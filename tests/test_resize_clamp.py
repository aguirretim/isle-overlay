"""
Tests for the window-resize clamp that prevents users from shrinking
the overlay so small they can't grab the resize grip again.
"""
from __future__ import annotations

from overlay_app import JsApi


def test_user_drag_floor_blocks_unrecoverable_size():
    """The original bug: a user dragged the grip down to ~220x40 and
    couldn't recover. The user-grip path must reject anything below
    MIN_W_USER x MIN_H_USER."""
    w, h = JsApi._clamp_size(220, 40, allow_compact=False)
    assert w == JsApi.MIN_W_USER
    assert h == JsApi.MIN_H_USER


def test_user_drag_passes_normal_size():
    """A normal grip drag stays untouched."""
    w, h = JsApi._clamp_size(800, 600, allow_compact=False)
    assert w == 800
    assert h == 600


def test_compact_mode_floor_permits_toolbar_strip():
    """Compact mode passes allow_compact=True to shrink to its
    340x46 toolbar-only dimensions. The user-floor must NOT apply."""
    w, h = JsApi._clamp_size(340, 46, allow_compact=True)
    assert w == 340
    assert h == 46


def test_compact_mode_still_blocks_truly_tiny_values():
    """Even compact mode has a floor — a window of 10x10 would be
    nonsense and we never want to ship one."""
    w, h = JsApi._clamp_size(10, 10, allow_compact=True)
    assert w >= JsApi.MIN_W_COMPACT
    assert h >= JsApi.MIN_H_COMPACT


def test_max_caps_never_exceeded():
    """An overzealous request can't push the window past 4K."""
    w, h = JsApi._clamp_size(99_999, 99_999, allow_compact=False)
    assert w == JsApi.MAX_W
    assert h == JsApi.MAX_H


def test_compact_floor_smaller_than_user_floor():
    """Sanity invariant — the compact floor must be <= the user floor,
    otherwise compact mode could never shrink past user dimensions."""
    assert JsApi.MIN_W_COMPACT <= JsApi.MIN_W_USER
    assert JsApi.MIN_H_COMPACT <= JsApi.MIN_H_USER


def test_user_floor_keeps_compact_button_clickable():
    """The compact-toggle button is in the top-bar. The user-floor must
    be tall enough to render the top-bar (~46px) plus a clickable area
    around the resize grip."""
    assert JsApi.MIN_H_USER >= 46 + 32  # toolbar + grip target


def _launch_clamp(saved_w: int, saved_h: int, in_compact: bool):
    """Reproduce overlay_app.py's launch-time geometry clamp logic
    so the per-mode behavior is unit-testable without spinning up
    pywebview. Mirrors the snippet inside main()'s create_window block."""
    out_w = max(JsApi.MIN_W_USER, int(saved_w))
    out_h = int(saved_h)
    if in_compact:
        out_h = max(JsApi.MIN_H_COMPACT, out_h)
    else:
        out_h = max(JsApi.MIN_H_USER, out_h)
    return out_w, out_h


def test_launch_clamp_normal_mode_floors_both_axes():
    """A pre-fix saved tiny size in non-compact mode is lifted to user
    floor on next launch."""
    w, h = _launch_clamp(220, 40, in_compact=False)
    assert w == JsApi.MIN_W_USER
    assert h == JsApi.MIN_H_USER


def test_launch_clamp_compact_mode_keeps_short_height():
    """A legitimate compact-state save (340x46) survives the clamp so
    the user re-opens in their chosen compact mode."""
    w, h = _launch_clamp(340, 46, in_compact=True)
    assert w == 340  # at the user width floor — unchanged
    assert h == 46   # below user height but above compact height — unchanged


def test_launch_clamp_compact_mode_still_floors_width():
    """The friend's bug: compact_mode=true AND a corrupt tiny width must
    NOT bypass the width floor — that left them sub-compact-floor with
    no visible compact button to click. Width is now always clamped."""
    w, h = _launch_clamp(120, 46, in_compact=True)
    assert w == JsApi.MIN_W_USER  # forced up even though compact_mode=true
    assert h == 46                # height still respects the compact floor


def test_launch_clamp_normal_mode_keeps_large_size():
    """A normal saved size passes through untouched in non-compact mode."""
    w, h = _launch_clamp(800, 600, in_compact=False)
    assert w == 800
    assert h == 600
