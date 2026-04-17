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
import signal
import sys
import threading
import time
from copy import deepcopy
from pathlib import Path
from typing import Any, Dict, Optional

import keyboard
import pyperclip
import webview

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

    # -- wiring (not JS-visible) ---------------------------------------

    def _set_window(self, w: "webview.Window") -> None:
        self._win = w

    def _window(self) -> Optional["webview.Window"]:
        return self._win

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

    def resize_window(self, w: int, h: int) -> bool:
        """Programmatic resize — called by the bottom-right corner grip
        in the web UI. Frameless windows hide the OS resize border, so
        we ship our own grip that drags via ``pywebview.api.resize_window``.
        Clamps to sensible min/max so the user can't make the window so
        small it vanishes or larger than their desktop."""
        win = self._win
        if win is None:
            return False
        try:
            wi, hi = int(w), int(h)
        except (TypeError, ValueError):
            return False
        # Clamp — floors are low enough to allow compact-mode's tiny
        # toolbar strip (~340×46) while still preventing a totally
        # vanished window. Max is a generous 4K bound.
        wi = max(220, min(wi, 3840))
        hi = max(40,  min(hi, 2160))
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
        """Graceful shutdown triggered from JS (e.g. a close button)."""
        w = self._win
        if w is not None:
            try:
                w.destroy()
            except Exception:
                pass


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
    ) -> None:
        super().__init__(name="ClipboardWatcher", daemon=True)
        self._window = window
        self._poll_s = max(0.05, poll_ms / 1000.0)
        # NOTE: must NOT be named ``_stop`` — threading.Thread uses
        # ``self._stop()`` internally for thread cleanup, so shadowing
        # it with an Event instance breaks ``thread.join()``.
        self._stop_event = stop_event or threading.Event()
        self._last_raw: Optional[str] = None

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
            log.info(
                "hotkeys registered: toggle=%s recenter=%s opacity=ctrl+alt+up/down",
                toggle,
                recenter,
            )
            self._registered = True
        except Exception as e:
            # Commonly fails when the user isn't admin on Win10 and
            # another app already owns the hotkey. Log and continue.
            log.warning("hotkey registration failed: %s", e)

    def unregister(self) -> None:
        try:
            keyboard.unhook_all_hotkeys()
        except Exception:
            pass
        self._handles.clear()
        self._registered = False

    # -- callbacks ------------------------------------------------------

    def _on_toggle(self) -> None:
        self._api.toggle_visible()

    def _on_recenter(self) -> None:
        self._api.request_recenter()

    def _bump_opacity(self, delta: float) -> None:
        cur = float(self._api.get_config().get("opacity", 0.85))
        new = max(0.30, min(1.0, cur + delta))
        self._api.set_opacity(new)
        w = self._api._window()
        if w is not None:
            try:
                w.evaluate_js(
                    f"document.body && (document.body.style.opacity = {new});"
                )
            except Exception as e:
                log.debug("opacity js apply failed: %s", e)


# --------------------------------------------------------------------- #
# Entry point
# --------------------------------------------------------------------- #


def _on_closing(api: "JsApi", watcher: "ClipboardWatcher", hotkeys: "HotkeyManager"):
    """Return a no-arg callback suitable for ``window.events.closing``."""

    def handler() -> None:
        log.info("shutting down")
        watcher.stop()
        hotkeys.unregister()
        # Stop the game-attach follower if it's running.
        try:
            att = getattr(api, "_game_attach", None)
            if att and att.is_alive():
                att.stop()
        except Exception:
            pass
        # Best-effort final config flush (window geometry is pushed from
        # JS on close; this just ensures whatever is in memory is on disk).
        try:
            save_config(api.get_config())
        except OSError as e:
            log.warning("final config save failed: %s", e)

    return handler


def _on_loaded(api: "JsApi", hotkeys: "HotkeyManager", cfg: Dict[str, Any]):
    """Return a no-arg callback for ``window.events.loaded``."""

    def handler() -> None:
        hotkeys.register()
        w = api._window()
        if w is None:
            return
        # Push initial opacity into the DOM so the CSS reflects saved state.
        opacity = float(cfg.get("opacity", 0.85))
        try:
            w.evaluate_js(
                f"document.body && (document.body.style.opacity = {opacity});"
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

    window = webview.create_window(
        title="Isle Overlay",
        url=_prepare_cache_busted_html(),
        js_api=api,
        width=int(win_cfg.get("w", 520)),
        height=int(win_cfg.get("h", 620)),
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
        # Floor must allow compact-mode's ~340x46 toolbar strip. Window
        # expands back to saved size when user un-compacts.
        min_size=(220, 40),
    )
    api._set_window(window)

    poll_ms = int(cfg.get("clipboard", {}).get("poll_ms", 300))
    autostart = bool(cfg.get("clipboard", {}).get("autostart", True))
    watcher = ClipboardWatcher(window, poll_ms=poll_ms)
    hotkeys = HotkeyManager(api, cfg)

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
    watcher.stop()
    hotkeys.unregister()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
