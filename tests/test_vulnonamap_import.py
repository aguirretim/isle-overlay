"""
Validate the output of ``scripts/import_from_vulnonamap.py``.

This test does NOT hit the network — it reads the already-generated
``web/pois.json`` and ``web/pois.source.json`` that the importer (run
manually by the user or during the CI bootstrap) leaves on disk.

Contract validated (v4 schema, full Vulnona taxonomy + Foods & Items):
  * ``web/pois.json`` exists and parses as JSON.
  * Every granular Vulnona category present (sanctuaries through hoists +
    areas, plus per-species food_* keys), even ones Vulnona ships 0
    entries for on Gateway_v0.21 — so B1's renderer can rely on the key
    existing.
  * Categories that should be NON-empty for Gateway_v0.21 are non-empty.
    The "0-on-Gateway" categories (mud_pools, tp_points,
    landmarks_underwater, trails, ditches, hoists, food_frog, food_dulse)
    are documented.
  * Polyline categories carry list-of-[x,y] shape, not list-of-{x,y}.
  * Air-current entries have an ``angle_deg`` field.
  * Underwater flag rides on the right entries.
  * Legacy aggregate keys (landmarks, water, caves) match the union of
    their granular children — backwards compat for B1's old map.js.
  * Food group aliases (food_terrestrial_prey, food_aquatic, food_fruits,
    food_nuts, food_vegetables, food_flowers, food_other_plants,
    food_mushrooms, food_earthworks) + foods_all match the union of
    their per-species children.
  * Each food entry carries ``species`` (Vulnona code) and an
    ``updated`` date-stamp when available.  Food-area entries
    (``area_mode: true``) carry ``radii``.
  * ``web/pois.source.json`` exists and references ``Gateway_v0.21``.
  * Imported POIs carry a ``source`` tag identifying VulnonaMAP, and
    wallows are flagged as manual.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest


_REPO = Path(__file__).resolve().parent.parent
if str(_REPO) not in sys.path:
    sys.path.insert(0, str(_REPO))


POIS_PATH = _REPO / "web" / "pois.json"
SIDECAR_PATH = _REPO / "web" / "pois.source.json"

# Food species categories (v4, from data_4.txt).  Must stay in sync with
# FOOD_SPECIES_TO_KEY in scripts/import_from_vulnonamap.py.
FOOD_SPECIES_CATEGORIES = (
    # -- Animal (terrestrial) --
    "food_boar", "food_chicken", "food_deer",
    "food_goat", "food_rabbit", "food_taco", "food_galli",
    # -- Animal (aquatic) --
    "food_fish", "food_crab", "food_frog", "food_turtle",
    # -- Fruits --
    "food_ash", "food_banana", "food_coconut", "food_jackfruit",
    "food_mango", "food_melon", "food_orange", "food_redcurrant",
    "food_papaya", "food_pumpkin",
    # -- Nuts --
    "food_brazilnuts", "food_cashew",
    # -- Vegetables --
    "food_potato", "food_radish",
    # -- Flowers --
    "food_fireweed", "food_marigold", "food_potatovine",
    "food_sumac", "food_sunchoke", "food_trillium",
    # -- Other Plants --
    "food_azureapol", "food_crimapol", "food_violetapol",
    "food_agave", "food_fiddlehead", "food_dulse",
    # -- Mushrooms --
    "food_chanterelle", "food_russula",
    # -- Earthworks --
    "food_gastro",
)

# Non-food granular categories (v3 shape preserved).
_NON_FOOD_GRANULAR = (
    "sanctuaries",
    "salt_licks",
    "migrations",
    "patrol_zones",
    "landmarks_surface",
    "landmarks_underwater",
    "mountains",
    "mud_pools",
    "tp_points",
    "drinking_water_river_pond",
    "drinking_water_waterfall",
    "caves_surface",
    "caves_underwater",
    "cave_exits_up",
    "cave_exits_down",
    "air_currents",
    "updrafts",
    "roads",
    "trails",
    "ditches",
    "hoists",
    "areas",
)

# All granular categories the v4 importer is expected to emit.
# Wallows are manual and excluded from the upstream-validation tests.
ALL_GRANULAR_CATEGORIES = _NON_FOOD_GRANULAR + FOOD_SPECIES_CATEGORIES

# Categories that MUST be non-empty after a fresh Gateway_v0.21 import.
# Anything not in this set is allowed to be 0 (Vulnona doesn't ship them
# for Gateway right now).
EXPECTED_NONEMPTY = (
    "sanctuaries",
    "salt_licks",
    "migrations",
    "patrol_zones",
    "landmarks_surface",
    "mountains",
    "drinking_water_river_pond",
    "drinking_water_waterfall",
    "caves_surface",
    "caves_underwater",
    "cave_exits_up",
    "cave_exits_down",
    "air_currents",
    "updrafts",
    # "roads" used to be here via Vulnona's single test stub
    # ("new road (282,29)") which we've since removed — the road data is
    # genuinely empty on Gateway_v0.21. See research/gateway_roads_source_search.md.
    "areas",
    # Food species that Vulnona definitely ships on Gateway_v0.21:
    "food_boar", "food_chicken", "food_deer",
    "food_goat", "food_rabbit", "food_taco",
    "food_fish", "food_crab", "food_turtle",
    "food_ash", "food_banana", "food_coconut", "food_jackfruit",
    "food_mango", "food_melon", "food_orange", "food_redcurrant",
    "food_papaya", "food_pumpkin",
    "food_brazilnuts", "food_cashew",
    "food_potato", "food_radish",
    "food_fireweed", "food_marigold", "food_potatovine",
    "food_sumac", "food_sunchoke", "food_trillium",
    "food_azureapol", "food_crimapol", "food_violetapol",
    "food_agave", "food_fiddlehead",
    "food_chanterelle", "food_russula",
    "food_gastro",
)

# Categories Vulnona genuinely ships 0 of on Gateway_v0.21 (documented in
# the importer's docstring §3 and §FOOD_SPECIES_TO_KEY).  Tests skip
# non-empty assertions for these.
EXPECTED_EMPTY_ON_GATEWAY = (
    "landmarks_underwater",  # no per-landmark `uw` flag in data_1
    "mud_pools",             # not a first-class Vulnona dir on Gateway
    "tp_points",             # not a first-class Vulnona dir on Gateway
    "roads",                 # Vulnona ships 1 test stub we've removed; no real data anywhere
    "trails",                # _Road_ dir empty in current Gateway data
    "ditches",
    "hoists",
    # food_frog was expected empty based on data_4 alone; post-audit we
    # merged data_2.txt which has 11 real frog entries, so this is now
    # a populated category. Removed from EXPECTED_EMPTY.
    "food_dulse",            # dir Dulse exists in data_4 but is empty
)

# Categories whose entries are polylines (list-of-[x,y]) rather than points.
POLYLINE_CATEGORIES = (
    "caves_surface",
    "caves_underwater",
    "roads",
    "trails",
    "ditches",
    "hoists",
)

# Legacy aggregate keys still emitted for backwards compat.  Each is the
# concat of a fixed set of granular children.
LEGACY_ALIASES = {
    "landmarks": ("landmarks_surface", "landmarks_underwater", "mountains"),
    "water":     ("drinking_water_river_pond", "drinking_water_waterfall"),
    "caves":     ("caves_surface", "caves_underwater"),
}

# Food group aliases (v4).  Each is the union of its per-species children.
FOOD_GROUP_ALIASES = {
    "food_terrestrial_prey": (
        "food_boar", "food_chicken", "food_deer",
        "food_goat", "food_rabbit", "food_taco", "food_galli",
    ),
    "food_aquatic": (
        "food_fish", "food_crab", "food_frog", "food_turtle",
    ),
    "food_fruits": (
        "food_ash", "food_banana", "food_coconut", "food_jackfruit",
        "food_mango", "food_melon", "food_orange", "food_redcurrant",
        "food_papaya", "food_pumpkin",
    ),
    "food_nuts": (
        "food_brazilnuts", "food_cashew",
    ),
    "food_vegetables": (
        "food_potato", "food_radish",
    ),
    "food_flowers": (
        "food_fireweed", "food_marigold", "food_potatovine",
        "food_sumac", "food_sunchoke", "food_trillium",
    ),
    "food_other_plants": (
        "food_azureapol", "food_crimapol", "food_violetapol",
        "food_agave", "food_fiddlehead", "food_dulse",
    ),
    "food_mushrooms": (
        "food_chanterelle", "food_russula",
    ),
    "food_earthworks": (
        "food_gastro",
    ),
}


# --------------------------------------------------------------------- #
# Fixtures
# --------------------------------------------------------------------- #


@pytest.fixture(scope="module")
def pois() -> dict:
    assert POIS_PATH.exists(), (
        f"pois.json not found at {POIS_PATH}. "
        "Run `python scripts/import_from_vulnonamap.py` first."
    )
    return json.loads(POIS_PATH.read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def sidecar() -> dict:
    assert SIDECAR_PATH.exists(), (
        f"pois.source.json not found at {SIDECAR_PATH}. "
        "Run `python scripts/import_from_vulnonamap.py` first."
    )
    return json.loads(SIDECAR_PATH.read_text(encoding="utf-8"))


# --------------------------------------------------------------------- #
# Tests — top-level shape
# --------------------------------------------------------------------- #


def test_pois_json_is_valid_and_non_trivial(pois):
    assert isinstance(pois, dict), "pois.json top level must be an object"
    total = 0
    for key, value in pois.items():
        if key.startswith("_"):
            continue
        assert isinstance(value, list), f"{key} must be a list, got {type(value).__name__}"
        total += len(value)
    # v4 expands 252 → 900+ with food entries + food group aliases.
    # Total counts granular + legacy aliases + food groups + foods_all +
    # wallows (foods_all alone is ~700 on Gateway).
    assert total > 800, f"too few POIs in pois.json: {total} (expected 800+ from v4 import)"


def test_granular_total_crosses_v4_threshold(pois):
    """Granular-only total (excluding aliases) should be 500+ for v4."""
    granular_total = sum(
        len(pois.get(k, [])) for k in ALL_GRANULAR_CATEGORIES
    )
    assert granular_total > 500, (
        f"granular total {granular_total} is below v4 expected floor (500+); "
        f"did the food importer run? check scripts/import_from_vulnonamap.py"
    )


def test_all_granular_categories_present(pois):
    """v3 schema must emit every category key, even if empty (Vulnona may
    have 0 of that type on Gateway).  B1's renderer can rely on the key
    existing without a `dict.get(...)` dance."""
    missing = [c for c in ALL_GRANULAR_CATEGORIES if c not in pois]
    assert not missing, f"v3 schema missing granular keys: {missing}"


def test_expected_nonempty_categories_have_entries(pois):
    empty: list[str] = []
    for cat in EXPECTED_NONEMPTY:
        if not pois.get(cat):
            empty.append(cat)
    assert not empty, (
        f"these categories should be non-empty for Gateway_v0.21 "
        f"but are empty: {empty}"
    )


def test_documented_empty_categories_acknowledged(pois):
    """Make sure we explicitly acknowledge the categories Vulnona ships
    0 of for Gateway — they exist as keys but should be empty lists."""
    for cat in EXPECTED_EMPTY_ON_GATEWAY:
        assert pois.get(cat) == [], (
            f"{cat} expected to be [] on Gateway_v0.21 (Vulnona ships none); "
            f"got {len(pois.get(cat) or [])} entries — investigate before "
            f"updating this assertion"
        )


# --------------------------------------------------------------------- #
# Tests — coord & shape integrity
# --------------------------------------------------------------------- #


def test_every_nonempty_category_has_nonzero_coords(pois):
    """At least one entry per non-empty category must have (x, y) != (0, 0).
    That's the canary for a broken coord transform."""
    zero_only_cats: list[str] = []
    for cat in ALL_GRANULAR_CATEGORIES:
        entries = pois.get(cat, [])
        if not entries:
            continue
        if not any(
            (e.get("x", 0) != 0 or e.get("y", 0) != 0)
            for e in entries
            if isinstance(e, dict)
        ):
            zero_only_cats.append(cat)
    assert not zero_only_cats, (
        f"upstream categories have only (0, 0) coords — "
        f"coord transform broken? Affected: {zero_only_cats}"
    )


def test_polyline_categories_have_list_of_xy_pairs(pois):
    """Polyline categories must use list-of-[x,y] shape (B1's Leaflet
    renderer expects 2-tuples, not {x,y} dicts)."""
    bad: list[tuple[str, str, str]] = []
    for cat in POLYLINE_CATEGORIES:
        for e in pois.get(cat, []):
            poly = e.get("polyline")
            if poly is None:
                bad.append((cat, e.get("name", "?"), "polyline missing"))
                continue
            if not isinstance(poly, list) or not poly:
                bad.append((cat, e.get("name", "?"), "polyline empty/wrong type"))
                continue
            v0 = poly[0]
            if not (isinstance(v0, list) and len(v0) == 2
                    and all(isinstance(c, (int, float)) for c in v0)):
                bad.append((cat, e.get("name", "?"), f"vertex shape={type(v0).__name__}"))
    assert not bad, f"polyline-shape violations: {bad[:5]}..."


def test_air_currents_have_angle_deg(pois):
    """Each air-current entry needs ``angle_deg`` (renderer needs it for
    the arrow rotation)."""
    air = pois.get("air_currents", [])
    assert len(air) > 0, "air_currents expected to be non-empty"
    for e in air:
        assert "angle_deg" in e, f"air_current missing angle_deg: {e!r}"
        ang = e["angle_deg"]
        assert isinstance(ang, (int, float)), f"angle_deg wrong type: {type(ang).__name__}"
        assert -181 <= ang <= 181, f"angle_deg out of range: {ang}"


def test_updrafts_do_not_have_angle(pois):
    """Updrafts are vertical chevrons — no direction angle expected."""
    for e in pois.get("updrafts", []):
        assert "angle_deg" not in e, (
            f"updraft should not have angle_deg, but got {e.get('angle_deg')!r}"
        )


def test_underwater_flag_on_underwater_caves(pois):
    """``caves_underwater`` entries must carry ``underwater: true``."""
    for e in pois.get("caves_underwater", []):
        assert e.get("underwater") is True, (
            f"caves_underwater entry missing underwater flag: {e.get('name')!r}"
        )


def test_cave_exits_carry_cave_name(pois):
    """``cave_exits_up`` and ``cave_exits_down`` entries should carry
    the originating cave's name as ``cave_name`` so the renderer can
    associate them visually."""
    for cat in ("cave_exits_up", "cave_exits_down"):
        for e in pois.get(cat, []):
            assert "cave_name" in e, f"{cat} missing cave_name: {e!r}"


# --------------------------------------------------------------------- #
# Tests — backwards-compat aliases
# --------------------------------------------------------------------- #


def test_legacy_aliases_emitted(pois):
    """Legacy aggregate keys (landmarks/water/caves) must still exist so
    B1's pre-v3 renderer keeps working during the migration."""
    for legacy_key in LEGACY_ALIASES:
        assert legacy_key in pois, f"legacy alias missing: {legacy_key}"
        assert isinstance(pois[legacy_key], list)


def test_legacy_aliases_match_granular_union(pois):
    """Each legacy alias must equal the union of its granular children
    (count-wise — entries should be the same set, just merged)."""
    mismatches: list[tuple[str, int, int]] = []
    for legacy_key, children in LEGACY_ALIASES.items():
        legacy_count = len(pois.get(legacy_key, []))
        granular_count = sum(len(pois.get(c, [])) for c in children)
        if legacy_count != granular_count:
            mismatches.append((legacy_key, legacy_count, granular_count))
    assert not mismatches, (
        f"legacy alias count != sum of granular children: {mismatches}"
    )


def test_meta_block_acknowledges_deprecation(pois):
    """_meta should list legacy aggregate keys as deprecated so future
    overlay code knows to migrate."""
    meta = pois.get("_meta", {})
    deprecated = meta.get("deprecated_keys", [])
    assert "landmarks" in deprecated
    assert "water" in deprecated
    assert "caves" in deprecated


def test_food_group_aliases_emitted(pois):
    """All v4 food group aliases must be present + aggregate foods_all."""
    for group_key in FOOD_GROUP_ALIASES:
        assert group_key in pois, f"food group alias missing: {group_key}"
        assert isinstance(pois[group_key], list)
    assert "foods_all" in pois, "foods_all summary alias missing"
    assert isinstance(pois["foods_all"], list)


def test_food_group_aliases_match_granular_union(pois):
    """Each food_* group alias must equal the union of its per-species
    children (count-wise)."""
    mismatches: list[tuple[str, int, int]] = []
    for group_key, children in FOOD_GROUP_ALIASES.items():
        group_count = len(pois.get(group_key, []))
        granular_count = sum(len(pois.get(c, [])) for c in children)
        if group_count != granular_count:
            mismatches.append((group_key, group_count, granular_count))
    assert not mismatches, (
        f"food group alias count != sum of per-species children: {mismatches}"
    )


def test_foods_all_matches_all_species_union(pois):
    """foods_all should equal the union of every food_* granular key."""
    total_species = sum(
        len(pois.get(k, [])) for k in FOOD_SPECIES_CATEGORIES
    )
    assert len(pois.get("foods_all", [])) == total_species, (
        f"foods_all ({len(pois.get('foods_all', []))}) != union of "
        f"per-species keys ({total_species})"
    )


def test_meta_block_lists_food_group_keys(pois):
    """_meta should advertise the food_group_keys list so the renderer
    can drive the layer/legend panel from a single source of truth."""
    meta = pois.get("_meta", {})
    group_keys = meta.get("food_group_keys", [])
    for expected in FOOD_GROUP_ALIASES:
        assert expected in group_keys, (
            f"_meta.food_group_keys missing {expected!r}"
        )
    assert "foods_all" in group_keys


# --------------------------------------------------------------------- #
# Tests — food entry shape (v4)
# --------------------------------------------------------------------- #


def test_every_food_entry_has_species_field(pois):
    """Every entry under a per-species food_* key must carry a ``species``
    field (renderer uses it for per-species palette lookups)."""
    bad: list[tuple[str, str]] = []
    for cat in FOOD_SPECIES_CATEGORIES:
        for e in pois.get(cat, []):
            if not e.get("species"):
                bad.append((cat, e.get("name", "?")))
    assert not bad, f"food entries missing species: {bad[:5]}..."


def test_food_species_field_matches_category_key(pois):
    """``species`` must match the expected Vulnona code for each food_*
    key.  Catches accidental cross-routing (e.g. a Boar ending up in
    food_chicken)."""
    key_to_species = {
        "food_boar": "Boar", "food_chicken": "Chicken", "food_deer": "Deer",
        "food_goat": "Goat", "food_rabbit": "Rabbit", "food_taco": "Taco",
        "food_fish": "Fish", "food_crab": "Crab", "food_frog": "Frog",
        "food_turtle": "Turtle",
        "food_ash": "Ash", "food_banana": "Banana", "food_coconut": "Coconut",
        "food_jackfruit": "Jackfruit", "food_mango": "Mango",
        "food_melon": "Melon", "food_orange": "Orange",
        "food_redcurrant": "RedCurrant", "food_papaya": "Papaya",
        "food_pumpkin": "Pumpkin",
        "food_brazilnuts": "Brazilnuts", "food_cashew": "Cashew",
        "food_potato": "Potato", "food_radish": "Radish",
        "food_fireweed": "Fireweed", "food_marigold": "Marigold",
        "food_potatovine": "PotatoVine", "food_sumac": "Sumac",
        "food_sunchoke": "Sunchoke", "food_trillium": "Trillium",
        "food_azureapol": "AzureApol", "food_crimapol": "CrimApol",
        "food_violetapol": "VioletApol", "food_agave": "Agave",
        "food_fiddlehead": "Fiddlehead", "food_dulse": "Dulse",
        "food_chanterelle": "Chanterelle", "food_russula": "Russula",
        "food_gastro": "Gastro",
    }
    bad: list[tuple[str, str, str]] = []
    for cat, expected_species in key_to_species.items():
        for e in pois.get(cat, []):
            actual = e.get("species", "")
            if actual != expected_species:
                bad.append((cat, expected_species, actual))
    assert not bad, f"food category / species mismatch: {bad[:5]}..."


def test_food_entries_carry_vulnonamap_data_4_source(pois):
    """Food entries must cite a Vulnona data file (originally data_4, but
    the 2026-04 MeatAuditor pass added entries from the fresher data_2.txt
    too, so either suffix is now acceptable)."""
    bad: list[tuple[str, str, str]] = []
    for cat in FOOD_SPECIES_CATEGORIES:
        for e in pois.get(cat, []):
            src = str(e.get("source", "")).lower()
            if "vulnonamap" not in src:
                bad.append((cat, e.get("name", "?"), src))
            elif "data_4" not in src and "data_2" not in src:
                bad.append((cat, e.get("name", "?"), src))
    assert not bad, f"food entries missing data_2/data_4 source tag: {bad[:5]}..."


def test_food_area_mode_entries_have_radii(pois):
    """If an entry has ``area_mode: true``, it MUST have a ``radii`` dict
    with rx/ry/rot — the renderer draws a rotated ellipse."""
    bad: list[tuple[str, str]] = []
    any_area = False
    for cat in FOOD_SPECIES_CATEGORIES:
        for e in pois.get(cat, []):
            if e.get("area_mode"):
                any_area = True
                r = e.get("radii")
                if not isinstance(r, dict) or "rx" not in r or "ry" not in r:
                    bad.append((cat, e.get("name", "?")))
    assert any_area, (
        "no food entries with area_mode=true found — data_4 usually has "
        "some Vulnona-tagged range spawns (check parser)"
    )
    assert not bad, f"area_mode food entries missing radii: {bad[:5]}..."


def test_food_names_have_sequence_number(pois):
    """Food entry names are auto-generated as ``<Species> <n>`` for
    tooltips.  Verify the sequence is contiguous starting at 1 within
    each species."""
    bad: list[tuple[str, list[int]]] = []
    for cat in FOOD_SPECIES_CATEGORIES:
        entries = pois.get(cat, [])
        if not entries:
            continue
        nums = []
        for e in entries:
            name = e.get("name", "")
            parts = name.rsplit(" ", 1)
            if len(parts) != 2 or not parts[1].isdigit():
                bad.append((cat, []))
                break
            nums.append(int(parts[1]))
        else:
            expected = list(range(1, len(entries) + 1))
            if nums != expected:
                bad.append((cat, nums[:5]))
    assert not bad, f"food sequence numbering broken: {bad[:3]}..."


def test_gastro_is_largest_food_category(pois):
    """Gastroliths are the most abundant food entry type on Gateway_v0.21
    (168+ as of 2026-04-17).  This is a canary for parse correctness —
    if food_gastro is suddenly smaller than food_boar, we've got a bug."""
    gastro_n = len(pois.get("food_gastro", []))
    boar_n = len(pois.get("food_boar", []))
    assert gastro_n > boar_n, (
        f"food_gastro ({gastro_n}) should outnumber food_boar ({boar_n}); "
        f"check if data_4.txt Gastro block is being parsed"
    )
    assert gastro_n >= 100, (
        f"food_gastro ({gastro_n}) below expected floor — "
        f"Vulnona usually ships 150+ gastrolith points on Gateway"
    )


# --------------------------------------------------------------------- #
# Tests — wallows + sourcing
# --------------------------------------------------------------------- #


def test_wallows_preserved_and_flagged(pois):
    """VulnonaMAP does NOT track wallows.  Our wallow list comes from
    wiredredman's Steam community guide (Gateway POIs 3065862163) cross-
    verified against two independent mirrors.  Entries must carry a
    non-placeholder source attribution, NOT a VulnonaMAP one."""
    wallows = pois.get("wallows", [])
    assert len(wallows) >= 20, (
        f"expected >=20 wallows; got {len(wallows)}"
    )
    VALID_SOURCE_TOKENS = ("manual", "wiredredman", "steam guide")
    for w in wallows:
        src = str(w.get("source", "")).lower()
        assert any(tok in src for tok in VALID_SOURCE_TOKENS), (
            f"wallow {w.get('name','?')!r} missing non-Vulnona source tag: {src!r}"
        )
        assert "vulnonamap" not in src, (
            f"wallow {w.get('name','?')!r} incorrectly tagged as VulnonaMAP source"
        )


def test_imported_pois_tagged_with_vulnona_source(pois):
    """Every entry under a Vulnona-sourced category should cite a
    non-fabricated source. VulnonaMAP is the default; post-audit merges
    (wiredredman Steam guide cross-verified via gameplay.tips/bisecthosting)
    are also accepted since they deliver real Unreal-cm coords with
    traceable attribution."""
    VALID_SOURCE_TOKENS = ("vulnonamap", "wiredredman", "steam guide", "manual")
    bad: list[tuple[str, str]] = []
    for cat in EXPECTED_NONEMPTY:
        for e in pois.get(cat, []):
            src = str(e.get("source", "")).lower()
            if not any(tok in src for tok in VALID_SOURCE_TOKENS):
                bad.append((cat, e.get("name", "?")))
    assert not bad, f"entries missing a recognised source tag: {bad[:5]}..."


# --------------------------------------------------------------------- #
# Tests — _meta and sidecar
# --------------------------------------------------------------------- #


def test_meta_block_identifies_upstream_version(pois):
    meta = pois.get("_meta", {})
    assert meta.get("map_version") == "Gateway_v0.21", (
        f"_meta.map_version mismatch: {meta.get('map_version')}"
    )
    assert "vulnona" in meta.get("source", "").lower()
    assert meta.get("calibration_status") == "calibrated-from-vulnona"
    # Schema version 5 — v5 merged data_2 fresh food entries + added
    # food_galli (Gallimimus AI prey) category.
    assert meta.get("version") == 5, (
        f"_meta.version should be 5 (v5 schema with data_2 food merge + galli); "
        f"got {meta.get('version')!r}"
    )
    assert meta.get("taxonomy_changelog"), "missing taxonomy_changelog in _meta"
    # v4 _meta must reference data_4.txt in source_urls
    urls = meta.get("source_urls", [])
    assert any("data_4" in u for u in urls), (
        f"_meta.source_urls missing data_4.txt reference: {urls}"
    )


def test_sidecar_references_gateway_v021(sidecar):
    assert sidecar.get("map_version") == "Gateway_v0.21"
    assert sidecar.get("source", "").lower() == "vulnonamap"
    assert "vulnona.com" in sidecar.get("home_url", "")
    assert sidecar.get("author", "") == "Coco.N"
    cfg = sidecar.get("cfg", {})
    assert cfg.get("mapname") == "Gateway_v0.21"
    assert cfg.get("min_X") == "-607"
    assert cfg.get("max_Y") == "607"
    # v4 sidecar: schema version + per-category counts (including food_*) +
    # changelog + data_4 endpoint
    assert sidecar.get("schema_version") == 4
    counts = sidecar.get("category_counts", {})
    assert counts.get("air_currents", 0) > 0
    assert counts.get("mountains", 0) >= 1
    # v4 counts must include food species
    assert counts.get("food_boar", 0) > 0, "sidecar missing food_boar count"
    assert counts.get("food_gastro", 0) > 0, "sidecar missing food_gastro count"
    assert sidecar.get("changelog"), "sidecar missing changelog"
    # endpoints must include data_4
    endpoints = sidecar.get("endpoints", {})
    assert "foods_items" in endpoints, (
        f"sidecar endpoints missing foods_items: {endpoints}"
    )
    assert "data_4" in endpoints["foods_items"]


def test_coord_magnitudes_in_unreal_cm_range(pois):
    """Vulnona Simple-Code coords on Gateway are within [-607, 607].
    After ×1000 they're within ±700_000 cm.  Anything above 1M means
    the transform double-ran or applied wrong."""
    MAX_ABS = 1_000_000
    offenders: list[tuple[str, str, int, int]] = []
    for cat in ALL_GRANULAR_CATEGORIES:
        for e in pois.get(cat, []):
            x, y = e.get("x", 0), e.get("y", 0)
            if abs(x) > MAX_ABS or abs(y) > MAX_ABS:
                offenders.append((cat, e.get("name", "?"), x, y))
    assert not offenders, (
        f"coord magnitude out of expected Gateway range: {offenders[:3]}..."
    )
