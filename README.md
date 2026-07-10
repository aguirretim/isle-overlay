# Isle Overlay

A frameless, always-on-top, **EAC-safe** desktop overlay for [**The Isle: Evrima**](https://store.steampowered.com/app/376210/The_Isle/).
Tracks your in-game position via the "Copy Location" clipboard hook and renders
it on a self-hosted Leaflet map with ~950 POIs, hot-pink breadcrumb trail,
GPS-style heading arrow, and Vulnona-sourced coordinate calibration.

![Isle Overlay showing the Gateway map with area labels, sanctuary/migration zones, and POI markers](docs/screenshot.png)

*The Gateway basemap with region labels, sanctuary circles, migration zones, and POI markers rendered over the top-bar controls (opacity/map-alpha sliders, layer menu, attach/recenter) and live status strip.*

> **Out-of-process by design.** No DLL injection, no `SetParent`, no DirectX
> hooks — everything is observable-equivalent to an external window that reads
> the clipboard and renders a webview. Architecturally identical to the
> browser-popup + AlwaysOnTop workflow the community has used safely for years.

---

## Features

### Map + data
- **946 POIs** across 22 categories imported from [VulnonaMAP](https://vulnona.com/game/map/) (Gateway_v0.21): sanctuaries, migrations, patrol zones, landmarks (surface + underwater), areas, water bodies, caves (surface + underwater + up/down exits), mountains, air currents, updrafts, roads, salt licks, 39 food species (boar / deer / goat / rabbit / chicken / taco / gallimimus / fish / crab / turtle / frog / 24 plants + mushrooms + gastroliths)
- **23 wallow locations** from [wiredredman's Steam guide](https://steamcommunity.com/sharedfiles/filedetails/?id=3065862163) (cross-verified via two independent mirrors)
- **6 extra pond locations** from the same source (not in VulnonaMAP's feed)
- **Pixel-perfect Vulnona calibration** — our `worldToLatLng` transform mirrors Vulnona's `js/map.js` byte-for-byte; 8 known POIs verified at 0 px delta

### Live tracking
- **Player marker** — GPS-puck style hot-pink dot with white ring, pulsing halo, distinct from every POI color family
- **Heading kite** — SVG nav arrow (Google-Maps-style kite) inferred from motion vector; rotates smoothly, dims when stationary
- **Compass bearing readout** — `NE 047°` in the status strip, updates live
- **Breadcrumb trail** — fading polyline showing last ~20 minutes / 240 points of movement, with flow arrows along the path and a **START** marker at the oldest point
- **Density-scaled food zones** — optional DBSCAN clustering groups spawns into convex-hull polygons with opacity proportional to cluster density (more spawns → darker)

### Overlay chrome
- **Frameless always-on-top window** with WS_EX_LAYERED true-window transparency (see the game through the overlay)
- **Two transparency sliders** — window opacity (whole app) + map alpha (basemap only, controls stay solid)
- **Compact mode** — collapses the entire window to a 340×46 toolbar strip, click to restore
- **Attach / Detach** — tracks The Isle's window position so the overlay follows it as you move/resize the game. Out-of-process poller via `GetWindowRect`
- **Resize grip** (bottom-right corner) — frameless windows hide the OS grip, we ship a visible one
- **Collapsible layers menu** mirroring VulnonaMAP's hierarchy (Basic Data / Map Data → Drinking Water / Locations / Cave / Air / Road / Food)
- **Live legend panel** — "Visible Now" section updates as you toggle layers; click any row to toggle that layer
- **Target Pins** — Shift+Click the map to drop a persistent marker, click to remove. Saved in localStorage

### Readability polish
- **Meiryo font stack** — matches Vulnona's typography baseline
- **5-tier area label hierarchy** — major regions (DELTA, SWAMPS, MUDFLATS) render at 20px amber uppercase; sub-regions, mountains, water bodies, coasts each get their own color + size
- **8-subtype water classification** — Lake / River / Pond / Puddle / Marsh / Cave water / Specialty / Waterfall with distinct cyan-family colors and inline glyphs (◉ ↝ ● ∙ ≈ ⌒ ◐ ∼)
- **Per-tier text outlines** — 2.5px black stroke + paint-order on every label, text-stroke + 8-direction shadow fallback for any basemap background

---

## Quick start

### Prereqs
1. [Python 3.11+](https://www.python.org/downloads/windows/) — check "Add Python to PATH" during install
2. In-game: **Settings → Controls → bind a key to "Copy Location"** (the key that copies `x, y, z` to your clipboard)
3. Run The Isle in **Borderless Windowed** (Video Settings) — required for any out-of-process overlay to float above the game

### Launch

Double-click **`run.bat`**. On first launch it creates `.venv/`, installs `pip install -r requirements.txt`, and opens the overlay. Subsequent launches reuse the venv.

Manual equivalent:
```bat
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
python overlay_app.py
```

### Basemap (bundled in repo)

The Gateway basemap (`web/assets/gateway.webp`, ~4.4 MB) is **bundled with this
repo** for one-click setup — no manual download needed. Original Gateway map
imagery is created and copyrighted by **VulnonaMAP** ([vulnona.com](https://vulnona.com/game/map/));
their work is used here with attribution for the convenience of overlay users
(see *Data sources & attribution* below). If a newer Gateway revision is
released, refetch it with `python scripts/fetch_vulnona_basemap.py`.

### Download + run (for non-technical friends)

Easiest way to share the overlay: grab the latest ZIP from
[**GitHub Releases**](https://github.com/aguirretim/isle-overlay/releases/latest).
No Python install, no setup, just:

1. Download `isle-overlay-vX.Y.Z.zip` (~42 MB).
2. Right-click the ZIP → **Properties** → tick **Unblock** → **OK**
   (this removes the "mark of the web" tag Windows puts on internet
   downloads; without it, SmartScreen is stricter).
3. Extract the ZIP wherever you like.
4. Open the extracted folder, double-click **`isle-overlay.exe`**.
5. **First launch only:** if Windows shows *"Windows protected your PC"*,
   click **More info → Run anyway**. One-time prompt — Windows remembers
   after that.

> **Runtime prerequisites.** Almost every modern Windows install already
> has these — but some stripped-down setups (Windows N/KN editions,
> LTSC, or aggressively "debloated" installs) don't. If you double-click
> the exe and get a popup saying a runtime is missing, install:
>
> - **[Microsoft Edge WebView2 Runtime](https://developer.microsoft.com/microsoft-edge/webview2/)** (Evergreen Standalone Installer)
> - **[.NET Framework 4.8](https://dotnet.microsoft.com/download/dotnet-framework/net48)**
>
> Both are free one-click installers from Microsoft. The overlay now
> detects this on startup and opens those pages for you automatically.

#### Troubleshooting: `Failed to resolve Python.Runtime.Loader.Initialize`

If you see this error (even though the runtimes above are installed):
you almost certainly forgot step **2** — unblocking the ZIP before
extracting. Windows tags internet-downloaded ZIPs with a "mark of the
web", and if you extract without unblocking first, every DLL inside
inherits the mark. .NET then refuses to load those DLLs as managed
assemblies, which is what pywebview needs.

**Fix:**

1. Delete the extracted `isle-overlay-vX.Y.Z/` folder.
2. Find the original `.zip` file, right-click → **Properties** → tick
   **Unblock** at the bottom → **OK**.
3. Re-extract the ZIP.
4. Launch `isle-overlay.exe` again.

(v1.0.2+ also strips the mark automatically on every launch, so a
plain re-launch may fix it too. Third-party antivirus — Avast,
Kaspersky, Norton — occasionally strips `Python.Runtime.dll` as a
false positive; temporarily disabling it during the first launch is
the last-resort workaround.)

**Why does Windows warn me?** This is a free app shared by a friend.
It isn't signed by a paid certificate authority, so Windows doesn't
recognize the publisher yet. The full source is public in this repo —
every line is inspectable. The warning goes away after the first
Run anyway click.

Per-user state (config.json, debug.log) is saved to
`%APPDATA%\isle-overlay\` so you keep your window position, layer
toggles, nickname, color, etc. even if you re-download a newer ZIP.

### Build it yourself

If you'd rather build from source (or want to modify the overlay),
double-click **`build.bat`** after running `run.bat` once. Output:
- `dist\isle-overlay\` — the portable folder (test launch from here).
- `dist\isle-overlay-vX.Y.Z.zip` — the distributable ZIP, ready to
  upload to a GitHub Release.

The release workflow is documented in
[`BUILD.md`](./BUILD.md) — including the (optional) SignPath OSS
code-signing path for eliminating the SmartScreen warning entirely.

---

## In-game workflow

1. Launch the game, start your session
2. Launch the overlay (`run.bat`)
3. Optionally click **Attach** to lock the overlay to the game's window rect
4. Press your Copy Location key any time you want the dot to update
5. Shift+Click the map anywhere to drop a persistent Target Pin

---

## Hotkeys

| Shortcut | Action |
|---|---|
| **Ctrl+Alt+M** | Show/hide overlay window |
| **Ctrl+Alt+R** | Recenter map on player |
| **Ctrl+Alt+C** | Toggle compact mode (rescue if the in-UI button is unreachable) |
| **Ctrl+Alt+↑** | Increase window opacity |
| **Ctrl+Alt+↓** | Decrease window opacity |
| **Shift+Click map** | Drop a Target Pin |
| **Click a pin** | Remove it |

Hotkeys and all preferences persist to `%APPDATA%\isle-overlay\config.json`.

---

## Top-bar controls

| Button | What it does |
|---|---|
| **Layers ▾** | Opens the collapsible layer menu (Basic Data / Map Data / Food / Display) |
| **Attach / Detach** | Toggles game-window follower (out-of-process) |
| **Recenter** | Centers the map on the player dot |
| **Clear** | Wipes all live-location data (trail, heading, player marker, Target Pins) — click twice to confirm |
| **Hide** | Hides/shows the overlay window |
| **−** | Collapses the whole window to a 340×46 toolbar strip |
| **✕** | Quits the app (saves state first) |

Plus two sliders:
- **Opacity** (lime thumb) — whole-window transparency via `SetLayeredWindowAttributes`
- **Map** (cyan thumb) — basemap-only alpha via Leaflet's `imageOverlay.setOpacity`

---

## Food display modes

Three-way radio in the Display section of the layers menu:

| Mode | Visual |
|---|---|
| **Precise** | Individual letter markers per spawn (default — deep-dive fidelity) |
| **Zones** | One DBSCAN convex-hull polygon per food group, opacity scaled by cluster density |
| **Both** | Zones as background context + precise markers stacked on top |

Per-species toggles always work; mode switches never clobber your checkbox selections.

---

## EAC safety

The Isle runs Easy Anti-Cheat at kernel level. This overlay is deliberately architected to stay outside EAC's concern zone:

| Technique | Status |
|---|---|
| Read clipboard (`pyperclip`) | ✅ Standard userland |
| Find game window by title (`EnumWindows`) | ✅ Read-only |
| Read game window rect (`GetWindowRect`) | ✅ Read-only |
| Move our own window (`MoveWindow`) | ✅ Owns our HWND only |
| Set our window's alpha (`SetLayeredWindowAttributes`) | ✅ Own HWND only |
| `SetParent` to nest our window inside the game | ❌ **Never** (observable by EAC) |
| DLL injection / DirectX hook / memory read | ❌ **Never** |

Functionally identical to every clipboard-watcher + AlwaysOnTop browser overlay the community has used for years without issue. Run the game in **Borderless Windowed** so our window can float above it.

---

## Architecture

```
overlay_app.py        Python entry — pywebview window, clipboard watcher,
                      Win32 hooks, game-attach follower, config I/O
coord_parser.py       Parses The Isle's "X, Y, Z" clipboard format
                      (handles thousands separators + Unicode minus)

scripts/
  fetch_vulnona_basemap.py    One-time Vulnona webp download (personal use)
  import_from_vulnonamap.py   Re-import POIs from Vulnona's data_1/2/3/4.txt
  generate_gateway_map.py     Procedural stylized basemap (clean-room fallback)

web/
  index.html        HTML skeleton (top-bar, panels, status strip)
  map.js            Leaflet setup, worldToLatLng transform, renderer,
                    trail/heading inference, food zone DBSCAN, attach UI
  style.css         ~2000 lines — dark forest theme, palette tokens,
                    area label tiers, player pink system
  pois.json         946 POIs across 22 categories (Vulnona + wiredredman)
  pois.source.json  Provenance sidecar (version, changelog, counts)
  vendor/           Leaflet 1.9.4 (BSD-2-Clause, self-hosted)

tests/              114 pytest tests — coord parsing, calibration parity,
                    category schema, legend, area tiers, import integrity
```

---

## Data sources & attribution

**POI coordinates, calibration, and most labels** are imported from [**VulnonaMAP**](https://vulnona.com/game/map/), created and maintained by **Coco.N (Ciro)**. VulnonaMAP is a fan-made mapping tool — the canonical community source for The Isle map data. We consume four text files from it:

- `https://vulnona.com/game/map/dat.txt` (master index)
- `https://vulnona.com/game/map/map/Gateway_v0.21/data_1.txt` (POIs)
- `https://vulnona.com/game/map/map/Gateway_v0.21/data_2.txt` (food spawns + additional POIs)
- `https://vulnona.com/game/map/map/Gateway_v0.21/data_4.txt` (historical food reference)

**Coordinates are facts** ([Feist v. Rural Telephone](https://en.wikipedia.org/wiki/Feist_Publications,_Inc.,_v._Rural_Telephone_Service_Co.) — raw factual data is not copyrightable) and VulnonaMAP's creator does not claim rights over them. Attribution is requested, not legally required, and we provide it in this README, in `web/pois.source.json`, and in the app's in-UI tooltips.

**Basemap imagery is NOT mirrored.** Coco.N's published policy: *"Basemap image's copyright is belonged to Game developers. Map images are a composite of in-game screenshots. I never claim those copyright as my original creations. Please understand I will keep quiet even if you ask for permission to use them."* Since the composite basemap is derived from Afterthought LLC's copyrighted game assets, we don't distribute it. `scripts/fetch_vulnona_basemap.py` does a one-time personal-use local download; the `.gitignore` excludes the resulting webp from being committed.

**Wallow coordinates** (23 entries) are from **wiredredman's** [Steam community guide "Locations And POI's (GATEWAY)"](https://steamcommunity.com/sharedfiles/filedetails/?id=3065862163), cross-verified against two independent mirrors (gameplay.tips, bisecthosting). One known source typo (Vein Island South duplicate coord) was filtered during import.

**Roads / trails / ditches / hoists / rails — no public data exists.** As of April 2026, zero community sources publish coordinate polylines for Gateway infrastructure. Schema keys are in place; the moment real polyline data surfaces, the importer picks it up with no code changes. See `research/gateway_roads_source_search.md` for the full audit.

---

## Development

```bat
pytest tests/               # run all 114 tests
python overlay_app.py       # launch (skip run.bat)
set ISLE_OVERLAY_DEBUG=1 && python overlay_app.py   # enable Inspect Element
```

Logs go to `debug.log` in the project root (truncated on each launch). JS-side
diagnostics are piped to the same file via `pywebview.api.log()`.

### Rebuilding POIs

If Vulnona publishes a new map version (e.g. `Gateway_v0.22`):

```bat
python scripts/import_from_vulnonamap.py --version Gateway_v0.22
```

This re-fetches the data files, parses them, and rebuilds `web/pois.json`.
Calibration constants live in `config_default.json` — update `min_X / max_X /
min_Y / max_Y / scale / axis_X / image_width_px / image_height_px` per the new
`#cfg` block at the top of `data_1.txt`.

### Standalone executable

```bat
pip install pyinstaller
pyinstaller isle-overlay.spec
```

Produces `dist/isle-overlay.exe`. Do **not** bundle the fetched Vulnona webp
into the exe — that's the line between personal-use cache and redistribution.
The procedural generator (`scripts/generate_gateway_map.py`) produces a
redistribution-safe alternative basemap.

---

## License

Code is MIT-licensed (see `LICENSE` — TBD). Leaflet is BSD-2-Clause. POI data
is facts with attribution. Basemap imagery rights sit with Afterthought LLC —
nothing in this repo ships game imagery.

**If you use this overlay, please credit VulnonaMAP / Coco.N alongside your
work. The upstream project is donation-funded via OFUSE** — send a coffee if
the data saves you time.

---

## Acknowledgements

- [**Coco.N / Ciro**](https://vulnona.com/game/map/) — VulnonaMAP creator. Every POI coord + the entire calibration chain originates here.
- [**wiredredman**](https://steamcommunity.com/sharedfiles/filedetails/?id=3065862163) — Gateway POI / wallow / pond coordinate strings, verified across mirrors.
- [**Muslix**](https://github.com/Muslix/the-isle-map-updater) — original Python+Selenium clipboard watcher that set the pattern this project improves on.
- The Isle dev team at **Afterthought LLC** — for the game.
