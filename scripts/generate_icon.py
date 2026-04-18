"""
generate_icon.py - generate web/assets/icon.ico for the app + executable.

Produces a multi-resolution .ico file (16, 32, 48, 64, 128, 256 px)
embedded in the PyInstaller .exe via the spec's `icon=` kwarg. The
design mirrors the in-app player marker (hot-pink GPS puck with
directional kite arrow on a dark forest background) so the app icon
looks consistent with what you see on the map.

Run once after the app's palette changes, or if icon.ico is missing:
    python scripts/generate_icon.py

Dependencies: Pillow (already required for OCR screen capture).
"""
from __future__ import annotations

import math
from pathlib import Path

from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parent.parent
OUT_PATH = ROOT / "web" / "assets" / "icon.ico"

# Brand colors — matches --player-color (hot pink) + dark forest basemap
# + the lime migration accent.
BG_DARK = (18, 24, 20)         # near-black forest
BG_RING = (46, 88, 56)         # --forest-green
KITE_FILL = (255, 61, 192)     # --player-color / --player-pink
KITE_GLOW = (255, 139, 222)    # --player-pink-lt
DOT_CORE = (255, 255, 255)     # white GPS-puck highlight
DOT_RING = (255, 61, 192)      # pink ring matching kite
DOT_SHADOW = (26, 0, 18)       # --player-ink


def draw_icon(size: int) -> Image.Image:
    """Render the Isle Overlay marker icon at `size` px."""
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    d = ImageDraw.Draw(img, "RGBA")

    cx, cy = size / 2, size / 2
    outer_r = size / 2 - 1

    # 1. Dark rounded background disc.
    d.ellipse(
        [(cx - outer_r, cy - outer_r), (cx + outer_r, cy + outer_r)],
        fill=BG_DARK,
        outline=BG_RING,
        width=max(1, size // 32),
    )

    # 2. Lime accent ring (subtle — just a dashed compass hint at larger sizes).
    if size >= 48:
        inset = size * 0.10
        d.ellipse(
            [(cx - outer_r + inset, cy - outer_r + inset),
             (cx + outer_r - inset, cy + outer_r - inset)],
            outline=(126, 207, 74, 64),  # lime, very faint
            width=max(1, size // 48),
        )

    # 3. Kite / directional arrow — hot pink, pointing up (the "heading
    #    arrow" from the player marker). Triangular kite with a
    #    tail-notch cut out: (0,-top) -> (right,mid) -> (0, notch) -> (-right, mid).
    top = -size * 0.33
    right = size * 0.23
    mid = size * 0.08
    notch = size * 0.00
    kite = [
        (cx + 0, cy + top),
        (cx + right, cy + mid),
        (cx + 0, cy + notch),
        (cx - right, cy + mid),
    ]
    # Soft outer glow (bigger pink halo).
    if size >= 32:
        glow = [
            (cx + 0, cy + top * 1.08),
            (cx + right * 1.15, cy + mid * 1.15),
            (cx + 0, cy + notch),
            (cx - right * 1.15, cy + mid * 1.15),
        ]
        d.polygon(glow, fill=(255, 61, 192, 72))
    # Main kite fill.
    d.polygon(kite, fill=KITE_FILL, outline=KITE_GLOW)

    # 4. GPS puck dot at the kite's pivot (slightly below kite's bottom).
    dot_r = size * 0.13
    dot_cy = cy + size * 0.12
    # Shadow
    d.ellipse(
        [(cx - dot_r, dot_cy - dot_r + 1), (cx + dot_r, dot_cy + dot_r + 1)],
        fill=DOT_SHADOW,
    )
    # Ring
    d.ellipse(
        [(cx - dot_r, dot_cy - dot_r), (cx + dot_r, dot_cy + dot_r)],
        fill=DOT_RING,
    )
    # Core highlight
    core_r = dot_r * 0.55
    d.ellipse(
        [(cx - core_r, dot_cy - core_r - 1), (cx + core_r, dot_cy + core_r - 1)],
        fill=DOT_CORE,
    )

    return img


def main() -> int:
    OUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    sizes = [16, 24, 32, 48, 64, 128, 256]

    # Render each size individually — drawing at the final pixel size
    # gives sharper results than letting Pillow downscale from 256px
    # (especially for the 16/24 taskbar sizes where anti-aliasing matters).
    # Pass the LARGEST image first; Pillow's ICO writer uses that as the
    # default and bundles the rest as alternate resolutions.
    images = [draw_icon(s) for s in sorted(sizes, reverse=True)]
    images[0].save(
        OUT_PATH,
        format="ICO",
        sizes=[(s, s) for s in sizes],
    )
    size_b = OUT_PATH.stat().st_size
    print(f"Wrote {OUT_PATH} ({size_b} bytes, {len(sizes)} resolutions)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
