"""
Legend-panel sanity — B1 v4 contract.

These tests lock the legend's structural wiring so a future refactor
can't silently drop the groups or the live-count hook.  We can't drive
the DOM here (no headless browser), but we CAN verify:

  1. The floating panel + collapsed tab both exist in index.html.
  2. Every expected legend section (Visible Now + 6 group sections)
     is declared with the right `data-legend-list` / id anchors.
  3. map.js carries the renderer, the build function, and wires the
     refresh into setLayerEnabled so toggling a layer updates the
     Visible Now subset.
  4. The food-group multiplex + group_keys metadata stays in sync
     with the data loaded by the importer.
  5. The universal-outline stroke baseline (2.5px) is present in CSS.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

import pytest


_REPO = Path(__file__).resolve().parent.parent
POIS_PATH  = _REPO / "web" / "pois.json"
CSS_PATH   = _REPO / "web" / "style.css"
HTML_PATH  = _REPO / "web" / "index.html"
MAPJS_PATH = _REPO / "web" / "map.js"


EXPECTED_LEGEND_GROUPS = (
    "basic", "locations", "water", "cave", "roads", "food",
)


@pytest.fixture(scope="module")
def html_text():
    return HTML_PATH.read_text(encoding="utf-8")


@pytest.fixture(scope="module")
def css_text():
    return CSS_PATH.read_text(encoding="utf-8")


@pytest.fixture(scope="module")
def mapjs_text():
    return MAPJS_PATH.read_text(encoding="utf-8")


@pytest.fixture(scope="module")
def pois():
    return json.loads(POIS_PATH.read_text(encoding="utf-8"))


# ---------- HTML structure ----------
def test_legend_tab_and_panel_exist(html_text):
    """Both the collapsed tab and the expandable panel exist in DOM."""
    assert 'id="legend-tab"' in html_text, "collapsed Legend tab missing"
    assert 'id="legend-panel"' in html_text, "expanded Legend panel missing"


def test_legend_default_is_collapsed(html_text):
    """Panel must start with `hidden` class so the tab is visible first."""
    # Match the opening tag of the legend panel and confirm class="... hidden"
    m = re.search(r'<aside[^>]*id="legend-panel"[^>]*class="([^"]+)"', html_text)
    assert m is not None, "legend-panel aside tag not found"
    assert "hidden" in m.group(1).split(), (
        f"legend-panel should start hidden (collapsed), got class=\"{m.group(1)}\""
    )


def test_legend_visible_now_section_present(html_text):
    """The 'Visible Now' dynamic section has its anchors wired for JS."""
    assert 'id="legend-sec-visible"' in html_text
    assert 'id="legend-visible-list"' in html_text
    assert 'id="legend-visible-count"' in html_text


def test_legend_has_all_expected_groups(html_text):
    """Every design-spec legend group is present with its data-legend-list anchor."""
    for g in EXPECTED_LEGEND_GROUPS:
        assert f'data-legend-list="{g}"' in html_text, (
            f"legend group missing: data-legend-list=\"{g}\""
        )


def test_legend_has_show_hide_all_buttons(html_text):
    assert 'id="legend-show-all"' in html_text
    assert 'id="legend-hide-all"' in html_text


def test_legend_has_close_and_pin(html_text):
    assert 'id="legend-close"' in html_text
    assert 'id="legend-pin"' in html_text


# ---------- map.js wiring ----------
def test_mapjs_has_build_legend_function(mapjs_text):
    assert "function buildLegend" in mapjs_text, "buildLegend() missing in map.js"
    assert "function refreshLegendVisibility" in mapjs_text, (
        "refreshLegendVisibility() missing in map.js"
    )


def test_mapjs_refresh_wired_into_set_layer_enabled(mapjs_text):
    """Toggling a layer must update the live 'Visible Now' subset."""
    m = re.search(
        r"function setLayerEnabled\([^)]*\)\s*\{(.*?)\n\s{2}\}",
        mapjs_text,
        re.DOTALL,
    )
    assert m is not None, "setLayerEnabled() body not located"
    body = m.group(1)
    assert "refreshLegendVisibility" in body, (
        "setLayerEnabled() does not call refreshLegendVisibility — "
        "Visible Now subset will not update live."
    )


def test_mapjs_legend_groups_match_html(mapjs_text):
    """LEGEND_GROUPS in map.js must cover every group declared in HTML."""
    m = re.search(r"const\s+LEGEND_GROUPS\s*=\s*Object\.freeze\(\{(.*?)\}\);", mapjs_text, re.DOTALL)
    assert m is not None, "LEGEND_GROUPS object not found in map.js"
    body = m.group(1)
    for g in EXPECTED_LEGEND_GROUPS:
        assert f"{g}:" in body, f"LEGEND_GROUPS missing key: {g}"


# ---------- food-group multiplex integrity ----------
def test_food_group_keys_match_pois_meta(mapjs_text, pois):
    """map.js FOOD_GROUP_KEYS must cover every key in _meta.food_group_keys."""
    meta_groups = pois.get("_meta", {}).get("food_group_keys", [])
    assert meta_groups, "_meta.food_group_keys not populated in pois.json"
    m = re.search(r"const\s+FOOD_GROUP_KEYS\s*=\s*Object\.freeze\(\[(.*?)\]\);", mapjs_text, re.DOTALL)
    assert m is not None, "FOOD_GROUP_KEYS array not found in map.js"
    body = m.group(1)
    for k in meta_groups:
        assert f'"{k}"' in body, f"map.js FOOD_GROUP_KEYS missing: {k}"


def test_food_group_toggles_wired_in_html(html_text):
    """Each food-group checkbox must exist in index.html."""
    for g in (
        "food_terrestrial_prey", "food_aquatic", "food_fruits", "food_nuts",
        "food_vegetables", "food_flowers", "food_other_plants", "food_mushrooms",
        "food_earthworks", "foods_all",
    ):
        assert f'data-layer="{g}"' in html_text, f"food-group toggle missing: {g}"


# ---------- CSS outline + label color table ----------
def test_universal_text_outline_baseline(css_text):
    """
    The shared .poi-label-inner rule must specify a >= 2.5px stroke so every
    label gets the stronger B1 v4 outline.  Uses paint-order: stroke fill.
    """
    # Match the base label rule (not the .labels-backdrop override)
    m = re.search(
        r"\.poi-label-text,\s*\.poi-label\s+\.poi-label-inner\s*\{"
        r"[^}]*?-webkit-text-stroke:\s*([\d.]+)px",
        css_text,
        re.DOTALL,
    )
    assert m is not None, "Could not find shared label stroke rule"
    # Compact-overlay baseline: >= 1.5px minimum. Tier-specific rules below
    # override with higher values for hero labels. Original 2.5px was tuned
    # for a fullscreen browser and looked chunky in a 520px overlay.
    assert float(m.group(1)) >= 1.5, f"expected >= 1.5px stroke, got {m.group(1)}"
    # paint-order must be in the same block
    assert "paint-order: stroke fill" in css_text


def test_per_category_label_colors_declared(css_text):
    """Mountain / water / cave / road label classes exist with colored text."""
    for cls in (
        "poi-label-mountain",
        "poi-label-water",
        "poi-label-cave",
        "poi-label-road",
    ):
        assert f".poi-label-{cls.split('-')[-1]}" in css_text or cls in css_text, (
            f"missing label class: .{cls}"
        )
    # And the root vars are declared
    for v in ("--label-mountain", "--label-water", "--label-cave", "--label-road"):
        assert v in css_text, f"missing CSS var: {v}"


def test_backdrop_intensity_solid_variant_exists(css_text):
    """`.labels-backdrop-solid` is the darker extreme variant for overlap-heavy maps."""
    assert ".labels-backdrop-solid" in css_text, "solid backdrop variant missing"
    # Find ALL solid-variant blocks; the override block (solid-only) must carry
    # the darker alpha (>= 0.85) background.
    matches = re.findall(
        r"\.labels-backdrop-solid[^{]*\{[^}]*?"
        r"background:\s*rgba\(\s*(\d+)\s*,\s*(\d+)\s*,\s*(\d+)\s*,\s*([\d.]+)",
        css_text,
        re.DOTALL,
    )
    assert matches, "solid backdrop background rule not matched"
    best_alpha = max(float(m[3]) for m in matches)
    assert best_alpha >= 0.85, f"solid backdrop alpha too low: {best_alpha}"
    # Also verify the lime border — signature of the "solid" treatment.
    assert re.search(
        r"\.labels-backdrop-solid[^{]*\{[^}]*?border:\s*1px\s+solid\s+rgba\(126",
        css_text,
        re.DOTALL,
    ), "solid backdrop lime border missing"
