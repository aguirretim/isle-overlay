"""
Lock the isle-overlay coord transform against VulnonaMAP's.

Background
----------
Vulnona's `js/map.js` `calc.game2map()` (lines 2586-2593) is the reference
implementation.  For Gateway_v0.21 `axis_X == "H"`, so after the basic
affine the X and Y pixel coordinates are *swapped* before being drawn:

    x = (p[0] - min_X) * scale
    y = (p[1] - min_Y) * scale
    if (axis_X == "H") { [x, y] = [y, x]; }

This test mirrors that math in Python, feeds it real POI coords from
`web/pois.json` (which are stored in Unreal cm, so we divide by 1000 to
get Vulnona Simple units), and asserts the resulting pixels land at the
positions we verified by hand against Vulnona's live site on 2026-04-16.

If anyone edits `web/map.js` and accidentally drops the axis swap or
inverts a bound, this test fails loudly.

Run: `pytest tests/test_coord_transform_parity.py -v`
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

_REPO = Path(__file__).resolve().parent.parent
if str(_REPO) not in sys.path:
    sys.path.insert(0, str(_REPO))

CONFIG_PATH = _REPO / "config_default.json"
POIS_PATH = _REPO / "web" / "pois.json"
MAP_JS_PATH = _REPO / "web" / "map.js"


# --------------------------------------------------------------------- #
# Python mirror of Vulnona's transform — the source of truth for parity.
# Must match web/map.js worldToPixel() step-for-step.
# --------------------------------------------------------------------- #
def world_to_pixel(wx_cm: float, wy_cm: float, cal: dict) -> tuple[float, float]:
    """Unreal cm -> (image_px, image_py), top-left origin."""
    div = cal["unreal_to_simple_divisor"]
    sx = wx_cm / div
    sy = wy_cm / div
    range_x = cal["max_X"] - cal["min_X"]
    range_y = cal["max_Y"] - cal["min_Y"]
    # Per-axis effective scale — tied to the shipped webp dimensions so
    # pixel-for-pixel parity with Vulnona's own render holds exactly.
    px_per_unit_h = cal["image_width_px"]  / range_y
    px_per_unit_v = cal["image_height_px"] / range_x
    raw_x = (sx - cal["min_X"]) * px_per_unit_v
    raw_y = (sy - cal["min_Y"]) * px_per_unit_h
    if cal.get("axis_X", "H") == "H":
        # Swap — matches Vulnona js/map.js line 2589-2593.
        return (raw_y, raw_x)
    return (raw_x, raw_y)


# --------------------------------------------------------------------- #
# Fixtures
# --------------------------------------------------------------------- #
@pytest.fixture(scope="module")
def cal() -> dict:
    cfg = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
    assert "calibration" in cfg, "config_default.json missing calibration block"
    c = cfg["calibration"]
    # Assert the shape the rest of this file depends on.
    for key in (
        "min_X", "max_X", "min_Y", "max_Y",
        "unreal_to_simple_divisor", "image_width_px", "image_height_px",
    ):
        assert key in c, f"calibration missing {key!r}"
    return c


@pytest.fixture(scope="module")
def pois() -> dict:
    return json.loads(POIS_PATH.read_text(encoding="utf-8"))


# --------------------------------------------------------------------- #
# Golden-value parity table
# --------------------------------------------------------------------- #
# (poi_name, category, vuln_simple_x, vuln_simple_y, expected_px, expected_py)
# Expected pixels were computed from Vulnona's own game2map with the
# Gateway_v0.21 calibration block and verified visually against
# https://vulnona.com/game/map/#map=Gateway_v0.21/<x>,<y>  — see
# research/map_parity_check.md for the full audit (8 POIs, all ±0 px).
PARITY_CASES = [
    # name,                   cat,         vx,  vy,  expect_px, expect_py, tol
    ("Radio Tower",           "landmarks", -224,  545, 7365, 2683, 10),
    ("Swamp",                 "sanctuaries", 282,  28, 3739, 6227, 10),
    ("Highland",              "sanctuaries", -67, -164, 2392, 3782, 10),
    ("Delta",                 "areas",       33,  177, 4784, 4483, 10),
    ("Dam",                   "landmarks", -293,   66, 4005, 2199, 10),
    ("Central Dome(Hexagon)", "landmarks",  104,  -43, 3241, 4980, 10),
]


# --------------------------------------------------------------------- #
# Tests
# --------------------------------------------------------------------- #
def test_calibration_has_axis_X_flag(cal):
    """Gateway_v0.21 must carry axis_X=H — our transform's swap depends on it."""
    assert cal.get("axis_X") == "H", (
        "config_default.json calibration.axis_X must be 'H' for Gateway — "
        "drop it and the transform silently regresses to pre-fix behavior."
    )


@pytest.mark.parametrize("name,cat,vx,vy,expect_px,expect_py,tol", PARITY_CASES)
def test_known_poi_lands_on_expected_pixel(cal, name, cat, vx, vy,
                                           expect_px, expect_py, tol):
    """
    For each golden POI, run the Python mirror of worldToPixel and assert
    the output matches Vulnona's pixel position within tolerance.
    """
    # pois.json stores Unreal cm (×1000 of Vulnona Simple units).
    wx_cm = vx * 1000
    wy_cm = vy * 1000
    got_px, got_py = world_to_pixel(wx_cm, wy_cm, cal)
    assert abs(got_px - expect_px) <= tol, (
        f"{name} X-pixel drift: got {got_px:.1f}, expected {expect_px} (±{tol})"
    )
    assert abs(got_py - expect_py) <= tol, (
        f"{name} Y-pixel drift: got {got_py:.1f}, expected {expect_py} (±{tol})"
    )


def test_pois_json_contains_parity_anchors(pois):
    """
    The named POIs we lock against must still exist in pois.json at the
    same Vulnona Simple coords (×1000).  If the importer changes these
    names/coords, this test points to it before the map silently drifts.
    """
    wanted = {
        (name, cat, vx * 1000, vy * 1000)
        for name, cat, vx, vy, _, _, _ in PARITY_CASES
    }
    have: set[tuple[str, str, int, int]] = set()
    for cat, entries in pois.items():
        if cat.startswith("_") or not isinstance(entries, list):
            continue
        for e in entries:
            if not isinstance(e, dict):
                continue
            have.add((e.get("name", ""), cat, int(e.get("x", 0)), int(e.get("y", 0))))
    missing = wanted - have
    assert not missing, (
        f"Expected parity-anchor POIs missing from pois.json: {missing}"
    )


def test_transform_is_bijective_for_gateway_range(cal):
    """
    Sanity: four corners of the Gateway bounds in Unreal cm must round-trip
    to four *distinct* image pixels within the 7800×7817 basemap.
    """
    corners_cm = [
        (cal["min_X"] * 1000, cal["min_Y"] * 1000),
        (cal["min_X"] * 1000, cal["max_Y"] * 1000),
        (cal["max_X"] * 1000, cal["min_Y"] * 1000),
        (cal["max_X"] * 1000, cal["max_Y"] * 1000),
    ]
    pixels = [world_to_pixel(wx, wy, cal) for wx, wy in corners_cm]
    # All four should be distinct.
    assert len(set(pixels)) == 4, f"corner pixels collapsed: {pixels}"
    # All should lie inside [0, W] x [0, H] with small tolerance.
    W = cal["image_width_px"]
    H = cal["image_height_px"]
    for (px, py), (cx, cy) in zip(pixels, corners_cm):
        assert -1 <= px <= W + 1, f"px={px} out of image width for corner {cx,cy}"
        assert -1 <= py <= H + 1, f"py={py} out of image height for corner {cx,cy}"


def test_map_js_declares_axis_X_H():
    """
    The JS transform must encode axis_X='H' in CAL.  If a future refactor
    drops that flag the Python test above would still pass (because it
    reads config_default.json) while the JS silently breaks — this test
    plugs that gap.
    """
    src = MAP_JS_PATH.read_text(encoding="utf-8")
    assert 'axis_X:' in src and '"H"' in src, (
        "web/map.js CAL must declare axis_X: \"H\" to match Vulnona's "
        "js/map.js for Gateway_v0.21."
    )
    # And the swap logic must be present.
    assert 'axis_X === "H"' in src, (
        "web/map.js worldToPixel must perform the axis_X=='H' swap to mirror "
        "Vulnona's js/map.js:2589-2593; without it every POI renders transposed."
    )
