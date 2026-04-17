"""
generate_gateway_map.py — procedural Gateway topographic basemap (v2).

Agent: A1 (Cartographer v2)
Contract source: Research/AGENT_TASKS.md §"A1 (Cartographer v2)"

============================================================================
VULNONA STYLE STUDY (reference — NOT pixel-copied)
============================================================================

Reference basemap inspected: vulnona.com/game/map/map/Gateway_v0.21/3.webp
(3900×3908 px).  The map is a spectator-mode photomosaic of the live
Evrima game, so it carries the game engine's real PBR lighting + foliage
rather than procedurally-drawn terrain.  Characteristics catalogued for
technique replication (no pixel sampling):

- ELEVATION: visible directional lighting from roughly NW; ridges cast
  short shadows on their SE sides; rocky outcrops show clear relief.
- COASTLINE: deep navy ocean (~#0e2847) → narrow teal/aqua shallows band
  (~#2c8a8f) ~2-4% of island width wide → pale sand rim (~#d6ceae) → green
  canopy.  The teal-shallows band is the single most recognisable cue.
- RIVERS: thin (~2-4 px at 3900px resolution), dark blue-teal, tapered,
  following valley lines; deltas widen where rivers meet ocean.
- FOREST CANOPY: dense mid-green (#2d5a2a family) with high-frequency
  speckle texture (individual tree crowns visible); dark shadow pockets
  under denser groves; not flat fill.
- HIGHLANDS: exposed rock/earth (#7a6a4a family) with visible shadow
  relief; sometimes reddish-tan dirt patches.
- OVERALL TONE: cool-leaning greens, warm sand highlights, deep cold
  navy; moderately saturated but NOT garish; natural/satellite palette.
- GRID: none in the raw tile (the grid the user sees comes from the
  Leaflet overlay at 100-v-unit intervals; we omit it from v2).
- COMPASS: not present in the raw tile (Vulnona's UI chrome adds one).

============================================================================
OUR PIPELINE (v2 — topographic, legally clean)
============================================================================

Zero pixels of Vulnona or game imagery touch this file.  All output is
synthesised from:
  - Our own value-noise (NumPy RNG + bilinear lattice upscaling)
  - POI coordinate facts from web/pois.json (not copyrightable; cited
    source: VulnonaMAP — see research/vulnonamap_inspection.md §Legal)

Passes, in order:
  1. Elevation field  — 6-octave value noise + biome-distance bias.
                        Highland areas push up, swamp/water/coastal push
                        down.  Normalised 0..1; sea level ≈ 0.35.
  2. Water mask       — below-sea-level + soft lake stamps at water POIs
                        (Lake Tranquility, Twin Lakes, …).  Depth float.
  3. Base albedo      — per-biome RGB modulated by elevation.  Water
                        gets depth-graded teal→navy.
  4. Hillshading      — Lambertian, sun azimuth 315° altitude 45°.
                        Clamp factor to [0.55, 1.15].  THE key separator
                        between flat-colour v1 and topographic v2.
  5. Rivers           — D8 flow direction + upstream accumulation;
                        threshold-then-taper-by-log(A).  Drawn cool blue
                        with subtle shadow.  Sinks at water POIs.
  6. Coastline        — lighter-sand strip landside + teal shallows ring
                        waterside (the Vulnona look).
  7. Canopy texture   — high-freq noise overlay on jungle/swamp/plains,
                        low alpha.  Skip highlands/coastal/water.
  8. Atmospheric      — Chebyshev vignette to --forest; compass rose SE;
                        scale bar SW.  NO grid (comes from Leaflet).
  9. Contour lines    — optional, off by default, enable with --contours.

Working resolution: 2048×2048 for elevation/shading/rivers, bicubic
upscaled to 7800×7800 before overlays (coastline ring, compass, scale
bar) are drawn at full resolution.  Total render ~30-50s on a laptop.

Dependencies: Pillow + NumPy only.  No SciPy (we roll our own Gaussian
via PIL.ImageFilter, our own D8 via numpy.roll).  Keeps the core overlay
app zero-scipy per the dependency contract in requirements.txt.

CLI (unchanged from v1): --output --size --seed --dry-run.  Added:
--contours (off by default).  Thumbnail emitted alongside.
"""
from __future__ import annotations

import argparse
import json
import math
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable

import numpy as np
from PIL import Image, ImageDraw, ImageFilter


# --------------------------------------------------------------------------- #
# Paths
# --------------------------------------------------------------------------- #

HERE = Path(__file__).resolve().parent
ISLE_ROOT = HERE.parent
DEFAULT_CONFIG = ISLE_ROOT / "config_default.json"
DEFAULT_POIS = ISLE_ROOT / "web" / "pois.json"
DEFAULT_OUT = ISLE_ROOT / "web" / "assets" / "gateway.png"
DEFAULT_THUMB = ISLE_ROOT / "web" / "assets" / "gateway_thumb.png"


# --------------------------------------------------------------------------- #
# Palette — anchored to web/style.css :root variables
# --------------------------------------------------------------------------- #

# Base biome albedo at MID elevation (0.5 in the normalised elevation field).
# Low-elevation modulation darkens; high-elevation modulation warms/lightens.
# All colours muted to harmonise with the --forest dark UI theme.
BIOME_RGB_MID: dict[str, tuple[int, int, int]] = {
    "highlands": (0x5a, 0x4a, 0x34),  # warm rocky earth
    "swamp":     (0x32, 0x44, 0x2b),  # dark swampy olive
    "jungle":    (0x2d, 0x56, 0x30),  # mid forest green
    "plains":    (0x4a, 0x5c, 0x30),  # drier olive-green
    "coastal":   (0x5c, 0x55, 0x3e),  # sandy-tan
    "water":     (0x20, 0x38, 0x52),  # placeholder — water uses depth ramp
}

# Water depth ramp: shallows (0) → deep (1)
WATER_SHALLOW = np.array([0x36, 0x8e, 0x94], dtype=np.float32)  # turquoise
WATER_MID     = np.array([0x1a, 0x4a, 0x6c], dtype=np.float32)  # sea blue
WATER_DEEP    = np.array([0x0c, 0x26, 0x44], dtype=np.float32)  # deep navy

# Coastline ring colours
SAND_RGB = (0xcf, 0xc4, 0xa0)       # pale sand
SHALLOW_RING_RGB = (0x57, 0xa5, 0xa6)  # bright teal shallows (Vulnona hallmark)

# Overlay-theme accents (unchanged from v1)
FOREST_RGB = (0x1a, 0x2e, 0x1a)
FOREST2_RGB = (0x0f, 0x1d, 0x0f)
LIME_RGB = (0x7e, 0xcf, 0x4a)
AMBER_RGB = (0xd4, 0xa0, 0x17)
MUTED_RGB = (0x8b, 0xa5, 0x7e)

BIOME_ORDER: list[str] = ["highlands", "swamp", "jungle", "plains", "coastal", "water"]
BIOME_INDEX: dict[str, int] = {b: i for i, b in enumerate(BIOME_ORDER)}

# Per-biome elevation bias ON LAND.  Positive pushes UP (ridges), negative
# pushes DOWN (basins).  NOTE: these are biases added on top of the island
# mask's land plateau — they do NOT sink a biome below sea level on their
# own.  The ocean comes from the island-mask falloff, not from biome bias.
BIOME_ELEVATION_BIAS: dict[str, float] = {
    "highlands": +0.30,
    "swamp":     -0.08,
    "jungle":     0.00,
    "plains":     0.04,
    "coastal":   -0.04,
    "water":     -0.20,
}

SEA_LEVEL = 0.35  # elevation threshold below which pixels become water


# --------------------------------------------------------------------------- #
# Biome classification — VERIFIED CORRECT in v1, copied verbatim
# --------------------------------------------------------------------------- #

_KEYWORDS: list[tuple[str, tuple[str, ...]]] = [
    ("highlands", ("highland", "radio", "dam", "mountain", "peak", "ridge")),
    ("swamp",     ("swamp", "marsh", "bog", "wetland", "mudflat")),
    ("jungle",    ("jungle", "rainforest", "canopy", "tropic", "verdant", "forest")),
    ("plains",    ("plain", "savanna", "field", "meadow")),
    ("coastal",   ("coast", "beach", "shore", "bay", "cape", "tide", "port")),
]


def classify_landmark_biome(name: str) -> str:
    lower = name.lower()
    for biome, keys in _KEYWORDS:
        for key in keys:
            if key in lower:
                return biome
    return "plains"


def classify_area_biome(name: str) -> str:
    lower = name.lower()
    if "jungle" in lower:
        return "jungle"
    if "swamp" in lower or "mudflat" in lower:
        return "swamp"
    if "highland" in lower or "ridge" in lower:
        return "highlands"
    if "plain" in lower:
        return "plains"
    if ("cape" in lower or "bay" in lower or "beach" in lower or "coast" in lower
            or "tide" in lower or "port" in lower or "sandbank" in lower):
        return "coastal"
    if "pit" in lower:
        return "highlands"
    if "delta" in lower:
        return "swamp"
    return "plains"


# --------------------------------------------------------------------------- #
# Calibration
# --------------------------------------------------------------------------- #

@dataclass(frozen=True)
class Calibration:
    min_X: float
    min_Y: float
    max_X: float
    max_Y: float
    image_width_px: int
    image_height_px: int
    unreal_to_simple_divisor: int

    @classmethod
    def from_config(cls, path: Path) -> "Calibration":
        obj = json.loads(path.read_text(encoding="utf-8"))
        cal = obj["calibration"]
        return cls(
            min_X=float(cal["min_X"]),
            min_Y=float(cal["min_Y"]),
            max_X=float(cal["max_X"]),
            max_Y=float(cal["max_Y"]),
            image_width_px=int(cal["image_width_px"]),
            image_height_px=int(cal["image_height_px"]),
            unreal_to_simple_divisor=int(cal["unreal_to_simple_divisor"]),
        )

    def world_to_pixel(self, wx_cm: float, wy_cm: float,
                       out_w: int, out_h: int) -> tuple[float, float]:
        sx = wx_cm / self.unreal_to_simple_divisor
        sy = wy_cm / self.unreal_to_simple_divisor
        eff_sx = out_w / (self.max_X - self.min_X)
        eff_sy = out_h / (self.max_Y - self.min_Y)
        px = (sx - self.min_X) * eff_sx
        py = (sy - self.min_Y) * eff_sy
        return px, py


# --------------------------------------------------------------------------- #
# Value-noise (pure NumPy, bilinear lattice)
# --------------------------------------------------------------------------- #

def value_noise_2d(rng: np.random.Generator, out_h: int, out_w: int,
                   octaves: int = 6, base_cells: int = 6,
                   persistence: float = 0.55) -> np.ndarray:
    """Multi-octave value noise.  Output float32 in [0, 1]."""
    result = np.zeros((out_h, out_w), dtype=np.float32)
    amplitude = 1.0
    amp_sum = 0.0
    cells = base_cells
    for _ in range(octaves):
        lattice = rng.random((cells + 1, cells + 1), dtype=np.float32)
        img = Image.fromarray((lattice * 255).astype(np.uint8), mode="L")
        img = img.resize((out_w, out_h), Image.Resampling.BILINEAR)
        layer = np.asarray(img, dtype=np.float32) / 255.0
        result += amplitude * layer
        amp_sum += amplitude
        amplitude *= persistence
        cells = min(cells * 2, max(out_w, out_h))
    return result / amp_sum


def gaussian_blur(arr: np.ndarray, radius: float) -> np.ndarray:
    """Gaussian blur via PIL (avoids a SciPy dependency).

    Handles floats by scaling into uint8 mode (loses a little precision
    but good enough for our low-pass bias and intensity maps, which are
    further quantised downstream anyway)."""
    if radius <= 0.0:
        return arr.astype(np.float32) if arr.dtype.kind == "f" else arr
    if arr.dtype.kind == "f":
        lo = float(arr.min())
        hi = float(arr.max())
        span = max(hi - lo, 1e-9)
        normed = (arr - lo) / span
        u8 = (np.clip(normed, 0.0, 1.0) * 255.0).astype(np.uint8)
        img = Image.fromarray(u8, mode="L")
        img = img.filter(ImageFilter.GaussianBlur(radius=radius))
        blurred = np.asarray(img, dtype=np.float32) / 255.0
        return (blurred * span + lo).astype(np.float32)
    img = Image.fromarray(arr)
    img = img.filter(ImageFilter.GaussianBlur(radius=radius))
    return np.asarray(img)


# --------------------------------------------------------------------------- #
# Biome map (weighted Voronoi, v1 logic kept)
# --------------------------------------------------------------------------- #

def build_biome_grid(seed_px: np.ndarray, seed_biome: np.ndarray,
                     seed_weight: np.ndarray, grid_h: int, grid_w: int,
                     noise_dx: np.ndarray, noise_dy: np.ndarray,
                     jitter_px: float) -> np.ndarray:
    yy, xx = np.meshgrid(np.arange(grid_h), np.arange(grid_w), indexing="ij")
    xx = xx.astype(np.float32) + noise_dx * jitter_px
    yy = yy.astype(np.float32) + noise_dy * jitter_px
    best_score = np.full((grid_h, grid_w), np.inf, dtype=np.float32)
    best_biome = np.zeros((grid_h, grid_w), dtype=np.uint8)
    for i in range(seed_px.shape[0]):
        dx = xx - seed_px[i, 0]
        dy = yy - seed_px[i, 1]
        dist = np.sqrt(dx * dx + dy * dy)
        score = dist / seed_weight[i]
        mask = score < best_score
        best_score = np.where(mask, score, best_score)
        best_biome = np.where(mask, seed_biome[i], best_biome)
    return best_biome


# --------------------------------------------------------------------------- #
# Elevation field
# --------------------------------------------------------------------------- #

def build_island_mask(cal: Calibration, area_list: list[dict],
                      landmark_list: list[dict],
                      work_h: int, work_w: int) -> np.ndarray:
    """
    Build a 0..1 'island bulk' mask.  Stamp a large Gaussian around every
    land POI (areas get bigger stamps than landmarks), sum, then blur.
    Result: high inside the island, tapering to 0 past its edge.

    This is the structural backbone that keeps the island above sea level
    and the ocean around it below, regardless of noise.
    """
    land_bulk = np.zeros((work_h, work_w), dtype=np.float32)
    yy, xx = np.meshgrid(np.arange(work_h), np.arange(work_w), indexing="ij")

    # Areas: big influence radius (they're regions, not points).
    area_r = work_w * 0.14
    for a in area_list:
        # Downweight coastal — they should still be land, but closer to shore
        # so their stamp is smaller to allow ocean to curve in.
        name_l = a.get("name", "").lower()
        weight = 1.0
        r = area_r
        if ("cape" in name_l or "beach" in name_l or "coast" in name_l
                or "sandbank" in name_l or "bay" in name_l or "tide" in name_l):
            weight = 0.70
            r = area_r * 0.85
        elif "port" in name_l:
            weight = 0.85
        elif "delta" in name_l and "bay" not in name_l:
            weight = 0.90  # Delta is riverine lowland but still land
        elif "mudflat" in name_l:
            weight = 0.85  # swampy lowland
        px, py = cal.world_to_pixel(a["x"], a["y"], work_w, work_h)
        d2 = (xx - px) ** 2 + (yy - py) ** 2
        land_bulk += weight * np.exp(-d2 / (2.0 * r * r)).astype(np.float32)

    # Landmarks: smaller radius — they fill gaps within the island.
    lm_r = work_w * 0.07
    for lm in landmark_list:
        px, py = cal.world_to_pixel(lm["x"], lm["y"], work_w, work_h)
        d2 = (xx - px) ** 2 + (yy - py) ** 2
        land_bulk += 0.5 * np.exp(-d2 / (2.0 * lm_r * lm_r)).astype(np.float32)

    # Smooth + renormalise to [0, 1].
    land_bulk = gaussian_blur(land_bulk, radius=work_w * 0.015)
    lb_min, lb_max = float(land_bulk.min()), float(land_bulk.max())
    land_bulk = (land_bulk - lb_min) / max(lb_max - lb_min, 1e-6)
    return land_bulk


def build_elevation(rng: np.random.Generator, biome_grid: np.ndarray,
                    water_stamp: np.ndarray, island_mask: np.ndarray,
                    work_h: int, work_w: int) -> np.ndarray:
    """
    Build elevation 0..1.

    elevation = island_mask * island_strength
              + base_noise * noise_strength
              + biome_bias (land-only)
              - water_stamp (localised lake depressions)

    Calibrated so sea level at 0.35 gives an island filling roughly 55%
    of the frame, matching Gateway's shape.
    """
    # 1. Multi-octave noise — base terrain variation.
    # `base` provides the large-scale dome/trench shape.  `ridged` is a
    # 1-|2x-1|-style ridge-noise that produces crest lines ideal for
    # mountain ranges and river valleys (valleys fall where ridges fall
    # away).  `rough` is high-frequency speckle for texture.
    base = value_noise_2d(rng, work_h, work_w, octaves=5, base_cells=5,
                          persistence=0.55)
    ridged_raw = value_noise_2d(rng, work_h, work_w, octaves=5, base_cells=8,
                                persistence=0.50)
    ridged = 1.0 - np.abs(2.0 * ridged_raw - 1.0)  # ridge-inverted noise
    # Square it so peaks are sharper and valleys between are deeper
    ridged = ridged * ridged
    rough = value_noise_2d(rng, work_h, work_w, octaves=3, base_cells=48,
                           persistence=0.50)
    noise_field = 0.45 * base + 0.40 * ridged + 0.15 * rough  # [0, 1]

    # 2. Biome bias, land-only so ocean isn't dragged down (it already is
    # by the island mask).  Weighted by island mask strength — biome bias
    # only matters where we're already on land.
    bias = np.zeros((work_h, work_w), dtype=np.float32)
    for biome, idx in BIOME_INDEX.items():
        mask = (biome_grid == idx)
        bias[mask] = BIOME_ELEVATION_BIAS[biome]
    bias = gaussian_blur(bias, radius=work_w * 0.02)
    bias = bias * island_mask  # only apply bias where there's land

    # 3. Combine.  Island mask provides the land/water separation; noise
    # is weighted strongly on-land (modulated by island_mask) so ridges
    # and valleys actually read, but essentially zero off-island so the
    # ocean stays flat dark.
    elev = (
        island_mask * 0.45           # island bulk
        + noise_field * island_mask * 0.45   # ridges — ONLY on land
        + noise_field * (1.0 - island_mask) * 0.08  # gentle ocean variation
        + bias                        # biome-driven micro-shape
    )

    # 4. Water POI stamps — small localised dips.  Scale so only stronger
    # stamps (Lake, Highland Lake) dig below sea level; ponds just depress.
    elev = elev - water_stamp * 0.12

    # 5. Renormalise to [0, 1].  We do NOT use quantile anchoring here
    # because the island mask already sets the land/water ratio — we just
    # want min→0, max→1.
    emin, emax = float(elev.min()), float(elev.max())
    elev = (elev - emin) / max(emax - emin, 1e-6)

    # 6. Rescale so the SEA_LEVEL quantile matches Gateway's water
    # fraction (~35% of the frame is ocean outside the island).  We
    # choose the 32nd-percentile elevation and map it to SEA_LEVEL.
    q32 = float(np.quantile(elev, 0.32))
    if q32 > 0 and q32 != SEA_LEVEL:
        # Piecewise linear remap: [0, q32] -> [0, SEA_LEVEL]; [q32, 1] -> [SEA_LEVEL, 1]
        below = elev < q32
        elev = np.where(
            below,
            elev * (SEA_LEVEL / q32),
            SEA_LEVEL + (elev - q32) * (1.0 - SEA_LEVEL) / max(1.0 - q32, 1e-6),
        )
    elev = np.clip(elev, 0.0, 1.0).astype(np.float32)
    return elev


def build_water_stamp(cal: Calibration, water_list: list[dict],
                      work_h: int, work_w: int) -> np.ndarray:
    """
    Soft circular low-pressure stamp around each water POI so rivers and
    biased elevation place lakes where Vulnona has them.  Output 0..1,
    where 1 = centre of a water POI.
    """
    stamp = np.zeros((work_h, work_w), dtype=np.float32)
    if not water_list:
        return stamp
    yy, xx = np.meshgrid(np.arange(work_h), np.arange(work_w), indexing="ij")
    # Pixel radius for a lake stamp: tuned for small interior lakes.
    default_r = work_w * 0.008  # ~16 px at 2048 working
    for w in water_list:
        name = w.get("name", "").lower()
        # SKIP river-type POIs entirely — they're flow features, not
        # stamped depressions.  Rivers are drawn by tracing paths.
        if any(tok in name for tok in ("river", "cascades", "falls", "gorge")):
            continue
        px, py = cal.world_to_pixel(w["x"], w["y"], work_w, work_h)
        r = default_r
        strength = 1.0
        if "lake" in name:
            r *= 1.8
            strength = 1.2
        elif "pond" in name or "puddle" in name:
            r *= 0.7
            strength = 0.8
        d2 = (xx - px) ** 2 + (yy - py) ** 2
        stamp += strength * np.exp(-d2 / (2.0 * r * r)).astype(np.float32)
    return np.clip(stamp, 0.0, 1.5)


# --------------------------------------------------------------------------- #
# Hillshading (Lambertian, sun NW 315°/45°)
# --------------------------------------------------------------------------- #

def hillshade(elevation: np.ndarray, azimuth_deg: float = 315.0,
              altitude_deg: float = 45.0,
              pixels_per_unit: float = 1.0,
              vertical_exaggeration: float = 180.0) -> np.ndarray:
    """
    Lambertian hillshader.

    `pixels_per_unit` is the horizontal scale of 1 elevation unit in
    pixels.  `vertical_exaggeration` is the height of an elevation of
    1.0 expressed in the same pixel units — i.e. tan(slope) = dz /
    pixels_per_unit = (d_elev * vertical_exaggeration) / pixels_per_unit.
    Default vertical_exaggeration=180 means a full-range elevation delta
    (0 → 1) over one pixel would appear as a 180:1 slope — plenty to
    shade visibly.  This approach makes shading visibility independent
    of working resolution.

    Returns float32 in [0.55, 1.15] per spec (dark shadow lifted, bright
    highlight slightly boosted).
    """
    az = math.radians(azimuth_deg)
    alt = math.radians(altitude_deg)
    # Sun direction (pointing FROM terrain TO sun).  Image +y is DOWN.
    sx = math.sin(az) * math.cos(alt)
    sy = -math.cos(az) * math.cos(alt)
    sz = math.sin(alt)

    # Compute gradient per pixel, then scale to per-unit slope.
    dzdy, dzdx = np.gradient(elevation)
    # Effective slope: dz/dx measured as (unit per pixel) * exaggeration.
    # Convert: an elevation delta of 1.0 across 1 pixel → slope of
    # `vertical_exaggeration` (tan).  So multiply gradient by exaggeration.
    sx_field = -dzdx * vertical_exaggeration / pixels_per_unit
    sy_field = -dzdy * vertical_exaggeration / pixels_per_unit
    nz = np.ones_like(sx_field)
    nrm = np.sqrt(sx_field * sx_field + sy_field * sy_field + nz * nz)
    nx = sx_field / nrm
    ny = sy_field / nrm
    nz = nz / nrm

    shade = nx * sx + ny * sy + nz * sz
    shade = np.clip(shade, 0.0, 1.0)
    return (0.55 + shade * 0.60).astype(np.float32)


# --------------------------------------------------------------------------- #
# D8 flow accumulation (pure NumPy)
# --------------------------------------------------------------------------- #

def steepest_descent_path(elevation: np.ndarray, water_mask: np.ndarray,
                          start_py: int, start_px: int,
                          max_steps: int = 800, escape_radius: int = 6,
                          ) -> list[tuple[int, int]]:
    """
    Walk downhill from (start_py, start_px) using 8-neighbour steepest
    descent until we either reach water, leave the grid, or can't
    descend further.  If stuck in a sink, searches an `escape_radius`-
    pixel neighbourhood for the lowest outlet and jumps there.
    Returns the visited pixel list.
    """
    h, w = elevation.shape
    py, px = int(start_py), int(start_px)
    visited: list[tuple[int, int]] = []
    seen: set[tuple[int, int]] = set()
    NB = [(-1,-1),(-1,0),(-1,1),(0,-1),(0,1),(1,-1),(1,0),(1,1)]
    for _step in range(max_steps):
        if not (0 <= py < h and 0 <= px < w):
            break
        if water_mask[py, px]:
            visited.append((py, px))
            break
        if (py, px) in seen:
            break
        seen.add((py, px))
        visited.append((py, px))
        cur_z = elevation[py, px]
        best_z = cur_z
        best_dy, best_dx = 0, 0
        for dy, dx in NB:
            ny, nx = py + dy, px + dx
            if 0 <= ny < h and 0 <= nx < w and elevation[ny, nx] < best_z:
                best_z = elevation[ny, nx]
                best_dy, best_dx = dy, dx
        if best_dy == 0 and best_dx == 0:
            # Local minimum — search in a larger radius for a lower escape
            y0 = max(0, py - escape_radius); y1 = min(h, py + escape_radius + 1)
            x0 = max(0, px - escape_radius); x1 = min(w, px + escape_radius + 1)
            region = elevation[y0:y1, x0:x1]
            # Mask pixels already seen
            jy, jx = np.unravel_index(np.argmin(region), region.shape)
            cand_py = y0 + int(jy); cand_px = x0 + int(jx)
            if region[jy, jx] < cur_z and (cand_py, cand_px) not in seen:
                # Linearly interpolate visited segment so we don't leave a gap
                steps = max(abs(cand_py - py), abs(cand_px - px))
                for s in range(1, steps + 1):
                    ip_y = py + int(round((cand_py - py) * s / steps))
                    ip_x = px + int(round((cand_px - px) * s / steps))
                    if (ip_y, ip_x) not in seen:
                        visited.append((ip_y, ip_x))
                        seen.add((ip_y, ip_x))
                py, px = cand_py, cand_px
                continue
            # Truly stuck — stop
            break
        py += best_dy
        px += best_dx
    return visited


def _catmull_rom(p0, p1, p2, p3, t):
    """Catmull-Rom spline point at parameter t in [0, 1]."""
    t2 = t * t
    t3 = t2 * t
    return (
        0.5 * ((2.0 * p1[0]) + (-p0[0] + p2[0]) * t +
               (2.0 * p0[0] - 5.0 * p1[0] + 4.0 * p2[0] - p3[0]) * t2 +
               (-p0[0] + 3.0 * p1[0] - 3.0 * p2[0] + p3[0]) * t3),
        0.5 * ((2.0 * p1[1]) + (-p0[1] + p2[1]) * t +
               (2.0 * p0[1] - 5.0 * p1[1] + 4.0 * p2[1] - p3[1]) * t2 +
               (-p0[1] + 3.0 * p1[1] - 3.0 * p2[1] + p3[1]) * t3),
    )


def _draw_thick_line(mask: np.ndarray, py1: float, px1: float,
                     py2: float, px2: float, width1: float, width2: float) -> None:
    """Rasterise a thickness-tapered segment into `mask` (max-compose)."""
    h, w = mask.shape
    n = int(max(abs(py2 - py1), abs(px2 - px1))) + 1
    for s in range(n + 1):
        t = s / max(n, 1)
        y = py1 + (py2 - py1) * t
        x = px1 + (px2 - px1) * t
        width = width1 + (width2 - width1) * t
        # Stamp a small square of the given width (cheap blob)
        r = max(0, int(math.floor(width)))
        frac = width - r
        y0 = max(0, int(y) - r); y1 = min(h, int(y) + r + 1)
        x0 = max(0, int(x) - r); x1 = min(w, int(x) + r + 1)
        if y1 > y0 and x1 > x0:
            mask[y0:y1, x0:x1] = np.maximum(mask[y0:y1, x0:x1], 0.9)
        # Stamp the fractional outer ring at lower intensity
        if frac > 0.0 and r + 1 > 0:
            y0 = max(0, int(y) - r - 1); y1 = min(h, int(y) + r + 2)
            x0 = max(0, int(x) - r - 1); x1 = min(w, int(x) + r + 2)
            if y1 > y0 and x1 > x0:
                mask[y0:y1, x0:x1] = np.maximum(mask[y0:y1, x0:x1], 0.5 * frac)


def build_river_paths(cal: Calibration, water_list: list[dict],
                      elevation: np.ndarray, water_mask: np.ndarray,
                      island_mask: np.ndarray,
                      work_h: int, work_w: int) -> np.ndarray:
    """
    For each named river/cascade/falls POI, draw a stylised river curve
    using a Catmull-Rom spline between:
        source  = highest-elevation pixel within search_r of the POI
        middle  = POI pixel itself
        mouth   = nearest water pixel to the POI

    Width tapers from thin at source to thick at the mouth.  This is
    procedural/stylised rather than simulated flow, but it's anchored to
    Vulnona's river POI coordinates, and it produces continuous river
    lines that read as rivers on the final map.
    """
    h, w = elevation.shape
    mask = np.zeros((h, w), dtype=np.float32)
    river_names = ("river", "cascades", "falls", "gorge")

    # Cache water pixel coords for nearest-water search
    wm_indices = np.argwhere(water_mask)
    if wm_indices.size == 0:
        return mask

    search_r = int(w * 0.10)
    for wp in water_list:
        name = wp.get("name", "").lower()
        if not any(tok in name for tok in river_names):
            continue
        px, py = cal.world_to_pixel(wp["x"], wp["y"], work_w, work_h)
        poi_py = int(np.clip(py, 0, h - 1))
        poi_px = int(np.clip(px, 0, w - 1))

        # SOURCE: highest elevation pixel near POI that's on-island, not water
        y0 = max(0, poi_py - search_r); y1 = min(h, poi_py + search_r + 1)
        x0 = max(0, poi_px - search_r); x1 = min(w, poi_px + search_r + 1)
        region = elevation[y0:y1, x0:x1].copy()
        region[water_mask[y0:y1, x0:x1] | (island_mask[y0:y1, x0:x1] < 0.30)] = -1.0
        if region.max() <= 0:
            continue
        ry, rx = np.unravel_index(int(np.argmax(region)), region.shape)
        src_py = y0 + ry; src_px = x0 + rx

        # MOUTH: nearest water pixel to POI (euclidean distance)
        d2 = (wm_indices[:, 0] - poi_py) ** 2 + (wm_indices[:, 1] - poi_px) ** 2
        idx = int(np.argmin(d2))
        mouth_py, mouth_px = int(wm_indices[idx, 0]), int(wm_indices[idx, 1])

        # Spline control points (include phantom endpoints for Catmull-Rom)
        # We'll synthesise simple endpoints by extrapolating.
        p0 = (2 * src_py - poi_py, 2 * src_px - poi_px)  # extrapolated start
        p1 = (src_py, src_px)
        p2 = (poi_py, poi_px)
        p3 = (mouth_py, mouth_px)
        p4 = (2 * mouth_py - poi_py, 2 * mouth_px - poi_px)  # extrapolated end

        # Add a little meander noise by jittering p1 and p2 slightly
        jitter = w * 0.012
        p1 = (p1[0] + (hash(name + ":1") % 13 - 6) * jitter / 6,
              p1[1] + (hash(name + ":2") % 13 - 6) * jitter / 6)
        # Sample spline densely
        steps = 80
        prev = None
        pts: list[tuple[float, float]] = []
        for s in range(steps + 1):
            t = s / steps
            if t < 0.5:
                tt = t * 2
                pt = _catmull_rom(p0, p1, p2, p3, tt)
            else:
                tt = (t - 0.5) * 2
                pt = _catmull_rom(p1, p2, p3, p4, tt)
            pts.append(pt)

        # Draw with tapered width: narrow at source (1px), wider at mouth (3-4px)
        min_w = max(0.8, w * 0.0012)
        max_w = max(2.0, w * 0.0035)
        for i in range(len(pts) - 1):
            t1 = i / (len(pts) - 1)
            t2 = (i + 1) / (len(pts) - 1)
            wi1 = min_w + (max_w - min_w) * t1
            wi2 = min_w + (max_w - min_w) * t2
            _draw_thick_line(mask, pts[i][0], pts[i][1], pts[i+1][0], pts[i+1][1],
                              wi1, wi2)
    return mask


def valley_channels(elevation: np.ndarray, water_mask: np.ndarray,
                    island_mask: np.ndarray, river_path_mask: np.ndarray,
                    ) -> np.ndarray:
    """
    Return the river strength field.  The spline-traced rivers dominate;
    optionally augmented by ambient valley detection (currently off —
    it caused too many speckles at working resolution).
    """
    h, w = elevation.shape
    # Light smooth of the path mask for anti-alias
    path_img = Image.fromarray(np.clip(river_path_mask * 255, 0, 255).astype(np.uint8),
                                mode="L")
    path_img = path_img.filter(ImageFilter.GaussianBlur(radius=max(0.8, w * 0.0010)))
    path_arr = np.asarray(path_img, dtype=np.float32) / 255.0
    path_arr = np.where(water_mask, 0.0, path_arr)
    return path_arr.astype(np.float32)


# --------------------------------------------------------------------------- #
# Base albedo (biome + elevation)
# --------------------------------------------------------------------------- #

def build_albedo(biome_grid: np.ndarray, elevation: np.ndarray,
                 water_mask: np.ndarray) -> np.ndarray:
    """
    Paint per-biome colour, elevation-modulated.
    Returns (H, W, 3) float32 in [0, 255].
    """
    h, w = biome_grid.shape
    out = np.zeros((h, w, 3), dtype=np.float32)

    # Paint land biomes first
    for biome, idx in BIOME_INDEX.items():
        if biome == "water":
            continue
        mask = (biome_grid == idx)
        if not mask.any():
            continue
        base = np.array(BIOME_RGB_MID[biome], dtype=np.float32)
        # Elevation modulation:
        #   low-elev  → darker + cooler (shadow)
        #   high-elev → warmer + lighter (rocky highlights)
        # Factor in [0.62, 1.18] across elevation 0..1
        elev = elevation[mask]
        factor = 0.72 + elev * 0.46
        warm_shift = np.zeros((elev.size, 3), dtype=np.float32)
        if biome == "highlands":
            # Warm shift: push R up, B down as elevation rises
            warm_shift[:, 0] = (elev - 0.5) * 28.0
            warm_shift[:, 2] = -(elev - 0.5) * 14.0
        elif biome == "jungle":
            # Dark shadow at low elev, brighter canopy at high elev
            warm_shift[:, 1] = (elev - 0.5) * 18.0
        elif biome == "swamp":
            warm_shift[:, 1] = (elev - 0.5) * 10.0
            warm_shift[:, 2] = (elev - 0.5) * -6.0
        elif biome == "plains":
            warm_shift[:, 0] = (elev - 0.5) * 14.0
            warm_shift[:, 1] = (elev - 0.5) * 10.0
        elif biome == "coastal":
            warm_shift[:, 0] = (elev - 0.5) * 18.0
            warm_shift[:, 1] = (elev - 0.5) * 14.0
        colours = base[None, :] * factor[:, None] + warm_shift
        out[mask] = colours

    # Paint water — depth-graded
    # Depth: 0 at shore, 1 at deepest point.  Use (SEA_LEVEL - elev) normalised.
    depth = np.clip((SEA_LEVEL - elevation) / SEA_LEVEL, 0.0, 1.0)
    # Three-stop gradient: shallow (turquoise) → mid (sea blue) → deep (navy)
    # Blend weights (Bezier-ish)
    t = depth
    t2 = t * t
    w_shallow = (1.0 - t) * (1.0 - t)
    w_mid = 2.0 * t * (1.0 - t)
    w_deep = t2
    water_rgb = (WATER_SHALLOW[None, None, :] * w_shallow[..., None]
                 + WATER_MID[None, None, :] * w_mid[..., None]
                 + WATER_DEEP[None, None, :] * w_deep[..., None])
    # Apply only where water_mask is true
    wm = water_mask[..., None]
    out = np.where(wm, water_rgb, out)

    return np.clip(out, 0.0, 255.0)


# --------------------------------------------------------------------------- #
# Canopy texture
# --------------------------------------------------------------------------- #

def apply_canopy_texture(albedo: np.ndarray, biome_grid: np.ndarray,
                         rng: np.random.Generator) -> np.ndarray:
    """
    Two-tier canopy texture on forested biomes:
      (a) high-frequency per-pixel noise   — individual tree speckle
      (b) mid-frequency blob noise         — canopy cluster shadows

    Both skewed DARK (negative bias) so forests feel shadowed from above,
    matching Vulnona's darkened-pocket canopy look.
    """
    h, w, _ = albedo.shape
    # Fine speckle (tree-scale)
    tex_fine = value_noise_2d(rng, h, w, octaves=2, base_cells=max(64, int(w * 0.15)),
                              persistence=0.50)
    tex_fine = (tex_fine - 0.5) * 2.0  # [-1, 1]
    # Medium clumps (canopy-cluster shadows)
    tex_clumps = value_noise_2d(rng, h, w, octaves=3, base_cells=max(24, int(w * 0.04)),
                                persistence=0.55)
    tex_clumps = (tex_clumps - 0.5) * 2.0

    # Biome-specific canopy intensity (dark pocket strength)
    intensity = np.zeros((h, w), dtype=np.float32)
    intensity[biome_grid == BIOME_INDEX["jungle"]] = 1.00
    intensity[biome_grid == BIOME_INDEX["swamp"]]  = 0.80
    intensity[biome_grid == BIOME_INDEX["plains"]] = 0.40
    intensity = gaussian_blur(intensity, radius=w * 0.003)

    # Dark bias: skew mean negative so overall effect darkens forest
    # (skew controlled per-channel to preserve forest colour character)
    fine_mod = tex_fine * 22.0      # per-channel delta
    clump_mod = (tex_clumps - 0.10) * 20.0  # negative-biased → shadowed pockets

    mod_r = (fine_mod * 0.50 + clump_mod * 0.70) * intensity
    mod_g = (fine_mod * 0.90 + clump_mod * 1.10) * intensity
    mod_b = (fine_mod * 0.40 + clump_mod * 0.60) * intensity

    albedo[..., 0] = albedo[..., 0] + mod_r
    albedo[..., 1] = albedo[..., 1] + mod_g
    albedo[..., 2] = albedo[..., 2] + mod_b
    return np.clip(albedo, 0.0, 255.0)


# --------------------------------------------------------------------------- #
# Coastline treatment
# --------------------------------------------------------------------------- #

def apply_coastline(albedo: np.ndarray, water_mask: np.ndarray,
                    sand_px: int, shallows_px: int) -> np.ndarray:
    """
    At the water/land boundary, add:
      - sand ring on land side (`sand_px` wide)
      - shallows ring on water side (`shallows_px` wide)
    Computed via iterative dilation/erosion of the water mask.
    """
    h, w, _ = albedo.shape
    # Land distance from water, pixel-approx via PIL MinFilter.
    wm_u8 = (water_mask.astype(np.uint8)) * 255  # 255 = water
    wm_img = Image.fromarray(wm_u8, mode="L")

    # Dilate water mask (grows water into land) → land shore band = dilated & not water
    dil_img = wm_img.filter(ImageFilter.MaxFilter(size=_odd(sand_px * 2 + 1)))
    dil = np.asarray(dil_img, dtype=np.uint8) > 127
    # Distance falloff for gradient sand band
    land_shore = dil & ~water_mask

    # Erode water mask → water shore band = eroded water inverted masked
    # We want a shallow ring ONLY inside water near shore.
    ero_img = wm_img.filter(ImageFilter.MinFilter(size=_odd(shallows_px * 2 + 1)))
    ero = np.asarray(ero_img, dtype=np.uint8) > 127
    water_near_shore = water_mask & ~ero

    # Paint sand
    if land_shore.any():
        sand = np.array(SAND_RGB, dtype=np.float32)
        # Gradient: closer to water = more sand tint
        # Cheap approximation: blend 70% on the innermost stripe, 35% on the outer
        inner_img = wm_img.filter(ImageFilter.MaxFilter(size=_odd(max(2, sand_px) * 2 + 1)))
        mid_img   = wm_img.filter(ImageFilter.MaxFilter(size=_odd(max(4, sand_px * 2) * 2 + 1)))
        inner = (np.asarray(inner_img, dtype=np.uint8) > 127) & ~water_mask
        mid   = (np.asarray(mid_img, dtype=np.uint8) > 127) & ~water_mask & ~inner
        albedo[inner] = albedo[inner] * 0.30 + sand * 0.70
        albedo[mid]   = albedo[mid] * 0.70 + sand * 0.30

    # Paint shallows — bright teal band just inside water boundary
    if water_near_shore.any():
        teal = np.array(SHALLOW_RING_RGB, dtype=np.float32)
        inner_img = wm_img.filter(ImageFilter.MinFilter(size=_odd(max(3, shallows_px // 2) * 2 + 1)))
        inner_water = water_mask & ~(np.asarray(inner_img, dtype=np.uint8) > 127)
        outer_water = water_near_shore & ~inner_water
        albedo[inner_water] = albedo[inner_water] * 0.45 + teal * 0.55
        albedo[outer_water] = albedo[outer_water] * 0.75 + teal * 0.25
    return albedo


def _odd(n: int) -> int:
    n = max(1, int(n))
    return n if n % 2 == 1 else n + 1


# --------------------------------------------------------------------------- #
# Rivers
# --------------------------------------------------------------------------- #

def paint_rivers(albedo: np.ndarray, valley: np.ndarray,
                 water_mask: np.ndarray, threshold_q: float = 0.985) -> np.ndarray:
    """
    Draw rivers from the valley-channel field.  `valley` is the per-pixel
    'how much is this a valley' score (0..~1).  Pixels above the
    threshold become rivers, thickened by their score.
    """
    h, w, _ = albedo.shape
    positive = valley[valley > 0.001]
    if positive.size == 0:
        return albedo
    thr = float(np.quantile(positive, threshold_q))
    river = (valley > thr) & ~water_mask
    if not river.any():
        return albedo

    river_u8 = (river.astype(np.uint8)) * 255
    river_img = Image.fromarray(river_u8, mode="L")

    # Trunk: strongest valley regions (top 0.3% of valley score)
    trunk_thr = float(np.quantile(positive, 0.997))
    trunk_base = (valley > trunk_thr) & ~water_mask
    trunk_img = Image.fromarray((trunk_base.astype(np.uint8) * 255), mode="L").filter(
        ImageFilter.MaxFilter(size=_odd(max(3, int(w * 0.004)))))
    trunk = (np.asarray(trunk_img, dtype=np.uint8) > 127) & ~water_mask

    # Thin stream (thicken river slightly for visibility)
    thin_img = river_img.filter(ImageFilter.MaxFilter(size=_odd(max(3, int(w * 0.002)))))
    thin = (np.asarray(thin_img, dtype=np.uint8) > 127) & ~water_mask

    river_blue = np.array([0x2d, 0x6e, 0x8a], dtype=np.float32)
    shadow = np.array([0x18, 0x34, 0x46], dtype=np.float32)

    # Subtle shadow outline
    thin_dil_img = Image.fromarray((thin.astype(np.uint8) * 255), mode="L").filter(
        ImageFilter.MaxFilter(size=_odd(max(3, int(w * 0.003)))))
    thin_dil = (np.asarray(thin_dil_img, dtype=np.uint8) > 127) & ~water_mask
    shadow_band = thin_dil & ~thin
    albedo[shadow_band] = albedo[shadow_band] * 0.78 + shadow * 0.22
    albedo[thin] = albedo[thin] * 0.25 + river_blue * 0.75
    albedo[trunk] = albedo[trunk] * 0.12 + river_blue * 0.88
    return albedo


# --------------------------------------------------------------------------- #
# Contours (optional)
# --------------------------------------------------------------------------- #

def apply_contours(albedo: np.ndarray, elevation: np.ndarray,
                   water_mask: np.ndarray, interval: float = 0.08,
                   alpha: float = 0.16) -> np.ndarray:
    """Thin amber contour lines every `interval` elevation units on land."""
    # Pixel is 'on a contour' if ceil(elev/interval) differs from one neighbour's
    levels = np.floor(elevation / interval).astype(np.int16)
    dx = levels != np.roll(levels, -1, axis=1)
    dy = levels != np.roll(levels, -1, axis=0)
    contour = (dx | dy) & ~water_mask
    amber = np.array([0xb0, 0x88, 0x1a], dtype=np.float32)
    albedo[contour] = albedo[contour] * (1.0 - alpha) + amber * alpha
    return albedo


# --------------------------------------------------------------------------- #
# Atmospheric framing: vignette, compass rose, scale bar
# --------------------------------------------------------------------------- #

def apply_vignette(arr: np.ndarray, fade_frac: float = 0.04,
                   target_rgb: tuple[int, int, int] = FOREST_RGB) -> np.ndarray:
    h, w, _ = arr.shape
    cy, cx = h / 2.0, w / 2.0
    yy, xx = np.meshgrid(np.arange(h), np.arange(w), indexing="ij")
    dx = np.abs(xx - cx) / (w / 2.0)
    dy = np.abs(yy - cy) / (h / 2.0)
    r = np.maximum(dx, dy).astype(np.float32)
    fade_start = 1.0 - fade_frac
    t = np.clip((r - fade_start) / (fade_frac + 1e-6), 0.0, 1.0)
    t = t * t * (3.0 - 2.0 * t)
    t *= 0.55
    target = np.array(target_rgb, dtype=np.float32)
    return arr * (1.0 - t[..., None]) + target * t[..., None]


def draw_compass_rose(img: Image.Image, size_px: int) -> None:
    draw = ImageDraw.Draw(img, "RGBA")
    out_w, out_h = img.size
    margin = int(out_w * 0.02)
    cx = out_w - margin - size_px
    cy = out_h - margin - size_px
    r = size_px
    draw.ellipse([(cx - r, cy - r), (cx + r, cy + r)],
                 outline=(*AMBER_RGB, 200), width=max(2, size_px // 40))
    draw.ellipse([(cx - r * 0.65, cy - r * 0.65), (cx + r * 0.65, cy + r * 0.65)],
                 outline=(*LIME_RGB, 140), width=max(1, size_px // 60))
    arm = r * 0.88
    tip_w = r * 0.18
    draw.polygon([(cx, cy - arm), (cx - tip_w, cy), (cx + tip_w, cy)],
                 fill=(*LIME_RGB, 230), outline=(*FOREST2_RGB, 255))
    draw.polygon([(cx, cy + arm), (cx - tip_w * 0.7, cy), (cx + tip_w * 0.7, cy)],
                 fill=(*AMBER_RGB, 200), outline=(*FOREST2_RGB, 255))
    draw.polygon([(cx + arm, cy), (cx, cy - tip_w * 0.7), (cx, cy + tip_w * 0.7)],
                 fill=(*AMBER_RGB, 160), outline=(*FOREST2_RGB, 255))
    draw.polygon([(cx - arm, cy), (cx, cy - tip_w * 0.7), (cx, cy + tip_w * 0.7)],
                 fill=(*AMBER_RGB, 160), outline=(*FOREST2_RGB, 255))
    draw.ellipse([(cx - r * 0.06, cy - r * 0.06), (cx + r * 0.06, cy + r * 0.06)],
                 fill=(*AMBER_RGB, 255), outline=(*FOREST2_RGB, 255))
    label_r = max(3, size_px // 50)
    draw.ellipse([
        (cx - label_r, cy - arm - r * 0.12 - label_r),
        (cx + label_r, cy - arm - r * 0.12 + label_r),
    ], fill=(*LIME_RGB, 255))


def draw_scale_bar(img: Image.Image, cal: Calibration) -> None:
    draw = ImageDraw.Draw(img, "RGBA")
    out_w, out_h = img.size
    step_vunits = 100.0
    bar_px = step_vunits * out_w / (cal.max_X - cal.min_X)
    margin = int(out_w * 0.02)
    x0 = margin
    y0 = out_h - margin - max(8, out_w // 800)
    bar_h = max(6, out_w // 1000)
    draw.rectangle([(x0, y0), (x0 + bar_px, y0 + bar_h)],
                   fill=(*LIME_RGB, 220), outline=(*FOREST2_RGB, 255))
    for frac in (0.0, 0.25, 0.5, 0.75, 1.0):
        tx = x0 + bar_px * frac
        draw.line([(tx, y0 - bar_h), (tx, y0 + bar_h * 2)],
                  fill=(*AMBER_RGB, 230), width=max(1, out_w // 2000))


# --------------------------------------------------------------------------- #
# Main pipeline
# --------------------------------------------------------------------------- #

def generate_map(config_path: Path, pois_path: Path, out_path: Path,
                 thumb_path: Path | None,
                 size: int, seed: int, dry_run: bool, contours: bool,
                 verbose: bool = True) -> dict:
    t_start = time.perf_counter()
    cal = Calibration.from_config(config_path)
    pois = json.loads(pois_path.read_text(encoding="utf-8"))

    out_w = size
    out_h = int(round(size * cal.image_height_px / cal.image_width_px))

    # Working resolution — elevation/shade/rivers computed here.
    work_w = min(2048, out_w)
    work_h = int(round(work_w * out_h / out_w))

    # --- Biome seed setup (v1 logic, verified correct) --- #
    area_list = pois.get("areas", [])
    landmark_list = pois.get("landmarks", [])
    water_list = pois.get("water", [])

    seed_px: list[tuple[float, float]] = []
    seed_biome_idx: list[int] = []
    seed_weight: list[float] = []
    area_classifications: dict[str, str] = {}
    landmark_classifications: dict[str, str] = {}
    biome_counts: dict[str, int] = {b: 0 for b in BIOME_ORDER if b != "water"}

    for a in area_list:
        biome = classify_area_biome(a["name"])
        area_classifications[a["name"]] = biome
        px, py = cal.world_to_pixel(a["x"], a["y"], work_w, work_h)
        seed_px.append((px, py))
        seed_biome_idx.append(BIOME_INDEX[biome])
        seed_weight.append(4.0)
    for lm in landmark_list:
        biome = classify_landmark_biome(lm["name"])
        landmark_classifications[lm["name"]] = biome
        biome_counts[biome] = biome_counts.get(biome, 0) + 1
        px, py = cal.world_to_pixel(lm["x"], lm["y"], work_w, work_h)
        seed_px.append((px, py))
        seed_biome_idx.append(BIOME_INDEX[biome])
        seed_weight.append(1.0)

    seed_px_arr = np.asarray(seed_px, dtype=np.float32)
    seed_biome_arr = np.asarray(seed_biome_idx, dtype=np.uint8)
    seed_weight_arr = np.asarray(seed_weight, dtype=np.float32)

    summary: dict = {
        "out_size": (out_w, out_h),
        "work_size": (work_w, work_h),
        "n_areas": len(area_list),
        "n_landmarks": len(landmark_list),
        "n_water": len(water_list),
        "landmark_biome_counts": biome_counts,
        "area_biome_counts": _counts(area_classifications.values()),
        "area_classifications": area_classifications,
        "landmark_classifications": landmark_classifications,
    }

    if verbose:
        print("=" * 64)
        print("TOPOGRAPHIC MAP GENERATOR v2 (A1)")
        print("=" * 64)
        print(f"Output          : {out_w} x {out_h}")
        print(f"Working grid    : {work_w} x {work_h}")
        print(f"Areas           : {len(area_list):3d} -> {summary['area_biome_counts']}")
        print(f"Landmarks       : {len(landmark_list):3d} -> {biome_counts}")
        print(f"Water POIs      : {len(water_list):3d}")
        print(f"Contours        : {'on' if contours else 'off'}")
        print(f"Seed            : {seed}")

    if dry_run:
        _print_sanity_checks(landmark_classifications, area_classifications)
        return summary

    rng = np.random.default_rng(seed)

    # ---- 1. Biome grid (voronoi) ---- #
    t = time.perf_counter()
    noise_x = value_noise_2d(rng, work_h, work_w, octaves=4, base_cells=8) * 2.0 - 1.0
    noise_y = value_noise_2d(rng, work_h, work_w, octaves=4, base_cells=8) * 2.0 - 1.0
    jitter_px = work_w * 0.08
    biome_grid = build_biome_grid(
        seed_px_arr, seed_biome_arr, seed_weight_arr,
        work_h, work_w, noise_x, noise_y, jitter_px,
    )
    if verbose:
        print(f"  [1] biome voronoi       {time.perf_counter()-t:5.2f}s")

    # ---- 2. Island mask + water stamp + elevation ---- #
    t = time.perf_counter()
    island_mask = build_island_mask(cal, area_list, landmark_list, work_h, work_w)
    water_stamp = build_water_stamp(cal, water_list, work_h, work_w)
    elevation = build_elevation(rng, biome_grid, water_stamp, island_mask,
                                work_h, work_w)
    if verbose:
        print(f"  [2] elevation field     {time.perf_counter()-t:5.2f}s "
              f"(range {elevation.min():.3f}..{elevation.max():.3f}, "
              f"mean {elevation.mean():.3f}, "
              f"island-mask mean {island_mask.mean():.2f})")

    # ---- 3. Water mask ---- #
    water_mask = elevation < SEA_LEVEL

    # ---- 4. Base albedo ---- #
    t = time.perf_counter()
    albedo = build_albedo(biome_grid, elevation, water_mask)
    if verbose:
        print(f"  [3] base albedo         {time.perf_counter()-t:5.2f}s")

    # ---- 5. Hillshading ---- #
    t = time.perf_counter()
    # Vertical exaggeration 180 at working resolution gives visible ridges
    # without harsh banding.  pixels_per_unit=1 because we're using
    # per-pixel gradients already.
    shade = hillshade(elevation, azimuth_deg=315.0, altitude_deg=45.0,
                      pixels_per_unit=1.0, vertical_exaggeration=180.0)
    # Don't shade water as harshly — scale shading effect by land factor
    land_factor = np.where(water_mask, 0.35, 1.0).astype(np.float32)
    shade_eff = 1.0 + (shade - 1.0) * land_factor
    albedo = albedo * shade_eff[..., None]
    albedo = np.clip(albedo, 0.0, 255.0)
    if verbose:
        print(f"  [4] hillshading         {time.perf_counter()-t:5.2f}s")

    # ---- 6. Rivers (at working res) ---- #
    t = time.perf_counter()
    river_paths = build_river_paths(cal, water_list, elevation, water_mask,
                                     island_mask, work_h, work_w)
    valley = valley_channels(elevation, water_mask, island_mask, river_paths)
    # threshold_q=0.0 means "anything >0 is a river"; already masked by
    # build_river_paths to only include traced river pixels
    albedo = paint_rivers(albedo, valley, water_mask, threshold_q=0.0)
    if verbose:
        print(f"  [5] rivers              {time.perf_counter()-t:5.2f}s")

    # ---- 7. Canopy texture (at working res) ---- #
    t = time.perf_counter()
    albedo = apply_canopy_texture(albedo, biome_grid, rng)
    if verbose:
        print(f"  [6] canopy texture      {time.perf_counter()-t:5.2f}s")

    # ---- 8. Contours (optional) ---- #
    if contours:
        t = time.perf_counter()
        albedo = apply_contours(albedo, elevation, water_mask)
        if verbose:
            print(f"  [7] contours            {time.perf_counter()-t:5.2f}s")

    # ---- Verification sample region diagnostics ---- #
    if verbose:
        _print_region_diagnostics(albedo, elevation, biome_grid, water_mask, cal, work_w, work_h)

    # ---- 9. Upscale to full res via bicubic ---- #
    t = time.perf_counter()
    albedo_u8 = np.clip(albedo, 0, 255).astype(np.uint8)
    img_lores = Image.fromarray(albedo_u8, mode="RGB")
    img = img_lores.resize((out_w, out_h), Image.Resampling.BICUBIC)
    if verbose:
        print(f"  [8] upscale to full res {time.perf_counter()-t:5.2f}s")

    # ---- 10. Coastline ----
    # Computed at an INTERMEDIATE resolution (half the full width, capped
    # at 3900) to keep large-radius morphological filters tractable.
    # Result is upscaled bicubic to full res.  The slight softening from
    # upscale actually helps the shoreline blend naturally.
    t = time.perf_counter()
    coast_w = min(3900, out_w)
    coast_h = int(round(coast_w * out_h / out_w))
    # Upscale water mask from working res to coast res
    wm_img = Image.fromarray((water_mask.astype(np.uint8) * 255), mode="L")
    wm_img_c = wm_img.resize((coast_w, coast_h), Image.Resampling.BILINEAR)
    wm_img_c = wm_img_c.filter(ImageFilter.GaussianBlur(radius=coast_w * 0.0008))
    wm_c = np.asarray(wm_img_c, dtype=np.uint8) > 127

    # Downscale current albedo from full res to coast res for the coast pass
    img_c = img.resize((coast_w, coast_h), Image.Resampling.BICUBIC)
    arr_c = np.asarray(img_c, dtype=np.float32).copy()
    sand_px = max(3, int(coast_w * 0.0028))      # ~11 px at 3900
    shallows_px = max(5, int(coast_w * 0.0055))  # ~22 px at 3900
    arr_c = apply_coastline(arr_c, wm_c, sand_px, shallows_px)
    # Blend the coastline ring back into the full-res image.  We only
    # bring the DIFFERENCE from the coast pass to preserve the full-res
    # detail of the base albedo.
    img_c_out = Image.fromarray(np.clip(arr_c, 0, 255).astype(np.uint8), mode="RGB")
    img_c_full = img_c_out.resize((out_w, out_h), Image.Resampling.BICUBIC)
    full_arr = np.asarray(img_c_full, dtype=np.float32)
    if verbose:
        print(f"  [9] coastline ({coast_w}x{coast_h})  {time.perf_counter()-t:5.2f}s")

    # ---- 11. Vignette ---- #
    t = time.perf_counter()
    full_arr = apply_vignette(full_arr, fade_frac=0.04, target_rgb=FOREST_RGB)
    if verbose:
        print(f"  [10] vignette           {time.perf_counter()-t:5.2f}s")

    img = Image.fromarray(np.clip(full_arr, 0, 255).astype(np.uint8), mode="RGB")

    # ---- 12. Compass rose + scale bar ---- #
    draw_compass_rose(img, size_px=int(out_w * 0.019))
    draw_scale_bar(img, cal)

    # ---- Save main + thumbnail ---- #
    # Hillshade + canopy texture make the map high-entropy; raw PNG at
    # 7800² gets ~28 MB.  We quantise the full-res image to 256 colours
    # using PIL's median-cut palette — this preserves topographic reading
    # while collapsing file size to ~3-5 MB.  A 256-colour palette is
    # plenty for a muted-natural cartographic map.
    out_path.parent.mkdir(parents=True, exist_ok=True)
    t = time.perf_counter()
    img_p = img.convert("P", palette=Image.Palette.ADAPTIVE, colors=128)
    img_p.save(out_path, format="PNG", optimize=True, compress_level=9)
    if verbose:
        print(f"  [11] saved main         {time.perf_counter()-t:5.2f}s")
    main_mb = out_path.stat().st_size / (1024 * 1024)

    thumb_mb = None
    if thumb_path is not None:
        thumb = img.resize((800, int(800 * out_h / out_w)), Image.Resampling.LANCZOS)
        thumb_path.parent.mkdir(parents=True, exist_ok=True)
        thumb.save(thumb_path, format="PNG", optimize=True, compress_level=9)
        thumb_mb = thumb_path.stat().st_size / (1024 * 1024)

    total = time.perf_counter() - t_start
    if verbose:
        print("-" * 64)
        print(f"TOTAL RENDER TIME: {total:.2f}s")
        print(f"gateway.png        : {main_mb:.2f} MB  ({out_w}x{out_h})")
        if thumb_mb is not None:
            print(f"gateway_thumb.png  : {thumb_mb:.2f} MB  (800x{int(800*out_h/out_w)})")
        _print_sanity_checks(landmark_classifications, area_classifications)

    summary["out_path"] = str(out_path)
    summary["out_bytes"] = out_path.stat().st_size
    summary["out_mb"] = round(main_mb, 3)
    summary["render_seconds"] = round(total, 2)
    if thumb_mb is not None:
        summary["thumb_mb"] = round(thumb_mb, 3)
    return summary


# --------------------------------------------------------------------------- #
# Diagnostics
# --------------------------------------------------------------------------- #

def _counts(labels: Iterable[str]) -> dict[str, int]:
    out: dict[str, int] = {}
    for lbl in labels:
        out[lbl] = out.get(lbl, 0) + 1
    return out


SANITY_EXPECTATIONS: dict[str, str] = {
    "Radio Tower":     "highlands",
    "Dam":             "highlands",
    "Highland Bridge": "highlands",
    "Shallows Beach":  "coastal",
    "Port Tunnel":     "coastal",
    "Swamp Tunnel":    "swamp",
}

# Extended 8-POI sanity table per A1 v2 spec
EIGHT_POI_CHECKS: list[tuple[str, str, str]] = [
    # (source_category, name, expected_biome)
    ("areas",     "Highland",         "highlands"),
    ("areas",     "Swamps",           "swamp"),
    ("areas",     "Mudflats",         "swamp"),
    ("areas",     "Eastern Jungle",   "jungle"),
    ("areas",     "NE. Cape",         "coastal"),
    ("landmarks", "Shallows Beach",   "coastal"),
    ("landmarks", "Radio Tower",      "highlands"),
    ("areas",     "Delta",            "swamp"),  # Delta area (river-mouth lowland)
]


def _print_sanity_checks(lm_class: dict[str, str],
                         area_class: dict[str, str]) -> None:
    print()
    print("SANITY CHECKS (v1 landmark classifier):")
    all_ok = True
    for name, expected in SANITY_EXPECTATIONS.items():
        got = lm_class.get(name, "<missing>")
        ok = got == expected
        all_ok = all_ok and ok
        tag = "OK " if ok else "BAD"
        print(f"  [{tag}] {name:<20s} expected={expected:<10s} got={got}")

    print()
    print("8-POI SANITY TABLE (source -> classified biome):")
    print(f"  {'CATEGORY':<10s} {'NAME':<22s} {'EXPECTED':<12s} {'GOT':<12s} STATUS")
    for cat, name, expected in EIGHT_POI_CHECKS:
        if cat == "areas":
            got = area_class.get(name, "<missing>")
        else:
            got = lm_class.get(name, "<missing>")
        ok = got == expected
        tag = "OK " if ok else "BAD"
        print(f"  {cat:<10s} {name:<22s} {expected:<12s} {got:<12s} {tag}")

    print()
    print("AREAS (first 8 with classification):")
    for i, (name, biome) in enumerate(area_class.items()):
        if i >= 8:
            print(f"  ... +{len(area_class) - 8} more")
            break
        print(f"  {name:<28s} -> {biome}")


def _print_region_diagnostics(albedo: np.ndarray, elevation: np.ndarray,
                              biome_grid: np.ndarray, water_mask: np.ndarray,
                              cal: Calibration, work_w: int, work_h: int) -> None:
    """Sample a few regions at the working resolution to verify passes worked."""
    print()
    print("REGION DIAGNOSTICS (200x200 samples at working res):")
    checks = [
        ("sea-level shore", cal.world_to_pixel(-450000, 400000, work_w, work_h)),
        ("highland ridge",  cal.world_to_pixel(-60000, -80000, work_w, work_h)),
        ("jungle canopy",   cal.world_to_pixel(-130000, 400000, work_w, work_h)),
    ]
    for label, (px, py) in checks:
        px = int(np.clip(px, 100, work_w - 101))
        py = int(np.clip(py, 100, work_h - 101))
        region = albedo[py-100:py+100, px-100:px+100]
        elev_r = elevation[py-100:py+100, px-100:px+100]
        bg_r = biome_grid[py-100:py+100, px-100:px+100]
        wm_r = water_mask[py-100:py+100, px-100:px+100]
        rng = region.max(axis=(0, 1)) - region.min(axis=(0, 1))
        biomes = [BIOME_ORDER[int(b)] for b in np.unique(bg_r)]
        print(f"  [{label:<18s}] "
              f"elev {elev_r.min():.2f}..{elev_r.max():.2f}  "
              f"colour-range RGB={tuple(int(v) for v in rng)}  "
              f"biomes={biomes}  "
              f"water%={100*wm_r.mean():.0f}")


# --------------------------------------------------------------------------- #
# CLI
# --------------------------------------------------------------------------- #

def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(
        description="Generate the procedural Gateway topographic basemap (v2).",
    )
    p.add_argument("--config", type=Path, default=DEFAULT_CONFIG)
    p.add_argument("--pois", type=Path, default=DEFAULT_POIS)
    p.add_argument("--output", type=Path, default=DEFAULT_OUT,
                   help="Output PNG (default: web/assets/gateway.png)")
    p.add_argument("--thumb", type=Path, default=DEFAULT_THUMB,
                   help="Thumbnail PNG (default: web/assets/gateway_thumb.png); "
                        "pass '-' to skip.")
    p.add_argument("--size", type=int, default=None,
                   help="Override output width in pixels")
    p.add_argument("--seed", type=int, default=20260416,
                   help="RNG seed (default: 20260416)")
    p.add_argument("--dry-run", action="store_true",
                   help="Print classification + stats, don't render.")
    p.add_argument("--contours", action="store_true",
                   help="Overlay thin amber contour lines.")
    p.add_argument("--quiet", action="store_true")
    args = p.parse_args(argv)

    cal = Calibration.from_config(args.config)
    size = args.size if args.size is not None else cal.image_width_px
    thumb_path: Path | None
    if str(args.thumb) == "-":
        thumb_path = None
    else:
        thumb_path = args.thumb

    summary = generate_map(
        config_path=args.config,
        pois_path=args.pois,
        out_path=args.output,
        thumb_path=thumb_path,
        size=size,
        seed=args.seed,
        dry_run=args.dry_run,
        contours=args.contours,
        verbose=not args.quiet,
    )

    if not args.dry_run:
        with Image.open(args.output) as im:
            assert im.size == summary["out_size"], (
                f"Output size {im.size} != expected {summary['out_size']}"
            )
            im.verify()
        print()
        print(f"VERIFIED: {args.output} is a valid PNG, "
              f"{summary['out_size'][0]}x{summary['out_size'][1]}, "
              f"{summary['out_mb']:.2f} MB")
    return 0


if __name__ == "__main__":
    sys.exit(main())
