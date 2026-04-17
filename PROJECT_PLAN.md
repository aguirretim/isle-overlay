# Isle Overlay — Project Plan (A1 Architect contract)

Author: A1 (Architect)
Date: 2026-04-16
Status: LOCKED for B1/B2 parallel build

This document specifies the complete architecture for `isle-overlay`, a desktop overlay app for The Isle: Evrima that beats `github.com/Muslix/the-isle-map-updater`. B1 and B2 must follow the file-ownership split in §8. Deviations must be raised as blockers, not silent changes.

---

## OPEN QUESTIONS (read first — tentative answers included so B1/B2 are unblocked)

### OQ-1. `transparent=True` is NOT supported on Windows in pywebview
**Source:** pywebview docs — *"The `transparent` parameter creates a transparent window, but is not supported on Windows."* (from pywebview.flowrl.com API reference, confirmed via web search 2026-04-16).
**Impact:** AGENT_TASKS.md and the A1 brief both assume `transparent=True`. On Windows this silently becomes a solid window.
**Tentative answer (use this for v1):** Drop `transparent=True`. Use `frameless=True` + `on_top=True` + `easy_drag=True` + a **dark opaque window body** with **CSS-level opacity** on the map container and UI chrome. Expose a slider that sets `document.body.style.opacity` (0.30–1.00). This gives a near-equivalent subjective effect (player sees the map translucently over the game) without requiring OS-level window compositing.
**If we later need true per-pixel alpha on Windows:** use Win32 `SetLayeredWindowAttributes(hwnd, 0, alpha, LWA_ALPHA)` via `ctypes` after the pywebview window is created. I1 can add this in a follow-up. Do NOT attempt in v1.

### OQ-2. Muslix has NO calibration data — it outsources coord→pixel to vulnona.com
**Source:** `C:\Users\aguir\the-isle-map-updater\map_config.json` contains only `{"selected_map": "Gateway v0.21", "last_updated": "..."}` (lines 1–4 of the file). `browser_manager.py` line 321 simply does `coordinate_input.send_keys(raw_coordinates)` — Muslix pipes the raw string into vulnona.com's input box and lets vulnona's JS do the math. There are no bounds, no pixel dimensions, no transform constants anywhere in the Muslix repo (verified by grep for `bounds|calibrat|pixel|scale|extent|world_to|worldTo` → zero matches).
**Impact:** We cannot "reuse the Muslix calibration constants" as the brief asks — they don't exist in the repo. We must produce our own.
**Tentative answer (v1 approach — document as CALIBRATION_TODO):**
1. Ship `web/pois.json` + `map.js` with a **placeholder affine transform** (see §6) based on the best publicly known Gateway map bounds. Mark it as `CALIBRATION_STATUS: "rough"` in `config_default.json`.
2. Add a **calibration UI mode** (post-v1, tracked in §9) where the user clicks 3 known landmarks and the app solves the 6 affine coefficients. B1/B2 do NOT implement this; I1 stubs the JSON schema so it's forward-compatible.
3. For v1 we ground-truth the transform by: (a) loading the Gateway map image at its native resolution, (b) sampling 3 landmark coords the user can verify in-game, (c) solving `[x_pix, y_pix] = A @ [world_x, world_y, 1]`. Initial coefficients in §6 are the **placeholder**; they will be refined during I1's smoke test against known sanctuary positions.

### OQ-3. Where does the Gateway map PNG come from? (legal sourcing)
**Impact:** We cannot ship vulnona.com's PNG — that's their asset. The Isle ships map textures inside its game files (`.pak`), but extracting them is a EULA grey area.
**Tentative answer:** v1 ships `web/gateway_map.png` as a **user-supplied file** — blank placeholder with on-screen instructions "drop your map.png here, 4096×4096 recommended". README.md will document this. For internal dogfooding we use a publicly-released community map (e.g. a Deep Dive–released topo). Do NOT bundle copyrighted assets in git. I1 adds this to README and `.gitignore`.

### OQ-4. PyInstaller + pywebview web assets
**Source:** pywebview docs recommend `--add-data "web;web"` or equivalent `.spec` `datas=[('web','web')]`.
**Tentative answer:** I1 writes `isle-overlay.spec` with `datas=[('web', 'web')]` and the Python side uses `sys._MEIPASS` to resolve the path at runtime. B1's `overlay_app.py` must call a helper `_resolve_web_path()` (spec'd in §5) that handles both frozen and dev modes.

### OQ-5. `on_top=True` + `frameless=True` interaction on Windows
**Source:** No known conflicts in pywebview issue tracker as of the search. Community discussions #1486, #1591, #1645 show both work together routinely.
**Tentative answer:** Combine freely. If `on_top` is lost after the user alt-tabs (a documented Windows quirk for some frameless apps), B1 adds a re-assertion via `window.hide(); window.show()` on a hotkey press.

### OQ-6. Leaflet `CRS.Simple` coordinate order
**Source:** Leaflet docs (leafletjs.com) — *"Coordinates in CRS.Simple take the form of [y, x] instead of [x, y]."*
**Impact:** If B2 writes `L.latLng(x, y)` they get a mirror-flipped map. Use `L.latLng(y, x)` (see §6 formula).

---

## 1. The Isle coord format (Evrima "Copy Location")

The Isle Evrima's in-game "Copy Location" button writes a single-line string to the OS clipboard in this format:

```
88,879.526, -288,696.11, 21,112.882
```

- Three signed decimals separated by `", "` (comma-space).
- Numbers use **comma as thousands separator** and **dot as decimal separator** (US locale).
- The three numbers are `X, Y, Z` in Unreal world-space cm (Unreal default is cm; The Isle follows this convention).
- Axes: `X` = east/west, `Y` = north/south, `Z` = altitude. We only need X and Y for the map.
- Negative values occur for both X and Y depending on the region of Gateway.
- Observed real-world magnitude: absolute values roughly in the `0 – 1,000,000` range per axis on Gateway (cm).

Muslix also supports a "Legacy" format: `Lat: 88,879.526 Long: -288,696.11 Alt: 21,112.882`. This appears to be from earlier Isle builds (pre-Evrima). We preserve it for back-compat.

### Source citations (Muslix)
- **Evrima regex** — `coordinate_parser.py` lines 106–145 (`_parse_evrima_format`). Core pattern at lines 112–118.
- **Legacy regex** — `coordinate_parser.py` lines 77–104 (`_parse_legacy_format`). Keyword-anchored pattern at lines 82–86.
- **Number sub-pattern** (handles thousand separators, apostrophes, Unicode minus) — `coordinate_parser.py` lines 44–75 (`_create_number_pattern`).
- **Test corpus proving the format** — `test_isle_coordinates.py` lines 17–44 (Legacy) and 64–95 (Evrima). Gold example lines 17 and 66.
- **Main-loop observed format** (from the in-game clipboard) — `isle_map_updater.py` line 45 comment: *"Copy Isle coordinates to clipboard (e.g., 88,879.526, -288,696.11, 21,112.882)"*.

### Our parser contract (`coord_parser.py`)
- **Public function:** `parse_coords(text: str) -> tuple[float, float, float] | None`
- Returns `(x, y, z)` as **floats in cm**. Do NOT return strings. We own the math now; no vulnona round-trip.
- Rejects: any text containing `[DEBUG]`, `[MAP]`, `[OK]`, `[ERROR]`, `[WARNING]`, `[INFO]`, `DevTools`, `USB:`, `WARNING:`, `Created TensorFlow` (port from `coordinate_parser.py` line 23). Reject `len(text) > 500` (bump from Muslix's 200 — some launcher logs run long but our game-only regex is strict enough to tolerate more).
- Rejects: `(0, 0, 0)` and the short-literal `"0.0, 0.0"` / `"0,0"` cases (port from `coordinate_parser.py` lines 135–138 and 93–97).
- Handles: thousands separators `, . ' ` ` ` (space), Unicode minus `−`, decimal `.` or `,`, keyword variants `Lat|LAT|lat`. Port all of Muslix's format table; our tests mirror `test_isle_coordinates.py`.

---

## 2. Calibration — the coord→pixel transform (OURS, not inherited)

See OQ-2 above: Muslix has no calibration in its repo. We create our own. The transform is an **affine map** from Unreal world cm to image pixels:

```
x_pix = a * world_x + b * world_y + c
y_pix = d * world_x + e * world_y + f
```

For Gateway (v0.21) the in-game playable region appears to be an axis-aligned box roughly `[-500,000 .. +500,000]` cm on each horizontal axis (this is a **v1 placeholder** — see OQ-2). Using a 4096×4096 source PNG with:
- `WORLD_X_MIN = -500000`, `WORLD_X_MAX = 500000`
- `WORLD_Y_MIN = -500000`, `WORLD_Y_MAX = 500000`   *(note: Y is inverted for pixel space — north at top)*
- `IMG_W = 4096`, `IMG_H = 4096`

The resulting axis-aligned affine (no rotation, no skew) is:
```
a = IMG_W / (WORLD_X_MAX - WORLD_X_MIN)          # = 4096 / 1_000_000 = 0.004096
b = 0
c = -WORLD_X_MIN * a                              # = +2048
d = 0
e = -IMG_H / (WORLD_Y_MAX - WORLD_Y_MIN)         # = -0.004096  (Y flip)
f = WORLD_Y_MAX * (IMG_H / (WORLD_Y_MAX - WORLD_Y_MIN))  # = +2048
```

These constants MUST live in `web/map.js` as module-level `const CALIBRATION = { a, b, c, d, e, f, img_w, img_h }` AND be echoed in `config_default.json` under `"calibration"` so Python-side tests can verify against the same numbers. See §6 for the JS formula.

**CALIBRATION_STATUS:** `"rough"` — these are placeholders. Refinement is an I1/post-v1 task. The architecture supports swapping in better values without code changes (it's just JSON).

---

## 3. Module boundaries

### `overlay_app.py` (B1)
Entry point. Responsibilities:
1. Load `config_default.json` + user overrides from `%APPDATA%\isle-overlay\config.json`.
2. Construct `JsApi` instance (see §4).
3. Call `webview.create_window(...)` with args from §5.
4. Start daemon thread `ClipboardWatcher` that polls `pyperclip.paste()` every 300 ms, runs it through `coord_parser.parse_coords`, and on valid new coords calls `window.evaluate_js(f"window.updatePlayer({x}, {y})")`. Debounce: only fire when the clipboard string *changes*.
5. Register global hotkeys via `keyboard` lib: `Ctrl+Alt+M` (toggle show/hide), `Ctrl+Alt+R` (recenter map on player). Hotkeys call methods on `JsApi` / the window instance.
6. On window close: persist current window geometry + opacity + layer toggles back to user config.
7. `webview.start(gui='edgechromium', debug=False)` blocks the main thread.

### `coord_parser.py` (B1)
Pure function module. Port Muslix's parser (`coordinate_parser.py`), but:
- Return `tuple[float, float, float]`, not a re-formatted string.
- Drop the `normalize_number` pretty-printer (we don't need vulnona-formatted output).
- Keep all format variants (separator types, Unicode minus, keyword variants).
- Add: explicit rejection of any tuple whose absolute values exceed `2_000_000` cm (sanity bound — outside the Gateway playable area by a factor of 4).

### `web/index.html` (B2)
- Loads Leaflet 1.9.4 **locally bundled** (drop `leaflet.js` + `leaflet.css` into `web/vendor/` — no CDN, per R1 and our offline-use requirement).
- Contains a `<div id="map">` (100vw × 100vh), a top-right collapsible `<div id="controls">` with an opacity slider and layer toggle checkboxes, and a bottom status strip.
- Inlines a tiny bootstrap `<script>` that waits for `pywebviewready`, then loads `map.js`.

### `web/map.js` (B2)
- Initializes Leaflet with `CRS: L.CRS.Simple` and image overlay for `gateway_map.png`.
- Defines `CALIBRATION` (see §2 / §6), `worldToLatLng(x, y)`, and layer groups.
- Creates one `L.LayerGroup` per POI category. Reads `pois.json` via `fetch('./pois.json')`.
- Creates a global `window.updatePlayer(x, y)` function that moves a `L.circleMarker`.
- Wires up opacity slider → `pywebview.api.set_opacity(v)` AND local CSS (`document.body.style.opacity = v`) for immediate feedback.
- Wires up layer toggles → `map.addLayer / removeLayer` + `pywebview.api.save_layer_state(name, enabled)`.

### `web/style.css` (B2)
Dark theme. `body { background: #000; color: #ddd }`, transparent-feeling `#controls` card (`rgba(0,0,0,0.7)`), Leaflet attribution hidden (it's our map, not a tile provider).

### `web/pois.json` (B2)
Starter dataset. Shape:
```json
{
  "sanctuaries": [ { "name": "...", "x": 0, "y": 0, "todo_calibration": true } ],
  "wallows":     [ ... 23 entries ... ],
  "salt_licks":  [ ... 9 entries ... ],
  "migrations":  [ ... 12 entries ... ]
}
```
Placeholder coords flagged with `"todo_calibration": true` until real Deep Dive data is ingested (post-v1).

### `config_default.json` (B1)
User preferences with sane defaults. See §5 for exact shape.

---

## 4. JsApi class — Python ↔ JS contract

```python
class JsApi:
    # Called FROM JS (via pywebview.api.xxx). Return values are JSON-serializable.
    def set_opacity(self, value: float) -> bool: ...    # 0.3..1.0, persist to config
    def save_layer_state(self, layer: str, on: bool) -> bool: ...
    def save_window_geometry(self, x: int, y: int, w: int, h: int) -> bool: ...
    def get_config(self) -> dict: ...                    # full config dump for JS init
    def log(self, level: str, msg: str) -> None: ...     # JS->Python logging
    def quit_app(self) -> None: ...                      # graceful shutdown

    # NOT exposed — starts with `_`, invisible to JS per pywebview rules
    def _window(self): return self._win
    def _set_window(self, w): self._win = w
```

Python → JS direction (called from B1's clipboard thread and hotkey handlers):
- `window.evaluate_js(f"window.updatePlayer({x}, {y})")` — push coords
- `window.evaluate_js("window.recenter()")` — center map on player
- `window.evaluate_js("window.toggleVisible()")` — show/hide UI chrome (NOT the window itself; the window is hidden by `window.hide()` from Python)

**Ready signal:** JS must wait for `window.pywebviewready` event before calling `pywebview.api.*`. This is a documented pywebview requirement (confirmed 2026-04-16).

---

## 5. `create_window` args + config schema

### `create_window` call
```python
window = webview.create_window(
    title='Isle Overlay',
    url=_resolve_web_path('index.html'),   # file:// URL to bundled web/index.html
    js_api=JsApi(),
    width=cfg['window']['w'],      # default 520
    height=cfg['window']['h'],     # default 620
    x=cfg['window']['x'],          # nullable — None = OS default
    y=cfg['window']['y'],
    resizable=True,
    frameless=True,
    easy_drag=True,
    on_top=True,
    # transparent=True  INTENTIONALLY OMITTED — see OQ-1
    background_color='#000000',
    text_select=False,
    zoomable=False,
    min_size=(360, 420),
)
webview.start(gui='edgechromium', debug=False)
```

### `config_default.json`
```json
{
  "version": 1,
  "window":     { "w": 520, "h": 620, "x": null, "y": null },
  "opacity":    0.85,
  "hotkeys":    { "toggle": "ctrl+alt+m", "recenter": "ctrl+alt+r" },
  "clipboard":  { "autostart": true, "poll_ms": 300 },
  "layers":     { "sanctuaries": true, "wallows": true, "salt_licks": true, "migrations": true },
  "calibration": {
    "status": "rough",
    "img_w": 4096, "img_h": 4096,
    "world_x_min": -500000, "world_x_max": 500000,
    "world_y_min": -500000, "world_y_max": 500000,
    "a":  0.004096, "b": 0, "c":  2048,
    "d":  0,        "e": -0.004096, "f": 2048
  },
  "map_image": "gateway_map.png"
}
```

---

## 6. Exact coord→pixel→latLng formula (copy into `web/map.js`)

```js
// Calibration MUST match config_default.json.calibration.
// world_x, world_y are raw Isle coords in cm (from the clipboard, parsed by coord_parser.py).
const CAL = {
  a: 0.004096, b: 0,         c: 2048,
  d: 0,        e: -0.004096, f: 2048,
  img_w: 4096, img_h: 4096,
};

function worldToPixel(wx, wy) {
  const px = CAL.a * wx + CAL.b * wy + CAL.c;
  const py = CAL.d * wx + CAL.e * wy + CAL.f;
  return [px, py];
}

// Leaflet CRS.Simple: L.latLng takes [y, x]. Y is inverted so top-of-image = high lat.
function worldToLatLng(wx, wy) {
  const [px, py] = worldToPixel(wx, wy);
  return L.latLng(CAL.img_h - py, px);   // note: [lat=y_from_bottom, lng=x]
}

// Map bounds:
const bounds = [[0, 0], [CAL.img_h, CAL.img_w]];
const map = L.map('map', { crs: L.CRS.Simple, minZoom: -3, maxZoom: 3, zoomSnap: 0.25 });
L.imageOverlay('gateway_map.png', bounds).addTo(map);
map.fitBounds(bounds);

// Player dot — exposed globally, called by Python via evaluate_js:
let playerMarker = null;
window.updatePlayer = (wx, wy) => {
  const ll = worldToLatLng(wx, wy);
  if (!playerMarker) {
    playerMarker = L.circleMarker(ll, { radius: 7, color: '#ff3b30', weight: 2, fillOpacity: 0.9 }).addTo(map);
  } else {
    playerMarker.setLatLng(ll);
  }
};
window.recenter = () => { if (playerMarker) map.panTo(playerMarker.getLatLng()); };
```

**Footgun reminder (OQ-6):** `L.CRS.Simple` wants `[y, x]`. Getting this wrong produces a mirror-flipped map and hours of confusion.

---

## 7. Threading model

```
┌─────────────────────────────────────────────────────────────┐
│ MAIN THREAD                                                 │
│  - webview.create_window(...)                               │
│  - webview.start(gui='edgechromium')  [BLOCKS]              │
└─────────────────────────────────────────────────────────────┘
┌─────────────────────────────────────────────────────────────┐
│ DAEMON THREAD: ClipboardWatcher                             │
│  while True:                                                │
│    txt = pyperclip.paste()                                  │
│    if txt != last:                                          │
│      coords = parse_coords(txt)                             │
│      if coords:                                             │
│        window.evaluate_js(f"window.updatePlayer({x},{y})")  │
│      last = txt                                             │
│    sleep(0.3)                                               │
└─────────────────────────────────────────────────────────────┘
┌─────────────────────────────────────────────────────────────┐
│ DAEMON THREAD (keyboard lib): global hotkey callbacks       │
│  - keyboard.add_hotkey('ctrl+alt+m', toggle_visibility)     │
│  - keyboard.add_hotkey('ctrl+alt+r', recenter_player)       │
└─────────────────────────────────────────────────────────────┘
```

- JsApi method calls arrive on pywebview-internal threads (per pywebview docs, exposed functions "run in separate threads and are not thread-safe"). Guard all config writes with a `threading.Lock`.
- `window.evaluate_js` is safe to call from any thread.
- Never call `keyboard.add_hotkey` before `webview.start()` — wait until the window is ready (bind in a `window.events.loaded` handler).

---

## 8. File ownership — B1 vs B2 (zero overlap)

### B1 produces (Python + config)
1. `overlay_app.py` — entry, window, clipboard thread, hotkeys, JsApi class, config load/save.
2. `coord_parser.py` — ported regex parser, returns `tuple[float, float, float] | None`.
3. `config_default.json` — exact schema in §5.
4. `requirements.txt` — exact versions in §9.

### B2 produces (Web UI)
1. `web/index.html` — Leaflet-bootstrapping HTML skeleton.
2. `web/map.js` — Leaflet init, `CALIBRATION`, `worldToLatLng`, POI layers, `window.updatePlayer`.
3. `web/style.css` — dark theme, overlay chrome.
4. `web/pois.json` — starter POI dataset (placeholders OK, flag `todo_calibration`).
5. `web/vendor/leaflet.js` + `web/vendor/leaflet.css` — bundled Leaflet 1.9.4 (B2 downloads from leafletjs.com/download).

### I1 produces (integration — downstream)
- `README.md`, `run.bat`, `isle-overlay.spec`, `tests/test_coord_parser.py`, PyInstaller bundling, the `_resolve_web_path` helper (or verifies B1's), calibration refinement pass, `.gitignore`.

### Shared contract (NEITHER B1 NOR B2 modifies without A1 signoff)
- The `JsApi` method signatures in §4.
- The `CALIBRATION` constants in §2/§6 (must match between `config_default.json` and `map.js`).
- The `window.updatePlayer(x, y)` function name/signature.

---

## 9. Dependencies (exact versions → `requirements.txt`)

```
pywebview==5.3.2
pyperclip==1.9.0
keyboard==0.13.5
```

- **pywebview 5.3.2** — latest 5.x as of Apr 2026. Ships `js_api` bridge, `frameless`, `on_top`, `easy_drag`. `transparent` is unsupported on Windows (see OQ-1).
- **pyperclip 1.9.0** — same as Muslix used; mature.
- **keyboard 0.13.5** — global hotkey registration. Requires admin on some Win10 configs; document in README.
- **PyInstaller 6.11.1** — I1 adds this to `requirements-dev.txt` (NOT shipped runtime dep).

No `selenium`, no `webdriver-manager`, no `requests`, no `psutil`. Muslix needed them; we don't.

---

## 10. Post-v1 roadmap (not for B1/B2)

- Three-point calibration wizard (OQ-2).
- Click-through mode (Win32 `WS_EX_TRANSPARENT`) for true overlay behavior.
- POI editor (users add personal markers, saved to `%APPDATA%`).
- Multi-map support (Spiro, Isla Spiro V3, etc.) — switch calibration profiles.
- Discord RPC integration (optional).
- Ingest Deep Dive POI dataset once we confirm licensing.

---

## 11. Verification / fact-check log

- **pywebview API surface** — verified via WebFetch of `pywebview.flowrl.com/guide/interdomain.html` and WebSearch (2026-04-16). `create_window` args `frameless`, `on_top`, `easy_drag`, `js_api` all confirmed. `transparent` confirmed NOT supported on Windows.
- **Leaflet 1.9.4** — confirmed as current stable on leafletjs.com (2026-04-16). `CRS.Simple` coord order `[y, x]` confirmed from leafletjs.com docs.
- **Muslix calibration** — confirmed ABSENT from the Muslix repo (grep for `bounds|calibrat|pixel|scale|extent|world_to|worldTo` returned zero matches across all `.py` and `.json` files in `C:\Users\aguir\the-isle-map-updater\`).
- **Muslix coord format** — verified from `coordinate_parser.py` (lines 106–145), `test_isle_coordinates.py` (lines 64–95), and the in-source comment at `isle_map_updater.py:45`.

End of A1 contract.
