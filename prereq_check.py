"""
prereq_check.py — Windows runtime prerequisite verification.

pywebview on Windows pulls in pythonnet at import time, which hard-crashes
with an opaque 'Failed to resolve Python.Runtime.Loader.Initialize' if the
machine is missing .NET Framework 4.7.2+ or the Edge WebView2 Runtime.
That crash surfaces as a useless 'Unhandled exception in script' popup.

This module probes the registry BEFORE we import webview, and if anything
is missing, shows a native Win32 MessageBox pointing the user at the right
installers. stdlib only (winreg, ctypes, webbrowser) so it can't itself
fail on a missing runtime.

References:
  .NET detection — learn.microsoft.com/dotnet/framework/migration-guide/
                   how-to-determine-which-versions-are-installed
  WebView2 detection — learn.microsoft.com/microsoft-edge/webview2/
                       concepts/distribution#detect-if-a-suitable-webview2-runtime-is-already-installed
"""

from __future__ import annotations

import sys
import webbrowser
from typing import List, Tuple

# .NET Framework 4.7.2 Release code: 461808 on most Windows, 461814 on
# Win10 1803+. Comparing with >= 461808 covers both.
_NETFX_MIN_RELEASE = 461808

# Evergreen WebView2 Runtime GUID — identical on x64 and x86.
_WEBVIEW2_GUID = "{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}"

_NETFX_URL = "https://dotnet.microsoft.com/download/dotnet-framework/net48"
_WEBVIEW2_URL = "https://developer.microsoft.com/microsoft-edge/webview2/"

# MessageBox style flags (winuser.h).
_MB_YESNO = 0x04
_MB_ICONERROR = 0x10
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

    # Evergreen registers under any of these; per-user install lives in HKCU.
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


def ensure_windows_prereqs() -> None:
    """Abort with a friendly dialog if .NET Framework or WebView2 is missing.

    No-op on non-Windows platforms. Must run BEFORE ``import webview``.
    """
    if sys.platform != "win32":
        return

    missing: List[Tuple[str, str]] = []
    if not _netfx_installed():
        missing.append((".NET Framework 4.8", _NETFX_URL))
    if not _webview2_installed():
        missing.append(("Microsoft Edge WebView2 Runtime", _WEBVIEW2_URL))

    if not missing:
        return

    bullet_list = "\n".join(f"  \u2022 {name}" for name, _ in missing)
    text = (
        "Isle Overlay needs a couple of free Microsoft runtimes that aren't "
        "installed on this PC:\n\n"
        f"{bullet_list}\n\n"
        "These are one-click installers direct from Microsoft and take about "
        "a minute. Open the download page(s) in your browser now?"
    )
    _prompt_and_open(
        "Isle Overlay \u2014 missing prerequisite",
        text,
        [url for _, url in missing],
    )
    sys.exit(1)


def show_runtime_error_dialog(exc: BaseException) -> None:
    """Fallback for a registry-passed-but-import-still-crashed pythonnet failure."""
    if sys.platform != "win32":
        sys.stderr.write(f"\nFailed to initialize webview: {exc}\n")
        return

    text = (
        "Isle Overlay failed to initialize the Microsoft .NET / WebView2 "
        "runtime that pywebview needs.\n\n"
        f"Technical detail: {type(exc).__name__}: {exc}\n\n"
        "Try installing or repairing:\n"
        "  \u2022 Microsoft Edge WebView2 Runtime\n"
        "  \u2022 .NET Framework 4.8\n\n"
        "Open the WebView2 download page in your browser now?"
    )
    _prompt_and_open(
        "Isle Overlay \u2014 runtime init failed",
        text,
        [_WEBVIEW2_URL, _NETFX_URL],
    )
