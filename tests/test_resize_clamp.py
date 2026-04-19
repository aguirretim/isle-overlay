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
