"""
Area-label tier hierarchy — A1 Typographer contract.

The 24 area entries in pois.json are classified into five tiers
(major / sub / water / mountain / coastal) by classifyAreaTier() in
web/map.js. Each tier has a matching CSS rule in web/style.css that
controls font-size, colour, stroke, and letter-spacing. Vulnona provides
the style reference (research/vulnona_main.css.ref :: text.area /
text.water / text.land + panel.css.ref :: --area-* tokens).

This test file locks three invariants:
  1. Every area in pois.json classifies to one of the five valid tiers
     (Python port of classifyAreaTier — keep in sync with map.js).
  2. Each tier has a matching .poi-label-area-<tier> CSS rule in
     style.css that sets colour + font-size + -webkit-text-stroke.
  3. The "major" tier has the LARGEST font-size of the five (it is the
     title-style hero treatment).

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
MAPJS_PATH = _REPO / "web" / "map.js"


# Mirror of the map.js heuristic — keep this in sync with classifyAreaTier().
# If the JS rules change, this Python copy must too.
AREA_TIER_KEYWORDS = {
    "water":    ("bay", "pool", "pond", "lake", "water access"),
    "mountain": ("highland", "mount", "peak", "ridge", "plateau"),
    "coastal":  ("coast", "cape", "beach", "shore", "port", "isle", "island"),
}
AREA_MAJOR_SINGLETONS = frozenset({
    "delta", "swamps", "mudflats", "jungle", "plains", "ocean",
    "highland", "coastal",
})
VALID_TIERS = frozenset({"major", "sub", "water", "mountain", "coastal"})


def classify_area_tier(name: str) -> str:
    raw = (name or "").strip()
    if not raw:
        return "sub"
    lc = raw.lower()
    for kw in AREA_TIER_KEYWORDS["water"]:
        if kw in lc:
            return "water"
    for kw in AREA_TIER_KEYWORDS["mountain"]:
        if kw in lc:
            return "mountain"
    for kw in AREA_TIER_KEYWORDS["coastal"]:
        if kw in lc:
            return "coastal"
    tokens = re.sub(r"[().,]", " ", lc).split()
    if len(tokens) == 1 and tokens[0] in AREA_MAJOR_SINGLETONS:
        return "major"
    return "sub"


@pytest.fixture(scope="module")
def areas() -> list[dict]:
    data = json.loads(POIS_PATH.read_text(encoding="utf-8"))
    return list(data.get("areas", []))


@pytest.fixture(scope="module")
def css_text() -> str:
    return CSS_PATH.read_text(encoding="utf-8")


@pytest.fixture(scope="module")
def mapjs_text() -> str:
    return MAPJS_PATH.read_text(encoding="utf-8")


def test_every_area_classifies_to_a_valid_tier(areas):
    """Every area in pois.json must resolve to one of the 5 known tiers."""
    assert len(areas) >= 1, "pois.json has no areas — test cannot run"
    unassigned: list[tuple[str, str]] = []
    for a in areas:
        t = classify_area_tier(a.get("name", ""))
        if t not in VALID_TIERS:
            unassigned.append((a.get("name", "(unnamed)"), t))
    assert not unassigned, f"areas not classifiable to valid tier: {unassigned}"


def test_every_tier_has_matching_css_rule(css_text):
    """style.css must declare .poi-label-area-<tier> .poi-label-inner with
    colour, font-size, and -webkit-text-stroke for every one of the 5 tiers.
    """
    missing: list[str] = []
    for tier in sorted(VALID_TIERS):
        block_re = re.compile(
            r"\.poi-label-area-" + tier +
            r"\s+\.poi-label-inner\s*\{([^}]*?)\}",
            re.DOTALL,
        )
        m = block_re.search(css_text)
        if m is None:
            missing.append(tier + " (no rule)")
            continue
        body = m.group(1)
        if "color:" not in body:
            missing.append(tier + " (no color)")
        if "font-size:" not in body:
            missing.append(tier + " (no font-size)")
        if "-webkit-text-stroke:" not in body:
            missing.append(tier + " (no stroke)")
    assert not missing, f"tier CSS rule issues: {missing}"


def test_major_tier_has_largest_font_size(css_text):
    """The 'major' tier is the title style — it MUST have the largest
    font-size of the five tiers (hero-region treatment)."""
    sizes: dict[str, float] = {}
    for tier in sorted(VALID_TIERS):
        m = re.search(
            r"\.poi-label-area-" + tier +
            r"\s+\.poi-label-inner\s*\{[^}]*?font-size:\s*([\d.]+)px",
            css_text,
            re.DOTALL,
        )
        assert m, f"no font-size for tier {tier}"
        sizes[tier] = float(m.group(1))
    assert sizes["major"] == max(sizes.values()), (
        f"major tier not the largest: sizes={sizes}"
    )
    # Defensive: major must also be strictly larger than the default 'sub' tier
    # (otherwise the visual hierarchy collapses).
    assert sizes["major"] > sizes["sub"], (
        f"major must exceed sub for visible hierarchy; got {sizes['major']} vs {sizes['sub']}"
    )


def test_mapjs_exposes_classify_area_tier(mapjs_text):
    """The JS renderer must define classifyAreaTier and wire AREA_TIER_CLASS
    into the debug handle — contract with any external test/harness."""
    assert "function classifyAreaTier" in mapjs_text, \
        "classifyAreaTier not found in map.js"
    assert "AREA_TIER_CLASS" in mapjs_text, \
        "AREA_TIER_CLASS not declared in map.js"
    # Each tier key must appear as a property inside AREA_TIER_CLASS.
    m = re.search(r"AREA_TIER_CLASS\s*=\s*Object\.freeze\(\{([^}]*)\}\)", mapjs_text, re.DOTALL)
    assert m is not None, "could not locate AREA_TIER_CLASS object literal"
    body = m.group(1)
    for tier in VALID_TIERS:
        assert f"{tier}:" in body, f"AREA_TIER_CLASS missing tier key {tier!r}"


def test_all_tiers_present_in_our_24_areas(areas):
    """The classification should actually use the five tiers — not default
    everything to 'sub'. Expected distribution on Gateway_v0.21:
      major >=1, sub >=1, water >=1, mountain >=1, coastal >=1
    """
    counts = {t: 0 for t in VALID_TIERS}
    for a in areas:
        counts[classify_area_tier(a.get("name", ""))] += 1
    for tier, n in counts.items():
        assert n >= 1, f"tier {tier!r} has 0 entries — heuristic broken? counts={counts}"
