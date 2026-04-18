"""
fetch_dino_images.py - download dino reference images from The Isle Fandom Wiki.

Saves each thumbnail to web/assets/dinos/<species>.jpg.
Re-running is safe: existing files are skipped unless --force is passed.

Usage:
    python scripts/fetch_dino_images.py
    python scripts/fetch_dino_images.py --force      # re-download all

The species list covers everything that can show up in a Status Report
preferred-food list (player playables + AI prey) plus the playable
Carnivore/Herbivore/Omnivore roster the user might be playing AS.
"""
from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path
from urllib.parse import quote
from urllib.request import Request, urlopen
import json

# Repo root = parent of this script's dir.
ROOT = Path(__file__).resolve().parent.parent
OUT_DIR = ROOT / "web" / "assets" / "dinos"

# Species we want images for. Key = filename slug used by the JS, value =
# list of Fandom page titles to try in order (some species have multiple
# valid spellings or alt pages on the wiki).
SPECIES = {
    # Player dinos (from preferred-food lists)
    "pachycephalosaurus": ["Pachycephalosaurus"],
    "tenontosaurus":      ["Tenontosaurus"],
    "herrerasaurus":      ["Herrerasaurus"],
    "omniraptor":         ["Omniraptor"],
    "diabloceratops":     ["Diabloceratops"],
    "troodon":            ["Troodon"],
    "dryosaurus":         ["Dryosaurus"],
    "gallimimus":         ["Gallimimus"],
    "maiasaura":          ["Maiasaura"],
    # Carnivore playables you might be playing AS
    "carnotaurus":        ["Carnotaurus"],
    "allosaurus":         ["Allosaurus"],
    "ceratosaurus":       ["Ceratosaurus"],
    "deinosuchus":        ["Deinosuchus"],
    # Herbivores you might play AS
    "stegosaurus":        ["Stegosaurus"],
    "triceratops":        ["Triceratops"],
    "pteranodon":         ["Pteranodon"],
    "hypsilophodon":      ["Hypsilophodon"],
    "beipiaosaurus":      ["Beipiaosaurus"],
    # AI prey — small ambient food
    "boar":               ["Boar", "Wild_Boar"],
    "deer":               ["Deer", "White-tailed_Deer"],
    "goat":               ["Goat"],
    "rabbit":             ["Rabbit"],
    "chicken":            ["Chicken"],
    "fish":               ["Fish"],
    "crab":               ["Crab"],
    "frog":               ["Frog"],
    "turtle":             ["Turtle"],
    "gastropod":          ["Gastropod", "Snail"],
    "taco":               ["Psittacosaurus", "Taco"],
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
    """Try each candidate page title until one returns a usable image."""
    out = OUT_DIR / f"{slug}.jpg"
    if out.exists() and not force:
        print(f"  [skip] {slug}.jpg already exists")
        return True
    for title in page_titles:
        # Try The Isle Fandom first (game-themed art).
        for host in ("isle.fandom.com", "en.wikipedia.org"):
            if host == "isle.fandom.com":
                url = (f"https://{host}/api.php?action=query"
                       f"&titles={quote(title)}&prop=pageimages"
                       f"&format=json&pithumbsize=320")
            else:
                # Wikipedia REST is simpler.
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
            time.sleep(0.2)  # be polite to wiki APIs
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
