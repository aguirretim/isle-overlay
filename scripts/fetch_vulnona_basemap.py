#!/usr/bin/env python3
"""
fetch_vulnona_basemap.py
========================

Download the VulnonaMAP Gateway basemap image directly from
`https://vulnona.com/game/map/map/<version>/<tier>.webp` for
**personal, local use** by this overlay on the user's own machine.

Personal-use disclaimer
-----------------------
This script performs the same request a browser makes when a user opens
VulnonaMAP. The downloaded file is saved locally under `web/assets/` and
is NOT bundled into any distributable (PyInstaller exe, GitHub push,
etc.). The underlying imagery is Afterthought LLC's (The Isle developer);
VulnonaMAP is a fan-made compositor by Coco.N (https://vulnona.com/game/map/).
Redistribution is explicitly out of scope. See the project README
"Basemap: Vulnona Fetch (Personal Use)" section for the full story.

Usage
-----
    python scripts/fetch_vulnona_basemap.py                  # defaults
    python scripts/fetch_vulnona_basemap.py --tier 3         # lower res
    python scripts/fetch_vulnona_basemap.py --version Gateway_v0.22
    python scripts/fetch_vulnona_basemap.py --output some/path/map.webp
    python scripts/fetch_vulnona_basemap.py --png           # also write PNG
    python scripts/fetch_vulnona_basemap.py --force         # overwrite

Dependencies
------------
Standard library only (`urllib.request`, `hashlib`, `argparse`, ...) for
the fetch. Pillow is only imported when `--png` is requested (to re-save
the webp as a PNG that the existing map.js probe expects).

Exit codes
----------
    0  success
    1  network failure, HTTP error, or local I/O failure
    2  invalid CLI usage
"""

from __future__ import annotations

import argparse
import hashlib
import io
import sys
import urllib.error
import urllib.request
from pathlib import Path

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

DEFAULT_VERSION = "Gateway_v0.21"
DEFAULT_TIER = 4
DEFAULT_OUTPUT = Path(__file__).resolve().parent.parent / "web" / "assets" / "gateway.webp"

VULNONA_BASE = "https://vulnona.com/game/map/map"
VULNONA_REFERER = "https://vulnona.com/game/map/"
USER_AGENT = "isle-overlay/1.0 (personal use; not redistribution)"

MIN_ACCEPTABLE_BYTES = 50_000            # tier 0 thumb ~50 KB; anything smaller is suspicious
MAX_ACCEPTABLE_BYTES = 30 * 1024 * 1024  # 30 MB generous ceiling; tier 4 is ~5 MB
NETWORK_TIMEOUT_SEC = 60


BANNER = r"""
============================================================
  VulnonaMAP Basemap Fetcher — Personal Use Only
  -----------------------------------------------
  - Downloads from vulnona.com to your local machine.
  - Same request a browser makes opening VulnonaMAP.
  - NOT for redistribution, bundling, or public hosting.
  - Basemap imagery rights: Afterthought LLC (The Isle).
  - Compositor: Coco.N / Ciro (https://vulnona.com/game/map/).
  - Please send Coco.N a coffee via OFUSE if you use this.
============================================================
""".strip()


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _build_url(version: str, tier: int) -> str:
    return f"{VULNONA_BASE}/{version}/{tier}.webp"


def _download(url: str) -> bytes:
    """Fetch the URL with honest headers. Raises urllib.error.* on failure."""
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": USER_AGENT,
            "Referer": VULNONA_REFERER,
            "Accept": "image/webp,image/*;q=0.8,*/*;q=0.5",
        },
        method="GET",
    )
    with urllib.request.urlopen(req, timeout=NETWORK_TIMEOUT_SEC) as resp:
        status = getattr(resp, "status", None) or resp.getcode()
        if status != 200:
            raise urllib.error.HTTPError(
                url, status, f"unexpected HTTP status {status}", resp.headers, None
            )
        ctype = resp.headers.get("Content-Type", "")
        if "webp" not in ctype.lower() and "image" not in ctype.lower():
            # Warn loudly but still download; server sometimes lies about Content-Type.
            print(
                f"[warn] unexpected Content-Type {ctype!r} (continuing anyway)",
                file=sys.stderr,
            )
        return resp.read()


def _save_png_from_webp(webp_bytes: bytes, out_path: Path) -> tuple[int, int]:
    """Decode webp via Pillow, re-save as PNG. Returns (width, height)."""
    try:
        from PIL import Image  # type: ignore
    except ImportError as e:  # pragma: no cover
        raise SystemExit(
            "Pillow is required for --png conversion. "
            "Install with: pip install Pillow"
        ) from e

    with Image.open(io.BytesIO(webp_bytes)) as im:
        im.load()
        w, h = im.size
        # PNG is lossless; re-save as-is. Optimize slows things down a lot for
        # large images — skip it; local file size is not the concern.
        im.save(out_path, format="PNG")
    return w, h


def _probe_dimensions(webp_bytes: bytes) -> tuple[int, int] | None:
    """Return (w, h) of a webp payload if Pillow is available, else None."""
    try:
        from PIL import Image  # type: ignore
    except ImportError:
        return None
    with Image.open(io.BytesIO(webp_bytes)) as im:
        return im.size


def _fmt_mb(n: int) -> str:
    return f"{n / (1024 * 1024):.2f} MB"


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(
        prog="fetch_vulnona_basemap.py",
        description=(
            "Download the VulnonaMAP Gateway basemap for local personal use. "
            "See the project README 'Basemap: Vulnona Fetch (Personal Use)' "
            "section for the policy and rationale."
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    p.add_argument(
        "--version",
        default=DEFAULT_VERSION,
        help=f"VulnonaMAP map version folder (default: {DEFAULT_VERSION}).",
    )
    p.add_argument(
        "--tier",
        type=int,
        default=DEFAULT_TIER,
        choices=range(0, 5),
        help=(
            "Image tier 0..4 — higher = larger + sharper (default: 4). "
            "If you change this, also update image_width_px / image_height_px "
            "in config_default.json + web/map.js CAL to match the chosen "
            "tier's pixel dimensions (pytest parity test will flag drift)."
        ),
    )
    p.add_argument(
        "--output",
        type=Path,
        default=DEFAULT_OUTPUT,
        help=f"Destination .webp path (default: {DEFAULT_OUTPUT}).",
    )
    p.add_argument(
        "--png",
        action="store_true",
        help=(
            "Also decode via Pillow and write a sibling gateway.png. "
            "map.js probes webp first so this is usually unnecessary; the "
            "7800-tier PNG is ~50 MB (PNG compresses photographic imagery "
            "poorly). Use only for webview backends that can't render webp."
        ),
    )
    p.add_argument(
        "--force",
        action="store_true",
        help="Overwrite existing output file(s) without asking.",
    )
    p.add_argument(
        "--quiet",
        action="store_true",
        help="Suppress the personal-use disclaimer banner. (It still runs.)",
    )

    args = p.parse_args(argv)

    if not args.quiet:
        print(BANNER)
        print()

    url = _build_url(args.version, args.tier)
    out_webp: Path = args.output.resolve()
    out_png: Path = out_webp.with_suffix(".png") if args.png else None  # type: ignore[assignment]

    # Pre-flight: refuse to clobber unless --force.
    for candidate in (out_webp, out_png):
        if candidate is None:
            continue
        if candidate.exists() and not args.force:
            print(
                f"[error] {candidate} already exists. Re-run with --force to overwrite.",
                file=sys.stderr,
            )
            return 1

    # Ensure parent dir exists.
    out_webp.parent.mkdir(parents=True, exist_ok=True)

    print(f"Fetching {url} ...")
    try:
        blob = _download(url)
    except urllib.error.HTTPError as e:
        print(
            f"[error] HTTP {e.code} from {url}\n"
            f"         {e.reason}\n"
            f"         The map version or tier may have moved. "
            f"Visit https://vulnona.com/game/map/ and check the current "
            f"Gateway version, then re-run with --version <NEW>.\n"
            f"         See README 'Basemap: Vulnona Fetch (Personal Use)'.",
            file=sys.stderr,
        )
        return 1
    except urllib.error.URLError as e:
        print(
            f"[error] Network failure contacting vulnona.com: {e.reason}\n"
            f"         Check your connection and try again. "
            f"See README 'Basemap: Vulnona Fetch (Personal Use)' for fallback "
            f"(scripts/generate_gateway_map.py — procedural alternative).",
            file=sys.stderr,
        )
        return 1
    except TimeoutError as e:  # pragma: no cover — rare
        print(f"[error] Timed out after {NETWORK_TIMEOUT_SEC}s: {e}", file=sys.stderr)
        return 1

    size_bytes = len(blob)
    if size_bytes < MIN_ACCEPTABLE_BYTES:
        print(
            f"[error] Downloaded only {size_bytes} bytes — suspiciously small. "
            f"Aborting without writing.",
            file=sys.stderr,
        )
        return 1
    if size_bytes > MAX_ACCEPTABLE_BYTES:
        print(
            f"[error] Downloaded {_fmt_mb(size_bytes)} — larger than ceiling "
            f"{_fmt_mb(MAX_ACCEPTABLE_BYTES)}. Aborting without writing.",
            file=sys.stderr,
        )
        return 1

    sha256 = hashlib.sha256(blob).hexdigest()

    # Write webp.
    try:
        out_webp.write_bytes(blob)
    except OSError as e:
        print(f"[error] Failed to write {out_webp}: {e}", file=sys.stderr)
        return 1

    print(f"  Wrote {out_webp}  ({_fmt_mb(size_bytes)}, sha256={sha256[:16]}...)")

    # Optional PNG conversion.
    dims: tuple[int, int] | None = None
    if args.png:
        try:
            dims = _save_png_from_webp(blob, out_png)
        except SystemExit:
            raise
        except Exception as e:
            print(f"[error] PNG conversion failed: {e}", file=sys.stderr)
            return 1
        png_size = out_png.stat().st_size
        print(
            f"  Wrote {out_png}  ({_fmt_mb(png_size)}, {dims[0]}x{dims[1]} px)"
        )
    else:
        dims = _probe_dimensions(blob)

    print()
    print("Summary")
    print("-------")
    print(f"  URL         : {url}")
    print(f"  Bytes       : {size_bytes}  ({_fmt_mb(size_bytes)})")
    print(f"  SHA-256     : {sha256}")
    if dims is not None:
        print(f"  Dimensions  : {dims[0]} x {dims[1]} px")
    else:
        print(f"  Dimensions  : (install Pillow to probe)")
    print(f"  Output      : {out_webp}")
    if args.png and out_png is not None:
        print(f"  Output PNG  : {out_png}")
    print()
    print(
        "Personal-use reminder: keep this file off public repos and out of "
        "distributable bundles. See README."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
