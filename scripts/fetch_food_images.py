"""
fetch_food_images.py - download in-game food reference images.

Saves each thumbnail to web/assets/food/<slug>.jpg. Slugs match the
pois.json food_<key> layer names (e.g. food_banana -> banana.jpg).

Source priority, same as fetch_dino_images.py:
  1. The Isle Fandom Wiki     (game-themed art when available)
  2. Wikipedia REST summary   (real-world photo)
  3. fall back to "no image"  (slug just doesn't get a file)

Re-running is safe: existing files are skipped unless --force is passed.

Usage:
    python scripts/fetch_food_images.py
    python scripts/fetch_food_images.py --force
"""
from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path
from urllib.parse import quote
from urllib.request import Request, urlopen
import json

ROOT = Path(__file__).resolve().parent.parent
OUT_DIR = ROOT / "web" / "assets" / "food"

# Slug -> list of Fandom / Wikipedia page titles to try in order.
# Slugs match the food_<key> layer names used in pois.json + status_ocr.py.
SPECIES = {
    # Fruits
    "banana":       ["Banana"],
    "coconut":      ["Coconut"],
    "mango":        ["Mango"],
    "melon":        ["Melon", "Watermelon"],
    "orange":       ["Orange_(fruit)"],
    "papaya":       ["Papaya"],
    "jackfruit":    ["Jackfruit"],
    "redcurrant":   ["Redcurrant", "Red_currant"],

    # Nuts
    "brazilnuts":   ["Brazil_nut"],
    "cashew":       ["Cashew"],

    # Vegetables / tubers
    "potato":       ["Potato"],
    "potatovine":   ["Air_potato", "Dioscorea_bulbifera"],  # the game's "potato vine"
    "pumpkin":      ["Pumpkin"],
    "radish":       ["Radish"],
    "sunchoke":     ["Jerusalem_artichoke", "Sunchoke"],

    # Flowers / herbs / shrubs
    "marigold":     ["Marigold", "Tagetes"],
    "fireweed":     ["Fireweed", "Chamaenerion_angustifolium"],
    "trillium":     ["Trillium"],
    "agave":        ["Agave"],
    "ash":          ["Ash_(genus)", "Fraxinus"],
    "sumac":        ["Sumac", "Rhus"],
    "fiddlehead":   ["Fiddlehead_fern", "Matteuccia_struthiopteris"],

    # Mushrooms / fungi
    "chanterelle":  ["Chanterelle", "Cantharellus"],
    "russula":      ["Russula"],

    # Aquatic
    "dulse":        ["Dulse", "Palmaria_palmata"],

    # Game-specific flora (Fandom only — real-world Wikipedia won't have these)
    "azureapol":    ["Azure_Apolio", "Apolio"],
    "crimapol":     ["Crim_Apolio", "Apolio"],
    "violetapol":   ["Violet_Apolio", "Apolio"],
}

UA = "isle-overlay/1.0 (https://github.com/aguirretim/isle-overlay)"


def _get_json(url: str) -> dict | None:
    req = Request(url, headers={"User-Agent": UA, "Accept": "application/json"})
    try:
        with urlopen(req, timeout=15) as r:
            return json.loads(r.read().decode("utf-8"))
    except Exception as e:
        print(f"  ! json fetch failed: {e}")
        return None


def _download(url: str, dest: Path) -> bool:
    req = Request(url, headers={"User-Agent": UA})
    try:
        with urlopen(req, timeout=20) as r:
            data = r.read()
        if len(data) < 500:  # too small = error page or 1px gif
            return False
        dest.write_bytes(data)
        return True
    except Exception as e:
        print(f"  ! image download failed: {e}")
        return False


def fetch_one(slug: str, page_titles: list[str], force: bool) -> bool:
    """Try each candidate page until one returns a usable image."""
    out = OUT_DIR / f"{slug}.jpg"
    if out.exists() and not force:
        print(f"  [skip] {slug}.jpg already exists")
        return True
    for title in page_titles:
        for host in ("isle.fandom.com", "en.wikipedia.org"):
            if host == "isle.fandom.com":
                url = (f"https://{host}/api.php?action=query"
                       f"&titles={quote(title)}&prop=pageimages"
                       f"&format=json&pithumbsize=320")
            else:
                url = f"https://{host}/api/rest_v1/page/summary/{quote(title)}"
            j = _get_json(url)
            if not j:
                continue
            img_url = None
            if host == "isle.fandom.com":
                pages = (j.get("query") or {}).get("pages") or {}
                for _, p in pages.items():
                    thumb = (p or {}).get("thumbnail") or {}
                    if thumb.get("source"):
                        img_url = thumb["source"]
                        break
            else:
                thumb = j.get("thumbnail") or {}
                img_url = thumb.get("source")
            if img_url and _download(img_url, out):
                print(f"  [ok]   {slug}.jpg <- {host} ({title}) -> {len(out.read_bytes())//1024} KB")
                return True
            time.sleep(0.2)  # be polite to the wiki APIs
    print(f"  [FAIL] {slug}: no image found in any source")
    return False


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--force", action="store_true",
                        help="Re-download even if file exists")
    args = parser.parse_args()

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    print(f"Writing to: {OUT_DIR}")
    print(f"Species count: {len(SPECIES)}")
    print()

    succeeded = failed = 0
    for slug, titles in SPECIES.items():
        print(f"-> {slug}")
        if fetch_one(slug, titles, args.force):
            succeeded += 1
        else:
            failed += 1

    print()
    print(f"Done: {succeeded} succeeded, {failed} failed")
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
