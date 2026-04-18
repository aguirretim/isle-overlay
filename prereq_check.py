"""
prereq_check.py — Windows runtime prerequisite verification + canary.

pywebview on Windows reaches pythonnet through ``guilib.initialize()``,
which runs during ``webview.start()`` — well after ``import webview``
has already succeeded. That means a naive ``try: import webview`` guard
catches nothing, and the opaque ``Failed to resolve
Python.Runtime.Loader.Initialize`` crash reaches the user as an
"Unhandled exception in script" popup.

This module runs three checks at startup, in order:

1. Registry probe — confirms .NET Framework 4.7.2+ and Edge WebView2
   Runtime are present. Catches stripped-down Windows installs fast.
2. Mark-of-the-Web (MOTW) scrub — strips ``:Zone.Identifier`` alternate
   data streams from every DLL/PYD/EXE under ``_internal/``. When users
   extract a downloaded ZIP without clicking Properties → Unblock first,
   Windows propagates MOTW to every file inside, and .NET CAS refuses
   to resolve managed entry points in marked assemblies. This is the
   single most common trigger of the Initialize-resolution error.
3. pythonnet canary — eagerly ``import clr`` so any remaining failure
   fires inside our try/except rather than deep inside the GUI loop.

stdlib only (os, sys, winreg, ctypes, webbrowser) so prereq_check itself
cannot fail from a missing runtime.

References:
  .NET detection — learn.microsoft.com/dotnet/framework/migration-guide/
                   how-to-determine-which-versions-are-installed
  WebView2 detection — learn.microsoft.com/microsoft-edge/webview2/
                       concepts/distribution
  Zone.Identifier ADS — learn.microsoft.com/windows/win32/api/
                       urlmon/nf-urlmon-izoneidentifier-setid
"""

from __future__ import annotations

import os
import sys
import webbrowser
from typing import List, Optional, Tuple

_NETFX_MIN_RELEASE = 461808          # .NET Framework 4.7.2 (also matches 461814).
_WEBVIEW2_GUID = "{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}"

_NETFX_URL = "https://dotnet.microsoft.com/download/dotnet-framework/net48"
_WEBVIEW2_URL = "https://developer.microsoft.com/microsoft-edge/webview2/"

_MB_YESNO = 0x04
_MB_OK = 0x00
_MB_ICONERROR = 0x10
_MB_ICONWARNING = 0x30
_MB_SYSTEMMODAL = 0x1000
_IDYES = 6


def _netfx_installed() -> bool:
    try:
        import winreg
        with winreg.OpenKey(
            winreg.HKEY_LOCAL_MACHINE,
            r"SOFTWARE\Microsoft\NET Framework Setup\NDP\v4\Full",
        ) as key:
            release, _ = winreg.QueryValueEx(key, "Release")
            return int(release) >= _NETFX_MIN_RELEASE
    except (OSError, ValueError, ImportError):
        return False


def _webview2_installed() -> bool:
    try:
        import winreg
    except ImportError:
        return False

    candidates = [
        (winreg.HKEY_LOCAL_MACHINE,
         rf"SOFTWARE\WOW6432Node\Microsoft\EdgeUpdate\Clients\{_WEBVIEW2_GUID}"),
        (winreg.HKEY_LOCAL_MACHINE,
         rf"SOFTWARE\Microsoft\EdgeUpdate\Clients\{_WEBVIEW2_GUID}"),
        (winreg.HKEY_CURRENT_USER,
         rf"SOFTWARE\Microsoft\EdgeUpdate\Clients\{_WEBVIEW2_GUID}"),
    ]
    for hive, subkey in candidates:
        try:
            with winreg.OpenKey(hive, subkey) as key:
                pv, _ = winreg.QueryValueEx(key, "pv")
                if pv and pv != "0.0.0.0":
                    return True
        except OSError:
            continue
    return False


def _message_box(title: str, text: str, style: int) -> int:
    try:
        import ctypes
        return ctypes.windll.user32.MessageBoxW(None, text, title, style)
    except Exception:  # noqa: BLE001
        sys.stderr.write(f"\n{title}\n\n{text}\n")
        return 0


def _prompt_and_open(title: str, text: str, urls: List[str]) -> None:
    result = _message_box(
        title, text, _MB_YESNO | _MB_ICONERROR | _MB_SYSTEMMODAL,
    )
    if result == _IDYES:
        for url in urls:
            try:
                webbrowser.open(url)
            except Exception:  # noqa: BLE001
                pass


def _strip_zone_identifier(path: str) -> bool:
    """Remove the ``:Zone.Identifier`` ADS from one file. True on success."""
    try:
        os.remove(path + ":Zone.Identifier")
        return True
    except (OSError, FileNotFoundError):
        return False


def _strip_bundle_motw() -> int:
    """Walk the frozen bundle's ``_internal/`` tree and strip MOTW from every
    native / managed binary. Returns the count of files unblocked (0 if the
    ADS wasn't present anywhere, which is the expected steady state)."""
    if not getattr(sys, "frozen", False):
        return 0  # dev-mode run from source — no bundle to scrub.

    bundle_root = os.path.dirname(os.path.abspath(sys.executable))
    internal = os.path.join(bundle_root, "_internal")
    if not os.path.isdir(internal):
        return 0

    stripped = 0
    targets = (".dll", ".pyd", ".exe")
    for dirpath, _dirnames, filenames in os.walk(internal):
        for fname in filenames:
            if fname.lower().endswith(targets):
                if _strip_zone_identifier(os.path.join(dirpath, fname)):
                    stripped += 1
    # Also scrub the exe itself.
    if _strip_zone_identifier(sys.executable):
        stripped += 1
    return stripped


def _canary_pythonnet() -> Optional[BaseException]:
    """Attempt to ``import clr`` here so any pythonnet failure surfaces
    inside the caller's try/except instead of inside ``webview.start()``."""
    try:
        import clr  # noqa: F401
        return None
    except BaseException as e:  # noqa: BLE001 - includes RuntimeError / SystemExit
        return e


def ensure_windows_prereqs() -> None:
    """Gate startup on .NET Framework + WebView2 + a working pythonnet.

    Shows a friendly dialog and ``sys.exit(1)``s on failure. No-op on
    non-Windows platforms. Must run BEFORE ``import webview``.
    """
    if sys.platform != "win32":
        return

    missing: List[Tuple[str, str]] = []
    if not _netfx_installed():
        missing.append((".NET Framework 4.8", _NETFX_URL))
    if not _webview2_installed():
        missing.append(("Microsoft Edge WebView2 Runtime", _WEBVIEW2_URL))

    if missing:
        bullet_list = "\n".join(f"  \u2022 {name}" for name, _ in missing)
        text = (
            "Isle Overlay needs a couple of free Microsoft runtimes that "
            "aren't installed on this PC:\n\n"
            f"{bullet_list}\n\n"
            "These are one-click installers direct from Microsoft and take "
            "about a minute. Open the download page(s) in your browser now?"
        )
        _prompt_and_open(
            "Isle Overlay \u2014 missing prerequisite",
            text,
            [url for _, url in missing],
        )
        sys.exit(1)

    # Silent MOTW scrub — fixes the common "downloaded ZIP not unblocked"
    # case without bothering the user.
    _strip_bundle_motw()

    # Canary — if pythonnet still fails (rare: installed-but-broken .NET,
    # AV tampering with Python.Runtime.dll, etc.), show a clear dialog
    # instead of letting the crash escape the overlay_app try/except.
    err = _canary_pythonnet()
    if err is not None:
        show_runtime_error_dialog(err)
        sys.exit(1)


def show_runtime_error_dialog(exc: BaseException) -> None:
    """Rich, troubleshooting-focused dialog for a pythonnet init failure."""
    if sys.platform != "win32":
        sys.stderr.write(f"\nFailed to initialize webview: {exc}\n")
        return

    text = (
        "Isle Overlay failed to initialize the Microsoft .NET / WebView2 "
        "runtime pywebview needs.\n\n"
        f"Technical detail: {type(exc).__name__}: {exc}\n\n"
        "Most common fixes, in order:\n\n"
        "1. Close this dialog, then right-click the ZIP you downloaded \u2192 "
        "Properties \u2192 tick 'Unblock' \u2192 OK. DELETE the extracted "
        "folder, then re-extract. Windows propagates a 'mark of the web' "
        "to every DLL inside a zip unless you unblock it first, and .NET "
        "refuses to load marked assemblies.\n\n"
        "2. Install the Microsoft Edge WebView2 Runtime (Evergreen) and "
        ".NET Framework 4.8 \u2014 both are free, both from Microsoft.\n\n"
        "3. Temporarily disable third-party antivirus (Avast, Kaspersky, "
        "Norton) while launching \u2014 some strip pythonnet because its "
        "pattern of a native process hosting .NET looks suspicious.\n\n"
        "Open the WebView2 and .NET download pages in your browser now?"
    )
    _prompt_and_open(
        "Isle Overlay \u2014 runtime init failed",
        text,
        [_WEBVIEW2_URL, _NETFX_URL],
    )
