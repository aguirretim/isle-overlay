"""
status_ocr.py — capture The Isle's Status Report screen + OCR the coords.

EAC-safe: this is pure observation. We take a screenshot of the DESKTOP
(not the game process) and run Windows' built-in OCR engine on the pixels.
No injection, no hooks, no game-process reads, no synthesized input.
Requires Windows 10/11 (Windows.Media.Ocr ships with the OS).

Flow:
    user presses Tab in-game
      → HotkeyManager's global listener fires
      → this module captures the full screen ~300 ms later
      → Windows OCR extracts text
      → regex pulls Lat / Long / Alt numbers
      → caller pushes (x, y, z) into the overlay via window.updatePlayer

Dependencies (added to requirements.txt):
  - winsdk  — Python bindings to Windows Runtime APIs (includes the OCR
              engine under winsdk.windows.media.ocr). Ships the runtime;
              zero external install required.
  - Pillow  — already a script-only dep; now promoted to core because
              ImageGrab.grab() is our screen-capture path.
"""
from __future__ import annotations

import asyncio
import io
import logging
import re
import sys
from typing import Optional, Tuple

log = logging.getLogger("isle-overlay.ocr")


# --------------------------------------------------------------------- #
# Coord extraction
# --------------------------------------------------------------------- #

# Matches "Lat: 298,261.122" with tolerance for OCR noise:
#   - thousands separators may be commas OR spaces (OCR dropped them)
#   - minus may be Unicode minus (−) or hyphen (-)
# Groups the signed decimal number.
_NUM = r"([−\-]?\s*[\d][\d,\s]*(?:\.\d+)?)"
# Stricter labels — require the full word so we don't mismatch:
#   "Lat" must include both the 'a' and 't' (not just "Lt")
#   "Long" must include 'o' and at least one of 'n','g' (handles "Lon"/"Long")
#   "Alt" must include 'l' and 't' (handles "AIt", "Ait" common OCR slips
#   on the lowercase 'l' which often becomes I/i/1)
_LAT_RE  = re.compile(rf"\bL[aou][ti]\b\s*[:.]?\s*{_NUM}", re.IGNORECASE)
_LONG_RE = re.compile(rf"\bL[o0c][nm][gq]?\b\s*[:.]?\s*{_NUM}", re.IGNORECASE)
_ALT_RE  = re.compile(rf"\bA[li1I][ti]\b\s*[:.]?\s*{_NUM}",  re.IGNORECASE)

# --------------------------------------------------------------------- #
# Profile parsing — Diet + Preferred Food list
# --------------------------------------------------------------------- #
#
# The Status Report screen shows much more than just coords:
#   - Diet (Carnivore / Herbivore / Omnivore)        -> drives bulk filter
#   - Preferred Food entries with α/β/γ tier markers -> drives per-species
#                                                       auto-toggle
# We parse what we can; fields we miss are simply omitted from the result
# and the JS side falls back to its existing layer settings.

_DIET_RE = re.compile(r"\bDi[ae]t\s*[:.]?\s*(Carnivore|Herbivore|Omnivore)", re.IGNORECASE)

# Server panel (top-right of Status Report). Three fields:
#   "Official US 12"
#   "# Players 74/115"
#   "Time: 1:24"
# OCR commonly:
#   - drops the leading "#" before Players
#   - drops the colon in Time, giving "Time 124" instead of "Time 1:24"
#   - leaves the server name alone (it's plain ASCII text)
_SERVER_RE = re.compile(
    r"\b(Official|Community|Modded|Private|Public|Server)\s+"
    r"([A-Z]{2,4})\s+(\d{1,3})\b",
    re.IGNORECASE,
)
_PLAYERS_RE = re.compile(
    r"(?:#\s*)?Players?\s*[:.]?\s*(\d{1,3})\s*/\s*(\d{1,3})",
    re.IGNORECASE,
)
# Time: optionally with colon, also accepts "1031" (no separator) — split
# the trailing 2 digits as minutes.
_TIME_RE = re.compile(
    r"\bTime\s*[:.]?\s*(\d{1,2})\s*[:.]?\s*(\d{2})\b",
    re.IGNORECASE,
)
_TIME_COMPACT_RE = re.compile(
    r"\bTime\s*[:.]?\s*(\d{3,4})\b",
    re.IGNORECASE,
)

# Each preferred-food line looks like:  "α Pachycephalosaurus, Located: Coastal"
# OCR commonly mis-reads the Greek tier symbol AND truncates long species
# names. The strategy: anchor on "Located:" (5 chars, mixed case, very
# distinctive — OCR rarely loses it), then walk back for the species and
# tier glyph. Worst-case if the tier glyph is unrecognized we tag "?" and
# still capture species + biomes.
#
# alpha = α / a / A / @ / e (curve mis-read)
# beta  = β / B / 8 / ß / 6 (looks like B with bottom curve)
# gamma = γ / y / Y / r / V (curve mis-read)
_TIER_MAP = {
    "α": "alpha", "a": "alpha", "A": "alpha", "@": "alpha",
    "β": "beta",  "B": "beta",  "8": "beta",  "ß": "beta", "6": "beta",
    "γ": "gamma", "y": "gamma", "Y": "gamma",
}
# Find every "X SpeciesName, Located: biomes" entry.
# - tier: ONE specific glyph followed by REQUIRED whitespace (the
#   whitespace requirement is what stops us from eating the species'
#   first letter when the tier glyph was lost in OCR).
# - species: 3-30 letters, must START a word (lookbehind on non-letter)
#   so we don't latch onto suffixes mid-word.
# - biomes: stops at newline OR start of next entry (whitespace + capital
#   letter) OR a large whitespace gap.
_TIER_CHARS = "αβγaABßy8YqQrRoO6@*ξ"
# Biome list ends when we see the START of the NEXT preferred-food entry.
# Three forms of "next entry":
#   1. " <tier_glyph> <Cap>"  (clean: "  a Boar,...")
#   2. " <Cap><lowers>, Located:"  (no tier; species followed by Located)
#   3. Newline OR 3+ spaces (paragraph break)
# Critically we do NOT stop on every "\s+[A-Z][a-z]" because biome words
# like "Land" in "All Land Biomes" would falsely terminate the list.
_BIOME_END = (
    r"(?=[\n\r]|$"
    r"|\s+[" + _TIER_CHARS + r"]\s+[A-Z]"
    r"|\s+[A-Z][a-zA-Z]{2,29}\s*[,.]?\s*L[o0]cated"
    r"|\s{3,})"
)
_FOOD_RE = re.compile(
    r"(?<![A-Za-z])"
    r"(?:(?P<tier>[" + _TIER_CHARS + r"])\s+)?"
    r"(?P<species>[A-Za-z][A-Za-z]{2,29})"
    r"\s*[,.]?\s*"
    r"L[o0]cated\s*[:.;]?\s*"
    r"(?P<biomes>[A-Za-z][A-Za-z, ]*?)"
    + _BIOME_END,
)

# Map species/plant name (lowercase) -> pois.json food layer key.
# Covers both AI prey (carnivore food) AND plants (herbivore food). The JS
# side auto-enables the matching layer for any food source listed in the
# Status Report's Preferred Food section.
#
# IMPORTANT: Gallimimus is a PLAYABLE dino in The Isle: Evrima, NOT an AI
# spawn. Per the wiki the only AI creatures are Boar, Deer, Goat, Taco
# (Psittacosaurus), plus small ambient: Chicken, Crab, Fish, Frog, Rabbit,
# Turtle, Gastropod. The food_galli markers in pois.json are historical
# Galli sighting locations, not ambient AI — Gallimimus stays a player_prey
# entry intentionally.
AI_PREY_TO_FOOD_KEY = {
    # Carnivore prey — AI / ambient creatures
    "boar":            "food_boar",
    "chicken":         "food_chicken",
    "crab":            "food_crab",
    "deer":            "food_deer",
    "fish":            "food_fish",
    "frog":            "food_frog",
    "gastro":          "food_gastro",
    "gastropod":       "food_gastro",
    "goat":            "food_goat",
    "rabbit":          "food_rabbit",
    "taco":            "food_taco",
    "psittacosaurus":  "food_taco",
    "turtle":          "food_turtle",
    # Herbivore food — plants / fungi / fruits / nuts / vegetables.
    # Aliases cover: condensed names (azureapol), game-shown multi-word
    # names (azure apollan k-trifolium), compound varieties (radish
    # flower/root both -> food_radish), and common OCR misreads.
    "agave":                  "food_agave",
    "ash":                    "food_ash",
    "mountain ash":           "food_ash",
    "azureapol":              "food_azureapol",
    "azure apolio":           "food_azureapol",
    "azure apollan":          "food_azureapol",
    "azure apollan k-trifolium": "food_azureapol",
    "azure apollan ktrifolium":  "food_azureapol",
    "banana":                 "food_banana",
    "brazilnut":              "food_brazilnuts",
    "brazilnuts":             "food_brazilnuts",
    "brazil nuts":            "food_brazilnuts",
    "cashew":                 "food_cashew",
    "chanterelle":            "food_chanterelle",
    "coconut":                "food_coconut",
    "crimapol":               "food_crimapol",
    "crim apolio":            "food_crimapol",
    "crim apollan":           "food_crimapol",
    "crim apollan k-trifolium":  "food_crimapol",
    "crim apollan ktrifolium":   "food_crimapol",
    "fiddlehead":             "food_fiddlehead",
    "fireweed":               "food_fireweed",
    "jackfruit":              "food_jackfruit",
    "mango":                  "food_mango",
    "marigold":               "food_marigold",
    "melon":                  "food_melon",
    "orange":                 "food_orange",
    "papaya":                 "food_papaya",
    "potato":                 "food_potato",
    "potatovine":             "food_potatovine",
    "potato vine":            "food_potatovine",
    "pumpkin":                "food_pumpkin",
    "radish":                 "food_radish",
    "radish flower":          "food_radish",
    "radish root":            "food_radish",
    "redcurrant":             "food_redcurrant",
    "red currant":            "food_redcurrant",
    "russula":                "food_russula",
    "sumac":                  "food_sumac",
    "sunchoke":               "food_sunchoke",
    "trillium":               "food_trillium",
    "violetapol":             "food_violetapol",
    "violet apolio":          "food_violetapol",
    "violet apollan":         "food_violetapol",
    "violet apollan k-trifolium": "food_violetapol",
    "violet apollan ktrifolium":  "food_violetapol",
    # Sanctuary-tier premium food (not a distinct layer key — uses the
    # generic mushroom bucket so the layer toggle works).
    "sanctuary mushroom":     "food_mushrooms",
    "sanctuary mushrooms":    "food_mushrooms",
}

# Canonical display name per food_key — restores correct in-game spelling
# when OCR mangled it (e.g. lowercase 'g' rounded loops read as 'c').
FOOD_KEY_TO_DISPLAY = {
    # AI prey
    "food_boar":         "Boar",
    "food_chicken":      "Chicken",
    "food_crab":         "Crab",
    "food_deer":         "Deer",
    "food_fish":         "Fish",
    "food_frog":         "Frog",
    "food_gastro":       "Gastropod",
    "food_goat":         "Goat",
    "food_rabbit":       "Rabbit",
    "food_taco":         "Taco",
    "food_turtle":       "Turtle",
    # Plants / fruits / fungi / nuts / vegetables — names as they appear
    # in The Isle's Status Report screen.
    "food_agave":        "Agave",
    "food_ash":          "Mountain Ash",
    "food_azureapol":    "Azure Apollan",
    "food_banana":       "Banana",
    "food_brazilnuts":   "Brazil Nuts",
    "food_cashew":       "Cashew",
    "food_chanterelle":  "Chanterelle",
    "food_coconut":      "Coconut",
    "food_crimapol":     "Crim Apollan",
    "food_fiddlehead":   "Fiddlehead",
    "food_fireweed":     "Fireweed",
    "food_jackfruit":    "Jackfruit",
    "food_mango":        "Mango",
    "food_marigold":     "Marigold",
    "food_melon":        "Melon",
    "food_mushrooms":    "Sanctuary Mushroom",
    "food_orange":       "Orange",
    "food_papaya":       "Papaya",
    "food_potato":       "Potato",
    "food_potatovine":   "Potato Vine",
    "food_pumpkin":      "Pumpkin",
    "food_radish":       "Radish",
    "food_redcurrant":   "Red Currant",
    "food_russula":      "Russula",
    "food_sumac":        "Sumac",
    "food_sunchoke":     "Sunchoke",
    "food_trillium":     "Trillium",
    "food_violetapol":   "Violet Apollan",
}

# Species name fixes applied to ALL preferred-food entries (AI or player).
# Key = lowercased OCR-output, value = correct in-game spelling.
# Add entries here as we observe new OCR corruption patterns.
SPECIES_NAME_FIXES = {
    "callimimus":     "Gallimimus",   # 'g' -> 'c' OCR slip
    "callirimus":     "Gallimimus",
    "gallirimus":     "Gallimimus",
    "omniraptor":     "Omniraptor",   # OCR sometimes downcases
    "diabloceratops": "Diabloceratops",
    "herrerasaurus":  "Herrerasaurus",
    "tenontosaurus":  "Tenontosaurus",
    "pachycephalosaurus": "Pachycephalosaurus",
    "dryosaurus":     "Dryosaurus",
    "maiasaura":      "Maiasaura",
    "troodon":        "Troodon",
}


def _canonicalize_species(species: str) -> str:
    """Normalize OCR-corrupted species names to their in-game spelling."""
    fix = SPECIES_NAME_FIXES.get(species.lower())
    if fix:
        return fix
    # Generic title-case fallback for all-lowercase OCR output.
    if species.islower():
        return species.title()
    return species


# --------------------------------------------------------------------- #
# Cross-contamination guards: canonical vocabularies of foods and areas.
#
# OCR output can run consecutive Status Report entries together, so a
# species walk-back occasionally grabs an area/landmark name (e.g. "Delta
# Bay") and a biome list occasionally swallows the next entry's food name
# (e.g. "...Grasslands, Boar, Located:..."). These two sets let us reject
# the obvious confusions without affecting any legitimate parse.
#
# Conservative on purpose: we only filter on EXACT case-insensitive
# matches against full canonical names. Substring matching would discard
# real biomes like "Highland" that share words with food/area names.
# --------------------------------------------------------------------- #

# Every recognized food / dino / plant name (lowercase). Any biome token
# that exactly matches one of these is treated as bled-in noise.
_FOOD_VOCAB: set = set(AI_PREY_TO_FOOD_KEY.keys())
_FOOD_VOCAB.update(d.lower() for d in FOOD_KEY_TO_DISPLAY.values())
# Common player species that aren't in AI_PREY_TO_FOOD_KEY but show up in
# Status Reports — same protection applies (these shouldn't appear in a
# biome list either).
_FOOD_VOCAB.update(s.lower() for s in SPECIES_NAME_FIXES.values())


def _load_area_vocab() -> set:
    """Lowercase set of canonical area/landmark/sanctuary/mountain names
    from web/pois.json. Used to reject species candidates that are
    actually area labels (the OCR walk-back from "Located:" sometimes
    grabs a multi-word area name when entries run together).

    Returns an empty set if pois.json can't be located (frozen-bundle
    layout, dev mode without web/, or a stripped install). Empty set
    makes the gate a safe no-op — no false rejections.
    """
    import json
    from pathlib import Path
    candidates = []
    if hasattr(sys, "_MEIPASS"):  # PyInstaller onedir/onefile
        candidates.append(Path(sys._MEIPASS) / "web" / "pois.json")
    candidates.append(Path(__file__).resolve().parent / "web" / "pois.json")
    for path in candidates:
        try:
            if not path.is_file():
                continue
            with path.open(encoding="utf-8") as f:
                data = json.load(f)
        except (OSError, json.JSONDecodeError):
            continue
        names: set = set()
        for cat in (
            "areas", "sanctuaries", "landmarks_surface",
            "landmarks_underwater", "mountains",
        ):
            for entry in data.get(cat, []) or []:
                name = (entry.get("name") or "").strip()
                if name:
                    names.add(name.lower())
        return names
    return set()


_AREA_VOCAB: set = _load_area_vocab()


def extract_coords(text: str) -> Optional[Tuple[float, float, float]]:
    """
    Parse Lat / Long / Alt numbers out of raw OCR text. Returns
    (x, y, z) in the same Unreal-cm coordinate system The Isle's
    in-game Status Report displays and our clipboard watcher handles,
    or None if the three labels aren't all present.
    """
    matches = extract_matches(text)
    if matches.get("lat_value") is None or matches.get("long_value") is None:
        return None
    x = matches["lat_value"]
    y = matches["long_value"]
    z = matches.get("alt_value") or 0.0
    BOUND = 2_500_000
    if abs(x) > BOUND or abs(y) > BOUND:
        log.debug("OCR bounds rejected: x=%s y=%s", x, y)
        return None
    return (x, y, z)


_LOCATED_RE = re.compile(r"L[o0]cated\s*[:.;,]?\s*", re.IGNORECASE)
# Walk-back from "Located:" to grab "[tier ]Species" — tier is OPTIONAL,
# species starts at a word boundary, ends right before optional comma/period.
# Species can be 1-4 words, with optional hyphen (e.g. "Azure Apollan
# K-Trifolium", "Violet Apollan K-Trifolium", "Sanctuary Mushroom",
# "Mountain Ash", "Radish Flower", "Radish Root", "Brazil Nuts",
# "Potato Vine", "Crim Apolio"). Each word starts with a letter; hyphen
# allowed in the last word only (K-Trifolium). Prefix-Word gates: must
# be capitalized (avoids matching "am a Tenontosaurus" as two words).
_SPECIES_PATTERN = (
    r"("
    r"(?:[A-Z][a-zA-Z]{1,15}[ \t]+){0,3}"   # 0-3 capitalized prefix words
    r"[A-Za-z][A-Za-z\-]{2,29}"             # main word, may contain hyphen
    r")"
)  # NOTE: inter-word separator is [ \t]+ (not \s+) so newlines can NEVER
   # be absorbed into a species name — newlines legitimately separate
   # entries in the Status Report, and allowing \s would silently merge
   # "Sanctuaries\nAzure Apollan" into a 3-word species string.
_SPECIES_BEFORE_RE = re.compile(
    r"(?:([" + _TIER_CHARS + r"])[ \t]+)?" + _SPECIES_PATTERN +
    r"[ \t]*[,.]?[ \t]*$"
)
# Used to find the next entry's species in the chunk between two Locateds.
_SPECIES_TAIL_RE = re.compile(
    r"(?:([" + _TIER_CHARS + r"])[ \t]+)?" + _SPECIES_PATTERN +
    r"[ \t]*[,.]?[ \t]*$"
)
# Critically: ALL whitespace matchers inside the species/tier regexes are
# [ \t]+ (space or tab only), never \s+. Newlines separate entries in the
# Status Report — allowing them into the tier gap was causing "a\nMango"
# to parse as tier="a" (stolen from Riverdelt[a]) + species="Mango".


def _match_ai_prey(species_lc: str) -> Optional[str]:
    """Find the food_X layer key for a species name, tolerating OCR errors."""
    if species_lc in AI_PREY_TO_FOOD_KEY:
        return AI_PREY_TO_FOOD_KEY[species_lc]
    # Strip dino suffixes (Pachycephalosaurus -> pachycephalo)
    for suffix in ("saurus", "raptor", "ceratops", "mimus", "don", "saura"):
        if species_lc.endswith(suffix):
            stripped = species_lc[:-len(suffix)]
            if stripped in AI_PREY_TO_FOOD_KEY:
                return AI_PREY_TO_FOOD_KEY[stripped]
    if len(species_lc) < 3:
        return None
    # Prefix match (Boa->Boar, Galli->Gallimimus)
    for prey_name, prey_key in AI_PREY_TO_FOOD_KEY.items():
        if prey_name.startswith(species_lc) or species_lc.startswith(prey_name):
            return prey_key
    # OCR character confusions: C<->G is the Gallimimus->Callimimus case
    confusions = [("c", "g"), ("g", "c"), ("o", "0"), ("l", "1"), ("m", "n")]
    for a, b in confusions:
        swapped = species_lc.replace(a, b)
        if swapped in AI_PREY_TO_FOOD_KEY:
            return AI_PREY_TO_FOOD_KEY[swapped]
        for prey_name, prey_key in AI_PREY_TO_FOOD_KEY.items():
            if prey_name.startswith(swapped) or swapped.startswith(prey_name):
                return prey_key
    # difflib fuzzy match (Levenshtein-ish) as last resort
    try:
        import difflib
        candidates = difflib.get_close_matches(
            species_lc, list(AI_PREY_TO_FOOD_KEY.keys()), n=1, cutoff=0.75,
        )
        if candidates:
            return AI_PREY_TO_FOOD_KEY[candidates[0]]
    except Exception:  # noqa: BLE001
        pass
    return None


def _infer_tiers_by_position(entries: list) -> None:
    """
    Greek α/β/γ glyphs are lost by Windows OCR almost every time. The
    Status Report shows preferred-food entries in tier order (sanctuary
    first if present, then α, β, γ top-to-bottom), so we infer the tier
    by index when none was captured.

    Special rule: any entry whose biome list contains "Sanctuaries" (or
    the single word "Sanctuary") is classified as tier "sanctuary" —
    this is a higher tier than alpha, only a handful of premium foods
    spawn there. These entries are lifted to the top of the implied
    ordering regardless of their parse position.

    For the remaining αβγ split:
      * 11 entries (typical Carnivore)      -> 4-4-3
      * 10 entries (typical Herbivore + sanctuary) -> use the 9 non-
        sanctuary entries as 3-3-3 (herb common split).
      * Otherwise equal thirds with remainder in γ.

    Mutates ``entries`` in place — only fills entries whose tier is "?"
    and promotes Sanctuary-biome entries regardless of current tier.
    """
    if not entries:
        return
    # First pass: promote any Sanctuaries-biome entry to sanctuary tier.
    for e in entries:
        biomes_lc = [b.lower() for b in e.get("biomes", [])]
        if any("sanctuar" in b for b in biomes_lc):
            e["tier"] = "sanctuary"
    # Second pass: fill "?" tiers by position over the remaining non-
    # sanctuary entries.
    rest = [e for e in entries if e["tier"] != "sanctuary"]
    n = len(rest)
    if n == 0:
        return
    if n == 11:
        sizes = [4, 4, 3]
    elif n == 10:       # herbivore common: 1 sanctuary already lifted, 3-3-4 split on remaining
        sizes = [3, 3, 4]
    elif n == 9:
        sizes = [3, 3, 3]
    elif n == 6:
        sizes = [2, 2, 2]
    elif n == 3:
        sizes = [1, 1, 1]
    else:
        third = max(1, n // 3)
        sizes = [third, third, n - 2 * third]
    tier_seq = (["alpha"] * sizes[0]) + (["beta"] * sizes[1]) + (["gamma"] * sizes[2])
    for i, e in enumerate(rest[:len(tier_seq)]):
        if e["tier"] == "?":
            e["tier"] = tier_seq[i]


def extract_profile(text: str) -> dict:
    """
    Pull non-coord profile fields from the Status Report screen.
    Returns a dict with diet, preferred_food list, plus a derived
    food_keys list of pois.json layer keys to auto-enable for AI prey.

    Failure-tolerant: any field we can't find is omitted, never raises.
    """
    out: dict = {
        "diet": None,
        "preferred_food": [],
        "food_keys": [],
        "ai_prey": [],
        "player_prey": [],
        "server": None,           # e.g. "Official US 12"
        "players_current": None,  # int 74
        "players_max": None,      # int 115
        "time_str": None,         # "1:24" — game day/night clock
    }
    if not text:
        return out

    md = _DIET_RE.search(text)
    if md:
        out["diet"] = md.group(1).title()

    # Server panel — independent of any other field; happily missing if
    # the OCR crop didn't capture the top-right corner.
    sm = _SERVER_RE.search(text)
    if sm:
        out["server"] = f"{sm.group(1).title()} {sm.group(2).upper()} {sm.group(3)}"
    pm = _PLAYERS_RE.search(text)
    if pm:
        out["players_current"] = int(pm.group(1))
        out["players_max"] = int(pm.group(2))
    tm = _TIME_RE.search(text)
    if tm:
        out["time_str"] = f"{int(tm.group(1))}:{tm.group(2)}"
    else:
        # Fallback: "Time 1031" with no separator -> split last 2 as minutes.
        tcm = _TIME_COMPACT_RE.search(text)
        if tcm:
            digits = tcm.group(1)
            if len(digits) >= 3:
                hh, mm = digits[:-2], digits[-2:]
                if 0 <= int(hh) <= 23 and 0 <= int(mm) <= 59:
                    out["time_str"] = f"{int(hh)}:{mm}"

    # Find all "Located:" anchor positions — most reliable landmark.
    located_matches = list(_LOCATED_RE.finditer(text))
    seen_species = set()
    for i, lm in enumerate(located_matches):
        # 1) Walk back from "Located" to grab the species + optional tier.
        before = text[:lm.start()]
        # Trim a "Preferred Food:" header and similar leading noise.
        sp = _SPECIES_BEFORE_RE.search(before)
        if not sp:
            continue
        tier_raw = sp.group(1)
        species = sp.group(2).strip()
        if species.lower() in seen_species:
            continue
        seen_species.add(species.lower())
        # Skip noise words that aren't actual species names.
        if species.lower() in ("preferred", "food", "located", "data", "report"):
            continue
        # Vocabulary gate: if the candidate exactly matches a known
        # area / landmark / sanctuary name (and isn't itself a known
        # food / dino), the walk-back grabbed the wrong text — drop it.
        sp_lc = species.lower()
        if sp_lc in _AREA_VOCAB and sp_lc not in _FOOD_VOCAB:
            log.debug("species rejected as area name: %r", species)
            continue

        # 2) Walk forward to grab biomes until the start of the next entry.
        biome_start = lm.end()
        if i + 1 < len(located_matches):
            biome_chunk = text[biome_start:located_matches[i + 1].start()]
            # Strip the next entry's species from the tail.
            tail = _SPECIES_TAIL_RE.search(biome_chunk)
            if tail:
                biome_chunk = biome_chunk[:tail.start()]
        else:
            # Last entry: stop at the next obvious section header.
            biome_chunk = text[biome_start:biome_start + 200]
            stop = re.search(r"\b(Growth|Back|Mating|Asset|Weight|Bite)\b", biome_chunk)
            if stop:
                biome_chunk = biome_chunk[:stop.start()]

        # Split biomes on commas OR periods; drop short/numeric noise.
        raw_biomes = re.split(r"[,.]", biome_chunk)
        biomes = []
        for b in raw_biomes:
            b = b.strip().strip(" .,;:\n\r\t")
            if not b or len(b) < 2 or b.isdigit():
                continue
            # Vocabulary gate: a token that exactly matches a known food
            # or dino name is bled-in noise from the next entry — drop
            # it so it doesn't masquerade as a biome label.
            if b.lower() in _FOOD_VOCAB:
                log.debug("biome rejected as food name: %r", b)
                continue
            biomes.append(b)

        tier = _TIER_MAP.get(tier_raw, "?") if tier_raw else "?"
        out["preferred_food"].append({
            "tier": tier, "species": species, "biomes": biomes,
        })

    # 3) When OCR lost the tier glyphs (the common case), infer by index.
    _infer_tiers_by_position(out["preferred_food"])

    # 4) Canonicalize every species name (AI or player) so the chip +
    #    test panel show in-game spellings, then bucket into AI prey
    #    (= layers we can auto-toggle) vs player-only (= must be hunted
    #    from other players, no auto-toggle).
    for e in out["preferred_food"]:
        e["species"] = _canonicalize_species(e["species"])
        food_key = _match_ai_prey(e["species"].lower())
        if food_key:
            # AI match — also use the canonical FOOD_KEY display name
            # (covers cases like "Boa" being matched via prefix).
            display = FOOD_KEY_TO_DISPLAY.get(food_key, e["species"])
            e["species"] = display
            if food_key not in out["food_keys"]:
                out["food_keys"].append(food_key)
            out["ai_prey"].append({
                "species": display, "tier": e["tier"],
                "key": food_key, "biomes": e["biomes"],
            })
        else:
            out["player_prey"].append({
                "species": e["species"], "tier": e["tier"], "biomes": e["biomes"],
            })

    return out


def extract_matches(text: str) -> dict:
    """
    Return a dict with the matched substring + parsed value for each label.
    Used by diagnose() so the user can see which numbers got picked up as
    Lat/Long/Alt — handy when OCR mis-labels and the player dot lands in
    the wrong place.

    Keys: lat_match, lat_value, long_match, long_value, alt_match, alt_value.
    Match strings are the full label+number substring (e.g. "Lat: 298,261.122").
    Values are floats (or None if parse failed).
    """
    out = {
        "lat_match": None, "lat_value": None,
        "long_match": None, "long_value": None,
        "alt_match": None, "alt_value": None,
    }
    if not text:
        return out

    def _f(s: str) -> Optional[float]:
        # The Isle's Status Report always displays coords with EXACTLY 3
        # decimal places (e.g. "291,156.289"). OCR routinely confuses ',' / '.'
        # and sometimes drops one of them — so a real "-320,196.925" can come
        # back as "-320.196925" (comma->period, period eaten), which naively
        # parses to -320.2 instead of -320196.925.
        # Fix by stripping everything but digits and the leading sign, then
        # placing the decimal point 3 chars from the right.
        s = s.replace("\u2212", "-").strip()
        sign = -1.0 if s.startswith("-") else 1.0
        if s and s[0] in "+-":
            s = s[1:]
        digits = "".join(c for c in s if c.isdigit())
        if not digits:
            return None
        if len(digits) <= 3:
            return sign * float("0." + digits.zfill(3))
        return sign * float(digits[:-3] + "." + digits[-3:])

    for key, regex in (("lat", _LAT_RE), ("long", _LONG_RE), ("alt", _ALT_RE)):
        m = regex.search(text)
        if m:
            out[f"{key}_match"] = m.group(0).strip()
            out[f"{key}_value"] = _f(m.group(1))
    return out


# --------------------------------------------------------------------- #
# Screen capture + Windows OCR
# --------------------------------------------------------------------- #

def _pil_to_png_bytes(img) -> bytes:
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


async def _ocr_bytes_async(png_bytes: bytes) -> str:
    """Windows.Media.Ocr pipeline. Returns the recognized text."""
    # Imported lazily so the rest of the app still boots on machines
    # without winsdk installed (e.g. CI, Linux dev).
    from winsdk.windows.graphics.imaging import BitmapDecoder
    from winsdk.windows.media.ocr import OcrEngine
    from winsdk.windows.storage.streams import (
        DataWriter, InMemoryRandomAccessStream,
    )

    # Write bytes into an in-memory WinRT stream.
    # winsdk 1.0.0b10's write_bytes expects a real bytes/bytearray object;
    # passing list(png_bytes) raises "a bytes-like object is required, not list".
    stream = InMemoryRandomAccessStream()
    writer = DataWriter(stream.get_output_stream_at(0))
    writer.write_bytes(png_bytes)
    await writer.store_async()
    await writer.flush_async()
    writer.detach_stream()
    stream.seek(0)

    decoder = await BitmapDecoder.create_async(stream)
    bitmap  = await decoder.get_software_bitmap_async()
    engine  = OcrEngine.try_create_from_user_profile_languages()
    if engine is None:
        raise RuntimeError(
            "Windows OCR engine not available — install an OCR language pack "
            "in Settings → Apps → Optional features → Add a feature → search 'OCR'."
        )
    result = await engine.recognize_async(bitmap)
    return result.text or ""


def capture_and_extract(
    save_debug_image: bool = False,
    crop_rect: Optional[Tuple[int, int, int, int]] = None,
) -> Optional[dict]:
    """
    Grab the screen (or just ``crop_rect`` = (left, top, right, bottom) if
    given), OCR it, return ``{coords: (x,y,z), profile: {...}}`` if the
    Status Report coords were on screen. Returns None on any failure
    (engine missing, capture blocked, text not present, parse failure) —
    caller logs. ``profile`` may be empty (no diet/food parsed) but coords
    presence is the gating condition.

    Cropping to the game window dramatically improves OCR quality because
    desktop noise (overlays, browsers, Discord) no longer competes for OCR
    attention and species names in the Preferred Food column don't get
    truncated by adjacent text.

    This is a blocking function intended to be called from a background
    thread so Tab's own delivery to the game isn't delayed.

    Logs every stage (capture dims, OCR timing, recognized text length,
    regex match results) so the debug.log trail makes it obvious whether
    OCR is working and WHAT it saw.

    If ``save_debug_image`` is True OR env var ISLE_OVERLAY_OCR_DEBUG=1,
    the captured screenshot is saved to ./debug_ocr.png for inspection.
    """
    import os
    import time as _time

    save_debug = save_debug_image or os.environ.get("ISLE_OVERLAY_OCR_DEBUG") == "1"

    t0 = _time.perf_counter()
    log.info("OCR: starting capture+extract pipeline")

    try:
        from PIL import ImageGrab
    except ImportError:
        log.warning("OCR: Pillow not installed — `pip install -r requirements.txt`")
        return None

    # --- Stage 1: screen capture ---
    t_cap_start = _time.perf_counter()
    try:
        if crop_rect is not None:
            img = ImageGrab.grab(bbox=crop_rect, all_screens=True)
        else:
            img = ImageGrab.grab(all_screens=True)
    except Exception as e:  # noqa: BLE001
        log.warning("OCR: screen capture failed: %s", e)
        return None
    t_cap_ms = (_time.perf_counter() - t_cap_start) * 1000.0

    w, h = img.size
    log.info(
        "OCR: captured %dx%d %s in %.0f ms",
        w, h, "game-window crop" if crop_rect else "desktop", t_cap_ms,
    )

    if save_debug:
        try:
            img.save("debug_ocr.png")
            log.info("OCR: debug image saved to debug_ocr.png")
        except Exception as e:  # noqa: BLE001
            log.warning("OCR: debug image save failed: %s", e)

    # --- Stage 2: PNG encode ---
    try:
        png = _pil_to_png_bytes(img)
        log.debug("OCR: encoded %d-byte PNG", len(png))
    except Exception as e:  # noqa: BLE001
        log.warning("OCR: PNG encode failed: %s", e)
        return None

    # --- Stage 3: OCR (Windows Media OCR) ---
    t_ocr_start = _time.perf_counter()
    try:
        # Fresh event loop per call — OCR isn't high-rate, and keeping a
        # long-lived loop across threads gets messy fast.
        loop = asyncio.new_event_loop()
        try:
            text = loop.run_until_complete(_ocr_bytes_async(png))
        finally:
            loop.close()
    except ImportError:
        log.warning("OCR: winsdk not installed — `pip install winsdk`")
        return None
    except Exception as e:  # noqa: BLE001
        log.warning("OCR: engine failed: %s", e)
        return None
    t_ocr_ms = (_time.perf_counter() - t_ocr_start) * 1000.0

    text = text or ""
    text_oneline = " ".join(text.split())
    log.info("OCR: engine returned %d chars in %.0f ms",
             len(text), t_ocr_ms)
    log.info("OCR: text[:240]: %r",
             text_oneline[:240] + ("..." if len(text_oneline) > 240 else ""))

    # --- Stage 4: regex parse ---
    t_parse_start = _time.perf_counter()
    coords = extract_coords(text)
    t_parse_ms = (_time.perf_counter() - t_parse_start) * 1000.0

    total_ms = (_time.perf_counter() - t0) * 1000.0

    if coords is None:
        log.warning(
            "OCR: parse FAILED — Lat/Long not found. "
            "total=%.0f ms (cap=%.0f + ocr=%.0f + parse=%.1f). "
            "Check text preview above; if it's blank, the Status "
            "Report wasn't on screen. If it contains numbers but no "
            "'Lat'/'Long' labels, check the screen resolution "
            "against your game window.",
            total_ms, t_cap_ms, t_ocr_ms, t_parse_ms,
        )
        return None

    x, y, z = coords
    profile = extract_profile(text)
    log.info(
        "OCR: parsed coords x=%.3f y=%.3f z=%.3f  "
        "(total %.0f ms: cap=%.0f + ocr=%.0f + parse=%.1f)",
        x, y, z, total_ms, t_cap_ms, t_ocr_ms, t_parse_ms,
    )
    if profile.get("diet") or profile.get("preferred_food"):
        log.info(
            "OCR: profile diet=%s  AI prey=%s  player prey=%d",
            profile.get("diet"),
            [p["species"] for p in profile["ai_prey"]],
            len(profile["player_prey"]),
        )
    return {"coords": coords, "profile": profile}


def diagnose(crop_rect: Optional[Tuple[int, int, int, int]] = None) -> dict:
    """
    User-facing OCR diagnostic. Returns a dict with every stage's result
    + timings so the JS side can render it in a popup or the console.

    Called by the "Test OCR now" button in the overlay UI. Pass ``crop_rect``
    (left, top, right, bottom) to limit OCR to the game window — same crop
    the live Tab capture uses.
    """
    import time as _time
    t0 = _time.perf_counter()
    out: dict = {
        "ok": False,
        "stage": "start",
        "coords": None,
        "text_preview": "",
        "text_length": 0,
        "image_size": None,
        "crop_rect": list(crop_rect) if crop_rect else None,
        "timings_ms": {},
        "error": None,
    }

    # Pillow
    try:
        from PIL import ImageGrab
    except ImportError as e:
        out["stage"] = "import_pillow"
        out["error"] = f"Pillow missing: {e}. Run: pip install -r requirements.txt"
        return out

    # winsdk
    try:
        from winsdk.windows.media.ocr import OcrEngine  # noqa: F401
    except ImportError as e:
        out["stage"] = "import_winsdk"
        out["error"] = (
            f"winsdk missing: {e}. Run: pip install winsdk==1.0.0b10"
        )
        return out

    # Capture
    t1 = _time.perf_counter()
    try:
        if crop_rect is not None:
            img = ImageGrab.grab(bbox=crop_rect, all_screens=True)
        else:
            img = ImageGrab.grab(all_screens=True)
    except Exception as e:  # noqa: BLE001
        out["stage"] = "capture"
        out["error"] = f"Screen capture failed: {e}"
        return out
    out["timings_ms"]["capture"] = round((_time.perf_counter() - t1) * 1000.0, 1)
    out["image_size"] = list(img.size)

    # OCR
    t2 = _time.perf_counter()
    try:
        png = _pil_to_png_bytes(img)
        loop = asyncio.new_event_loop()
        try:
            text = loop.run_until_complete(_ocr_bytes_async(png)) or ""
        finally:
            loop.close()
    except RuntimeError as e:
        out["stage"] = "ocr_engine"
        out["error"] = (
            f"{e}  (Install via Settings > Apps > Optional features > "
            "Add a feature > search 'OCR')"
        )
        return out
    except Exception as e:  # noqa: BLE001
        out["stage"] = "ocr"
        out["error"] = f"OCR failed: {e}"
        return out
    out["timings_ms"]["ocr"] = round((_time.perf_counter() - t2) * 1000.0, 1)
    preview = " ".join(text.split())
    out["text_length"] = len(preview)
    out["text_preview"] = preview[:400]

    # Parse — capture per-label matches so the user can see which substring
    # was picked up for each axis. Lets you spot mis-matches like "Long"
    # being read as "Lonq" and missed, or Alt being matched as Lat.
    t3 = _time.perf_counter()
    matches = extract_matches(text)
    coords = extract_coords(text)
    out["timings_ms"]["parse"] = round((_time.perf_counter() - t3) * 1000.0, 1)
    out["timings_ms"]["total"] = round((_time.perf_counter() - t0) * 1000.0, 1)
    out["matches"] = matches

    if coords is None:
        out["stage"] = "parse"
        missing = [k for k in ("lat", "long") if matches.get(f"{k}_value") is None]
        out["error"] = (
            f"OCR returned text but {'/'.join(missing) or 'Lat/Long'} not matched. "
            "Make sure the Status Report screen is open and visible."
        )
        return out

    out["ok"] = True
    out["stage"] = "done"
    out["coords"] = {"x": coords[0], "y": coords[1], "z": coords[2]}
    out["profile"] = extract_profile(text)
    return out
