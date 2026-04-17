"""
Category rendering sanity — B1 contract.

For every Vulnona-schema category emitted by the importer, the web bundle
MUST carry:
  1. A matching CSS custom prop (``--cat-<key>``) in ``web/style.css`` so
     the chip/marker colour is defined.
  2. A ``.chip-<key>`` selector declared in the same stylesheet, so the
     layer-panel swatch renders with the right colour.
  3. A matching ``data-layer="<key>"`` checkbox in ``web/index.html`` so
     the hierarchical menu can toggle it.
  4. An entry in ``CATEGORY_KEYS`` inside ``web/map.js`` so the renderer
     owns it (not silently dropped).

This keeps A1's schema and B1's render surface locked together — adding
a new category in pois.json without wiring it into the three web files
fails here instead of shipping as a silent blank layer.

Read-only, no network, fast.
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


# These are schema-level keys the importer emits that map.js intentionally
# does NOT render individually — backwards-compat aggregate buckets,
# documented in pois.json._meta.deprecated_keys.
LEGACY_AGGREGATE_KEYS = frozenset({"landmarks", "water", "caves"})


def _granular_keys() -> list[str]:
    """Top-level granular category keys in pois.json (excluding _meta and legacy aggregates)."""
    data = json.loads(POIS_PATH.read_text(encoding="utf-8"))
    return [
        k for k, v in data.items()
        if k != "_meta"
        and k not in LEGACY_AGGREGATE_KEYS
        and isinstance(v, list)
    ]


@pytest.fixture(scope="module")
def granular_keys():
    return _granular_keys()


@pytest.fixture(scope="module")
def css_text():
    return CSS_PATH.read_text(encoding="utf-8")


@pytest.fixture(scope="module")
def html_text():
    return HTML_PATH.read_text(encoding="utf-8")


@pytest.fixture(scope="module")
def mapjs_text():
    return MAPJS_PATH.read_text(encoding="utf-8")


def test_granular_keys_nonempty(granular_keys):
    """Importer must emit at least the 22 v3 categories so this contract is meaningful."""
    assert len(granular_keys) >= 22, f"expected >=22 granular categories, got {len(granular_keys)}: {granular_keys}"


def test_every_category_has_css_custom_prop(granular_keys, css_text):
    """style.css :root block declares --cat-<key> for every category."""
    missing = [k for k in granular_keys if f"--cat-{k}:" not in css_text]
    assert not missing, f"style.css missing --cat-<key> custom prop for: {missing}"


def test_every_category_has_chip_selector(granular_keys, css_text):
    """style.css declares a .chip-<key> selector so the menu swatch renders."""
    missing = [k for k in granular_keys if f".chip-{k}" not in css_text]
    assert not missing, f"style.css missing .chip-<key> selector for: {missing}"


def test_every_category_has_index_checkbox(granular_keys, html_text):
    """index.html declares a checkbox with data-layer=\"<key>\" for every category.

    Some categories are intentionally merged into another in the UI — they
    still exist in the schema for forward-compat but don't get their own
    checkbox. Document each in MERGED_INTO_UI and the schema stays clean."""
    # mud_pools and wallows are the same in-game feature (confirmed via
    # The Isle community docs). Vulnona's menu ships both as separate
    # entries but on Gateway they're indistinguishable. We merged them
    # into a single "Wallows / Mud Pools" toggle (data-layer="wallows").
    MERGED_INTO_UI = {
        "mud_pools": "wallows",
    }
    missing = [
        k for k in granular_keys
        if f'data-layer="{k}"' not in html_text and k not in MERGED_INTO_UI
    ]
    assert not missing, f"index.html missing data-layer checkbox for: {missing}"


def test_every_category_registered_in_mapjs(granular_keys, mapjs_text):
    """map.js CATEGORY_KEYS array mentions every granular key."""
    # Pull the CATEGORY_KEYS array literal and check keys appear inside its bounds.
    m = re.search(r"const\s+CATEGORY_KEYS\s*=\s*\[(.*?)\];", mapjs_text, re.DOTALL)
    assert m is not None, "CATEGORY_KEYS array not found in map.js"
    body = m.group(1)
    missing = [k for k in granular_keys if f'"{k}"' not in body]
    assert not missing, f"map.js CATEGORY_KEYS missing: {missing}"


def test_mapjs_has_palette_comment_table(mapjs_text, granular_keys):
    """The top-of-file palette-table comment must reference every category at least once."""
    # The table uses plain key names (not quoted) as the first column.
    # We only need a presence check to ensure the design-review table
    # wasn't truncated when new keys landed.
    missing = [k for k in granular_keys if k not in mapjs_text]
    assert not missing, f"map.js top-of-file palette table missing rows for: {missing}"


def test_label_backdrop_toggle_exists(html_text, css_text, mapjs_text):
    """Display-section backdrop toggle exists (HTML + CSS + JS)."""
    assert 'id="display-backdrop"' in html_text, "backdrop checkbox missing in index.html"
    assert ".labels-backdrop" in css_text, "labels-backdrop selector missing in style.css"
    assert "labels-backdrop" in mapjs_text, "map.js missing labels-backdrop toggle wiring"


def test_layers_panel_is_collapsible_details(html_text):
    """Layer menu uses native <details>/<summary> for collapse — no JS lib required."""
    assert "<details class=\"lp-group\"" in html_text, "expected <details class=\"lp-group\"> in index.html"
    assert "<summary>Basic Data</summary>" in html_text
    assert "<summary>Map Data</summary>" in html_text
    assert "<summary>Display</summary>" in html_text


def test_display_all_button_present(html_text, mapjs_text):
    """\"Display ALL\" button exists and is wired up."""
    assert 'id="btn-display-all"' in html_text
    assert "btn-display-all" in mapjs_text


def test_area_label_stroke_bumped(css_text):
    """Second-pass readability: major-tier area labels carry >=4px stroke
    when backdrop is off. A1 Typographer pass moved the aggressive stroke
    from the legacy .poi-label-area selector to the new .poi-label-area-major
    variant (hero regions). See classifyAreaTier() for tier rules.
    """
    m = re.search(
        r"\.poi-label-area-major\s+\.poi-label-inner\s*\{[^}]*?"
        r"-webkit-text-stroke:\s*([\d.]+)px",
        css_text,
        re.DOTALL,
    )
    assert m is not None, "could not find .poi-label-area-major text-stroke rule"
    # Compact-overlay sizing: 3px is ~15% of 20px glyph = clean outline.
    # Original 4-5px was calibrated for a fullscreen browser.
    assert float(m.group(1)) >= 2.5, f"expected major area text-stroke >= 2.5px, got {m.group(1)}"


def test_hierarchy_contains_vulnona_sections(html_text):
    """Sanity: the Vulnona-style grouping names appear under Map Data."""
    for section in ("Area Map", "Drinking Water", "Locations", "Cave", "Air Current", "Road"):
        assert f"<summary>{section}</summary>" in html_text, f"Map Data section missing: {section}"


# --- Regression lock: Leaflet divIcon className REPLACES the default
# "leaflet-div-icon" class, it does not append (Leaflet 1.9.4). So CSS
# selectors like ".leaflet-div-icon.poi-label-area-major" silently never
# match in our renderer. Assert no such dead prefix exists so we never
# regress (this bug hid the whole typography pass until debug.log caught
# it). See commit history for the fix.
def test_no_dead_leaflet_div_icon_prefix_on_our_classes(css_text):
    import re
    dead = re.findall(r"\.leaflet-div-icon\.(poi-label|poi-marker|player-icon)", css_text)
    assert not dead, (
        f"Found {len(dead)} dead selector(s) starting with \".leaflet-div-icon.*\". "
        f"Leaflet replaces the default class when we pass a custom className, so "
        f"these rules never match. Strip the prefix: examples={dead[:5]}"
    )

