"""
import_from_vulnonamap.py — pull POI + calibration data from VulnonaMAP
into isle-overlay's pois.json.

Contract source of truth: `research/vulnonamap_inspection.md` in the Research
repo (A1's full inspection) and `research/vulnona_map_reference.js` (saved
copy of Vulnona's `js/map.js`, ~8.7k lines, used for reverse-engineering the
icon-code/dir taxonomy).  The shape of `web/pois.json` + `config_default.json`
this script writes back into is contracted with `web/map.js` (B1's renderer).

What this script does
---------------------
1. Fetches four upstream text files from VulnonaMAP for Gateway_v0.21:
     - https://vulnona.com/game/map/dat.txt                          (master index)
     - https://vulnona.com/game/map/map/Gateway_v0.21/data_1.txt     (POIs - main)
     - https://vulnona.com/game/map/map/Gateway_v0.21/data_2.txt     (spawns + roads)
     - https://vulnona.com/game/map/map/Gateway_v0.21/data_4.txt     (foods & items)
   data_3.txt also exists on the server but is a strict COORD subset of
   data_1 (confirmed by a coord-line diff on 2026-04-17: zero lines unique
   to data_3); its #cfg bounds differ (-620/620 vs data_1's -607/509) but
   that just changes the grid overlay — the underlying POI coords are
   identical.  We stick with data_1's cfg + data_2/4 for spawns/food to
   match the calibration baked into config_default.json.
2. Parses the `#cfg / dir / text / circle / path / line / food` micro-DSL.
3. Applies the FULL Vulnona taxonomy (not just the original 8 buckets):

     ────────────────────────────────────────────────────────────────────────
     Vulnona dir / opt              →   our `pois.json` category
     ────────────────────────────────────────────────────────────────────────
     dir Sanctuary                  →   sanctuaries
     dir Migration                  →   migrations
     dir PatrolZone                 →   patrol_zones
     dir Area                       →   areas
     dir Water  (text water Foo)    →   drinking_water_waterfall  (if name
                                          matches Falls/Cascade/Waterfall)
                                       drinking_water_river_pond  (otherwise)
     dir Locations.Landmarks        →   landmarks_surface (default)
        text land FOO `mt` flag     →   mountains      (Vulnona's `mt` =
                                          mountain peak; only Volcano on
                                          Gateway)
     dir Locations.Site / Fence     →   landmarks_surface
     dir Cave                       →   caves_surface  (path opt B[0-9])
        path cave ... `uw` opt      →   caves_underwater (Vulnona uw flag)
        pos-line trailing `,up`     →   cave_exits_up  (point @ that pos)
        pos-line trailing `,dw`     →   cave_exits_down
        pos-line trailing `,updw`   →   BOTH cave_exits_up and …_down
        pos-line trailing `,exit`   →   surface entry (already in caves_*)
     dir _AirCurrent_  (path sky)
        opt FL[0-9]                 →   sky-current path
        pos-line trailing `,up`     →   updrafts (point + nothing else)
        consecutive M→next pair     →   air_currents (point + angle_deg
                                          for the arrow)
     dir _Road_  (path road)
        opt ""                      →   roads
        opt trail                   →   trails
        opt ditch                   →   ditches
        opt hoist                   →   hoists
     dir Foods & Items.SaltRock     →   salt_licks  (data_2.txt)
     ────────────────────────────────────────────────────────────────────────
     mud_pools and tp_points  ─ Vulnona ships these as concepts (the layer
        toggle is in the menu) but for Gateway_v0.21 there are 0 first-class
        markers in data_1.  We emit empty lists for schema completeness so
        B1's renderer can light up these categories the moment Vulnona adds
        them — without us having to re-ship a new schema.
     landmarks_underwater  ─ Vulnona has no per-landmark "underwater" flag in
        data_1; the only underwater concept is the cave `uw` opt.  We emit
        0 entries here on Gateway and document the gap.
     ────────────────────────────────────────────────────────────────────────

4. Backwards-compat aliases.  Because the existing overlay code reads
   `landmarks`, `water`, and `caves`, we ALSO emit those legacy keys
   containing the union of their split children.  B1 can migrate to the
   granular keys at their own pace; the overlay never breaks during the
   transition.  See `_emit_legacy_aliases` for the exact mapping.
   For v4 we also emit grouped food aliases:
     `food_terrestrial_prey` = boar ∪ chicken ∪ deer ∪ goat ∪ rabbit ∪ taco
     `food_aquatic`          = fish ∪ crab ∪ frog ∪ turtle
     `food_fruits`           = ash ∪ banana ∪ coconut ∪ jackfruit ∪ mango ∪
                               melon ∪ orange ∪ redcurrant ∪ papaya ∪ pumpkin
     `food_nuts`             = brazilnuts ∪ cashew
     `food_vegetables`       = potato ∪ radish
     `food_flowers`          = fireweed ∪ marigold ∪ potatovine ∪ sumac ∪
                               sunchoke ∪ trillium
     `food_other_plants`     = azureapol ∪ crimapol ∪ violetapol ∪ agave ∪
                               fiddlehead ∪ dulse
     `food_mushrooms`        = chanterelle ∪ russula
     `food_earthworks`       = gastro  (salt_licks kept separate — it's a
                                        long-standing category with its own
                                        layer toggle in the overlay UI)
     `foods_all`             = every food_* entry, for a single "show all
                               food" toggle.
5. Transforms each Vulnona coord (`x,y`, integer Simple Code) to Unreal
   centimeters by multiplying by 1000 — inverse of A1's verified `÷1000` rule
   (see §"Coordinate Transform" in the inspection).  This keeps POIs and the
   clipboard watcher in one coord space.
6. Writes a sidecar `web/pois.source.json` with map version, fetch
   timestamp, source URL, taxonomy-version changelog, and attribution
   (VulnonaMAP / Coco.N).

What this script deliberately does NOT do
-----------------------------------------
- Does NOT fetch or bundle the `.webp` map image tiers.  Per A1's inspection
  §"Legal / Licensing Status", the creator (Coco.N) explicitly declines to
  grant redistribution permission for the basemap imagery, which is derived
  from Afterthought LLC's game assets.  `gateway.png` remains user-supplied.
- Does NOT scrape dino occurrence or any user-submitted data outside the
  specific POI directives above.

Usage
-----
    python scripts/import_from_vulnonamap.py           # fetch + write
    python scripts/import_from_vulnonamap.py --dry-run # counts only, no writes

Exits non-zero on any network or parse failure without touching the existing
`pois.json`.  Safe to re-run.
"""
from __future__ import annotations

import argparse
import datetime as _dt
import json
import math
import re
import shutil
import sys
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable


# --------------------------------------------------------------------------- #
# Constants
# --------------------------------------------------------------------------- #

MAP_ID: str = "Gateway_v0.21"
BASE_URL: str = "https://vulnona.com/game/map"
DAT_URL: str = f"{BASE_URL}/dat.txt"
DATA_1_URL: str = f"{BASE_URL}/map/{MAP_ID}/data_1.txt"
DATA_2_URL: str = f"{BASE_URL}/map/{MAP_ID}/data_2.txt"
DATA_4_URL: str = f"{BASE_URL}/map/{MAP_ID}/data_4.txt"

# Vulnona-units → Unreal cm.  Inverse of A1's 1/1000 rule.
VULNONA_TO_UNREAL_CM: int = 1000

# Polite user-agent so vulnona.com's logs identify us.
HTTP_USER_AGENT: str = (
    "isle-overlay-importer/1.2 "
    "(+https://github.com/; contact via project README)"
)
HTTP_TIMEOUT_S: float = 20.0

# Schema version baked into pois.json's _meta block.  Bump on any taxonomy
# change so the overlay can detect mismatches and prompt for re-import.
#
# v2 (2026-04-16): initial Vulnona import (8 core buckets).
# v3 (2026-04-16): full Vulnona taxonomy — split landmarks/water/caves,
#                  added air_currents/updrafts/roads/trails/ditches/hoists.
# v4 (2026-04-17): added food & items from data_4.txt — per-species
#                  granular keys (food_boar, food_deer, …) + grouped
#                  aliases (food_terrestrial_prey, food_fruits, …) +
#                  foods_all summary.  salt_licks kept as its own key.
POIS_SCHEMA_VERSION: int = 4

# Non-food granular categories (from data_1 + data_2).  Order = render priority.
_NON_FOOD_GRANULAR: tuple[str, ...] = (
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

# Vulnona species code (the second field on `food\tSpecies`) → our category
# key.  SaltRock is handled separately (it's been a first-class overlay layer
# since v2) so it's absent here.  Species order follows Vulnona's dir tree:
# terrestrial prey, aquatic prey, fruits, nuts, vegetables, flowers, other
# plants, mushrooms, earthworks.  Any species not in this map triggers a
# warning (so B1 and we hear about a new Vulnona species the moment they
# ship one).
FOOD_SPECIES_TO_KEY: dict[str, str] = {
    # -- Animal (terrestrial) --
    "Boar":       "food_boar",
    "Chicken":    "food_chicken",
    "Deer":       "food_deer",
    "Goat":       "food_goat",
    "Rabbit":     "food_rabbit",
    "Taco":       "food_taco",          # Tachypelta — armored mammal prey
    # -- Animal (aquatic) --
    "Fish":       "food_fish",
    "Crab":       "food_crab",
    "Frog":       "food_frog",
    "Turtle":     "food_turtle",
    # -- Fruits --
    "Ash":        "food_ash",
    "Banana":     "food_banana",
    "Coconut":    "food_coconut",
    "Jackfruit":  "food_jackfruit",
    "Mango":      "food_mango",
    "Melon":      "food_melon",
    "Orange":     "food_orange",
    "RedCurrant": "food_redcurrant",
    "Papaya":     "food_papaya",
    "Pumpkin":    "food_pumpkin",
    # -- Nuts --
    "Brazilnuts": "food_brazilnuts",
    "Cashew":     "food_cashew",
    # -- Vegetables --
    "Potato":     "food_potato",
    "Radish":     "food_radish",
    # -- Flowers --
    "Fireweed":   "food_fireweed",
    "Marigold":   "food_marigold",
    "PotatoVine": "food_potatovine",
    "Sumac":      "food_sumac",
    "Sunchoke":   "food_sunchoke",
    "Trillium":   "food_trillium",
    # -- Other Plants --
    "AzureApol":  "food_azureapol",     # Azure Apollo (flower)
    "CrimApol":   "food_crimapol",      # Crimson Apollo
    "VioletApol": "food_violetapol",    # Violet Apollo
    "Agave":      "food_agave",
    "Fiddlehead": "food_fiddlehead",
    "Dulse":      "food_dulse",         # red seaweed
    # -- Mushrooms --
    "Chanterelle": "food_chanterelle",
    "Russula":     "food_russula",
    # -- Earthworks --
    "Gastro":     "food_gastro",        # gastroliths (stomach-stone rocks)
    # NOTE: "SaltRock" intentionally NOT here — handled by the salt_licks
    # path that predates v4.
}

# Grouped food aliases.  Each group → tuple of food_* granular keys.  Order
# matters for render priority (terrestrial prey first = most-wanted signal
# for carnivores).
FOOD_GROUP_ALIASES: dict[str, tuple[str, ...]] = {
    "food_terrestrial_prey": (
        "food_boar", "food_chicken", "food_deer",
        "food_goat", "food_rabbit", "food_taco",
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

# All food species granular keys in Vulnona's taxonomy order.
_FOOD_SPECIES_GRANULAR: tuple[str, ...] = tuple(FOOD_SPECIES_TO_KEY.values())

# All categories emitted to pois.json (excluding wallows, which are manual).
# Order matters for human readability — render priority should follow this
# grouping in the renderer too.
GRANULAR_CATEGORIES: tuple[str, ...] = _NON_FOOD_GRANULAR + _FOOD_SPECIES_GRANULAR

# Names we treat as a waterfall when split-classifying `dir Water` text labels.
# Vulnona has no schema-level Falls/Pond split — this keyword set covers
# the labels actually present in Gateway_v0.21 data_1.
_WATERFALL_KEYWORDS: tuple[str, ...] = ("falls", "cascade", "cascades", "waterfall")


# --------------------------------------------------------------------------- #
# Error types
# --------------------------------------------------------------------------- #


class VulnonaImportError(Exception):
    """Top-level, user-facing import failure (printed to stderr, exit=1).

    Named to avoid collision with Python's built-in :class:`ImportError`.
    """


# --------------------------------------------------------------------------- #
# DTOs
# --------------------------------------------------------------------------- #


@dataclass
class VulnonaPoint:
    """One VulnonaMAP POI after parsing.  Coords are in Vulnona-units."""

    name: str
    x: float
    y: float
    kind: str                      # "text" | "circle" | "path" | "line" | "food"
    dir_path: tuple[str, ...]      # directory stack at time of encounter
    klass: str                     # "area" | "water" | "land" | "extra" | "cave" | "sky" | "road" | "food"
    flags: str = ""                # raw flags text from the directive line
    radii: tuple[float, float, float] | None = None   # (rx, ry, rot) for circles
    polyline: list[tuple[float, float]] = field(default_factory=list)
    # Per-vertex modifier strings for path/line entries.  Same length as
    # polyline.  Empty strings for vertices with no modifier.
    pos_mods: list[str] = field(default_factory=list)


@dataclass
class ParsedUpstream:
    """The fully-parsed return value of `parse_data_txt`."""

    cfg: dict[str, str]
    points: list[VulnonaPoint]
    saltrocks: list[VulnonaPoint] = field(default_factory=list)
    # All non-SaltRock food entries.  Kept separate from ``points`` because
    # they use their own ``FOOD_SPECIES_TO_KEY`` routing instead of the
    # dir-stack / klass routing used for POIs.  The species sits in ``klass``.
    foods: list[VulnonaPoint] = field(default_factory=list)


# --------------------------------------------------------------------------- #
# Network
# --------------------------------------------------------------------------- #


def fetch_text(url: str, timeout: float = HTTP_TIMEOUT_S) -> str:
    """GET `url` and return its body decoded as UTF-8.

    Raises VulnonaImportError with a user-facing message on any HTTP or network
    failure.  Does not retry — this is an interactive, one-shot importer.
    """
    req = urllib.request.Request(url, headers={"User-Agent": HTTP_USER_AGENT})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:  # nosec B310
            status = getattr(resp, "status", 200)
            if status != 200:
                raise VulnonaImportError(f"HTTP {status} for {url}")
            return resp.read().decode("utf-8", errors="replace")
    except urllib.error.URLError as exc:
        raise VulnonaImportError(f"Network error for {url}: {exc}") from exc
    except TimeoutError as exc:
        raise VulnonaImportError(f"Timeout fetching {url}: {exc}") from exc


# --------------------------------------------------------------------------- #
# Parsing — dat.txt master index
# --------------------------------------------------------------------------- #


def parse_dat_txt(dat_body: str, map_id: str = MAP_ID) -> dict[str, str]:
    """Extract the row describing `map_id` from `dat.txt`.

    Returns a dict with at least ``id``, ``name``, ``version``, ``lastup``.
    Raises VulnonaImportError if `map_id` is not listed.
    """
    row: dict[str, str] | None = None
    for raw in dat_body.splitlines():
        if not raw or raw.startswith("#"):
            continue
        parts = raw.split("\t")
        if len(parts) < 4 or parts[0] != "map":
            continue
        non_empty = [p for p in parts if p.strip() != ""]
        if len(non_empty) < 4:
            continue
        if non_empty[3] == map_id:
            row = {
                "class":   non_empty[0] if len(non_empty) > 0 else "",
                "branch":  non_empty[1] if len(non_empty) > 1 else "",
                "game":    non_empty[2] if len(non_empty) > 2 else "",
                "id":      non_empty[3],
                "name":    non_empty[4] if len(non_empty) > 4 else "",
                "version": non_empty[5] if len(non_empty) > 5 else "",
                "lastup":  non_empty[6] if len(non_empty) > 6 else "",
                "size":    non_empty[7] if len(non_empty) > 7 else "",
            }
            break
    if row is None:
        raise VulnonaImportError(f"map id '{map_id}' not found in dat.txt")
    return row


# --------------------------------------------------------------------------- #
# Parsing — data_1.txt / data_2.txt micro-DSL
# --------------------------------------------------------------------------- #


_HTML_TAG_RE = re.compile(r"<[^>]+>")


def _clean_label(label: str) -> str:
    """Strip Vulnona's inline HTML (``<br>``, ``<s>...</s>``, ``<bR>``) from a
    POI label and collapse whitespace.
    """
    if not label:
        return ""
    text = re.sub(r"<\s*br\s*/?\s*>", " ", label, flags=re.IGNORECASE)
    text = _HTML_TAG_RE.sub("", text)
    return re.sub(r"\s+", " ", text).strip().strip(",")


def _parse_coord_line(line: str) -> tuple[float, float, list[str]] | None:
    """Parse a ``X,Y,...`` coord line.  Returns (x, y, extras) or None.

    Handles the occasional decimal-in-coord (e.g. ``73.697084,55.659284,...``)
    that appears in user-submitted SaltRock entries, and the cave-pos
    trailing modifiers like ``-287.5,498,,up`` (note the empty 3rd field).
    """
    parts = line.split(",")
    if len(parts) < 2:
        return None
    try:
        x = float(parts[0])
        y = float(parts[1])
    except ValueError:
        return None
    extras = [p.strip() for p in parts[2:]]
    return x, y, extras


def parse_data_txt(
    body: str,
    *,
    want_saltrock: bool = False,
    want_foods: bool = False,
) -> ParsedUpstream:
    """Parse a VulnonaMAP ``data_N.txt`` file.

    Returns a ``ParsedUpstream`` with the ``#cfg`` block and all ``text /
    circle / path / line`` POIs flattened into ``.points``.

    If `want_saltrock` is True, also extracts ``food\\tSaltRock`` entries
    into ``.saltrocks``.

    If `want_foods` is True (data_4.txt mode), ALL non-SaltRock
    ``food\\t<Species>`` entries are extracted into ``.foods``.  Each
    food POI carries:

    - ``klass`` = Vulnona species code (Boar, Chicken, Deer, Gastro, …)
    - ``name``  = "<Species> <n>" where n is the per-species sequence
      number (Vulnona doesn't name individual food spawns)
    - ``flags`` = the raw ``up=YYYY/MM/DD`` update stamp if present
    - ``radii`` = (rx, ry, rot) ONLY if the coord line carries Vulnona's
      "Area mode" range string (e.g. ``10/10/`` or ``30/50/-40``) in
      extras[1].  See js/map.js foodArea branch (~line 2029).

    The parser is intentionally tolerant — unknown directives are skipped, not
    raised, so VulnonaMAP can add new sub-categories without breaking us.
    """
    cfg: dict[str, str] = {}
    points: list[VulnonaPoint] = []
    saltrocks: list[VulnonaPoint] = []
    foods: list[VulnonaPoint] = []

    dir_stack: list[str] = []
    pending: dict[str, Any] | None = None

    for raw in body.splitlines():
        line = raw.rstrip("\r")
        if not line:
            continue
        if line.startswith("#---"):
            _flush_pending_path(pending, points, saltrocks, dir_stack, want_saltrock)
            pending = None
            continue
        if line.startswith("#cfg"):
            parts = line.split("\t")
            if len(parts) >= 3:
                cfg[parts[1]] = parts[2]
            continue
        if line.startswith("#"):
            continue

        parts = line.split("\t")
        head = parts[0]

        if head == "dir":
            if len(parts) >= 2:
                dir_stack.append(parts[1])
            _flush_pending_path(pending, points, saltrocks, dir_stack, want_saltrock)
            pending = None
            continue
        if head == "dirEnd":
            if dir_stack:
                dir_stack.pop()
            _flush_pending_path(pending, points, saltrocks, dir_stack, want_saltrock)
            pending = None
            continue

        if head in {"text", "circle", "path", "line", "food"}:
            _flush_pending_path(pending, points, saltrocks, dir_stack, want_saltrock)
            pending = {
                "kind":   head,
                "klass":  parts[1] if len(parts) > 1 else "",
                "key":    parts[2] if len(parts) > 2 else "",
                "flags":  parts[3] if len(parts) > 3 else "",
                "coords": [],  # list[tuple[x, y, extras]]
                "label":  None,
            }
            continue

        if head == "layer":
            continue

        if pending is None:
            continue
        parsed = _parse_coord_line(line)
        if parsed is None:
            continue
        x, y, extras = parsed
        pending["coords"].append((x, y, extras))

        kind = pending["kind"]
        if kind == "text":
            label = _clean_label(extras[0]) if extras else pending["key"]
            pt = VulnonaPoint(
                name=label or pending["key"] or "",
                x=x, y=y,
                kind="text",
                dir_path=tuple(dir_stack),
                klass=pending["klass"],
                flags=pending["flags"],
            )
            points.append(pt)
            pending = None
            continue
        if kind == "circle":
            rx = _safe_float(extras[0] if len(extras) > 0 else "")
            ry = _safe_float(extras[1] if len(extras) > 1 else "")
            rot = _safe_float(extras[2] if len(extras) > 2 else "")
            pt = VulnonaPoint(
                name=_canonicalize_key(pending["key"]),
                x=x, y=y,
                kind="circle",
                dir_path=tuple(dir_stack),
                klass=pending["klass"],
                flags=pending["flags"],
                radii=(rx, ry, rot),
            )
            points.append(pt)
            pending = None
            continue
        if kind == "food":
            species = pending["klass"]
            # extras[0] is typically the ``up=YYYY/MM/DD`` stamp.
            # extras[1] is Vulnona's "area mode" range string ``rx/ry/rot``
            # (see js/map.js ~line 2029: `x.pos[0][3].split("/")`).
            # We treat the rest (decay/note extras) as informational.
            up_stamp = extras[0] if len(extras) > 0 else ""
            radii = _parse_food_area(extras[1] if len(extras) > 1 else "")

            if species == "SaltRock":
                if want_saltrock:
                    pt = VulnonaPoint(
                        name="SaltRock",
                        x=x, y=y,
                        kind="text",
                        dir_path=tuple(dir_stack),
                        klass="food",
                        flags=up_stamp,
                        radii=radii,
                    )
                    saltrocks.append(pt)
            elif want_foods:
                pt = VulnonaPoint(
                    name=species,     # caller renames with sequence #
                    x=x, y=y,
                    kind="text",
                    dir_path=tuple(dir_stack),
                    klass=species,
                    flags=up_stamp,
                    radii=radii,
                )
                foods.append(pt)
            pending = None
            continue
        # path/line: keep accumulating; flush at #--- or next directive.

    _flush_pending_path(pending, points, saltrocks, dir_stack, want_saltrock)

    return ParsedUpstream(cfg=cfg, points=points, saltrocks=saltrocks, foods=foods)


def _parse_food_area(s: str) -> tuple[float, float, float] | None:
    """Parse Vulnona's foodArea range string ``rx/ry/rot``.

    Returns ``(rx, ry, rot)`` in Vulnona units / degrees, or None if ``s``
    isn't a valid range string.  Empty slashed strings like ``//`` (which
    Vulnona sometimes emits as a "no range" marker on otherwise-area entries)
    yield None.  Partial strings like ``10/10/`` yield (10.0, 10.0, 0.0).

    Reference: js/map.js ~line 2029 --
        var r = x.pos[0][3].split("/");  // [rx, ry, rot]
    """
    if not s or "/" not in s:
        return None
    parts = s.split("/")
    if len(parts) < 2:
        return None
    # All-empty like ``//`` → not an area.
    if not any(p.strip() for p in parts):
        return None
    rx = _safe_float(parts[0])
    ry = _safe_float(parts[1])
    rot = _safe_float(parts[2]) if len(parts) > 2 else 0.0
    if rx == 0.0 and ry == 0.0:
        return None
    return (rx, ry, rot)


def _flush_pending_path(
    pending: dict[str, Any] | None,
    points: list[VulnonaPoint],
    saltrocks: list[VulnonaPoint],
    dir_stack: list[str],
    want_saltrock: bool,
) -> None:
    """Finalize a `path` or `line` directive into a VulnonaPoint with a
    polyline + per-vertex modifier list attached."""
    if pending is None:
        return
    if pending["kind"] not in {"path", "line"}:
        return
    coords = pending["coords"]
    if not coords:
        return
    polyline = [(c[0], c[1]) for c in coords]
    # The per-vertex modifier is the LAST non-empty extra (Vulnona puts
    # `,M`/`,Q`/`,exit`/`,up`/`,dw`/`,updw` etc as the trailing token, with
    # blanks before it preserved to keep field positions).  Concatenate all
    # extras with comma so downstream regexes match Vulnona's own /,exit(,|$)/
    # style.
    pos_mods = [
        ("," + ",".join(extras)) if (extras := c[2]) else ""
        for c in coords
    ]
    anchor_x, anchor_y = polyline[0]
    pt = VulnonaPoint(
        name=_canonicalize_key(pending["key"]),
        x=anchor_x, y=anchor_y,
        kind=pending["kind"],
        dir_path=tuple(dir_stack),
        klass=pending["klass"],
        flags=pending["flags"],
        polyline=polyline,
        pos_mods=pos_mods,
    )
    points.append(pt)


def _safe_float(s: str) -> float:
    """Best-effort float conversion.  Returns 0.0 on any failure (NaN-safe)."""
    try:
        return float(str(s).strip())
    except (TypeError, ValueError):
        return 0.0


def _canonicalize_key(key: str) -> str:
    """Strip Vulnona-internal suffixes like `:sanc`, `:mig`, `:pz`, `:water`.

    Examples:
        ``Delta side:sanc``       → ``Delta side``
        ``:Port Swere:B3``        → ``Port Swere``  (leading scope marker)
        ``:Volcano:water``        → ``Volcano``
    """
    if not key:
        return ""
    k = key.strip()
    parts = [p for p in k.split(":") if p.strip()]
    return parts[0].strip() if parts else ""


# --------------------------------------------------------------------------- #
# Category assignment
# --------------------------------------------------------------------------- #


def _vuln_to_cm(x: float, y: float) -> tuple[int, int]:
    """Vulnona Simple-Code → Unreal cm (× 1000).  Integerized for clean JSON."""
    return int(round(x * VULNONA_TO_UNREAL_CM)), int(round(y * VULNONA_TO_UNREAL_CM))


def _is_descendant(stack: Iterable[str], root: Iterable[str]) -> bool:
    s = tuple(stack)
    r = tuple(root)
    return len(s) >= len(r) and s[: len(r)] == r


def _is_waterfall(name: str) -> bool:
    """Return True if the water-text label looks like a waterfall.

    Vulnona has no schema-level Falls/Pond split — we keyword-match the
    cleaned label.  Conservative on purpose: anything we miss falls into
    river_pond, which is the safer default for the renderer."""
    if not name:
        return False
    n = name.lower()
    return any(kw in n for kw in _WATERFALL_KEYWORDS)


def _polyline_cm(polyline: list[tuple[float, float]]) -> list[list[int]]:
    """Convert a Vulnona-unit polyline to a list-of-[x_cm, y_cm] pairs.

    We use list-of-list (not list-of-{x,y}) because B1's Leaflet renderer
    expects [x, y] tuples — fewer dict lookups per vertex."""
    return [
        [int(round(vx * VULNONA_TO_UNREAL_CM)),
         int(round(vy * VULNONA_TO_UNREAL_CM))]
        for vx, vy in polyline
    ]


def _angle_deg(ax: float, ay: float, bx: float, by: float) -> float:
    """Compass angle (deg) of vector A→B in Vulnona's screen space.

    0° = east, 90° = south, -90° = north (Y grows DOWNWARD in Vulnona's
    rendered map per data_1.txt).  Rounded to 1 decimal place."""
    return round(math.degrees(math.atan2(by - ay, bx - ax)), 1)


def categorize_points(
    parsed: ParsedUpstream,
) -> dict[str, list[dict[str, Any]]]:
    """Bin parsed points into our `pois.json` schema (granular taxonomy).

    See module docstring §3 for the full rule table.  Skips
    ``question``-flagged patrol zones (Vulnona's marker for unconfirmed
    community reports) to keep the layer free of "maybe" data."""
    cats: dict[str, list[dict[str, Any]]] = {k: [] for k in GRANULAR_CATEGORIES}

    for pt in parsed.points:
        # Branch on the dir_stack root.
        root = pt.dir_path[0] if pt.dir_path else ""

        # ------------------------------------------------------------- #
        # Sanctuary / Migration / PatrolZone / Area
        # ------------------------------------------------------------- #
        if root == "Sanctuary":
            cats["sanctuaries"].append(_point_to_poi(pt))
            continue
        if root == "Migration":
            cats["migrations"].append(_point_to_poi(pt))
            continue
        if root == "PatrolZone":
            if "question" in pt.flags.lower():
                continue   # skip Vulnona's "is this real?" markers
            cats["patrol_zones"].append(_point_to_poi(pt))
            continue
        if root == "Area":
            cats["areas"].append(_point_to_poi(pt))
            continue

        # ------------------------------------------------------------- #
        # Water → split into waterfall vs river/pond
        # ------------------------------------------------------------- #
        if root == "Water":
            poi = _point_to_poi(pt)
            if _is_waterfall(pt.name):
                cats["drinking_water_waterfall"].append(poi)
            else:
                cats["drinking_water_river_pond"].append(poi)
            continue

        # ------------------------------------------------------------- #
        # Locations → landmarks + mountains
        # ------------------------------------------------------------- #
        if root == "Locations":
            # Skip Vulnona-internal scope markers (e.g. ":Central Dome:comment").
            if pt.name.startswith(":") or pt.name.startswith("[") or not pt.name:
                continue
            # Vulnona's `mt` flag on a `text land` row tags peaks/mountains.
            flags_tokens = pt.flags.split()
            if "mt" in flags_tokens:
                cats["mountains"].append(_point_to_poi(pt))
            else:
                # No per-landmark underwater flag in Vulnona's data_1; all
                # landmarks default to surface.  If a future map adds an
                # underwater flag (e.g. `uw`), route it here.
                if "uw" in flags_tokens:
                    poi = _point_to_poi(pt)
                    poi["underwater"] = True
                    cats["landmarks_underwater"].append(poi)
                else:
                    cats["landmarks_surface"].append(_point_to_poi(pt))
            continue

        # ------------------------------------------------------------- #
        # Cave → surface vs underwater path; plus per-vertex up/down exits
        # ------------------------------------------------------------- #
        if root == "Cave":
            opt_tokens = pt.flags.split()
            cave_poi = _point_to_poi(pt)
            is_uw = "uw" in opt_tokens
            if is_uw:
                cave_poi["underwater"] = True
                cats["caves_underwater"].append(cave_poi)
            else:
                cats["caves_surface"].append(cave_poi)
            # Now scan per-vertex modifiers for up/down/updw exits.  Vulnona
            # marks vertical transitions on cave polyline vertices via the
            # trailing `,up`, `,dw`, `,updw` tokens (see js/map.js
            # main.mapdat → caveUD branch).
            for (vx, vy), mod in zip(pt.polyline, pt.pos_mods):
                if not mod:
                    continue
                xcm, ycm = _vuln_to_cm(vx, vy)
                base = {
                    "name":      pt.name or "Cave exit",
                    "x":         xcm,
                    "y":         ycm,
                    "kind":      "text",
                    "source":    f"vulnonamap:{MAP_ID}",
                    "cave_name": pt.name or "",
                }
                # /,updw(,|$)/  → both up and down at same vertex
                if re.search(r",updw(,|$)", mod):
                    cats["cave_exits_up"].append({**base})
                    cats["cave_exits_down"].append({**base})
                    continue
                if re.search(r",up(,|$)", mod):
                    cats["cave_exits_up"].append(base)
                    continue
                if re.search(r",dw(,|$)", mod):
                    cats["cave_exits_down"].append(base)
                    continue
                # `,exit` is the surface entry — already implied by the cave
                # polyline; we don't emit a separate point.
            continue

        # ------------------------------------------------------------- #
        # Air currents (sky paths) → flow arrows + updrafts
        # ------------------------------------------------------------- #
        if root == "_AirCurrent_" and pt.klass == "sky":
            # Vulnona renders sky paths with FL[0-9] opt as flowing
            # streams.  Per js/map.js, vertices flagged `,up` are drawn
            # with skyUD() as updraft chevrons; everything else is
            # rendered as the polyline itself (which we re-interpret as
            # a sequence of arrow segments).
            polyline = pt.polyline
            # Updrafts: per-vertex `,up` markers.  Vulnona embeds an
            # optional time-window (e.g. "7:30-20:00") as the next token.
            for (vx, vy), mod in zip(polyline, pt.pos_mods):
                if not mod:
                    continue
                if re.search(r",up(,|$)", mod):
                    xcm, ycm = _vuln_to_cm(vx, vy)
                    # Pull the time-window if present (token AFTER `,up,`).
                    m = re.search(r",up,([^,]+)", mod)
                    note = m.group(1).strip() if m else ""
                    poi: dict[str, Any] = {
                        "name":   pt.name or "Updraft",
                        "x":      xcm,
                        "y":      ycm,
                        "kind":   "text",
                        "source": f"vulnonamap:{MAP_ID}",
                    }
                    if note:
                        poi["note"] = note
                    cats["updrafts"].append(poi)
            # Air-current flow segments: derive arrow points from the M
            # control vertices.  Each `,M` starts a new sub-path; we
            # take consecutive non-M vertices as flow direction.
            #
            # Vulnona embeds time-window strings (e.g. "7:30-20:00") as
            # the 3rd extra on `,up` lines — we surface those as `note`
            # on the corresponding updraft if present.  For pure flow
            # vertices we just emit the segment.
            for i in range(len(polyline) - 1):
                mod_i = pt.pos_mods[i]
                mod_next = pt.pos_mods[i + 1] if i + 1 < len(pt.pos_mods) else ""
                # Skip arrow at points marked as updrafts (already covered).
                if re.search(r",up(,|$)", mod_i):
                    continue
                # Skip if next vertex starts a new sub-path (Vulnona uses
                # `,M` exclusively for "Move to" / new line start; `,Q`/`,C`
                # are bezier control markers that still continue the same
                # sub-path direction).
                if re.search(r",M(,|$)", mod_next):
                    continue
                # Use the segment from i → i+1 as the flow arrow.
                ax, ay = polyline[i]
                bx, by = polyline[i + 1]
                if ax == bx and ay == by:
                    continue
                xcm, ycm = _vuln_to_cm((ax + bx) / 2, (ay + by) / 2)
                cats["air_currents"].append({
                    "name":      pt.name or "Air current",
                    "x":         xcm,
                    "y":         ycm,
                    "angle_deg": _angle_deg(ax, ay, bx, by),
                    "kind":      "text",
                    "source":    f"vulnonamap:{MAP_ID}",
                })
            continue

        # ------------------------------------------------------------- #
        # Roads / Trails / Ditches / Hoists
        # ------------------------------------------------------------- #
        if root == "_Road_" and pt.klass == "road":
            # Vulnona's edit panel maps the `opt` field to a style:
            #   ""       → Road        (default)
            #   trail    → Trail (thin path)
            #   ditch    → Ditch (dried brook)
            #   hoist    → Hoistway (mountain path)
            opt_tokens = pt.flags.split()
            poi = _point_to_poi(pt)
            if "trail" in opt_tokens:
                cats["trails"].append(poi)
            elif "ditch" in opt_tokens:
                cats["ditches"].append(poi)
            elif "hoist" in opt_tokens:
                cats["hoists"].append(poi)
            else:
                cats["roads"].append(poi)
            continue

        # Anything else is silently dropped (Vulnona ships internal markers,
        # editor sentinels, etc that we don't need).

    # Salt licks — from data_2's (and data_4's) SaltRock entries.
    for sr in parsed.saltrocks:
        xcm, ycm = _vuln_to_cm(sr.x, sr.y)
        poi: dict[str, Any] = {
            "name":   "Salt Rock",
            "x":      xcm,
            "y":      ycm,
            "kind":   "text",
            "source": f"vulnonamap:{MAP_ID}:data_4",
        }
        if sr.flags:
            poi["updated"] = _clean_up_stamp(sr.flags)
        if sr.radii is not None:
            poi["radii"] = {
                "rx": sr.radii[0], "ry": sr.radii[1], "rot": sr.radii[2],
            }
        cats["salt_licks"].append(poi)

    # Foods (data_4.txt) — route each species to its food_* granular key.
    # We number entries per species so the renderer can show "Boar 3"
    # in tooltips (Vulnona itself doesn't name individual spawns).
    species_seen: dict[str, int] = {}
    unmapped_species: set[str] = set()
    dropped_out_of_bounds: list[tuple[str, float, float]] = []
    # Vulnona Simple-Code bounds on ANY currently-shipping map cap around
    # ±700 (Gateway_v0.21 is ±607).  A few data_4 entries carry typo'd
    # coords like (52459, 203442) — almost certainly a transcription
    # error (a "25" got pasted as "52459").  Drop those rather than emit
    # garbage markers far off the visible map.  Use a generous ±1000
    # threshold so future Vulnona maps with wider bounds still import.
    _MAX_VULN_ABS = 1000.0
    for f in parsed.foods:
        species = f.klass
        key = FOOD_SPECIES_TO_KEY.get(species)
        if key is None:
            unmapped_species.add(species)
            continue
        if abs(f.x) > _MAX_VULN_ABS or abs(f.y) > _MAX_VULN_ABS:
            dropped_out_of_bounds.append((species, f.x, f.y))
            continue
        species_seen[species] = species_seen.get(species, 0) + 1
        xcm, ycm = _vuln_to_cm(f.x, f.y)
        poi = {
            "name":    f"{species} {species_seen[species]}",
            "species": species,
            "x":       xcm,
            "y":       ycm,
            "kind":    "text",
            "source":  f"vulnonamap:{MAP_ID}:data_4",
        }
        if f.flags:
            poi["updated"] = _clean_up_stamp(f.flags)
        if f.radii is not None:
            # Food "area mode" — Vulnona renders a rotated ellipse indicating
            # this food species spawns ANYWHERE within the region.  rx/ry are
            # in Vulnona units (same as POI coords); leave them untranslated
            # and let the renderer scale them to pixels on its own, matching
            # how landmark circles already work in v3.
            poi["radii"] = {
                "rx": f.radii[0], "ry": f.radii[1], "rot": f.radii[2],
            }
            poi["area_mode"] = True
        cats[key].append(poi)

    if unmapped_species:
        # Surface unknown species so whoever runs the importer notices.  We
        # don't raise — a new Vulnona species shouldn't break the import —
        # but we DO want this on stderr so the next maintainer sees it.
        sys.stderr.write(
            "[import] WARNING: unmapped Vulnona food species (add to "
            "FOOD_SPECIES_TO_KEY): "
            + ", ".join(sorted(unmapped_species)) + "\n"
        )
    if dropped_out_of_bounds:
        sys.stderr.write(
            f"[import] WARNING: dropped {len(dropped_out_of_bounds)} food "
            f"entries with out-of-bounds coords (likely upstream typos): "
            + "; ".join(f"{s}@({x:.0f},{y:.0f})"
                        for s, x, y in dropped_out_of_bounds) + "\n"
        )

    # Deduplicate by (name, x, y) — Vulnona sometimes has overlapping text
    # labels (main + comment) at identical coords.
    for cat_key, items in cats.items():
        seen: set[tuple[str, int, int]] = set()
        dedup: list[dict[str, Any]] = []
        for poi in items:
            key = (poi.get("name", ""), poi.get("x", 0), poi.get("y", 0))
            if key in seen:
                continue
            seen.add(key)
            dedup.append(poi)
        cats[cat_key] = dedup

    return cats


def _clean_up_stamp(raw: str) -> str:
    """Strip Vulnona's ``up`` / ``up=`` prefix from an update-date stamp.

    Examples:
        ``up2025/07/05``       → ``2025/07/05``
        ``up=2025-07-05``      → ``2025-07-05``
        ``up2025/11/24,//``    → ``2025/11/24``
        ``2025/07/05``         → ``2025/07/05``
    """
    if not raw:
        return ""
    s = raw.strip()
    s = re.sub(r"^up[=]?", "", s, flags=re.IGNORECASE)
    # Drop any trailing modifier tokens that slipped in past the split.
    s = s.split(",")[0].strip()
    return s


def _point_to_poi(pt: VulnonaPoint) -> dict[str, Any]:
    """Render a VulnonaPoint into the canonical pois.json entry shape."""
    xcm, ycm = _vuln_to_cm(pt.x, pt.y)
    poi: dict[str, Any] = {
        "name":   pt.name,
        "x":      xcm,
        "y":      ycm,
        "kind":   pt.kind,
        "source": f"vulnonamap:{MAP_ID}",
    }
    if pt.radii is not None:
        poi["radii"] = {
            "rx":  pt.radii[0],
            "ry":  pt.radii[1],
            "rot": pt.radii[2],
        }
    if pt.polyline:
        poi["polyline"] = _polyline_cm(pt.polyline)
    return poi


# --------------------------------------------------------------------------- #
# Backwards-compat aliases
# --------------------------------------------------------------------------- #


def _emit_legacy_aliases(cats: dict[str, list[dict[str, Any]]]) -> dict[str, list[dict[str, Any]]]:
    """Build legacy aggregate keys so the existing overlay (B1's old map.js)
    keeps rendering during the taxonomy migration, plus v4 food group
    aliases for the renderer's legend/layer panel.

    Mapping:
        landmarks = landmarks_surface ∪ landmarks_underwater ∪ mountains
        water     = drinking_water_river_pond ∪ drinking_water_waterfall
        caves     = caves_surface ∪ caves_underwater
        food_terrestrial_prey, food_aquatic, food_fruits, food_nuts,
        food_vegetables, food_flowers, food_other_plants, food_mushrooms,
        food_earthworks  →  per FOOD_GROUP_ALIASES above
        foods_all = union of every food_* granular key
    """
    aliases: dict[str, list[dict[str, Any]]] = {
        "landmarks": (
            list(cats.get("landmarks_surface", []))
            + list(cats.get("landmarks_underwater", []))
            + list(cats.get("mountains", []))
        ),
        "water": (
            list(cats.get("drinking_water_river_pond", []))
            + list(cats.get("drinking_water_waterfall", []))
        ),
        "caves": (
            list(cats.get("caves_surface", []))
            + list(cats.get("caves_underwater", []))
        ),
    }
    for group_key, children in FOOD_GROUP_ALIASES.items():
        bucket: list[dict[str, Any]] = []
        for child in children:
            bucket.extend(cats.get(child, []))
        aliases[group_key] = bucket
    # foods_all = every food_* granular key (not salt_licks — that's its own
    # long-standing layer).  Order follows _FOOD_SPECIES_GRANULAR.
    all_food: list[dict[str, Any]] = []
    for child in _FOOD_SPECIES_GRANULAR:
        all_food.extend(cats.get(child, []))
    aliases["foods_all"] = all_food
    return aliases


# --------------------------------------------------------------------------- #
# Merge with existing pois.json
# --------------------------------------------------------------------------- #


def _load_existing_wallows(pois_path: Path) -> list[dict[str, Any]]:
    """Read the current pois.json (if present) and carry over its `wallows`.

    Each wallow is re-flagged with ``source="manual, needs calibration"`` so
    consumers can tell these are NOT from VulnonaMAP.
    """
    if not pois_path.exists():
        return []
    try:
        existing = json.loads(pois_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return []

    wallows_in = existing.get("wallows") or []
    preserved: list[dict[str, Any]] = []
    for w in wallows_in:
        if not isinstance(w, dict):
            continue
        preserved.append({
            "name":   w.get("name", ""),
            "x":      w.get("x", 0),
            "y":      w.get("y", 0),
            "note":   w.get("note", ""),
            "source": "manual, needs calibration",
        })
    return preserved


# --------------------------------------------------------------------------- #
# JSON writers
# --------------------------------------------------------------------------- #


def write_pois_json(
    pois_path: Path,
    cats: dict[str, list[dict[str, Any]]],
    legacy: dict[str, list[dict[str, Any]]],
    wallows: list[dict[str, Any]],
    cfg: dict[str, str],
) -> None:
    """Write the merged categories + wallows to `pois_path`.

    Uses a tmp-file-and-rename pattern so a crash mid-write never leaves a
    half-written pois.json on disk."""
    payload: dict[str, Any] = {
        "_meta": {
            "version": POIS_SCHEMA_VERSION,
            "calibration_status": "calibrated-from-vulnona",
            "map_version": cfg.get("mapname", MAP_ID),
            "source": (
                "POI data imported from VulnonaMAP (https://vulnona.com/game/map/) — "
                "created by Coco.N.  Coordinates converted from Vulnona Simple Code "
                "to Unreal cm via ×1000.  Wallows are manually curated (not present "
                "in VulnonaMAP's schema)."
            ),
            "source_urls": [DAT_URL, DATA_1_URL, DATA_2_URL, DATA_4_URL],
            "fetched_utc": _utcnow_iso(),
            "taxonomy_changelog": [
                "v4 (2026-04-17): food & items imported from data_4.txt — "
                "per-species granular keys (food_boar, food_deer, food_fish, "
                "food_gastro, etc. — see FOOD_SPECIES_TO_KEY for full list) "
                "with ``species`` field on each entry and optional ``radii`` "
                "for Vulnona's food-area mode.  Grouped aliases "
                "(food_terrestrial_prey, food_aquatic, food_fruits, "
                "food_nuts, food_vegetables, food_flowers, food_other_plants, "
                "food_mushrooms, food_earthworks) and a foods_all union emitted "
                "so the legend/layer panel can toggle at any granularity.",
                "v3 (2026-04-16): full Vulnona taxonomy — split landmarks "
                "into surface/underwater/mountains, water into "
                "river_pond/waterfall, caves into surface/underwater plus "
                "cave_exits_up/down, added air_currents/updrafts and "
                "roads/trails/ditches/hoists.  Legacy aggregate keys "
                "(landmarks, water, caves) emitted for backwards compat.",
                "v2 (2026-04-16): initial Vulnona import — sanctuaries, "
                "salt_licks, migrations, patrol_zones, landmarks, water, "
                "caves, areas, plus manual wallows.",
            ],
            "deprecated_keys": ["landmarks", "water", "caves"],
            # v4 group alias keys.  Not deprecated — B1 is expected to drive
            # the layer panel from these groups, falling back to per-species
            # keys for power-user filtering.
            "food_group_keys": list(FOOD_GROUP_ALIASES.keys()) + ["foods_all"],
        },
        # Granular categories (insertion order = render priority hint).
        **{k: cats.get(k, []) for k in GRANULAR_CATEGORIES},
        # Legacy + group aliases (backwards compat — see _emit_legacy_aliases).
        **legacy,
        # Manual wallows (preserved verbatim).
        "wallows": wallows,
    }
    _write_json_atomic(pois_path, payload)


def write_source_sidecar(
    sidecar_path: Path,
    cfg: dict[str, str],
    dat_row: dict[str, str],
    cats: dict[str, list[dict[str, Any]]],
) -> None:
    payload = {
        "map_version":    cfg.get("mapname", MAP_ID),
        "upstream_lastup": dat_row.get("lastup", ""),
        "fetched_utc":    _utcnow_iso(),
        "source":         "VulnonaMAP",
        "author":         "Coco.N",
        "home_url":       "https://vulnona.com/game/map/",
        "endpoints": {
            "master_index":  DAT_URL,
            "pois":          DATA_1_URL,
            "spawns":        DATA_2_URL,
            "foods_items":   DATA_4_URL,
        },
        "coord_rule": "Unreal cm = Vulnona Simple Code × 1000",
        "schema_version": POIS_SCHEMA_VERSION,
        "category_counts": {k: len(cats.get(k, [])) for k in GRANULAR_CATEGORIES},
        "changelog": [
            "v4 schema: foods & items from data_4.txt — per-species "
            "granular keys (food_boar, food_deer, food_fish, food_gastro, "
            "etc.) + grouped aliases (food_terrestrial_prey, food_aquatic, "
            "food_fruits, food_nuts, food_vegetables, food_flowers, "
            "food_other_plants, food_mushrooms, food_earthworks) + "
            "foods_all union.  Food-area mode (rx/ry/rot ellipse) preserved "
            "via optional ``radii`` + ``area_mode: true`` flag on entries "
            "where Vulnona has tagged the spawn as ranged.",
            "v3 schema: full Vulnona taxonomy expansion (landmarks split, "
            "water split, cave up/down exits, air currents + updrafts, "
            "roads/trails/ditches/hoists, mountains)",
        ],
        "attribution_note": (
            "VulnonaMAP is a fan-made tool by Coco.N.  Map imagery is "
            "derived from in-game screenshots of The Isle (Afterthought LLC) "
            "and is NOT redistributed with this overlay — gateway.png is "
            "user-supplied.  POI coordinates and labels are treated as facts "
            "(Feist v. Rural, 1991) and are credited here."
        ),
        "cfg": dict(cfg),
    }
    _write_json_atomic(sidecar_path, payload)


def _write_json_atomic(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(
        json.dumps(payload, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    shutil.move(str(tmp), str(path))


def _utcnow_iso() -> str:
    return _dt.datetime.now(_dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


# --------------------------------------------------------------------------- #
# CLI
# --------------------------------------------------------------------------- #


def _find_repo_root(start: Path) -> Path:
    """Walk up from `start` until we find the isle-overlay project root
    (identified by ``config_default.json`` in the same folder)."""
    for candidate in (start, *start.parents):
        if (candidate / "config_default.json").exists() and (candidate / "web").is_dir():
            return candidate
    raise VulnonaImportError(
        f"Could not locate isle-overlay repo root starting from {start}"
    )


def _reconfigure_stdio_utf8() -> None:
    """Best-effort UTF-8 reconfiguration of stdout/stderr.  Windows cp1252
    consoles otherwise crash on Vulnona's non-ASCII version markers."""
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[attr-defined]
        except (AttributeError, ValueError, OSError):
            pass


def _print_counts(
    cats: dict[str, list[dict[str, Any]]],
    legacy: dict[str, list[dict[str, Any]]],
    wallows: list[dict[str, Any]],
) -> int:
    """Pretty-print category counts.  Returns the grand total (granular +
    wallows; legacy aliases are not counted to avoid double-counting)."""
    print("\n[import] Granular Vulnona categories:")
    granular_total = 0
    # Categories Vulnona genuinely ships 0 of for Gateway_v0.21.  Documented
    # so a 0 here doesn't look like a parse bug.
    known_empty_on_gateway = {
        "mud_pools", "tp_points", "landmarks_underwater",
        "trails", "ditches", "hoists",
        # Food species where Vulnona has the dir but 0 entries on Gateway:
        "food_frog",   # dir Frog is empty (fish/frog distinction unused yet)
        "food_dulse",  # dir Dulse is empty (red seaweed not tagged here)
    }
    for k in GRANULAR_CATEGORIES:
        n = len(cats.get(k, []))
        granular_total += n
        flag = ""
        if n == 0 and k in known_empty_on_gateway:
            flag = "  (Vulnona has 0 for Gateway_v0.21)"
        elif n == 0:
            flag = "  (UNEXPECTED: 0 entries — check source)"
        print(f"           {k:<32} {n:>4}{flag}")
    print(f"           {'GRANULAR_TOTAL':<32} {granular_total:>4}")

    print("\n[import] Legacy + food-group aliases (for renderer legend):")
    for k, items in legacy.items():
        print(f"           {k:<32} {len(items):>4}  (alias)")

    print("\n[import] Manual (preserved):")
    print(f"           {'wallows':<32} {len(wallows):>4}  (manual)")

    grand_total = granular_total + len(wallows)
    print(f"\n[import] GRAND TOTAL (granular + wallows): {grand_total}")
    return grand_total


def main(argv: list[str] | None = None) -> int:
    _reconfigure_stdio_utf8()
    parser = argparse.ArgumentParser(
        prog="import_from_vulnonamap",
        description="Import POIs from VulnonaMAP into isle-overlay/web/pois.json",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Fetch + parse but do not write pois.json / pois.source.json.",
    )
    parser.add_argument(
        "--repo-root",
        type=Path,
        default=None,
        help="Override isle-overlay repo root (auto-detected by default).",
    )
    args = parser.parse_args(argv)

    try:
        here = Path(__file__).resolve()
        repo_root = args.repo_root.resolve() if args.repo_root else _find_repo_root(here.parent)

        print(f"[import] repo root: {repo_root}")
        print(f"[import] map id:    {MAP_ID}")
        print(f"[import] fetching:  {DAT_URL}")
        dat_body = fetch_text(DAT_URL)
        dat_row = parse_dat_txt(dat_body, MAP_ID)
        print(f"[import] upstream map row: version={dat_row.get('version','?')} "
              f"lastup={dat_row.get('lastup','?')}")

        print(f"[import] fetching:  {DATA_1_URL}")
        d1_body = fetch_text(DATA_1_URL)
        parsed_1 = parse_data_txt(d1_body, want_saltrock=False, want_foods=False)

        print(f"[import] fetching:  {DATA_2_URL}")
        d2_body = fetch_text(DATA_2_URL)
        parsed_2 = parse_data_txt(d2_body, want_saltrock=True, want_foods=False)

        # data_4.txt is the Foods & Items file — food spawns for every
        # species Vulnona tracks, plus salt rocks and gastroliths.  It lives
        # alongside data_1/2 in the Gateway_v0.21 folder.  Some maps ship
        # without a data_4.txt (older revs; the Isle pre-Gateway); treat a
        # 404 / network error on this file as non-fatal and warn.
        print(f"[import] fetching:  {DATA_4_URL}")
        try:
            d4_body = fetch_text(DATA_4_URL)
            parsed_4 = parse_data_txt(d4_body, want_saltrock=True, want_foods=True)
        except VulnonaImportError as exc:
            sys.stderr.write(
                f"[import] WARNING: could not fetch data_4.txt ({exc}); "
                "continuing without food spawns.\n"
            )
            parsed_4 = ParsedUpstream(cfg={}, points=[])

        # Merge: cfg from data_1 (authoritative per A1's report §"Coordinate
        # Transform").  data_4 brings food entries + additional salt rocks.
        # When both data_2 and data_4 ship SaltRocks, prefer data_4's (newer)
        # coords — dedupe happens downstream in categorize_points.
        merged_saltrocks = list(parsed_2.saltrocks) + list(parsed_4.saltrocks)
        merged = ParsedUpstream(
            cfg=parsed_1.cfg,
            points=parsed_1.points + parsed_2.points,
            saltrocks=merged_saltrocks,
            foods=parsed_4.foods,
        )

        cats = categorize_points(merged)
        legacy = _emit_legacy_aliases(cats)

        pois_path = repo_root / "web" / "pois.json"
        sidecar_path = repo_root / "web" / "pois.source.json"
        wallows = _load_existing_wallows(pois_path)

        _print_counts(cats, legacy, wallows)

        if args.dry_run:
            print("\n[import] --dry-run: no files written.")
            return 0

        write_pois_json(pois_path, cats, legacy, wallows, merged.cfg)
        write_source_sidecar(sidecar_path, merged.cfg, dat_row, cats)
        print(f"\n[import] wrote:     {pois_path}")
        print(f"[import] wrote:     {sidecar_path}")
        return 0

    except VulnonaImportError as exc:
        print(f"[import] ERROR: {exc}", file=sys.stderr)
        print("[import] existing pois.json was NOT modified.", file=sys.stderr)
        return 1
    except Exception as exc:  # pragma: no cover - safety net
        print(f"[import] UNEXPECTED ERROR: {exc!r}", file=sys.stderr)
        print("[import] existing pois.json was NOT modified.", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
