# Isle Overlay

A frameless, always-on-top, EAC-safe desktop overlay for **The Isle: Evrima**.
Tracks your in-game position via the "Copy Location" clipboard hook, renders it
on a self-hosted Leaflet map with toggleable POI layers (sanctuaries, wallows,
salt licks, migration zones) pulled from community Deep Dive data.

Replaces [Muslix/the-isle-map-updater](https://github.com/Muslix/the-isle-map-updater)
with a cleaner architecture, no Selenium, no ChromeDriver, no third-party map
dependency.

---

## Why this exists

| | Muslix `the-isle-map-updater` | This app |
|---|---|---|
| **Overlay type** | Regular Chrome window (no pinning built-in) | Frameless, always-on-top, adjustable opacity |
| **Dependencies** | Selenium + ChromeDriver (brittle, version-matched) | Pure Python + bundled web assets |
| **Map source** | vulnona.com (third-party uptime risk) | Self-hosted Leaflet + user-supplied Gateway PNG |
| **POI data** | None (VulnonaMAP's baked-in) | ~190 POIs — imported from VulnonaMAP (sanctuaries, salt licks, migrations, patrol zones, landmarks, water, caves, areas) + 23 manually-curated wallows. Toggleable layers. |
| **Update path** | Browser automation round-trip (~1 s) | In-process JS bridge `window.updatePlayer(x, y)` (<10 ms) |
| **Install** | `pip install` + manual ChromeDriver version match | `run.bat` (one click) or single `isle-overlay.exe` |

---

## Quick start

### One-click (recommended)

1. Install [Python 3.11 or newer](https://www.python.org/downloads/windows/) — check **"Add Python to PATH"** during install.
2. Double-click **`run.bat`**.
   - On the first launch it creates `.venv/`, runs `pip install -r requirements.txt`, and starts the overlay.
   - Subsequent launches reuse the venv and skip pip (gated by `.venv/installed.marker`).

### Manual

```bat
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
python overlay_app.py
```

### Standalone exe (optional)

```bat
pip install pyinstaller
pyinstaller isle-overlay.spec
```
Produces `dist\isle-overlay.exe` — single-file, windowed, no terminal popup.
Drop it anywhere and run. See [Building a standalone exe](#building-a-standalone-exe).

---

## First-time setup

### In-game (The Isle Evrima)

1. Open **Settings → Controls**.
2. Find **"Copy Location"** and bind it to a convenient key (e.g. `L` or a mouse side-button).
3. In-game, press that key. The overlay reads the clipboard every 300 ms and moves the red player dot.

Recommended: run The Isle in **Borderless Windowed** so the overlay can draw over the game without fighting fullscreen exclusive mode.

### Basemap

The overlay's map image is **not** committed to this repo. You fetch it once for local use. Two options, pick one:

1. **Recommended — fetch Vulnona's basemap directly** (sharp, game-accurate). One command; see [Basemap: Vulnona Fetch (Personal Use)](#basemap-vulnona-fetch-personal-use).
2. **Procedural fallback** (stylized, no upstream dependency). See [Procedural Basemap](#procedural-basemap).

If no basemap file is present, the overlay still runs — POI markers and the player dot render over a dark background, and a small notice tells you to fetch or generate one.

---

## Basemap: Vulnona Fetch (Personal Use)

```bat
python scripts\fetch_vulnona_basemap.py
```

Downloads `https://vulnona.com/game/map/map/Gateway_v0.21/4.webp` (~4.4 MB, 7800×7817 px) and saves it to `web/assets/gateway.webp`. One-shot, ~2 seconds on a decent connection. `map.js` probes for `gateway.webp` first, then `gateway.png` — the fetched file is picked up automatically on next launch.

**This is a personal-use local download.** It is functionally equivalent to opening VulnonaMAP in your browser and the file sits only on your machine.

### Policy (read before redistributing anything)

- **Do NOT commit `web/assets/gateway.png` or `gateway.webp` to any public repo.** Both are listed in `.gitignore` by default.
- **Do NOT bundle the basemap into a distributable `isle-overlay.exe` or any GitHub release.** If you build the exe for your own use that's fine; the exe-building story is unchanged, just don't ship basemaps with it.
- **Imagery rights** sit with **Afterthought LLC** (The Isle's developer). VulnonaMAP itself is a **fan-made compositor** by **Coco.N / Ciro** (https://vulnona.com/game/map/). The creator's own license statement says the basemap is "a composite of in-game screenshots" and declines to grant reuse permission — so reuse is strictly a personal-local-rendering matter, the same thing a browser does.
- **Attribution is requested, not required.** We link to VulnonaMAP here and in the in-app credits (`web/pois.source.json`); if you fork this project, please keep both.
- **Donations.** VulnonaMAP is donation-funded via OFUSE. If you rely on this tool, send Coco.N a coffee.

### CLI flags

| Flag | Default | Purpose |
|---|---|---|
| `--version Gateway_v0.21` | Gateway_v0.21 | Upstream map folder. Bump when VulnonaMAP tags a new Gateway. |
| `--tier 4` | 4 | Image tier 0..4. 4 = 7800 px / ~4.4 MB; 3 = 3900 px / ~1.7 MB; 2 = 1950 px; etc. If bandwidth is a concern drop to 3 — coordinates and POIs rescale because `CAL.image_width_px` / `image_height_px` drive everything. |
| `--output PATH` | `web/assets/gateway.webp` | Override destination. |
| `--png` | off | Also decode via Pillow and write a sibling `gateway.png`. The PNG for the 7800-tier is ~50 MB (7800×7817 RGBA PNG is that big — PNG compresses photographic imagery poorly); webp is the recommended on-disk format. Use `--png` only if a webview backend is webp-incapable on your system (modern Edge Chromium / WebView2 is not). |
| `--force` | off | Overwrite existing output(s) without asking. |
| `--quiet` | off | Suppress the disclaimer banner. |

Every run prints the URL fetched, downloaded size, final file path(s), and a **SHA-256** so you can verify integrity across runs.

### Tier / calibration pairing

`config_default.json.calibration` and `web/map.js` `CAL` both record `image_width_px` / `image_height_px`. These must match the tier you download, or POIs and the player dot will drift. Tier 4 (the shipped default) is `7800 × 7817 px`. If you change `--tier`, update both constants to match (the parity test at `tests/test_pipeline_smoke.py::test_calibration_parity_between_config_and_map_js` will red-flag drift on the next pytest run).

### Transform parity (2026-04-16 refinement)

Gateway's `#cfg axis_X H` directive means Vulnona's `js/map.js` **swaps the two pixel axes** after the basic affine: the Y-axis game coordinate drives the horizontal screen pixel and the X-axis drives the vertical pixel. Our earlier `worldToPixel` skipped that swap and rendered every POI transposed through the diagonal. The fix lives in `web/map.js` `worldToPixel` and `config_default.json.calibration.axis_X`; the new `tests/test_coord_transform_parity.py` locks six known POIs (Radio Tower, Swamp Sanctuary, Highland Sanctuary, Delta, Dam, Central Dome) to their Vulnona-verified pixel positions within ±10 px. The shipped `gateway.webp` does not need to be re-downloaded — only the math that plots onto it changed.

### Network failure / upstream moved

If the URL 404s (Vulnona bumped to `Gateway_v0.22` etc.):

1. Visit `https://vulnona.com/game/map/` in a browser and find the current map version name.
2. Re-run: `python scripts\fetch_vulnona_basemap.py --version Gateway_v0.22` (or whatever the new folder is).
3. Also re-run `python scripts\import_from_vulnonamap.py` to refresh POI data against the same new version.

If the fetcher fails for any other reason (offline, DNS, etc.), use the procedural fallback below — it needs no network.

---

## Procedural Basemap

If you prefer no upstream dependency at all (or want a stylized visual instead of game-accurate imagery), the procedural generator still ships:

```bat
python scripts\generate_gateway_map.py --output web\assets\gateway.png
```

Renders a 7800 px biome map programmatically from `web/pois.json` coordinates. Every pixel is drawn in Python from raw POI facts — zero game imagery or Vulnona tiles touch the pipeline. Looks flatter / more stylized than Vulnona's composite but is fully clean-room and deterministic.

### Why procedural?

- **Legally clean.** VulnonaMAP's composite basemap is derived from Afterthought LLC's in-game screenshots, and the author (Coco.N) explicitly declined to grant redistribution permission. Game screenshots carry Afterthought's copyright. A stylized biome map drawn programmatically from POI facts sidesteps both problems: coordinates and place names are raw facts (not copyrightable under _Feist v. Rural_, 499 U.S. 340 (1991)), and every pixel of the output is original artwork from our code.
- **Always geographically correct.** The basemap is built from the same `web/pois.json` + `config_default.json` calibration the overlay uses to plot markers. It cannot drift against the POI layer.
- **No network dependency.** Useful if vulnona.com is ever down or if you want a redistributable basemap.

### What it looks like

6-biome stylized terrain (highlands / swamp / jungle / plains / coastal / water) with muted dark-forest tones tuned so the overlay's POI circleMarkers (lime, amber, brown, pale-blue) stay visually dominant. Distance-weighted Voronoi regions with value-noise-displaced edges give organic biome boundaries. 28 lakes drawn from Water POIs. 100-unit grid. SE compass rose, SW scale bar. No text labels (Leaflet tooltips handle that).

Classification rules and the full palette are documented in `scripts/generate_gateway_map.py`'s module docstring.

### Regenerating

Runtime: ~13 seconds on a typical laptop. Writes `web/assets/gateway.png` in place.

| Flag | Purpose |
|---|---|
| `--seed 20260416` | RNG seed for the noise field. Same seed + same POI data = byte-identical output. Bump to try a different biome layout. |
| `--size 4096` | Override output width. Default is `image_width_px` from `config_default.json` (7800). A 4096 render is ~3× faster and ~70% smaller on disk but loses fidelity at max Leaflet zoom. |
| `--dry-run` | Classify POIs + print a stats summary (biome counts, sanity checks) without writing the PNG. |
| `--quiet` | Suppress progress output. |

Pillow + NumPy are required for the generator — listed in `requirements.txt` (installed by `run.bat`).

---

## Hotkeys

| Shortcut | Action |
|---|---|
| `Ctrl + Alt + M` | Show / hide overlay window |
| `Ctrl + Alt + R` | Recenter map on player |
| `Ctrl + Alt + ↑` | Increase window opacity (+0.05) |
| `Ctrl + Alt + ↓` | Decrease window opacity (−0.05) |

Hotkeys are registered by the [`keyboard`](https://pypi.org/project/keyboard/) library. On some Windows configs the library needs admin privileges to install its low-level hook — see [Troubleshooting](#troubleshooting).

---

## Calibration

**v1 ships real Gateway_v0.21 calibration imported from VulnonaMAP.** No manual landmark-picking required — the shipped `config_default.json.calibration` block and the `CAL` constants in `web/map.js` reflect the authoritative `#cfg` values from `https://vulnona.com/game/map/map/Gateway_v0.21/data_1.txt`:

```
min_X = -607    max_X =  509    (Vulnona Simple Code, X range 1116)
min_Y = -505    max_Y =  607    (Vulnona Simple Code, Y range 1112)
scale = 2.5     image = 7800 × 7800 px
```

### The transform

```
Unreal cm --(÷ 1000)--> Vulnona Simple Code --(affine)--> map-image pixel
```

Step-by-step, given world coords `(wx, wy)` in cm from the clipboard:

1. `sx = wx / 1000`, `sy = wy / 1000`  *(Unreal cm → Vulnona Simple Code; see `howto.html` on vulnona.com)*
2. `px = (sx − min_X) · (image_width_px / (max_X − min_X))`
3. `py = (sy − min_Y) · (image_height_px / (max_Y − min_Y))`
4. Because Leaflet `CRS.Simple` takes `[y, x]` with Y bottom-origin, we return `L.latLng(image_height_px − py, px)` so north is up.

The parity test (`tests/test_pipeline_smoke.py::test_calibration_parity_between_config_and_map_js`) enforces that every numeric key in `config_default.json.calibration` is echoed verbatim inside the `Object.freeze({...})` `CAL` literal in `web/map.js`, so drift between the two is impossible.

### If a future map revision lands

When VulnonaMAP tags a new Gateway release (e.g. `Gateway_v0.22`), just re-run:

```bat
python scripts\import_from_vulnonamap.py
```

The importer fetches the new `#cfg` block and POI data, rewrites `web/pois.json` and `web/pois.source.json`, and the parity test tells you if `config_default.json` + `map.js` need the new numbers. A `--dry-run` flag is available for a counts-only preview.

---

## EAC safety

The Isle ships **Easy Anti-Cheat**. This app is **architecturally equivalent** to
running [VulnonaMAP](https://vulnona.com/game/map/) in a browser with the window pinned always-on-top — which the community has done safely for years.

Specifically, this app:

- Runs in a **separate OS process** from the game.
- Reads **only the system clipboard** (populated by The Isle's own "Copy Location" key).
- Does **NOT** inject DLLs, hook game functions, read game memory, touch game files, overlay via DirectX/OpenGL hooks, or attach a debugger.
- Renders its UI in its own pywebview window (Edge Chromium / WebView2).
- Registers global hotkeys via the public `keyboard` Python library (same mechanism AutoHotkey / Discord / OBS / screenshot tools use).

Everything the app does happens at the OS level that EAC does not police, the same way a second monitor running a web browser does not trip EAC.

> **Recommendation:** run The Isle in **Borderless Windowed** (Settings → Video).
> This is not required for safety — it's required so the always-on-top overlay
> can actually draw over the game. Fullscreen-exclusive mode owns the whole
> display surface.

Research references for the EAC determination are in the team's R2 research pass (see `PROJECT_PLAN.md` section 11 — "EAC-safe" verification log).

---

## Troubleshooting

**Nothing happens when I press "Copy Location" in-game.**
- Confirm the bind is set: Settings → Controls → "Copy Location" should show a key.
- Paste into Notepad — you should see a string like `88,879.526, -288,696.11, 21,112.882`. If nothing pastes, the in-game bind isn't firing. If garbage pastes, the overlay rejects it as noise (by design).
- Check the overlay's status strip (bottom of window). "Live" means coords updated recently; "Idle" means >5 s since last update.

**Overlay doesn't stay on top of The Isle.**
- Run The Isle in **Borderless Windowed** (Video settings). Fullscreen-exclusive overrides Windows window ordering.

**Hotkeys don't fire.**
- The `keyboard` library's low-level hook can require admin on locked-down Windows builds. Close the app, right-click `run.bat` → Run as administrator.
- Another app may have grabbed the same chord. Edit `%APPDATA%\isle-overlay\config.json` → `hotkeys.toggle` / `hotkeys.recenter` and pick a different binding (e.g. `ctrl+alt+shift+m`).

**Map area is a dark rectangle with no image.**
- No basemap is present. Fetch the real Vulnona one (`python scripts\fetch_vulnona_basemap.py` — see [Basemap: Vulnona Fetch (Personal Use)](#basemap-vulnona-fetch-personal-use)) or generate the procedural fallback (`python scripts\generate_gateway_map.py --output web\assets\gateway.png` — see [Procedural Basemap](#procedural-basemap)).

**Overlay window won't launch / blank white window.**
- pywebview picks the `edgechromium` backend on Windows. It needs **Microsoft Edge WebView2 Runtime**, which is pre-installed on Win10 22H2+ and Win11 — but may be missing on stripped installs. Install it from [Microsoft's download page](https://developer.microsoft.com/microsoft-edge/webview2/). The app falls back to the default backend automatically; you'll see a log message.

**Clipboard doesn't seem to update.**
- Another app may be monopolizing the Windows clipboard (some password managers do this). Close it, or temporarily disable its clipboard monitor.

**Console output / log level.**
- Set the environment variable `ISLE_OVERLAY_LOG=DEBUG` before launching for verbose output. Works from `run.bat` if you edit it, or manually: `set ISLE_OVERLAY_LOG=DEBUG && python overlay_app.py`.

---

## Building a standalone exe

```bat
pip install pyinstaller
pyinstaller isle-overlay.spec
```

Outputs `dist\isle-overlay.exe`:

- Single file (`--onefile` equivalent via the spec).
- Windowed — no console popup.
- Bundles `web/` (incl. vendor/leaflet.*, pois.json) and `config_default.json`.
- Applies `web/assets/icon.ico` if you've dropped one in that folder; falls back to the PyInstaller default otherwise.

**Do not bundle a fetched Vulnona basemap into the exe.** `web/assets/gateway.webp` and `gateway.png` are `.gitignore`d for that reason. If you want a basemap baked into a personal-use exe, run the procedural generator first (`python scripts\generate_gateway_map.py --output web\assets\gateway.png`) — that output is a clean-room render and fair to ship to yourself.

The app's `overlay_app._resolve_web_path` also checks `%APPDATA%\isle-overlay\` and the bundle root, so you can drop a custom basemap there at runtime without rebuilding.

---

## Project layout

```
isle-overlay/
├── overlay_app.py          # entry: window, clipboard thread, hotkeys, JsApi
├── coord_parser.py         # Isle clipboard string -> (x, y, z) floats
├── config_default.json     # default user preferences + calibration
├── requirements.txt        # pinned runtime deps (pywebview, pyperclip, keyboard)
├── run.bat                 # Windows one-click launcher
├── isle-overlay.spec       # PyInstaller spec for the standalone exe
├── README.md               # this file
├── PROJECT_PLAN.md         # architecture contract (A1 Architect)
├── scripts/
│   ├── import_from_vulnonamap.py  # fetches + parses VulnonaMAP -> web/pois.json
│   ├── fetch_vulnona_basemap.py   # fetches Vulnona's Gateway basemap for local use
│   └── generate_gateway_map.py    # procedural clean-room biome basemap (fallback)
├── tests/
│   ├── test_coord_parser.py       # 34 unit tests
│   ├── test_pipeline_smoke.py     # 10 integration tests (mocked)
│   └── test_vulnonamap_import.py  # 7 schema/parity tests for imported POIs
└── web/
    ├── index.html          # Leaflet bootstrap UI
    ├── map.js              # map init, POI layers, window.updatePlayer
    ├── style.css           # dark overlay theme
    ├── pois.json           # ~190 POIs imported from VulnonaMAP (Gateway_v0.21) + 23 manual wallows
    ├── pois.source.json    # import provenance sidecar (upstream URLs, fetch timestamp)
    ├── assets/             # gateway.webp / gateway.png (git-ignored — personal-use only)
    └── vendor/             # bundled Leaflet 1.9.4
```

---

## Data Sources & Attribution

**POI coordinates, calibration, and most labels on this overlay are imported from [VulnonaMAP](https://vulnona.com/game/map/), created and maintained by Coco.N (aka Ciro).** VulnonaMAP is a fan-made mapping tool — the canonical community source for The Isle map data. We consume three text files from it and nothing else:

- `https://vulnona.com/game/map/dat.txt` — master index (which maps + versions exist)
- `https://vulnona.com/game/map/map/Gateway_v0.21/data_1.txt` — POIs (sanctuaries, migrations, patrol zones, landmarks, water, caves, areas)
- `https://vulnona.com/game/map/map/Gateway_v0.21/data_2.txt` — salt rock spawn coordinates

**We do NOT mirror, bundle, or redistribute VulnonaMAP's map imagery.** The author's own license statement on the site makes the policy unambiguous: *"Basemap image's copyright is belonged to Game developers. Map images are a composite of in-game screenshots. I never claim those copyright as my original creations. Please understand I will keep quiet even if you ask for permission to use them."* Since the composite basemap is derived from Afterthought LLC's copyrighted game assets, redistributing it is not our call to make.

**Basemap imagery handling (two options, both personal-use-only):**

1. **Vulnona fetch** (default) — `scripts/fetch_vulnona_basemap.py` downloads `Gateway_v0.21/4.webp` from vulnona.com to your local `web/assets/gateway.webp`. This is functionally identical to opening VulnonaMAP in a browser — same URL, same bytes, sitting on your machine for local rendering. The file is `.gitignore`d and must not be committed to any public repo, pushed to GitHub, or bundled into a distributable exe. See [Basemap: Vulnona Fetch (Personal Use)](#basemap-vulnona-fetch-personal-use) for the full policy.
2. **Procedural fallback** — `scripts/generate_gateway_map.py` generates `web/assets/gateway.png` programmatically from POI coords. Zero pixels of game imagery or Vulnona tiles touch that pipeline — it's safe to redistribute. See [Procedural Basemap](#procedural-basemap).

POI coordinates and place names *are* imported from VulnonaMAP (the Vulnona fetch policy applies to the image only).

Coordinates and place names ARE imported. Those are facts (Feist v. Rural, 499 U.S. 340 (1991) — raw factual data is not copyrightable), and VulnonaMAP's creator does not claim rights over them. Attribution is requested, not legally required, and we provide it here and in the in-app metadata (`web/pois.source.json`).

**Our 23 wallowing-hole POIs are not from VulnonaMAP** — that category doesn't exist in their schema. Wallows are manually curated and flagged `"source": "manual, needs calibration"` in `pois.json`. Their `x,y` remain `(0, 0)` placeholders until someone calibrates them in-game with "Copy Location" and updates the file by hand.

**Roads / trails / ditches / hoists / rails — NO PUBLIC DATA EXISTS.** As of April 2026, zero community sources publish coordinate polylines for Gateway infrastructure. VulnonaMAP's `data_1/2/3/4.txt` files contain no road paths (the one "new road (282,29)" entry in older imports was a test placeholder we've since removed). Islemaps.com, theisle.ru, Dino Den, the Fandom wiki, Reddit, Steam community guides, and The Isle's official dev blog all lack coord-level road data. The in-game features DO exist (West Rail train track, Oceanport paved roads, Radio Tower access road, Port Tunnel / Swamp Tunnel corridors, 4 bridges, 2 dams) — they're just unmapped anywhere public. Our `roads / trails / ditches / hoists` schema keys stay in place for forward compatibility; the moment real polyline data surfaces, the importer picks it up with no code changes. See `research/gateway_roads_source_search.md` for the full source-by-source audit.

If you use this overlay, please credit VulnonaMAP / Coco.N alongside your work. The project is donation-funded via OFUSE; send a coffee if the data saves you time.

## Importing / Refreshing POI data

When VulnonaMAP publishes a new Gateway revision (check the `lastup` column of `dat.txt` — currently `2026.03.14` for `Gateway_v0.21`), re-run the importer:

```bat
python scripts\import_from_vulnonamap.py
```

Or preview without writing anything:

```bat
python scripts\import_from_vulnonamap.py --dry-run
```

The script:

- Fetches the three `.txt` endpoints above (stdlib `urllib.request` — no added deps).
- Parses VulnonaMAP's `#cfg / dir / text / circle / path / line / food` micro-DSL.
- Filters strictly to `Gateway_v0.21`.
- Writes merged POIs (with the existing wallows preserved) to `web/pois.json`.
- Writes `web/pois.source.json` as a provenance sidecar (fetch timestamp, upstream `lastup` date, source URLs, attribution boilerplate).
- On network failure, exits with a clear stderr message and leaves the existing `pois.json` untouched.

Unreal cm → Vulnona Simple Code is `× 1000` (inverse of VulnonaMAP's documented `÷ 1000` rule) so our clipboard watcher and the map share one coord system.

If the `#cfg` block changes (e.g. new `max_X` bounds for a reshaped map), update `config_default.json.calibration` + `web/map.js`'s `CAL` block to match. The parity test will red-flag drift on the next pytest run.

## License / credits

- **Inspired by** [Muslix/the-isle-map-updater](https://github.com/Muslix/the-isle-map-updater) — original clipboard-coord-to-web-map concept. This project reimplements the approach with a self-hosted Leaflet map and an in-process JS bridge (no Selenium, no browser automation).
- **Leaflet 1.9.4** — © Vladimir Agafonkin, 2010-2024. [BSD-2-Clause](https://github.com/Leaflet/Leaflet/blob/main/LICENSE).
- **pywebview** — [BSD-3-Clause](https://github.com/r0x0r/pywebview/blob/master/LICENSE).
- **pyperclip** — [BSD-3-Clause](https://github.com/asweigart/pyperclip/blob/master/LICENSE.txt).
- **keyboard** — [MIT](https://github.com/boppreh/keyboard/blob/master/LICENSE.txt).

POI coordinates and most labels in `web/pois.json` are imported from [**VulnonaMAP**](https://vulnona.com/game/map/) (© Coco.N / Ciro, fan-made, donation-funded). See [Data Sources & Attribution](#data-sources--attribution) for the full provenance + licensing story. Our 23 wallow entries are manually curated separately and are NOT from VulnonaMAP.

This project is not affiliated with or endorsed by Afterthought LLC (The Isle's developer) or by VulnonaMAP. The Isle is Afterthought LLC's trademark.
