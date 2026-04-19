"""
overlay_app.py — Isle Overlay entry point (Python core).

Owns:

* pywebview window (frameless, always-on-top, easy-drag) pointing at
  the bundled ``web/index.html``.
* ``JsApi`` class — the object JS calls via ``pywebview.api.*``.
* Clipboard watcher daemon thread — polls ``pyperclip.paste()``,
  runs each new string through :func:`coord_parser.parse`, and pushes
  valid coords to JS via ``window.evaluate_js("window.updatePlayer(...)")``.
* Global hotkeys — show/hide, recenter, opacity bump.
* Config load/save at ``%APPDATA%/isle-overlay/config.json``.

Follows PROJECT_PLAN.md sections 3, 4, 5, and 7 exactly. B2's web/ files
are opaque to this module; our only coupling is the
``window.updatePlayer(x, y)`` / ``window.recenter()`` / ``window.toggleVisible()``
JS function names plus the :class:`JsApi` method signatures.
"""

from __future__ import annotations

import json
import logging
import os
import secrets
import signal
import string
import sys
import threading
import time
import uuid
from copy import deepcopy
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import keyboard
import pyperclip

# Runtime prereq gate. pywebview only loads pythonnet later, from
# guilib.initialize() during webview.start() — i.e. deep inside the GUI
# loop, well after `import webview` succeeds. So wrapping the import is
# useless; prereq_check.ensure_windows_prereqs() instead (a) verifies
# .NET + WebView2 via registry, (b) silently strips the Mark-of-the-Web
# ADS from every bundled DLL so CAS doesn't reject them, (c) canary
# imports clr to force any remaining failure to fire here.
from prereq_check import ensure_windows_prereqs, show_runtime_error_dialog

ensure_windows_prereqs()

try:
    import webview
except (RuntimeError, ImportError, OSError) as _webview_init_err:
    show_runtime_error_dialog(_webview_init_err)
    sys.exit(1)

# paho-mqtt is optional — Group Sync simply disables itself if missing.
try:
    import paho.mqtt.client as mqtt  # type: ignore
    _HAS_PAHO = True
except ImportError:
    mqtt = None  # type: ignore
    _HAS_PAHO = False

from coord_parser import parse as parse_coords


# --------------------------------------------------------------------- #
# Win32 window-transparency helper.
# pywebview's `transparent=True` is NOT supported on Windows (OQ-1), but
# we can achieve the same effect post-creation by calling the native
# SetLayeredWindowAttributes API on our window's HWND. This makes the
# ENTIRE window — background, webview, everything — translucent so the
# game behind shows through. Distinct from map_alpha (basemap-only) and
# from the old CSS body-opacity (contents-only, window stayed opaque).
# --------------------------------------------------------------------- #
_WIN32_USER32 = None
_OVERLAY_HWND: Optional[int] = None


def _win32_user32():
    """Lazy-load user32 only on Windows; no-op on other OSes."""
    global _WIN32_USER32
    if _WIN32_USER32 is not None:
        return _WIN32_USER32
    if sys.platform != "win32":
        _WIN32_USER32 = False
        return False
    try:
        import ctypes
        _WIN32_USER32 = ctypes.WinDLL("user32", use_last_error=True)
    except Exception as e:  # noqa: BLE001
        log.warning("user32 load failed: %s", e)
        _WIN32_USER32 = False
    return _WIN32_USER32


def _find_overlay_hwnd(title: str = "Isle Overlay") -> Optional[int]:
    """Enumerate top-level windows and return the HWND whose title matches."""
    user32 = _win32_user32()
    if not user32:
        return None
    import ctypes
    from ctypes import wintypes
    found: list[int] = []
    enum_proto = ctypes.WINFUNCTYPE(
        ctypes.c_bool, wintypes.HWND, wintypes.LPARAM
    )

    def _cb(hwnd, _lparam):  # pragma: no cover — system callback
        length = user32.GetWindowTextLengthW(hwnd)
        if length <= 0:
            return True
        buf = ctypes.create_unicode_buffer(length + 1)
        user32.GetWindowTextW(hwnd, buf, length + 1)
        if buf.value == title:
            found.append(hwnd)
        return True

    try:
        user32.EnumWindows(enum_proto(_cb), 0)
    except Exception as e:  # noqa: BLE001
        log.warning("EnumWindows failed: %s", e)
        return None
    return found[0] if found else None


def _ensure_layered_style(hwnd: int) -> bool:
    """Toggle WS_EX_LAYERED on the window so alpha blending works."""
    user32 = _win32_user32()
    if not user32:
        return False
    GWL_EXSTYLE = -20
    WS_EX_LAYERED = 0x00080000
    try:
        ex = user32.GetWindowLongW(hwnd, GWL_EXSTYLE)
        if not (ex & WS_EX_LAYERED):
            user32.SetWindowLongW(hwnd, GWL_EXSTYLE, ex | WS_EX_LAYERED)
        return True
    except Exception as e:  # noqa: BLE001
        log.warning("SetWindowLongW failed: %s", e)
        return False


def set_window_alpha(alpha: float) -> bool:
    """
    Set true window translucency via SetLayeredWindowAttributes.
    ``alpha`` is 0.10–1.00 (we clamp below 0.10 so the window can't
    become click-invisible). Returns True on success. Caches the HWND
    so repeated slider drags don't re-enumerate windows.
    """
    global _OVERLAY_HWND
    user32 = _win32_user32()
    if not user32:
        return False
    hwnd = _OVERLAY_HWND
    if not hwnd:
        hwnd = _find_overlay_hwnd()
        if not hwnd:
            return False
        _OVERLAY_HWND = hwnd
        _ensure_layered_style(hwnd)
    LWA_ALPHA = 0x00000002
    a = max(0.10, min(1.00, float(alpha)))
    alpha_byte = max(25, min(255, int(round(a * 255))))
    try:
        user32.SetLayeredWindowAttributes(hwnd, 0, alpha_byte, LWA_ALPHA)
        return True
    except Exception as e:  # noqa: BLE001
        log.warning("SetLayeredWindowAttributes failed: %s", e)
        return False


# --------------------------------------------------------------------- #
# Game-attach — follow The Isle's window position/size while it moves.
#
# EAC-safety: this is strictly out-of-process. We enumerate top-level
# windows via user32.EnumWindows, read The Isle's HWND rect via
# GetWindowRect, and call MoveWindow on OUR OWN overlay HWND to match.
# We never touch the game's process memory, never use SetParent
# (which would make our HWND a child of the game's HWND — observable
# by EAC), never inject, never hook. Functionally identical to any
# external overlay that just draws next to the game.
# --------------------------------------------------------------------- #


def _find_isle_hwnd() -> Optional[int]:
    """Find The Isle's main window by title. Returns HWND or None."""
    user32 = _win32_user32()
    if not user32:
        return None
    import ctypes
    from ctypes import wintypes
    found: list[int] = []
    enum_proto = ctypes.WINFUNCTYPE(
        ctypes.c_bool, wintypes.HWND, wintypes.LPARAM
    )

    def _cb(hwnd, _lparam):  # pragma: no cover — system callback
        if not user32.IsWindowVisible(hwnd):
            return True
        length = user32.GetWindowTextLengthW(hwnd)
        if length <= 0:
            return True
        buf = ctypes.create_unicode_buffer(length + 1)
        user32.GetWindowTextW(hwnd, buf, length + 1)
        title = buf.value
        # Exclude our own overlay (same-process HWND).
        if title == "Isle Overlay":
            return True
        # The Isle's Unreal window title is literally "The Isle" or
        # "TheIsle" depending on build; match either and some variants.
        low = title.strip().lower()
        if low in ("the isle", "theisle") or low.startswith("the isle"):
            found.append(hwnd)
        return True

    try:
        user32.EnumWindows(enum_proto(_cb), 0)
    except Exception as e:  # noqa: BLE001
        log.warning("EnumWindows (isle) failed: %s", e)
        return None
    return found[0] if found else None


def _isle_is_foreground() -> bool:
    """True only if The Isle is BOTH running AND the active foreground window.

    Used to gate the Tab->OCR hook so we don't capture screenshots when the
    user tabs in their browser, Discord, or any other app. The keyboard hook
    is global by necessity (no in-game input API), so this filter is what
    keeps it scoped to actual gameplay.
    """
    user32 = _win32_user32()
    if not user32:
        return False
    isle = _find_isle_hwnd()
    if not isle:
        return False
    try:
        fg = user32.GetForegroundWindow()
    except Exception:  # noqa: BLE001
        return False
    return bool(fg) and int(fg) == int(isle)


def _get_window_rect(hwnd: int):
    """Return (left, top, right, bottom) or None on failure."""
    user32 = _win32_user32()
    if not user32:
        return None
    import ctypes
    from ctypes import wintypes
    rect = wintypes.RECT()
    if not user32.GetWindowRect(hwnd, ctypes.byref(rect)):
        return None
    return (rect.left, rect.top, rect.right, rect.bottom)


def _is_iconic(hwnd: int) -> bool:
    """True if the window is minimized."""
    user32 = _win32_user32()
    if not user32:
        return False
    try:
        return bool(user32.IsIconic(hwnd))
    except Exception:
        return False


class GameAttach(threading.Thread):
    """Polls The Isle's HWND at ~5 Hz and keeps our overlay aligned.

    Modes:
        fit=False (default) — overlay keeps its own size, follows the
            game's top-left with a fixed offset captured at attach time.
            Best when the user wants a small floating panel that tracks
            the game as they move/resize it.
        fit=True — overlay resizes to match the game's full rect each
            tick. Best for a full-coverage HUD-style overlay.
    """

    POLL_SECONDS = 0.20

    def __init__(self, api: "JsApi", fit: bool = False, offset=(0, 0)):
        super().__init__(daemon=True, name="isle-overlay-attach")
        self._api = api
        self._fit = fit
        self._offset = offset
        self._stop_event = threading.Event()
        self._last_isle_hwnd: Optional[int] = None
        self._was_hidden = False

    @property
    def fit(self) -> bool:
        return self._fit

    @fit.setter
    def fit(self, value: bool) -> None:
        self._fit = bool(value)

    @property
    def offset(self):
        return self._offset

    @offset.setter
    def offset(self, value) -> None:
        try:
            self._offset = (int(value[0]), int(value[1]))
        except (TypeError, ValueError, IndexError):
            self._offset = (0, 0)

    def stop(self) -> None:
        self._stop_event.set()

    def run(self) -> None:  # pragma: no cover — thread loop
        while not self._stop_event.wait(self.POLL_SECONDS):
            try:
                self._tick()
            except Exception as e:  # noqa: BLE001
                log.debug("GameAttach tick error: %s", e)

    def _tick(self) -> None:
        user32 = _win32_user32()
        if not user32:
            return
        isle = _find_isle_hwnd()
        self._last_isle_hwnd = isle
        ov = _find_overlay_hwnd()
        if not ov:
            return
        if not isle:
            # Game isn't running — do nothing destructive. Overlay stays
            # wherever user left it.
            return
        # If game minimized: hide overlay. If restored: bring back.
        if _is_iconic(isle):
            if not self._was_hidden:
                try:
                    user32.ShowWindow(ov, 0)  # SW_HIDE
                except Exception:
                    pass
                self._was_hidden = True
            return
        if self._was_hidden:
            try:
                user32.ShowWindow(ov, 5)  # SW_SHOW
            except Exception:
                pass
            self._was_hidden = False
        rect = _get_window_rect(isle)
        if not rect:
            return
        gl, gt, gr, gb = rect
        gw, gh = gr - gl, gb - gt
        if self._fit:
            try:
                user32.MoveWindow(ov, gl, gt, gw, gh, True)
            except Exception as e:  # noqa: BLE001
                log.debug("MoveWindow(fit) failed: %s", e)
        else:
            orect = _get_window_rect(ov)
            if not orect:
                return
            ol, ot, or_, ob = orect
            ow, oh = or_ - ol, ob - ot
            dx, dy = self._offset
            nx, ny = gl + dx, gt + dy
            # No-op if already where we want — avoids thrash.
            if (ol, ot) == (nx, ny):
                return
            try:
                user32.MoveWindow(ov, nx, ny, ow, oh, True)
            except Exception as e:  # noqa: BLE001
                log.debug("MoveWindow(follow) failed: %s", e)


def _compute_attach_offset() -> tuple:
    """Capture current (overlay_left - isle_left, overlay_top - isle_top).
    Used when the user clicks Attach so the overlay stays where it is
    relative to the game at that moment."""
    isle = _find_isle_hwnd()
    ov = _find_overlay_hwnd()
    if not isle or not ov:
        return (0, 0)
    ir = _get_window_rect(isle)
    orr = _get_window_rect(ov)
    if not ir or not orr:
        return (0, 0)
    return (orr[0] - ir[0], orr[1] - ir[1])

# --------------------------------------------------------------------- #
# Logging — stderr + rotating file at <project-root>/debug.log.
# The file is TRUNCATED on each launch so only the latest session's
# diagnostics are kept. The JS side pipes console.log / errors / style
# checks through JsApi.log(), so this file is the single source of truth
# for what actually happened this run.
# --------------------------------------------------------------------- #
def _debug_log_path() -> Path:
    """Project-root debug.log, never in %APPDATA% so it's easy to read."""
    if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
        # When frozen, write next to the exe, not inside the bundle.
        return Path(sys.executable).resolve().parent / "debug.log"
    return Path(__file__).resolve().parent / "debug.log"


_LOG_FMT = "%(asctime)s %(levelname)s %(name)s: %(message)s"

_root_logger = logging.getLogger()
_root_logger.setLevel(os.environ.get("ISLE_OVERLAY_LOG", "DEBUG").upper())

# stderr handler (always on)
_stderr_handler = logging.StreamHandler()
_stderr_handler.setFormatter(logging.Formatter(_LOG_FMT))
_root_logger.addHandler(_stderr_handler)

# File handler — truncate-on-launch so I can read a clean per-run log
try:
    _debug_path = _debug_log_path()
    _debug_path.parent.mkdir(parents=True, exist_ok=True)
    _file_handler = logging.FileHandler(_debug_path, mode="w", encoding="utf-8")
    _file_handler.setFormatter(logging.Formatter(_LOG_FMT))
    _file_handler.setLevel(logging.DEBUG)
    _root_logger.addHandler(_file_handler)
except Exception:
    # Non-fatal — stderr still works.
    pass

log = logging.getLogger("isle-overlay")
log.info("====== isle-overlay launch ======")
log.info("python %s", sys.version.replace("\n", " "))
log.info("cwd: %s", os.getcwd())
log.info("script: %s", Path(__file__).resolve())

# --------------------------------------------------------------------- #
# Paths
# --------------------------------------------------------------------- #

APP_NAME = "isle-overlay"


def _resolve_web_path(filename: str = "index.html") -> str:
    """
    Return an absolute filesystem path to a file under ``web/``, handling
    both dev mode and PyInstaller frozen mode.

    When frozen, PyInstaller extracts bundled data to ``sys._MEIPASS``
    (see PROJECT_PLAN.md OQ-4). In dev mode we resolve relative to this
    source file.
    """
    if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
        base = Path(sys._MEIPASS)  # type: ignore[attr-defined]
    else:
        base = Path(__file__).resolve().parent
    return str(base / "web" / filename)


def _prepare_cache_busted_html() -> str:
    """
    Edge WebView2 caches ``style.css`` / ``map.js`` / ``index.html`` across
    launches — edits to those files don't appear until cache entries expire
    or the user manually wipes the WebView cache. That made iterative UI
    work silently invisible for the user.

    Fix: generate a launch-scoped copy ``web/index.runtime.html`` whose asset
    URLs carry ``?v=<mtime>`` query strings. The mtime of each referenced
    local file becomes the version, so edits automatically invalidate cache
    on next launch.  localStorage (user pins, saved layers, window geom)
    persists unaffected because we aren't touching cookies / storage.

    Returns the absolute filesystem path of the generated runtime HTML.
    Falls back to the original ``index.html`` on any failure so the app
    still starts.
    """
    import re

    try:
        src = Path(_resolve_web_path("index.html"))
        web_dir = src.parent
        if not src.exists():
            return _resolve_web_path("index.html")
        html = src.read_text(encoding="utf-8")

        def _ver_for(rel_url: str) -> str:
            # Strip query/fragment, resolve against web_dir, stat mtime.
            asset = rel_url.split("?")[0].split("#")[0]
            path = (web_dir / asset).resolve()
            try:
                return str(int(path.stat().st_mtime))
            except OSError:
                return "0"

        # Cache-bust <link href="..."> and <script src="..."> and a few
        # other common local refs. Skip http(s):// and data: URLs; only
        # touch relative paths.
        def _bust(m: "re.Match[str]") -> str:
            prefix, quote, url = m.group(1), m.group(2), m.group(3)
            if url.startswith(("http://", "https://", "data:", "//", "mailto:")):
                return m.group(0)
            ver = _ver_for(url)
            sep = "&" if "?" in url else "?"
            return f"{prefix}{quote}{url}{sep}v={ver}{quote}"

        patterns = [
            r"""(<link\b[^>]*?\shref=)(["'])([^"'<>]+)\2""",
            r"""(<script\b[^>]*?\ssrc=)(["'])([^"'<>]+)\2""",
        ]
        for pat in patterns:
            html = re.sub(pat, _bust, html, flags=re.IGNORECASE)

        # Inject a visible build-timestamp marker into the status strip so
        # the user can verify at a glance whether the freshly-edited CSS
        # actually loaded. If they see an outdated timestamp, the cache is
        # still serving an old copy and the Inspect panel will confirm.
        import datetime
        stamp = datetime.datetime.now().strftime("%H:%M:%S")
        css_mtime = _ver_for("style.css")
        marker = (
            f'<span class="st-build" style="margin-left:auto;font-family:Meiryo,Arial,sans-serif;'
            f'color:#7ecf4a;font-weight:700;font-size:10px;letter-spacing:0.04em;'
            f'padding:0 8px;opacity:0.75;">BUILD {stamp} · css v{css_mtime}</span>'
        )
        # Insert right before </div> that closes the status strip, or at end
        # of body if not found.
        if 'id="status-strip"' in html:
            html = re.sub(
                r'(<div[^>]*id="status-strip"[^>]*>)',
                r'\1' + marker,
                html,
                count=1,
            )

        # Inject the JS diagnostics block. Runs on DOMContentLoaded +
        # window.load, reports stylesheet status, computed font-family on
        # body, POI-label class counts, Leaflet init status, and traps
        # console.log / console.error / uncaught errors / unhandled
        # rejections. All piped to pywebview.api.log() → Python file log.
        diag_script = """
<script>
/* === isle-overlay runtime diagnostics (auto-injected) ===
   Pipes browser-side state to pywebview.api.log() so the Python
   debug.log captures exactly what the WebView actually rendered. */
(function () {
  var Q = [];  // queue until pywebview.api is ready
  function post(level, msg) {
    try {
      if (window.pywebview && window.pywebview.api && window.pywebview.api.log) {
        window.pywebview.api.log(level, msg);
      } else {
        Q.push([level, msg]);
      }
    } catch (e) { /* ignore */ }
  }
  function flush() {
    while (Q.length && window.pywebview && window.pywebview.api) {
      var e = Q.shift();
      try { window.pywebview.api.log(e[0], e[1]); } catch (_) {}
    }
  }
  window.addEventListener("pywebviewready", flush);
  setInterval(flush, 500);

  // --- Trap console + errors ---
  ["log", "warn", "error"].forEach(function (fn) {
    var orig = console[fn];
    console[fn] = function () {
      try {
        var parts = Array.prototype.slice.call(arguments).map(function (a) {
          if (typeof a === "string") return a;
          try { return JSON.stringify(a); } catch (_) { return String(a); }
        });
        post(fn === "log" ? "info" : fn, "console." + fn + ": " + parts.join(" "));
      } catch (_) {}
      return orig.apply(console, arguments);
    };
  });
  window.addEventListener("error", function (ev) {
    post("error", "window.onerror: " + ev.message + " @ " +
         (ev.filename || "?") + ":" + (ev.lineno || "?") + ":" + (ev.colno || "?"));
  });
  window.addEventListener("unhandledrejection", function (ev) {
    post("error", "unhandledrejection: " + (ev.reason && ev.reason.stack ? ev.reason.stack : ev.reason));
  });

  // --- Stylesheet + DOM diagnostic report ---
  function report(stage) {
    try {
      var sheets = Array.from(document.styleSheets).map(function (s) {
        var href = s.href ? s.href.split("/").pop() : "(inline)";
        var rules;
        try { rules = s.cssRules ? s.cssRules.length : "?"; }
        catch (e) { rules = "BLOCKED (" + (e.name || "?") + ")"; }
        return href + "=" + rules + " rules";
      });
      post("info", "[" + stage + "] stylesheets: " + sheets.join(" | "));

      var body = document.body;
      var cs = getComputedStyle(body);
      post("info", "[" + stage + "] body font-family: " + cs.fontFamily);
      post("info", "[" + stage + "] body font-weight: " + cs.fontWeight + ", size: " + cs.fontSize);

      var counts = {};
      ["poi-label", "poi-label-area", "poi-label-area-major",
       "poi-label-area-sub", "poi-label-area-water", "poi-label-area-mountain",
       "poi-label-area-coastal", "poi-marker", "leaflet-div-icon",
       "pywebview-drag-region", "top-bar", "layers-panel", "legend-panel"].forEach(function (cls) {
        counts[cls] = document.getElementsByClassName(cls).length;
      });
      post("info", "[" + stage + "] class counts: " + JSON.stringify(counts));

      // Sample one area-major element's computed styles to confirm CSS applied
      var maj = document.querySelector(".poi-label-area-major .poi-label-inner");
      if (maj) {
        var mc = getComputedStyle(maj);
        post("info", "[" + stage + "] .poi-label-area-major .poi-label-inner: " +
             "font=" + mc.fontFamily + " size=" + mc.fontSize +
             " weight=" + mc.fontWeight + " color=" + mc.color +
             " stroke-width=" + mc.webkitTextStrokeWidth);
      } else {
        post("warn", "[" + stage + "] no .poi-label-area-major element found yet");
      }

      // Sample the top-bar title color
      var title = document.querySelector(".top-bar .title");
      if (title) {
        var tc = getComputedStyle(title);
        post("info", "[" + stage + "] top-bar title: " +
             "font=" + tc.fontFamily + " size=" + tc.fontSize +
             " color=" + tc.color);
      }

      // Report Leaflet init
      post("info", "[" + stage + "] Leaflet loaded: " + (typeof L !== "undefined") +
           ", map global: " + (typeof window.__isleMap !== "undefined" ? "yes" : "no"));

      // Report map zoom + leaflet-container class list (tells us if
      // labels-hide-areas / labels-hide-landmarks are active).
      var lc = document.querySelector(".leaflet-container");
      if (lc) {
        post("info", "[" + stage + "] .leaflet-container classes: " + lc.className);
      }
      // Grab a sample area label's computed opacity/visibility/display and
      // bounding rect so we know if CSS is applied AND if it's in-viewport.
      var majEl = document.querySelector(".poi-label-area-major");
      if (majEl) {
        var ms = getComputedStyle(majEl);
        var r = majEl.getBoundingClientRect();
        post("info", "[" + stage + "] major area wrapper: opacity=" + ms.opacity +
             " visibility=" + ms.visibility + " display=" + ms.display +
             " rect=" + Math.round(r.left) + "," + Math.round(r.top) +
             " " + Math.round(r.width) + "x" + Math.round(r.height));
      }

      // Report viewport + window dims
      post("info", "[" + stage + "] viewport: " + window.innerWidth + "x" + window.innerHeight +
           " devicePixelRatio=" + window.devicePixelRatio);
    } catch (e) {
      post("error", "[" + stage + "] report failed: " + (e.stack || e.message));
    }
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", function () { report("DOMContentLoaded"); });
  } else {
    report("already-loaded");
  }
  window.addEventListener("load", function () {
    setTimeout(function () { report("load+500ms"); }, 500);
    setTimeout(function () { report("load+2s"); }, 2000);
  });
})();
</script>
"""
        # Inject before </body> if present, else append to end.
        if "</body>" in html:
            html = html.replace("</body>", diag_script + "</body>", 1)
        else:
            html = html + diag_script

        out = web_dir / "index.runtime.html"
        out.write_text(html, encoding="utf-8")
        log.info("cache-busted HTML ready: %s (css v%s, build %s)",
                 out, css_mtime, stamp)
        log.info("debug log: %s", _debug_log_path())
        return str(out)
    except Exception as e:  # noqa: BLE001
        log.warning("cache-bust failed (%s); loading index.html directly", e)
        return _resolve_web_path("index.html")


def _user_config_dir() -> Path:
    """``%APPDATA%/isle-overlay`` on Windows; XDG-style fallback elsewhere."""
    appdata = os.environ.get("APPDATA")
    if appdata:
        return Path(appdata) / APP_NAME
    return Path.home() / f".{APP_NAME}"


def _user_config_path() -> Path:
    return _user_config_dir() / "config.json"


def _default_config_path() -> Path:
    if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
        base = Path(sys._MEIPASS)  # type: ignore[attr-defined]
    else:
        base = Path(__file__).resolve().parent
    return base / "config_default.json"


# --------------------------------------------------------------------- #
# Config load / save
# --------------------------------------------------------------------- #


def _deep_merge(base: Dict[str, Any], override: Dict[str, Any]) -> Dict[str, Any]:
    """Recursively merge ``override`` into ``base`` (non-destructive)."""
    out = deepcopy(base)
    for k, v in override.items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _deep_merge(out[k], v)
        else:
            out[k] = v
    return out


def load_config() -> Dict[str, Any]:
    """
    Load ``config_default.json``, then merge any keys the user has
    overridden in ``%APPDATA%/isle-overlay/config.json`` on top.

    First-run behavior: user file may not exist; we create the directory
    but do NOT write a user config until something changes.
    """
    with _default_config_path().open("r", encoding="utf-8") as f:
        defaults = json.load(f)

    user_path = _user_config_path()
    if user_path.exists():
        try:
            with user_path.open("r", encoding="utf-8") as f:
                user_cfg = json.load(f)
            return _deep_merge(defaults, user_cfg)
        except (OSError, json.JSONDecodeError) as e:
            log.warning("user config unreadable (%s); using defaults", e)
    return defaults


def save_config(cfg: Dict[str, Any]) -> None:
    """Persist full config dict to ``%APPDATA%/isle-overlay/config.json``."""
    path = _user_config_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".json.tmp")
    with tmp.open("w", encoding="utf-8") as f:
        json.dump(cfg, f, indent=2)
    tmp.replace(path)


# --------------------------------------------------------------------- #
# JsApi — surface exposed to JS via pywebview
# --------------------------------------------------------------------- #


class JsApi:
    """
    Python methods callable from JS as ``pywebview.api.<method>(...)``.

    pywebview invokes these on internal worker threads; any shared state
    must be guarded by the instance lock ``self._lock``. Methods whose
    names start with ``_`` are **not** exposed to JS (pywebview convention).

    All return values must be JSON-serializable.
    """

    def __init__(self, config: Dict[str, Any]) -> None:
        self._config: Dict[str, Any] = config
        self._lock = threading.Lock()
        self._win: Optional[webview.Window] = None
        self._visible: bool = True
        self._group: Optional["GroupSyncManager"] = None  # set after construction

    # -- wiring (not JS-visible) ---------------------------------------

    def _set_window(self, w: "webview.Window") -> None:
        self._win = w

    def _window(self) -> Optional["webview.Window"]:
        return self._win

    def _set_group(self, g: "GroupSyncManager") -> None:
        self._group = g

    def _snapshot(self) -> Dict[str, Any]:
        with self._lock:
            return deepcopy(self._config)

    def _mutate(self, mutator) -> None:
        """Run ``mutator(config_dict)`` under the lock and persist."""
        with self._lock:
            mutator(self._config)
            try:
                save_config(self._config)
            except OSError as e:
                log.warning("config save failed: %s", e)

    # -- JS-callable surface -------------------------------------------

    def get_config(self) -> Dict[str, Any]:
        """Return the full config dict for JS initialization."""
        return self._snapshot()

    def set_opacity(self, value: float) -> bool:
        """
        Set TRUE window-level transparency (10%–100%) via Win32's
        SetLayeredWindowAttributes, so you can see the game behind the
        overlay, not just a CSS-dimmed window. Original pywebview
        ``transparent=True`` isn't supported on Windows (OQ-1); we do
        it post-creation at the native HWND level.

        JS side also sets ``document.body.style.opacity`` for visual
        preview, but this Python path is the authoritative transparency.
        """
        try:
            v = float(value)
        except (TypeError, ValueError):
            return False
        v = max(0.10, min(1.00, v))
        # Apply at the window level — this is the actual see-through.
        set_window_alpha(v)
        self._mutate(lambda c: c.update({"opacity": v}))
        return True

    def set_map_alpha(self, value: float) -> bool:
        """
        Persist the user's chosen map-basemap transparency (0.10–1.00).
        Separate from ``set_opacity`` — this fades ONLY the basemap image
        via Leaflet's imageOverlay.setOpacity, leaving POI markers,
        labels, and UI chrome fully visible. Useful for seeing through
        the map to the game behind without losing control readability.
        """
        try:
            v = float(value)
        except (TypeError, ValueError):
            return False
        v = max(0.10, min(1.0, v))
        self._mutate(lambda c: c.update({"map_alpha": v}))
        return True

    def set_food_display_mode(self, mode: str) -> bool:
        """
        Persist the user's food display preference. Three values:
          - "precise" : individual species markers only (deep-dive default)
          - "zones"   : DBSCAN cluster polygons per food group (quick read)
          - "both"    : zones as context + markers on top
        Any other value is ignored.
        """
        if mode not in ("precise", "zones", "both"):
            return False
        self._mutate(lambda c: c.update({"food_display_mode": mode}))
        return True

    def set_food_zones_mode(self, on: bool) -> bool:
        """Legacy single-bool API — mapped onto the new 3-way mode.
        Kept so older saved configs / external callers don't break."""
        return self.set_food_display_mode("zones" if on else "precise")

    def set_compact_mode(self, on: bool) -> bool:
        """Persist compact-toolbar preference. When True, the UI collapses
        every panel (legend, layer menu, status strip, control cluster)
        down to a drag handle + expand button. Click to re-expand."""
        self._mutate(lambda c: c.update({"compact_mode": bool(on)}))
        return True

    def set_trail_enabled(self, on: bool) -> bool:
        """Persist the breadcrumb-trail visibility preference."""
        self._mutate(lambda c: c.update({"trail_enabled": bool(on)}))
        return True

    def test_ocr(self) -> dict:
        """
        Run a diagnostic OCR capture immediately and return a dict the
        JS side can render. Works regardless of the tab_status_sync
        setting — useful for verifying the pipeline before binding it
        to a key. If coords are successfully extracted, they're also
        pushed to the overlay via window.updatePlayer.
        """
        try:
            from status_ocr import diagnose
        except ImportError as e:
            return {
                "ok": False,
                "stage": "import",
                "error": f"status_ocr module not found: {e}",
            }
        # Same game-window crop as the live Tab capture — without it OCR
        # picks up desktop noise and the Preferred Food column gets garbled.
        crop = None
        isle = _find_isle_hwnd()
        if isle:
            crop = _get_window_rect(isle)
        result = diagnose(crop_rect=crop)
        log.info("OCR test_ocr() result: ok=%s stage=%s coords=%s error=%s",
                 result.get("ok"), result.get("stage"),
                 result.get("coords"), result.get("error"))
        # If coords parsed, also push them to the map so the user sees
        # the dot move during the diagnostic. Same goes for the profile —
        # firing it through updateProfile makes the auto-filter and chip
        # respond identically to a real Tab capture.
        if result.get("ok") and result.get("coords"):
            c = result["coords"]
            w = self._window()
            if w is not None:
                try:
                    w.evaluate_js(
                        f"window.updatePlayer && window.updatePlayer({c['x']}, {c['y']});"
                    )
                except Exception as e:  # noqa: BLE001
                    log.debug("test_ocr → evaluate_js failed: %s", e)
                profile = result.get("profile") or {}
                if profile.get("diet") or profile.get("preferred_food"):
                    try:
                        import json as _json
                        payload = _json.dumps(profile)
                        w.evaluate_js(
                            f"window.updateProfile && window.updateProfile({payload});"
                        )
                    except Exception as e:  # noqa: BLE001
                        log.debug("test_ocr profile -> evaluate_js failed: %s", e)
        return result

    def set_tab_status_sync(self, enabled: bool, _copy_location_key: str = "") -> bool:
        """
        Persist the Tab→OCR-capture config. When `enabled` is True, every
        Tab press triggers a desktop screenshot + Windows OCR pass that
        reads the Lat/Long/Alt numbers off the in-game Status Report and
        pushes them into the overlay. Takes effect on next hotkey register
        (overlay restart rebinds the Tab hook).

        The legacy `copy_location_key` argument is retained for API
        backwards-compat but ignored — no key-forwarding happens anymore.
        """
        self._mutate(lambda c: c.update({
            "tab_status_sync": {
                "enabled": bool(enabled),
                "copy_location_key": "",  # deprecated, keep key so schema stays stable
            }
        }))
        return True

    # ----- Group Sync (multi-player position/chat over MQTT) ----- #

    def group_status(self) -> dict:
        if self._group is None:
            return {"available": False, "connected": False}
        return self._group.status()

    def group_create_room(self) -> dict:
        if self._group is None:
            return {"ok": False, "error": "group sync not available"}
        return self._group.create_room()

    def group_join_room(self, code: str) -> dict:
        if self._group is None:
            return {"ok": False, "error": "group sync not available"}
        return self._group.join_room(code)

    def group_leave_room(self) -> dict:
        if self._group is None:
            return {"ok": False, "error": "group sync not available"}
        return self._group.leave_room()

    def group_set_nickname(self, name: str) -> bool:
        if self._group is None:
            return False
        return self._group.set_nickname(name)

    def set_player_color(self, color: str) -> bool:
        """Persist the player's chosen marker color (hex like '#ff3dc0').
        Applies to the local player marker AND is broadcast to peers when
        in a Group Sync room (so they see you in your color, not the
        auto-assigned one)."""
        c = (color or "").strip()
        # Accept #rgb or #rrggbb only.
        import re as _re
        if not _re.match(r"^#(?:[0-9a-fA-F]{3}|[0-9a-fA-F]{6})$", c):
            return False
        self._mutate(lambda cfg: cfg.setdefault("player", {}).update({"color": c}))
        return True

    def set_player_species(self, species: str) -> bool:
        """Persist the player's species (matches an asset slug under
        web/assets/dinos/<slug>.jpg). Sent to peers via Group Sync so
        they see your dino's image on your marker."""
        s = (species or "").strip()[:32]
        self._mutate(lambda cfg: cfg.setdefault("player", {}).update({"species": s}))
        return True

    def group_set_auto_rejoin(self, on: bool) -> bool:
        if self._group is None:
            return False
        return self._group.set_auto_rejoin(on)

    def group_publish_position(self, x: float, y: float) -> None:
        if self._group is not None:
            try:
                self._group.push_position(float(x), float(y))
            except (TypeError, ValueError):
                pass

    def group_publish_profile(self, species: str, diet: str) -> None:
        if self._group is not None:
            self._group.push_profile(species or "", diet or "")

    def group_publish_pin(self, x: float, y: float, label: str = "") -> dict:
        if self._group is None:
            return {"ok": False, "error": "group sync not available"}
        return self._group.push_pin(float(x), float(y), label or "")

    def group_send_chat(self, text: str) -> dict:
        if self._group is None:
            return {"ok": False, "error": "group sync not available"}
        return self._group.send_chat(text or "")

    # ----- Game attach (EAC-safe, out-of-process follower) ----- #

    def attach_to_isle(self, fit: bool = False) -> dict:
        """Start tracking The Isle's window. Our overlay will follow
        its position (or its full rect, if fit=True) until detach_from_isle
        is called. Strictly out-of-process: we only read the game's
        window rect via user32.GetWindowRect and call MoveWindow on
        our own HWND. No injection, no SetParent, no hooks — EAC-safe.

        Returns {ok: bool, error?: str, fit: bool}."""
        isle = _find_isle_hwnd()
        if not isle:
            return {
                "ok": False,
                "error": "The Isle window not found. Launch the game first, "
                         "set it to Borderless Windowed in Video Settings, "
                         "then click Attach again.",
            }
        offset = _compute_attach_offset() if not fit else (0, 0)
        # Stop any existing thread before starting a new one.
        att = getattr(self, "_game_attach", None)
        if att and att.is_alive():
            att.stop()
        self._game_attach = GameAttach(self, fit=bool(fit), offset=offset)
        self._game_attach.start()
        self._mutate(lambda c: c.update({
            "attached": True,
            "attach_fit": bool(fit),
        }))
        log.info("attached to The Isle (fit=%s, offset=%s)", fit, offset)
        return {"ok": True, "fit": bool(fit)}

    def detach_from_isle(self) -> dict:
        """Stop tracking. Overlay becomes freely draggable again."""
        att = getattr(self, "_game_attach", None)
        if att and att.is_alive():
            att.stop()
        self._game_attach = None
        self._mutate(lambda c: c.update({"attached": False}))
        log.info("detached from The Isle")
        return {"ok": True}

    def is_attached(self) -> bool:
        """Whether the attach follower is currently running."""
        att = getattr(self, "_game_attach", None)
        return bool(att and att.is_alive())

    def isle_running(self) -> bool:
        """Cheap check the JS side uses to grey-out the Attach button
        when The Isle isn't launched yet."""
        return _find_isle_hwnd() is not None

    def save_layer_state(self, layer: str, on: bool) -> bool:
        """Persist a POI layer's visibility flag."""
        if not isinstance(layer, str) or not layer:
            return False
        self._mutate(
            lambda c: c.setdefault("layers", {}).__setitem__(layer, bool(on))
        )
        return True

    def save_window_geometry(self, x: int, y: int, w: int, h: int) -> bool:
        """Persist current window position + size."""
        try:
            xi, yi, wi, hi = int(x), int(y), int(w), int(h)
        except (TypeError, ValueError):
            return False
        self._mutate(
            lambda c: c.setdefault("window", {}).update(
                {"x": xi, "y": yi, "w": wi, "h": hi}
            )
        )
        return True

    # Alias for the B1 task-brief naming (PROJECT_PLAN.md's ``save_window_geometry``
    # is the canonical one but some JS callers may prefer this).
    def save_window_position(self, x: int, y: int, w: int, h: int) -> bool:
        return self.save_window_geometry(x, y, w, h)

    # Two floors: user-grip drags must leave the window large enough
    # that the user can grab the grip again next time (the original bug:
    # a friend dragged the window down to ~220×40 and couldn't recover).
    # Compact-mode programmatic shrinks bypass the user floor because
    # they're always undoable via the visible compact-toggle button.
    MIN_W_USER, MIN_H_USER = 340, 220
    MIN_W_COMPACT, MIN_H_COMPACT = 300, 40
    MAX_W, MAX_H = 3840, 2160

    @classmethod
    def _clamp_size(cls, w: int, h: int, allow_compact: bool) -> Tuple[int, int]:
        """Apply the appropriate min/max bounds to a requested window size.
        Class method so it can be unit-tested without spinning up pywebview."""
        min_w = cls.MIN_W_COMPACT if allow_compact else cls.MIN_W_USER
        min_h = cls.MIN_H_COMPACT if allow_compact else cls.MIN_H_USER
        return (max(min_w, min(w, cls.MAX_W)),
                max(min_h, min(h, cls.MAX_H)))

    def resize_window(self, w: int, h: int, allow_compact: bool = False) -> bool:
        """Programmatic resize — called by the bottom-right corner grip
        in the web UI and by the compact-mode toggle.

        Frameless windows hide the OS resize border, so we ship our own
        grip that drags via ``pywebview.api.resize_window``. Default
        clamps enforce a usable floor (340×220) so the user can never
        drag the window so small that the grip itself is unreachable.

        ``allow_compact=True`` (passed by the compact-mode JS path)
        permits the smaller toolbar-strip floor (300×40) — safe because
        the compact-toggle button is always visible at that size and
        clicking it restores the pre-compact dimensions.
        """
        win = self._win
        if win is None:
            return False
        try:
            wi, hi = int(w), int(h)
        except (TypeError, ValueError):
            return False
        wi, hi = self._clamp_size(wi, hi, bool(allow_compact))
        try:
            win.resize(wi, hi)
            return True
        except Exception as e:  # noqa: BLE001
            log.warning("resize_window(%s, %s) failed: %s", wi, hi, e)
            return False

    def toggle_visible(self) -> bool:
        """Show or hide the overlay window."""
        w = self._win
        if w is None:
            return False
        try:
            if self._visible:
                w.hide()
                self._visible = False
            else:
                w.show()
                self._visible = True
            return self._visible
        except Exception as e:  # pywebview raises various platform errors
            log.warning("toggle_visible failed: %s", e)
            return False

    def request_recenter(self) -> bool:
        """Ask the JS side to recenter the map on the player marker."""
        w = self._win
        if w is None:
            return False
        try:
            w.evaluate_js("window.recenter && window.recenter();")
            return True
        except Exception as e:
            log.warning("request_recenter failed: %s", e)
            return False

    def log(self, level: str, msg: str) -> None:
        """JS-side logging bridge."""
        lvl = {
            "debug": logging.DEBUG,
            "info": logging.INFO,
            "warn": logging.WARNING,
            "warning": logging.WARNING,
            "error": logging.ERROR,
        }.get(str(level).lower(), logging.INFO)
        log.log(lvl, "[js] %s", msg)

    def quit_app(self) -> None:
        """Fast shutdown triggered from JS (e.g. the X button).

        Runs the exit sequence in a detached daemon thread so this
        method returns immediately to the JS bridge, then calls
        os._exit(0) within ~50ms — the window vanishes from the
        screen at the same moment the process disappears from Task
        Manager, matching normal Windows app close behavior.
        """
        threading.Thread(
            target=_fast_shutdown, args=(self,),
            daemon=True, name="quit-app",
        ).start()


# --------------------------------------------------------------------- #
# Clipboard watcher
# --------------------------------------------------------------------- #


class ClipboardWatcher(threading.Thread):
    """
    Daemon thread that polls the clipboard, parses coord strings, and
    pushes the ``(x, y)`` pair to JS via ``window.evaluate_js``.

    De-duplication:
      We compare against the **last raw clipboard string**, not the last
      parsed tuple. This avoids spamming JS when the player leaves their
      location on the clipboard while pasting it into Discord etc.
    """

    def __init__(
        self,
        window: "webview.Window",
        poll_ms: int = 300,
        stop_event: Optional[threading.Event] = None,
        position_callback=None,
    ) -> None:
        super().__init__(name="ClipboardWatcher", daemon=True)
        self._window = window
        self._poll_s = max(0.05, poll_ms / 1000.0)
        # NOTE: must NOT be named ``_stop`` — threading.Thread uses
        # ``self._stop()`` internally for thread cleanup, so shadowing
        # it with an Event instance breaks ``thread.join()``.
        self._stop_event = stop_event or threading.Event()
        self._last_raw: Optional[str] = None
        # Optional hook invoked with (x, y) every time a coord parses
        # successfully — wired to HotkeyManager.note_position so the
        # OCR outlier check has a ground-truth anchor to compare against.
        self._position_callback = position_callback

    def stop(self) -> None:
        self._stop_event.set()

    def run(self) -> None:
        while not self._stop_event.is_set():
            try:
                raw = pyperclip.paste()
            except Exception as e:
                # pyperclip can briefly fail on Windows if another app
                # holds the clipboard. Ignore and retry next tick.
                log.debug("clipboard read error: %s", e)
                self._stop_event.wait(self._poll_s)
                continue

            if raw != self._last_raw:
                self._last_raw = raw
                coords = parse_coords(raw) if raw else None
                if coords is not None:
                    x, y, _z = coords
                    # Anchor the OCR outlier check against this ground-truth
                    # position before we even push to JS. Order matters: if
                    # evaluate_js raises, we still want the anchor recorded.
                    if self._position_callback is not None:
                        try:
                            self._position_callback(x, y)
                        except Exception as e:  # noqa: BLE001
                            log.debug("position callback failed: %s", e)
                    try:
                        # pywebview serializes evaluate_js calls to the
                        # webview main thread internally; safe from any
                        # Python thread.
                        self._window.evaluate_js(
                            f"window.updatePlayer && window.updatePlayer({x}, {y});"
                        )
                        log.info("updatePlayer(%s, %s)", x, y)
                    except Exception as e:
                        log.warning("evaluate_js failed: %s", e)

            self._stop_event.wait(self._poll_s)


# --------------------------------------------------------------------- #
# Hotkey registration
# --------------------------------------------------------------------- #


class HotkeyManager:
    """
    Global hotkeys via the ``keyboard`` lib. Uses a single instance so
    we can cleanly unhook on shutdown.
    """

    def __init__(self, api: "JsApi", config: Dict[str, Any]) -> None:
        self._api = api
        self._config = config
        self._handles: list = []
        self._registered: bool = False

    def register(self) -> None:
        # window.events.loaded can fire more than once (page reloads,
        # pywebview dev loops). Guard against double-registration.
        if self._registered:
            return
        cfg = self._config
        toggle = cfg.get("hotkeys", {}).get("toggle", "ctrl+alt+m")
        recenter = cfg.get("hotkeys", {}).get("recenter", "ctrl+alt+r")
        compact = cfg.get("hotkeys", {}).get("compact", "ctrl+alt+c")

        try:
            self._handles.append(
                keyboard.add_hotkey(toggle, self._on_toggle, suppress=False)
            )
            self._handles.append(
                keyboard.add_hotkey(recenter, self._on_recenter, suppress=False)
            )
            self._handles.append(
                keyboard.add_hotkey(
                    "ctrl+alt+up", lambda: self._bump_opacity(+0.05), suppress=False
                )
            )
            self._handles.append(
                keyboard.add_hotkey(
                    "ctrl+alt+down", lambda: self._bump_opacity(-0.05), suppress=False
                )
            )
            # Compact-mode toggle keyboard escape. Critical safety net for
            # the case where the in-UI compact button has somehow gone
            # off-screen — user can always Ctrl+Alt+C to expand back to a
            # usable window without touching config files.
            self._handles.append(
                keyboard.add_hotkey(compact, self._on_compact_toggle, suppress=False)
            )

            # Optional: OCR the Status Report screen when Tab is pressed.
            # The Isle doesn't expose a Copy Location hotkey — the only way
            # to get coords to the clipboard is clicking the Lat/Long text
            # on the Tab menu. This hook captures the desktop + runs Windows
            # OCR to read those numbers without needing a click.
            # EAC-safe: we only read desktop pixels, never the game process.
            tab_cfg = cfg.get("tab_status_sync", {}) or {}
            tab_ocr_enabled = bool(tab_cfg.get("enabled", False))
            if tab_ocr_enabled:
                self._handles.append(
                    keyboard.on_press_key(
                        "tab", self._on_tab_status, suppress=False
                    )
                )
                # Release handler powers double-tap detection: a real
                # double-tap requires release-between, so this filters out
                # Windows key-repeat (holding Tab fires press events at the
                # OS auto-repeat rate which would otherwise look like spam).
                self._handles.append(
                    keyboard.on_release_key(
                        "tab", self._on_tab_release, suppress=False
                    )
                )
                log.info("Tab->OCR status-report capture registered")

            log.info(
                "hotkeys registered: toggle=%s recenter=%s compact=%s "
                "opacity=ctrl+alt+up/down",
                toggle,
                recenter,
                compact,
            )
            self._registered = True
        except Exception as e:
            # Commonly fails when the user isn't admin on Win10 and
            # another app already owns the hotkey. Log and continue.
            log.warning("hotkey registration failed: %s", e)

    def unregister(self) -> None:
        # unhook_all_hotkeys() only removes hotkey combinations — it leaves
        # on_press_key/on_release_key hooks (like our Tab listener) wired,
        # which keeps the `keyboard` library's listener thread alive and
        # blocks Python from exiting. unhook_all() removes BOTH and tears
        # down the listener thread, so the frozen exe exits cleanly on
        # close.
        try:
            keyboard.unhook_all_hotkeys()
        except Exception:
            pass
        try:
            keyboard.unhook_all()
        except Exception:
            pass
        self._handles.clear()
        self._registered = False

    # -- callbacks ------------------------------------------------------

    def _on_toggle(self) -> None:
        self._api.toggle_visible()

    def _on_recenter(self) -> None:
        self._api.request_recenter()

    def _on_compact_toggle(self) -> None:
        """Programmatically click the in-UI compact button. Triggers the
        same JS handler as a real click, so it picks up whatever current
        compact state is and toggles it. Works even when the button is
        rendered off-screen — the click still fires on the DOM node."""
        w = self._api._window()
        if w is None:
            return
        try:
            w.evaluate_js(
                "(function(){var b=document.getElementById('btn-compact');"
                "if(b){b.click();}})();"
            )
        except Exception as e:  # noqa: BLE001
            log.debug("compact toggle js failed: %s", e)

    def _bump_opacity(self, delta: float) -> None:
        cur = float(self._api.get_config().get("opacity", 0.85))
        new = max(0.10, min(1.0, cur + delta))
        self._api.set_opacity(new)
        w = self._api._window()
        if w is not None:
            # Same UI_OPACITY_FLOOR as map.js — keep the top-bar readable
            # no matter how low the user drops the slider.
            body_opacity = max(0.5, new)
            try:
                w.evaluate_js(
                    f"document.body && (document.body.style.opacity = {body_opacity});"
                )
            except Exception as e:
                log.debug("opacity js apply failed: %s", e)

    # -- Tab → OCR status capture --------------------------------------- #
    #
    # Throttled to at most one fire per 1.5s so holding Tab doesn't spam
    # the OCR engine (each OCR pass takes ~300-800 ms).
    #
    # Outlier rejection: OCR occasionally misreads a digit (e.g. ',' as '.'
    # in '320,196.925'), producing a position hundreds of meters from the
    # real one. We track the last accepted position and discard any new
    # reading that implies impossible movement — > 300_000 unreal units
    # within 30 seconds (well above any dino's sprint speed). After 30 s
    # of no readings we accept anything (player may have legitimately
    # traveled far between captures).

    _tab_last_fire_ms: float = 0.0
    _tab_last_press_ms: float = 0.0  # for double-tap detection
    _tab_was_released: bool = True   # filters Windows key-auto-repeat
    _tab_gen: int = 0                # bumped each press; OCR aborts on mismatch
    _last_pos_xy = None       # last accepted (x, y), unreal units
    _last_pos_t: float = 0.0  # monotonic seconds when accepted

    _OUTLIER_MAX_DIST = 300_000.0       # ~300 m in-game; bigger than any sprint
    _OUTLIER_PER_AXIS = 250_000.0       # single-axis jump cap (catches digit slips)
    _OUTLIER_TIME_WINDOW = 120.0        # seconds; beyond this, accept anything.
                                        # 250k units / 120s = >2km/s — well above
                                        # any real in-game movement, so widening
                                        # the window doesn't dilute the cap.
    _DOUBLE_TAP_MS = 400.0              # max gap between releases for double-tap
    # Map-bounds sanity. The Gateway map calibration ranges from -607 to 509
    # (simple) on X and -505 to 607 on Y, * 1000 = unreal units. Add a fat
    # safety margin to allow boats / out-of-bounds exploration.
    _MAP_BOUND_X = 1_500_000.0
    _MAP_BOUND_Y = 1_500_000.0
    # Two-sample agreement: when a coord arrives, we take a second OCR
    # ~250 ms later and only accept if both samples agree within this many
    # units on each axis. Eliminates almost all transient OCR misreads.
    _SAMPLE_GAP_S = 0.25
    _SAMPLE_AGREEMENT = 5_000.0  # units; two real reads of the same screen
                                 # always match to within OCR noise (<<1k)

    def _on_tab_release(self, event) -> None:  # keyboard.KeyboardEvent
        self._tab_was_released = True

    def _coord_in_bounds(self, x: float, y: float) -> bool:
        """Reject coords outside the playable map by a wide margin."""
        return abs(x) <= self._MAP_BOUND_X and abs(y) <= self._MAP_BOUND_Y

    def _is_outlier(self, x: float, y: float, now_s: float) -> bool:
        """True iff the new coord is an impossible jump from the last one.
        Checks both Euclidean distance AND per-axis delta — a single-digit
        OCR slip on one axis (e.g. 199,041 -> 199,041,000) explodes one axis
        without affecting the other, which the per-axis check catches.
        """
        if self._last_pos_xy is None:
            return False
        dt = now_s - self._last_pos_t
        if dt >= self._OUTLIER_TIME_WINDOW:
            return False
        px, py = self._last_pos_xy
        dx = abs(x - px)
        dy = abs(y - py)
        if dx > self._OUTLIER_PER_AXIS or dy > self._OUTLIER_PER_AXIS:
            return True
        dist = (dx * dx + dy * dy) ** 0.5
        return dist > self._OUTLIER_MAX_DIST

    def note_position(self, x: float, y: float) -> None:
        """Record a ground-truth position so the OCR outlier check has an
        anchor. The clipboard watcher calls this every time it parses a
        Copy Location string — that's the most reliable coord source we
        have (game-supplied, never OCR'd) and using it as the anchor stops
        consistent OCR misreads from teleporting the player dot when the
        clipboard already knows the real position.

        Tuple/float assignment is GIL-atomic in CPython, so no lock is
        needed even though clipboard, OCR, and main threads can all call
        this concurrently. The benign race is reading _last_pos_xy paired
        with the previous _last_pos_t — the only effect is one outlier
        check uses an off-by-one age, which the wide time window absorbs.
        """
        self._last_pos_xy = (x, y)
        self._last_pos_t = time.monotonic()

    def _on_tab_status(self, event) -> None:  # keyboard.KeyboardEvent
        # Filter Windows key-auto-repeat: in The Isle the user holds Tab
        # to view the Status Report, which fires repeated press events at
        # the OS auto-repeat rate (~30 Hz after a 250ms initial delay).
        # A real double-tap requires a release between presses, so we only
        # accept a press if the previous one was released.
        if not self._tab_was_released:
            return
        self._tab_was_released = False

        # Skip Alt+Tab / Ctrl+Tab / Shift+Tab / Win+Tab — only plain Tab
        # opens The Isle's Status Report, and Alt+Tab in particular means
        # the user is leaving the game window, not asking for coords.
        for mod in ("alt", "ctrl", "shift", "windows"):
            try:
                if keyboard.is_pressed(mod):
                    return
            except Exception:  # noqa: BLE001
                pass
        # Hard gate: only react when The Isle is the active foreground
        # window. The keyboard hook is global so without this we'd OCR the
        # desktop every time the user hits Tab in their browser, IDE, etc.
        if not _isle_is_foreground():
            return
        now_ms = time.monotonic() * 1000.0
        delta = now_ms - self._tab_last_press_ms
        self._tab_last_press_ms = now_ms
        # Bump generation BEFORE the double-tap check so any in-flight OCR
        # from the first press notices the mismatch and aborts.
        self._tab_gen += 1
        my_gen = self._tab_gen

        # Double-tap (release-then-press within the window) clears all
        # live location data — trail, player marker, target pins.
        if 0.0 < delta < self._DOUBLE_TAP_MS:
            log.info(
                "Tab double-tap detected (%dms gap) -> clearAllLiveData",
                int(delta),
            )
            w = self._api._window()
            if w is not None:
                try:
                    w.evaluate_js(
                        "window.clearAllLiveData && window.clearAllLiveData();"
                    )
                except Exception as e:  # noqa: BLE001
                    log.debug("double-tap clear -> evaluate_js failed: %s", e)
            # Reset position memory so the next OCR isn't compared against
            # a stale 'last accepted' point.
            self._last_pos_xy = None
            self._last_pos_t = 0.0
            return

        if now_ms - self._tab_last_fire_ms < 1500.0:
            return
        self._tab_last_fire_ms = now_ms

        # Run OCR in a background thread so Tab's own delivery to the game
        # is never delayed (keyboard hook must return fast).
        def _fire():
            try:
                # Let the status screen render before we capture. 300 ms
                # is enough for the Tab menu fade-in animation.
                time.sleep(0.30)
                # Abort if a newer Tab press happened during the wait —
                # most often a double-tap that just cleared the map; we
                # don't want this stale OCR to undo the clear.
                if self._tab_gen != my_gen:
                    log.info(
                        "OCR aborted (gen %d -> %d): newer Tab press",
                        my_gen, self._tab_gen,
                    )
                    return
                from status_ocr import capture_and_extract
                # Crop OCR to The Isle's window so desktop UI (browsers,
                # overlay, Discord) doesn't pollute the text and species
                # names in the Preferred Food column don't get truncated.
                crop = None
                isle = _find_isle_hwnd()
                if isle:
                    crop = _get_window_rect(isle)
                # ---- Two-sample agreement -----------------------------------
                # Take TWO OCR captures ~250 ms apart. Both must succeed AND
                # agree within 5,000 units on each axis before we accept.
                # Real OCR of a static screen matches to <<1k units; any
                # disagreement above that means at least one sample misread
                # a digit. Cuts random-jump errors to near zero, costs ~1s.
                result1 = capture_and_extract(crop_rect=crop)
                if not result1:
                    return
                if self._tab_gen != my_gen:
                    log.info("OCR result discarded (gen %d -> %d): superseded",
                             my_gen, self._tab_gen)
                    return
                time.sleep(self._SAMPLE_GAP_S)
                if self._tab_gen != my_gen:
                    return
                result2 = capture_and_extract(crop_rect=crop)
                if not result2:
                    log.warning("OCR sample-2 failed; rejecting (need both)")
                    return
                if self._tab_gen != my_gen:
                    return
                x1, y1, _ = result1["coords"]
                x2, y2, _ = result2["coords"]
                if abs(x1 - x2) > self._SAMPLE_AGREEMENT or \
                   abs(y1 - y2) > self._SAMPLE_AGREEMENT:
                    log.warning(
                        "OCR samples disagree: (%.0f, %.0f) vs (%.0f, %.0f) "
                        "delta=(%.0f, %.0f) -> rejecting both, likely a "
                        "transient OCR misread",
                        x1, y1, x2, y2, abs(x1 - x2), abs(y1 - y2),
                    )
                    return
                # Use sample 2 (most recent) and the profile that came with it.
                x, y, _z = result2["coords"]
                profile = result2.get("profile") or result1.get("profile") or {}
                now_s = time.monotonic()
                # Hard map-bounds check — even agreed samples can both be
                # garbage if the Status Report wasn't on screen.
                if not self._coord_in_bounds(x, y):
                    log.warning(
                        "OCR coord out of map bounds: (%.0f, %.0f) — "
                        "rejecting", x, y,
                    )
                    return
                if self._is_outlier(x, y, now_s):
                    px, py = self._last_pos_xy
                    dist = ((x - px) ** 2 + (y - py) ** 2) ** 0.5
                    log.warning(
                        "OCR outlier rejected: jump=%.0f units in %.1fs from "
                        "(%.0f, %.0f) to (%.0f, %.0f) — likely OCR misread, "
                        "skipping updatePlayer",
                        dist, now_s - self._last_pos_t, px, py, x, y,
                    )
                    return
                # Diagnostic: log delta from anchor on accept so post-mortem
                # analysis of debug.log can spot near-misses.
                if self._last_pos_xy is not None:
                    px, py = self._last_pos_xy
                    log.info(
                        "OCR accepted: delta=(%.0f, %.0f) age=%.1fs from anchor",
                        abs(x - px), abs(y - py), now_s - self._last_pos_t,
                    )
                self.note_position(x, y)
                # Push through the same path clipboard updates use.
                w = self._api._window()
                if w is not None:
                    try:
                        w.evaluate_js(
                            f"window.updatePlayer && window.updatePlayer({x}, {y});"
                        )
                        log.info("OCR updatePlayer(%s, %s)", x, y)
                    except Exception as e:  # noqa: BLE001
                        log.debug("OCR→evaluate_js failed: %s", e)
                    # Push the parsed profile (diet + preferred food) so the
                    # JS side can auto-toggle food layers and show the chip.
                    if profile.get("diet") or profile.get("preferred_food"):
                        try:
                            import json as _json
                            payload = _json.dumps(profile)
                            w.evaluate_js(
                                f"window.updateProfile && window.updateProfile({payload});"
                            )
                        except Exception as e:  # noqa: BLE001
                            log.debug("OCR profile->evaluate_js failed: %s", e)
            except Exception as e:  # noqa: BLE001
                log.debug("tab→OCR capture failed: %s", e)
        threading.Thread(target=_fire, name="tab-ocr", daemon=True).start()


# --------------------------------------------------------------------- #
# Group Sync — multi-player position/profile/pin/chat sharing via MQTT.
# Connects to a public MQTT broker (default: broker.hivemq.com over WSS)
# so peers running the overlay can join the same room with a short code
# and see each other's positions on the map. Pure outbound network I/O
# in our own Python process — EAC-safe.
# --------------------------------------------------------------------- #


_ROOM_RE = __import__("re").compile(r"^[a-z0-9]{8}$")


def _gen_room_code() -> str:
    """Cryptographically random 8-char room code (a-z0-9, 36^8 = 2.8T)."""
    alphabet = string.ascii_lowercase + string.digits
    return "".join(secrets.choice(alphabet) for _ in range(8))


class GroupSyncManager:
    """MQTT-backed peer-position sync with chat + shared pins.

    Owns the paho client + a publish-throttle thread + an age-out thread.
    All JS bridge calls go through ``self._push_js()`` which JSON-serializes
    payloads. Loopback messages (own peer_id) are silently ignored.
    """

    PROTOCOL_VERSION = 1
    KEEPALIVE_S = 30
    AGE_STALE_S = 30.0
    AGE_DROP_S = 120.0
    NICK_MAX = 16
    CHAT_MAX = 500

    def __init__(self, api: "JsApi") -> None:
        self._api = api
        self._peer_id: str = uuid.uuid4().hex[:12]
        cfg = api.get_config().get("group_sync", {}) or {}
        self._nickname: str = (cfg.get("nickname") or "").strip() or self._default_nick()
        # If first run, persist the auto-generated nickname so it stays stable.
        if not (cfg.get("nickname") or "").strip():
            api._mutate(lambda c: c.setdefault("group_sync", {}).update(
                {"nickname": self._nickname}
            ))
        self._publish_interval_ms = int(cfg.get("publish_interval_ms", 1500))
        self._broker_host = cfg.get("broker_host", "broker.hivemq.com")
        self._broker_port = int(cfg.get("broker_port", 8884))
        self._broker_path = cfg.get("broker_path", "/mqtt")
        self._topic_prefix = cfg.get("topic_prefix", "isle-overlay")

        self._client: Optional["mqtt.Client"] = None
        self._room: Optional[str] = None
        self._connected = threading.Event()
        self._stop = threading.Event()
        # Latest pos/profile we want to publish next throttle window.
        self._pending_pos: Optional[Tuple[float, float]] = None
        self._pending_profile: Optional[Tuple[str, str]] = None  # (species, diet)
        self._last_pub_ms: float = 0.0
        # Peers we've heard from this session: id -> {last_ts (monotonic)}.
        self._peers: Dict[str, Dict[str, Any]] = {}
        self._pub_thread: Optional[threading.Thread] = None
        self._age_thread: Optional[threading.Thread] = None
        self._lock = threading.Lock()

    # ----------------- helpers ----------------- #

    def _default_nick(self) -> str:
        return f"Player-{self._peer_id[:4].upper()}"

    def _topic(self, suffix: str) -> str:
        return f"{self._topic_prefix}/{self._room}/{suffix}"

    def _push_js(self, fn_name: str, payload: Any) -> None:
        w = self._api._window()
        if w is None:
            return
        try:
            data = json.dumps(payload)
            w.evaluate_js(f"window.{fn_name} && window.{fn_name}({data});")
        except Exception as e:  # noqa: BLE001
            log.debug("group _push_js(%s) failed: %s", fn_name, e)

    def _emit_status(self) -> None:
        self._push_js("applyGroupStatus", {
            "connected": self._connected.is_set(),
            "room": self._room or "",
            "peer_id": self._peer_id,
            "nickname": self._nickname,
            "peer_count": len(self._peers),
            "auto_rejoin": bool(
                (self._api.get_config().get("group_sync", {}) or {}).get("auto_rejoin")
            ),
        })

    # ----------------- public API (called from JsApi) ----------------- #

    def is_available(self) -> bool:
        return _HAS_PAHO

    def status(self) -> dict:
        return {
            "available": _HAS_PAHO,
            "connected": self._connected.is_set(),
            "room": self._room or "",
            "peer_id": self._peer_id,
            "nickname": self._nickname,
            "peer_count": len(self._peers),
        }

    def set_nickname(self, name: str) -> bool:
        name = (name or "").strip()[: self.NICK_MAX]
        if not name:
            return False
        self._nickname = name
        self._api._mutate(lambda c: c.setdefault("group_sync", {}).update(
            {"nickname": name}
        ))
        # Force-publish so peers see the new name promptly.
        self._last_pub_ms = 0.0
        if self._connected.is_set() and self._pending_pos is None:
            # No position yet; just send a hello with empty coords.
            self._publish_now(force_no_pos=True)
        self._emit_status()
        return True

    def set_auto_rejoin(self, on: bool) -> bool:
        self._api._mutate(lambda c: c.setdefault("group_sync", {}).update(
            {"auto_rejoin": bool(on)}
        ))
        self._emit_status()
        return True

    def create_room(self) -> dict:
        code = _gen_room_code()
        return self.join_room(code)

    def join_room(self, code: str) -> dict:
        if not _HAS_PAHO:
            return {"ok": False, "error": "paho-mqtt not installed; run `pip install -r requirements.txt`"}
        code = (code or "").strip().lower()
        if not _ROOM_RE.match(code):
            return {"ok": False, "error": "Room code must be exactly 8 lowercase letters/digits"}
        if self._room == code and self._connected.is_set():
            return {"ok": True, "room": code, "noop": True}
        # Disconnect any existing session first.
        self.leave_room(_silent=True)
        self._room = code
        self._stop.clear()
        try:
            client = mqtt.Client(
                client_id=self._peer_id,
                callback_api_version=mqtt.CallbackAPIVersion.VERSION2,
                protocol=mqtt.MQTTv311,
                transport="websockets",
            )
            client.tls_set()
            client.ws_set_options(path=self._broker_path)
            # LWT — published if we vanish without a clean disconnect.
            lwt_payload = json.dumps({"v": self.PROTOCOL_VERSION, "id": self._peer_id})
            client.will_set(self._topic("bye"), lwt_payload, qos=0, retain=False)
            client.on_connect = self._on_connect
            client.on_disconnect = self._on_disconnect
            client.on_message = self._on_message
            client.connect_async(self._broker_host, self._broker_port, keepalive=self.KEEPALIVE_S)
            client.loop_start()
            self._client = client
        except Exception as e:  # noqa: BLE001
            log.warning("group join_room failed: %s", e)
            self._room = None
            return {"ok": False, "error": f"MQTT connect failed: {e}"}
        self._api._mutate(lambda c: c.setdefault("group_sync", {}).update(
            {"last_room": code}
        ))
        # Start helper threads if not already running.
        if self._pub_thread is None or not self._pub_thread.is_alive():
            self._pub_thread = threading.Thread(
                target=self._publish_loop, name="group-pub", daemon=True
            )
            self._pub_thread.start()
        if self._age_thread is None or not self._age_thread.is_alive():
            self._age_thread = threading.Thread(
                target=self._age_out_loop, name="group-age", daemon=True
            )
            self._age_thread.start()
        log.info("group: joining room=%s as peer_id=%s nick=%s",
                 code, self._peer_id, self._nickname)
        return {"ok": True, "room": code}

    def leave_room(self, _silent: bool = False) -> dict:
        client = self._client
        room = self._room
        # Clear state first so the publish loop bails immediately.
        self._client = None
        self._room = None
        self._connected.clear()
        with self._lock:
            self._peers.clear()
        self._pending_pos = None
        self._pending_profile = None
        if client is not None:
            try:
                if room is not None:
                    payload = json.dumps({"v": self.PROTOCOL_VERSION, "id": self._peer_id})
                    client.publish(f"{self._topic_prefix}/{room}/bye",
                                   payload, qos=0, retain=False)
                client.disconnect()
                client.loop_stop()
            except Exception as e:  # noqa: BLE001
                log.debug("group leave teardown error: %s", e)
        if not _silent:
            self._push_js("applyPeerClear", {})
            self._emit_status()
            log.info("group: left room=%s", room)
        return {"ok": True}

    def push_position(self, x: float, y: float) -> None:
        self._pending_pos = (float(x), float(y))
        # Throttled publish — actual send happens in _publish_loop.

    def push_profile(self, species: str, diet: str) -> None:
        self._pending_profile = (str(species or ""), str(diet or ""))

    def push_pin(self, x: float, y: float, label: str = "") -> dict:
        if not (self._connected.is_set() and self._room and self._client):
            return {"ok": False, "error": "not connected"}
        payload = {
            "v": self.PROTOCOL_VERSION, "id": self._peer_id,
            "nick": self._nickname,
            "x": float(x), "y": float(y),
            "label": str(label or "")[:64],
            "ts": time.time(),
        }
        try:
            self._client.publish(self._topic("pin"), json.dumps(payload),
                                 qos=0, retain=False)
            return {"ok": True}
        except Exception as e:  # noqa: BLE001
            return {"ok": False, "error": str(e)}

    def send_chat(self, text: str) -> dict:
        text = (text or "").strip()[: self.CHAT_MAX]
        if not text:
            return {"ok": False, "error": "empty"}
        if not (self._connected.is_set() and self._room and self._client):
            return {"ok": False, "error": "not connected"}
        payload = {
            "v": self.PROTOCOL_VERSION, "id": self._peer_id,
            "nick": self._nickname, "text": text, "ts": time.time(),
        }
        try:
            self._client.publish(self._topic("chat"), json.dumps(payload),
                                 qos=0, retain=False)
            return {"ok": True}
        except Exception as e:  # noqa: BLE001
            return {"ok": False, "error": str(e)}

    # ----------------- MQTT callbacks ----------------- #

    def _on_connect(self, client, userdata, flags, rc, properties=None):
        if rc != 0:
            log.warning("group: MQTT connect failed rc=%s", rc)
            return
        self._connected.set()
        # Subscribe to all 4 sub-topics under our room.
        for suffix in ("pos", "bye", "pin", "chat"):
            try:
                client.subscribe(self._topic(suffix), qos=0)
            except Exception as e:  # noqa: BLE001
                log.warning("group: subscribe %s failed: %s", suffix, e)
        log.info("group: connected to %s as peer_id=%s room=%s",
                 self._broker_host, self._peer_id, self._room)
        # Force an immediate publish so peers see us right away.
        self._last_pub_ms = 0.0
        self._publish_now()
        self._emit_status()

    def _on_disconnect(self, client, userdata, *args, **kwargs):
        was = self._connected.is_set()
        self._connected.clear()
        if was:
            log.info("group: disconnected from broker — paho will retry")
        # Don't push applyPeerClear; markers stay until aging removes them.
        self._emit_status()

    def _on_message(self, client, userdata, msg):
        try:
            payload = json.loads(msg.payload.decode("utf-8"))
        except Exception as e:  # noqa: BLE001
            log.debug("group: bad payload on %s: %s", msg.topic, e)
            return
        peer_id = payload.get("id")
        if not peer_id or peer_id == self._peer_id:
            return  # ignore loopback / malformed
        topic_suffix = msg.topic.rsplit("/", 1)[-1]
        if topic_suffix == "pos":
            with self._lock:
                self._peers[peer_id] = {"last_ts": time.monotonic()}
            self._push_js("applyPeerUpdate", payload)
        elif topic_suffix == "bye":
            with self._lock:
                self._peers.pop(peer_id, None)
            self._push_js("applyPeerDrop", [peer_id])
        elif topic_suffix == "pin":
            self._push_js("applyPeerPin", payload)
        elif topic_suffix == "chat":
            self._push_js("applyChatMessage", payload)

    # ----------------- worker loops ----------------- #

    def _publish_now(self, force_no_pos: bool = False) -> None:
        """Build + send a single position payload right now (no throttle)."""
        if not (self._connected.is_set() and self._room and self._client):
            return
        if self._pending_pos is None and not force_no_pos:
            return
        x, y = self._pending_pos if self._pending_pos else (0.0, 0.0)
        species_ocr, diet = self._pending_profile or ("", "")
        # Player config — color + species the user picked override what
        # OCR detected (OCR doesn't actually identify the player's species).
        player_cfg = (self._api.get_config().get("player") or {})
        color = player_cfg.get("color") or ""
        species_pick = player_cfg.get("species") or ""
        payload = {
            "v": self.PROTOCOL_VERSION,
            "id": self._peer_id, "nick": self._nickname,
            "x": x, "y": y, "ts": time.time(),
            "species": species_pick or species_ocr,
            "diet": diet,
            "color": color,
        }
        try:
            self._client.publish(self._topic("pos"), json.dumps(payload),
                                 qos=0, retain=False)
            self._last_pub_ms = time.monotonic() * 1000.0
        except Exception as e:  # noqa: BLE001
            log.debug("group: publish pos failed: %s", e)

    def _publish_loop(self) -> None:
        while not self._stop.is_set():
            time.sleep(0.10)
            if not (self._connected.is_set() and self._room):
                continue
            now_ms = time.monotonic() * 1000.0
            if now_ms - self._last_pub_ms < self._publish_interval_ms:
                continue
            if self._pending_pos is None:
                continue
            self._publish_now()

    def _age_out_loop(self) -> None:
        while not self._stop.is_set():
            time.sleep(5.0)
            if not self._room:
                continue
            now = time.monotonic()
            stale_ids: List[str] = []
            drop_ids: List[str] = []
            with self._lock:
                for pid, meta in list(self._peers.items()):
                    age = now - meta["last_ts"]
                    if age > self.AGE_DROP_S:
                        drop_ids.append(pid)
                        self._peers.pop(pid, None)
                    elif age > self.AGE_STALE_S and not meta.get("stale"):
                        meta["stale"] = True
                        stale_ids.append(pid)
            if stale_ids:
                self._push_js("applyPeerFade", stale_ids)
            if drop_ids:
                self._push_js("applyPeerDrop", drop_ids)
            if drop_ids:
                self._emit_status()

    def shutdown(self) -> None:
        """Called once on app close — clean leave + thread stop."""
        self._stop.set()
        try:
            self.leave_room(_silent=True)
        except Exception:
            pass


# --------------------------------------------------------------------- #
# Entry point
# --------------------------------------------------------------------- #


def _fast_shutdown(api: "JsApi") -> None:
    """Make the app disappear from the user's screen, then terminate.

    Target: the window is visually gone within <50ms of the X click, so
    it *feels* as instant as any other Windows app. The actual process
    termination may take another 1-2 seconds while Windows reaps the
    WebView2 child processes, but the user doesn't see that — by then
    their cursor has moved on.

    Order (chosen for minimum perceived latency):
      1. Hide the window FIRST — SW_HIDE is a single Win32 call, the
         pixels are gone from the screen immediately.
      2. Save config (fast, ~5ms) — user's last window geometry,
         nickname, color, etc. Can't skip.
      3. Keyboard unhook — quick and polite.
      4. os._exit(0) — force-terminate. The paho-mqtt LWT tells peers
         we're gone; daemon threads die with the process.
    """
    # 1. VISUAL close first — this is what the user perceives as "closed".
    try:
        w = api._window()
        if w is not None:
            w.hide()
    except Exception:
        pass

    # 2. Persist settings.
    try:
        save_config(api.get_config())
    except Exception:
        pass

    # 3. Keyboard cleanup (fast — avoids ghost hooks across launches).
    try:
        keyboard.unhook_all_hotkeys()
    except Exception:
        pass
    try:
        keyboard.unhook_all()
    except Exception:
        pass

    log.info("shutdown: os._exit(0)")
    os._exit(0)


def _on_closing(api: "JsApi", watcher: "ClipboardWatcher", hotkeys: "HotkeyManager"):
    """Return a no-arg callback suitable for ``window.events.closing``.

    The window-close path (user closes via Win10 shutdown, task-bar
    End task, or anything other than our own X button) goes through
    here — we route it into the same _fast_shutdown helper so behavior
    matches whichever close mechanism fires.
    """

    def handler() -> None:
        log.info("shutting down (closing event)")
        # Run on a daemon thread so pywebview's GUI thread isn't blocked.
        threading.Thread(
            target=_fast_shutdown, args=(api,),
            daemon=True, name="shutdown",
        ).start()

    return handler


def _on_loaded(api: "JsApi", hotkeys: "HotkeyManager", cfg: Dict[str, Any]):
    """Return a no-arg callback for ``window.events.loaded``."""

    def handler() -> None:
        hotkeys.register()
        w = api._window()
        if w is None:
            return
        # Push initial opacity into the DOM so the CSS reflects saved state.
        # Floor body.style.opacity at 0.5 so the top-bar is always readable;
        # Win32 alpha below still gives the user the full see-through range.
        opacity = float(cfg.get("opacity", 0.85))
        body_opacity = max(0.5, opacity)
        try:
            w.evaluate_js(
                f"document.body && (document.body.style.opacity = {body_opacity});"
            )
        except Exception as e:
            log.debug("initial opacity apply failed: %s", e)
        # Also apply TRUE window-level transparency via Win32. The DOM
        # body.opacity only dims contents; this is what makes the game
        # actually show through the window background.
        try:
            if set_window_alpha(opacity):
                log.info("window transparency set to %.2f on launch", opacity)
            else:
                log.info("window transparency unavailable (non-Windows or HWND lookup failed)")
        except Exception as e:
            log.debug("initial window alpha apply failed: %s", e)
        # Group sync: emit initial status so the JS chip starts in sync,
        # then auto-rejoin if enabled and we have a remembered last_room.
        try:
            grp = getattr(api, "_group", None)
            if grp is not None:
                grp._emit_status()
                gs = (cfg.get("group_sync") or {})
                if gs.get("auto_rejoin") and gs.get("last_room"):
                    log.info("group: auto-rejoin enabled, joining %s", gs["last_room"])
                    threading.Thread(
                        target=lambda: grp.join_room(gs["last_room"]),
                        name="group-autorejoin", daemon=True,
                    ).start()
        except Exception as e:  # noqa: BLE001
            log.debug("group auto-rejoin/init failed: %s", e)

    return handler


def _install_sigint_handler(api: "JsApi") -> None:
    """Ctrl+C in the launching console triggers a clean window destroy."""

    def _handler(signum, frame):  # noqa: ARG001
        log.info("SIGINT received; closing window")
        api.quit_app()

    try:
        signal.signal(signal.SIGINT, _handler)
    except (ValueError, OSError):
        # signal.signal may fail if we're not on the main thread;
        # we're called from main before webview.start, so this is fine.
        pass


def main() -> int:
    """Load config, create window, start webview (blocks), clean up."""
    cfg = load_config()

    api = JsApi(cfg)
    win_cfg = cfg.get("window", {})

    # Launch-time geometry clamp. v1.0.7 only clamped when not in compact
    # mode, but a pre-v1.0.7 user with both compact_mode=true AND a too-
    # small saved width could still open below compact's own floor and
    # have no visible compact button to click for restore. Width is now
    # always clamped to the user floor; height is clamped to the per-mode
    # floor so a legitimate compact start still opens at 340x46.
    saved_w = max(JsApi.MIN_W_USER, int(win_cfg.get("w", 520)))
    saved_h = int(win_cfg.get("h", 620))
    if bool(cfg.get("compact_mode", False)):
        saved_h = max(JsApi.MIN_H_COMPACT, saved_h)
    else:
        saved_h = max(JsApi.MIN_H_USER, saved_h)

    window = webview.create_window(
        title="Isle Overlay",
        url=_prepare_cache_busted_html(),
        js_api=api,
        width=saved_w,
        height=saved_h,
        x=win_cfg.get("x"),
        y=win_cfg.get("y"),
        resizable=True,
        frameless=True,
        easy_drag=True,
        on_top=True,
        # transparent intentionally omitted (PROJECT_PLAN.md OQ-1)
        background_color="#000000",
        text_select=False,
        zoomable=False,
        # OS-level safety net. Lower than JsApi.MIN_W/H_USER so compact
        # mode (which calls resize_window with allow_compact=True) can
        # still shrink to its toolbar-strip dimensions; the user-floor
        # enforcement happens in resize_window itself.
        min_size=(JsApi.MIN_W_COMPACT, JsApi.MIN_H_COMPACT),
    )
    api._set_window(window)

    poll_ms = int(cfg.get("clipboard", {}).get("poll_ms", 300))
    autostart = bool(cfg.get("clipboard", {}).get("autostart", True))
    # Build hotkeys first so the watcher can hand parsed clipboard coords
    # back to it as outlier-check anchors via position_callback.
    hotkeys = HotkeyManager(api, cfg)
    watcher = ClipboardWatcher(
        window, poll_ms=poll_ms, position_callback=hotkeys.note_position,
    )

    # Group sync — if paho-mqtt is unavailable, the manager just no-ops.
    group = GroupSyncManager(api)
    api._set_group(group)

    window.events.loaded += _on_loaded(api, hotkeys, cfg)
    window.events.closing += _on_closing(api, watcher, hotkeys)

    if autostart:
        watcher.start()

    _install_sigint_handler(api)

    # webview.start blocks the main thread until the window closes.
    # edgechromium is the Windows-preferred backend (PROJECT_PLAN.md §3).
    # debug=True enables right-click → Inspect Element in WebView2. Off by
    # default for a clean UI; opt-in with ISLE_OVERLAY_DEBUG=1 if needed.
    # The Python debug.log still captures everything either way — the JS
    # diagnostic bridge doesn't depend on debug mode.
    debug_mode = os.environ.get("ISLE_OVERLAY_DEBUG", "0") == "1"
    try:
        webview.start(gui="edgechromium", debug=debug_mode)
    except Exception:
        # Fall back to the default backend if edgechromium is unavailable
        # (e.g. on non-Windows dev machines).
        log.info("edgechromium backend unavailable; falling back to default")
        webview.start(debug=debug_mode)

    # Ensure threads/hotkeys are torn down even if the closing handler
    # did not fire (e.g. hard-kill paths).
    try:
        if group is not None:
            group.shutdown()
    except Exception:
        pass
    watcher.stop()
    hotkeys.unregister()
    # Force-exit as a safety net. webview's backend + paho's network
    # thread + the keyboard library's hook thread can all occasionally
    # keep a reference alive past return. Daemonizing them is fragile
    # across versions, so we just hard-exit once cleanup has had its
    # chance. The frozen .exe user expects a close button to actually
    # close the app, and lingering processes are the #1 usability
    # complaint. Do this AFTER save_config so nothing is lost.
    try:
        save_config(api.get_config())
    except Exception:
        pass
    log.info("main() complete — force-exiting")
    os._exit(0)


if __name__ == "__main__":
    raise SystemExit(main())
