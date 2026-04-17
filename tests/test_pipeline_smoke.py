"""
End-to-end pipeline smoke test.

Exercises:

    fake clipboard string
         ->  coord_parser.parse
         ->  ClipboardWatcher.run() [one poll cycle]
         ->  mocked window.evaluate_js('window.updatePlayer(x, y)')

We never spawn a real pywebview window — that would require a display and
an Edge Chromium runtime. Instead we inject a mock ``window`` object with
an ``evaluate_js`` attribute and assert it was called with the expected
invocation.

Run with: ``pytest tests/test_pipeline_smoke.py -v``
"""

from __future__ import annotations

import sys
import threading
import time
import types
from pathlib import Path
from unittest.mock import MagicMock

import pytest

# Make repo-root importable so ``import overlay_app`` works during tests
# regardless of pytest's rootdir discovery.
_REPO = Path(__file__).resolve().parent.parent
if str(_REPO) not in sys.path:
    sys.path.insert(0, str(_REPO))


# --------------------------------------------------------------------- #
# Module import isolation
# --------------------------------------------------------------------- #
# overlay_app imports pywebview + keyboard at module load time. In a CI /
# headless environment those libs may not install cleanly, so we stub
# them out BEFORE importing overlay_app. If the real libs are already
# present this is a no-op.


def _stub_module(name: str) -> types.ModuleType:
    if name in sys.modules:
        return sys.modules[name]
    m = types.ModuleType(name)
    sys.modules[name] = m
    return m


# Minimal pywebview stub — overlay_app references webview.Window only as
# a type hint in a class attribute, so a bare sentinel is enough.
_wv = _stub_module("webview")
if not hasattr(_wv, "Window"):
    _wv.Window = type("Window", (), {})  # type: ignore[attr-defined]
if not hasattr(_wv, "create_window"):
    _wv.create_window = lambda *a, **kw: MagicMock(name="MockWindow")  # type: ignore[attr-defined]
if not hasattr(_wv, "start"):
    _wv.start = lambda *a, **kw: None  # type: ignore[attr-defined]

# Minimal keyboard stub — only used inside HotkeyManager at runtime.
_kb = _stub_module("keyboard")
if not hasattr(_kb, "add_hotkey"):
    _kb.add_hotkey = lambda *a, **kw: object()  # type: ignore[attr-defined]
if not hasattr(_kb, "unhook_all_hotkeys"):
    _kb.unhook_all_hotkeys = lambda: None  # type: ignore[attr-defined]

# Minimal pyperclip stub — we replace its .paste in each test via
# monkeypatch, but need the import to succeed at module load time.
_pc = _stub_module("pyperclip")
if not hasattr(_pc, "paste"):
    _pc.paste = lambda: ""  # type: ignore[attr-defined]

import overlay_app  # noqa: E402  — must come after the stubs above
from coord_parser import parse as parse_coords  # noqa: E402


# --------------------------------------------------------------------- #
# Fixtures
# --------------------------------------------------------------------- #


@pytest.fixture
def mock_window():
    """A pywebview.Window stand-in with a spy on evaluate_js."""
    w = MagicMock()
    w.evaluate_js = MagicMock(return_value=None)
    return w


# --------------------------------------------------------------------- #
# Contract: parser is wired into ClipboardWatcher
# --------------------------------------------------------------------- #


def test_watcher_pushes_updatePlayer_on_valid_coord(monkeypatch, mock_window):
    """
    Gold-path: the in-game clipboard string lands in the watcher, passes
    the parser, and triggers a single ``window.updatePlayer(x, y)`` call
    with the correct float args.
    """
    # Arrange — clipboard yields the PROJECT_PLAN.md §1 gold sample once,
    # then keeps returning it so subsequent polls de-dupe.
    sample = "88,879.526, -288,696.11, 21,112.882"
    monkeypatch.setattr(overlay_app.pyperclip, "paste", lambda: sample)

    watcher = overlay_app.ClipboardWatcher(
        mock_window, poll_ms=50, stop_event=threading.Event()
    )

    # Act — run one poll cycle directly via _run-like inline logic.
    # We use the public API: start the thread, let it tick once, stop.
    watcher.start()
    # Give it enough time to poll at least once; 200 ms is 4x the poll period.
    time.sleep(0.2)
    watcher.stop()
    watcher.join(timeout=1.0)

    # Assert — evaluate_js called with an updatePlayer(...) string containing
    # the correct numeric args. We don't pin the exact float formatting since
    # Python may render as 88879.526 or 88879.526000000... depending on repr.
    assert mock_window.evaluate_js.call_count >= 1, \
        "watcher never called evaluate_js"
    call_arg = mock_window.evaluate_js.call_args_list[0][0][0]
    assert "window.updatePlayer" in call_arg
    assert "88879.526" in call_arg
    assert "-288696.11" in call_arg
    # Z is parsed but NOT pushed to JS (we only need x, y for the 2D map)
    assert "21112.882" not in call_arg, \
        "z-axis should not be in updatePlayer call"


def test_watcher_dedupes_identical_clipboard_strings(monkeypatch, mock_window):
    """
    The watcher must NOT spam evaluate_js when the clipboard hasn't
    changed. Asserts at most ONE call despite many poll cycles.
    """
    sample = "88,879.526, -288,696.11, 21,112.882"
    monkeypatch.setattr(overlay_app.pyperclip, "paste", lambda: sample)

    watcher = overlay_app.ClipboardWatcher(
        mock_window, poll_ms=30, stop_event=threading.Event()
    )
    watcher.start()
    # Let it poll ~10 times
    time.sleep(0.35)
    watcher.stop()
    watcher.join(timeout=1.0)

    assert mock_window.evaluate_js.call_count == 1, (
        f"expected exactly one evaluate_js call (dedupe), "
        f"got {mock_window.evaluate_js.call_count}"
    )


def test_watcher_ignores_noise_clipboard(monkeypatch, mock_window):
    """Noise clipboards (log lines, empty, junk) must NOT trigger JS calls."""
    # Rotate through a set of never-valid strings
    noise = iter([
        "[DEBUG] hello",
        "DevTools listening",
        "",
        "random chat message",
        "0, 0, 0",
        "[DEBUG] hello",  # loop — tests paste() stays callable
    ])

    def fake_paste():
        try:
            return next(noise)
        except StopIteration:
            return "[DEBUG] hello"

    monkeypatch.setattr(overlay_app.pyperclip, "paste", fake_paste)

    watcher = overlay_app.ClipboardWatcher(
        mock_window, poll_ms=20, stop_event=threading.Event()
    )
    watcher.start()
    time.sleep(0.3)
    watcher.stop()
    watcher.join(timeout=1.0)

    assert mock_window.evaluate_js.call_count == 0, (
        "watcher called evaluate_js on noise input"
    )


def test_watcher_updates_when_clipboard_actually_changes(monkeypatch, mock_window):
    """A real coord change must produce a second evaluate_js call."""
    sequence = iter([
        "88,879.526, -288,696.11, 21,112.882",
        "88,879.526, -288,696.11, 21,112.882",  # dedupe
        "156,234.789, -89,456.123, 45,678.901",  # new coords
        "156,234.789, -89,456.123, 45,678.901",  # dedupe again
    ])

    def fake_paste():
        try:
            return next(sequence)
        except StopIteration:
            return "156,234.789, -89,456.123, 45,678.901"

    monkeypatch.setattr(overlay_app.pyperclip, "paste", fake_paste)

    watcher = overlay_app.ClipboardWatcher(
        mock_window, poll_ms=20, stop_event=threading.Event()
    )
    watcher.start()
    time.sleep(0.3)
    watcher.stop()
    watcher.join(timeout=1.0)

    assert mock_window.evaluate_js.call_count == 2, (
        f"expected 2 evaluate_js calls (two distinct coords), "
        f"got {mock_window.evaluate_js.call_count}"
    )
    second_call = mock_window.evaluate_js.call_args_list[1][0][0]
    assert "156234.789" in second_call
    assert "-89456.123" in second_call


# --------------------------------------------------------------------- #
# JsApi surface — B1 ↔ B2 wiring contract (PROJECT_PLAN.md §4)
# --------------------------------------------------------------------- #


def test_jsapi_exposes_all_methods_map_js_calls():
    """
    Guard rail: every pywebview.api.<method> name referenced from map.js
    MUST exist on JsApi. This test reads map.js as text and verifies.
    """
    api = overlay_app.JsApi(config={"opacity": 0.85, "layers": {}})

    map_js = (_REPO / "web" / "map.js").read_text(encoding="utf-8")

    import re
    # Match both window.pywebview.api.method(...) and api[method] style
    referenced = set(re.findall(r'pywebview\.api\.([a-zA-Z_][a-zA-Z_0-9]*)', map_js))
    referenced |= set(re.findall(r'callApi\("([a-zA-Z_][a-zA-Z_0-9]*)"', map_js))

    missing = []
    for name in sorted(referenced):
        if name.startswith("_"):
            continue
        if not hasattr(api, name):
            missing.append(name)

    assert not missing, (
        f"map.js references pywebview.api methods that JsApi does not "
        f"expose: {missing}"
    )


def test_jsapi_get_config_returns_full_dict():
    cfg = {
        "opacity": 0.9,
        "layers": {"wallows": True, "salt_licks": False},
        "version": 1,
    }
    api = overlay_app.JsApi(config=cfg)
    out = api.get_config()
    assert out["opacity"] == 0.9
    assert out["layers"]["wallows"] is True
    assert out["layers"]["salt_licks"] is False
    # Must be a copy — mutating returned dict should not change internal state
    out["opacity"] = 0.1
    assert api.get_config()["opacity"] == 0.9


def test_jsapi_set_opacity_clamps_and_persists(tmp_path, monkeypatch):
    """set_opacity should clamp to [0.10, 1.0] and call save_config. The
    0.10 floor matches the new window-level transparency range — below
    that the window is unusably click-invisible."""
    saved = {}
    monkeypatch.setattr(overlay_app, "save_config", lambda c: saved.update(c))

    api = overlay_app.JsApi(config={"opacity": 0.85})
    assert api.set_opacity(2.0) is True
    assert saved["opacity"] == 1.0  # clamped high

    assert api.set_opacity(0.0) is True
    assert saved["opacity"] == 0.10  # clamped low (window alpha floor)

    assert api.set_opacity(0.65) is True
    assert saved["opacity"] == 0.65

    assert api.set_opacity("not a number") is False


def test_jsapi_save_layer_state_persists(monkeypatch):
    saved = {}
    monkeypatch.setattr(overlay_app, "save_config", lambda c: saved.update(c))

    api = overlay_app.JsApi(config={"layers": {"wallows": True}})
    assert api.save_layer_state("wallows", False) is True
    assert saved["layers"]["wallows"] is False

    assert api.save_layer_state("salt_licks", True) is True
    assert saved["layers"]["salt_licks"] is True

    assert api.save_layer_state("", True) is False
    assert api.save_layer_state(None, True) is False  # type: ignore[arg-type]


def test_jsapi_save_window_position_accepts_four_args(monkeypatch):
    """map.js beforeunload calls save_window_position with (x, y, w, h)."""
    saved = {}
    monkeypatch.setattr(overlay_app, "save_config", lambda c: saved.update(c))

    api = overlay_app.JsApi(config={})
    assert api.save_window_position(100, 200, 520, 620) is True
    assert saved["window"] == {"x": 100, "y": 200, "w": 520, "h": 620}

    # Also the aliased save_window_geometry name per PROJECT_PLAN.md §4
    assert api.save_window_geometry(50, 60, 400, 500) is True
    assert saved["window"] == {"x": 50, "y": 60, "w": 400, "h": 500}


# --------------------------------------------------------------------- #
# Calibration parity (PROJECT_PLAN.md §6 — map.js MUST match config_default.json)
# --------------------------------------------------------------------- #


def test_calibration_parity_between_config_and_map_js():
    """
    Every numeric key present in config_default.json's `calibration` block
    MUST also appear inside the ``Object.freeze({ ... })`` CAL literal in
    `web/map.js` with the same value.  Reading keys dynamically means this
    test does not need touching when calibration numbers change upstream.
    """
    import json
    import re

    cfg = json.loads((_REPO / "config_default.json").read_text(encoding="utf-8"))
    cal = cfg["calibration"]

    map_js = (_REPO / "web" / "map.js").read_text(encoding="utf-8")
    m = re.search(r"const\s+CAL\s*=\s*Object\.freeze\(\{([^}]+)\}", map_js, re.S)
    assert m is not None, "CAL block not found in map.js"
    body = m.group(1)

    def extract(key: str) -> float | None:
        kv = re.search(rf'\b{re.escape(key)}\s*:\s*(-?\d+(?:\.\d+)?)', body)
        return float(kv.group(1)) if kv is not None else None

    numeric_keys = [k for k, v in cal.items() if isinstance(v, (int, float))]
    assert numeric_keys, "config_default.json.calibration has no numeric keys"

    for key in numeric_keys:
        got = extract(key)
        assert got is not None, f"CAL.{key} not found in map.js"
        assert got == float(cal[key]), (
            f"calibration drift: map.js CAL.{key}={got} "
            f"config_default.json calibration.{key}={cal[key]}"
        )
