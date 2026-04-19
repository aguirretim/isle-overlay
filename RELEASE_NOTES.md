## v1.0.10 — compact mode no longer hides its own restore button

The actual cause of "user shrunk the window and can't restore" reports
turned out to be compact mode, not the resize grip. The compact-mode
CSS only hid 3 of the 6 non-essential top-bar buttons; `btn-attach`,
`btn-group`, `btn-clear-loc`, and the profile chip stayed visible.
At 340 px wide that pushed `btn-compact` (the + expand button) off the
right edge — user could see the bar but had no UI way to restore.

Two fixes:

  * **CSS**: every non-essential element is now hidden in compact
    mode. Only the drag handle, `btn-compact` (+), and `btn-close` (✕)
    remain. Plenty of room to reach both at 340 px.
  * **Keyboard escape**: new `Ctrl+Alt+C` global hotkey toggles
    compact mode. Even if the in-UI button is somehow unreachable
    (a future regression, OS rendering quirk, etc.), users can always
    expand back to a usable window without touching config files.
    Bound via `cfg.hotkeys.compact` (default `ctrl+alt+c`).

README hotkey table updated.

## v1.0.9 — auto-rescue when the window ends up too small

A user reported still hitting the unusable-tiny-window state even after
v1.0.7. Two layers added:

  * **Launch clamp now always enforces width.** v1.0.7 bypassed the
    launch clamp when `compact_mode=true` so a legitimate compact
    start could re-open at 340x46 — but a pre-v1.0.7 user with a
    corrupt saved width AND `compact_mode=true` could still open
    sub-compact-floor with no visible compact button to click for
    restore. Width is now always clamped to the user floor (340);
    height is per-mode (compact-floor in compact, user-floor otherwise).

  * **JS detect-and-correct rescue.** A new `wireSizeRescue()` runs
    once 700ms after page load and re-runs on every resize event
    (debounced). If the window is below the safe minimum AND the user
    is not mid-grip-drag, it forces a resize back to the appropriate
    floor. In compact mode it snaps up to 340x46; in normal mode it
    expands to a known-good 520x620 default. Diagnostic line written
    to debug.log so post-mortem analysis can spot what triggered the
    rescue.

Either layer alone fixes the friend's case; together they cover any
path that ever produces a sub-floor window — current bugs, future
bugs, and the corrupt-saved-state from older versions.

Four new unit tests pin the launch clamp's per-mode behavior.

## v1.0.8 — revert "Taco" disambiguation

v1.0.6 added "(Psittacosaurus)" everywhere "Taco" appeared. Reverting
that — the in-game name "Taco" is enough on its own and pinning it to
a specific species risks being wrong if Evrima later changes the AI.
Layer-panel checkbox, Visible-Now legend, per-marker tooltip, and the
source comment all go back to plain "Taco".

## v1.0.7 — can't shrink the window into an unrecoverable state anymore

A user reported dragging the corner resize grip down to a tiny size
and then being unable to grab anything to make the window full-size
again. The minimum size in `resize_window` was 220×40 — well below
the dimensions where the resize grip itself stays clickable.

Two-tier floor now:

  * **User-grip floor: 340×220.** Anything the user drags via the
    bottom-right grip is clamped here. That's enough to keep the full
    top-bar visible (so the compact-toggle stays one click away) and
    leaves the grip itself in a clickable corner.
  * **Compact-mode floor: 300×40.** The compact-toggle JS now passes
    `allow_compact=true` when shrinking to the toolbar strip, so the
    grip floor doesn't apply. Compact's own button is always visible
    at that size, so it's always undoable.

Launch-time geometry is also clamped to the user floor unless
`compact_mode` is set in config — that means anyone with a corrupt
saved-tiny size from a pre-fix version automatically recovers on the
next launch.

JS-side grip clamp raised to match (340×220) so the bridge never
sees out-of-range requests. Seven new unit tests pin both floors.

## v1.0.6 — "T" markers spell out Psittacosaurus

The "T" glyph on the map is `food_taco` — community slang for
Psittacosaurus, the small parrot-beaked herbivore. Anyone who hadn't
heard the nickname before had no way to know what those markers were.

Three label tweaks make it self-explanatory:

  * Layer panel checkbox now reads "Taco (Psittacosaurus)" instead of
    just "Taco", with a hover-title that explains the nickname.
  * The Visible-Now legend chip uses the same expanded label.
  * Hovering any individual "T" marker on the map appends
    "— Psittacosaurus" to the tooltip (e.g. "Taco 7 — Psittacosaurus").

The actual symbol stays "T" — keeping the consistent single-letter
abbreviation scheme the other AI prey markers (B/C/D/G/R/g) use.

## v1.0.5 — OCR no longer mixes area names with food/dino entries

Fixes the parsing bug where area / landmark / sanctuary names sometimes
ended up in the species column of the parsed Status Report, and where
food or dino names sometimes leaked into a previous entry's biome list.
Both happen when consecutive Status Report entries run together in the
OCR text and the regex walk-back / biome split can't tell where one
entry ends and the next begins.

Two vocabulary gates were added:

  * **Species gate** — if a candidate species name is an exact match
    against a known area/landmark/sanctuary/mountain name from
    `web/pois.json`, the entry is rejected as a misparsed area.
  * **Biome gate** — if a token in a parsed biome list is an exact
    match against a known food or dino name (from
    `AI_PREY_TO_FOOD_KEY` + `FOOD_KEY_TO_DISPLAY` + the player species
    fix table), it's dropped as bled-in noise from the next entry.

Both gates use exact case-insensitive matches only. Substring matching
would discard legitimate biomes like "Highland" or "Plains" that share
words with food/area names. The biome gate filters across both AI prey
(Boar, Deer, Crab...) and herbivore food (Mango, Brazil Nuts, Mountain
Ash...), and the species gate covers all 24 areas + 7 sanctuaries +
44 surface landmarks + the underwater landmarks + the mountain set.

If `web/pois.json` can't be located (rare — only happens in
extremely stripped dev installs), the area gate falls back to a no-op.
Six new unit tests pin both the filtering and the no-regression cases.

## v1.0.4 — OCR teleports much harder to slip past

The Tab→OCR coord capture used to occasionally launch the player marker
across the map when Windows.Media.Ocr misread a digit on the Status
Report. The "two-sample agreement" guard catches OCR results that *flap*
between two captures, but the same image OCR'd twice almost always
produces the *same* misread — so a consistent error sailed straight
through both samples. And the per-axis outlier check anchored against
the last accepted OCR position, which was None on the first Tab of a
session and reset after 30 seconds of inactivity.

Two changes:

1. **Clipboard now anchors the OCR outlier check.** Every Copy Location
   the user makes (game-supplied, never OCR'd, ground truth) now feeds
   the outlier anchor as well as the player marker. Any OCR result that
   implies a >250k unreal-unit jump on either axis from a recent
   clipboard read is now rejected as a misread. Previously the outlier
   check only knew about previous OCR results, so a clipboard-only
   user got zero protection.

2. **Anchor freshness window extended 30s → 120s.** The per-axis cap
   (250k units / 2 minutes ≈ 2 km/s) is still well above any in-game
   movement speed, so widening the window doesn't dilute the check —
   it just keeps the anchor live for normal play patterns where Tab
   and Copy Location can be 60-90 seconds apart.

Net effect for users who use Copy Location even occasionally: random
across-map teleports from Tab→OCR should drop close to zero. Accepted
OCR coords now also log their delta from the anchor in `debug.log` so
near-misses are diagnosable post-hoc.

## v1.0.3 — opacity slider can't lock itself away anymore

Fixes a UX self-lockout: pulling the window-opacity slider all the way
to the bottom used to fade the top-bar (and the slider itself) to about
1% visible, leaving no practical way to drag it back up short of
remembering the Ctrl+Alt+↑ hotkey.

Root cause: the slider was driving **both** a true Win32 alpha
(`SetLayeredWindowAttributes`, desired) **and** `document.body.style.opacity`
(legacy CSS dim, redundant). The two multiplied, and at slider 0.10 the
compound was 0.01 — unusable.

Fix: `document.body.style.opacity` is now floored at **0.5** in every
path (slider, hotkey bump, initial load from config). The Win32 alpha
still follows the slider 1:1, so the see-through-the-overlay effect is
preserved at the full 0.10–1.00 range. The only change users notice is
that at very low slider values the top-bar remains legible instead of
dissolving into the game behind. Existing users whose saved config has
a very low opacity will still see the desired translucency effect, just
without losing their controls.

The `beforeunload` persistence handler now also reads from the slider
element (true user intent) rather than `body.style.opacity` (now
clamped), so the saved value round-trips correctly.

## v1.0.2 — actually catches the pythonnet crash this time

v1.0.1 moved the prereq check to before `import webview`, but pywebview's
Windows backend doesn't load pythonnet at import time — it defers it to
`guilib.initialize()`, which only runs during `webview.start()`. That
meant the guard was wrapping the wrong spot and the crash still
reached users as an "Unhandled exception in script" popup.

v1.0.2 fixes it three ways:

1. **Mark-of-the-Web scrub.** When Windows downloads a ZIP from the web
   and the user extracts it without clicking Properties → Unblock first,
   every DLL inside inherits a `Zone.Identifier` alternate data stream.
   .NET Framework's code-access-security then refuses to resolve managed
   entry points in those DLLs — the exact signature of the crash users
   were seeing. Startup now strips the ADS from every bundled binary
   silently, fixing the most common root cause without any user action.

2. **pythonnet canary.** We now eagerly `import clr` during the prereq
   check so any runtime failure happens inside our try/except and
   surfaces as a readable dialog instead of a traceback popup.

3. **Better error text.** The dialog now lists the "Unblock the ZIP
   before extracting" step first, since that's the single fix that
   resolves 90% of reports.

## v1.0.1 — friendlier runtime-missing error

Patch release. Only one change: when `isle-overlay.exe` is run on a
Windows install that's missing **.NET Framework 4.7.2+** or the
**Microsoft Edge WebView2 Runtime**, you now get a clear dialog
offering to open the Microsoft installer pages, instead of the
opaque *"Unhandled exception in script — Failed to resolve
Python.Runtime.Loader.Initialize"* crash.

These runtimes ship pre-installed on almost every modern Windows,
but stripped-down setups (N/KN editions, LTSC, aggressively
"debloated" builds) can be missing them. Nothing else changed — if
v1.0.0 launched fine for you, so will v1.0.1.

---

## v1.0.0 — first public release

The full Isle Overlay as a zipped Windows app. No Python install
required — just download, unzip, run.

### What's in this release

**Core overlay**
- Always-on-top, frameless, draggable map window that sits over
  *The Isle: Evrima* in Borderless Windowed mode
- Full Gateway basemap bundled (~4.4 MB, sourced from VulnonaMAP)
- 946 POIs across 22 categories with accurate coordinate calibration
- Clipboard + Tab→OCR auto-capture so your player marker follows
  your in-game position without any clicking
- Per-axis outlier rejection + two-sample OCR agreement so a
  misread digit can't teleport your dot
- Trail breadcrumbs with heading arrow, Shift+Click waypoint pins,
  4 window transparency modes, attach-to-game follower

**Group Sync (multi-player)**
- Create or join an 8-char room code; share with up to 8 friends
- Live peer positions, breadcrumbs, shared Shift+Click target pins,
  and a rolling text chat — all over a public MQTT broker with no
  account required
- Auto-rejoin your last room on launch (opt-in)
- Each peer gets a distinct color from an 8-color palette; your own
  color is a freely chosen hex via a color wheel picker

**Status Report OCR**
- Parses Diet, Server, Player count, in-game Time, and the full
  Preferred Food list (including the Sanctuary premium tier for
  herbivores)
- Auto-enables the food layers you can actually eat — Carnivore
  gets AI prey (Boar, Deer, etc.), Herbivore gets plants (Banana,
  Mango, Apollans, Sanctuary Mushroom, etc.) across 27 species
- Hover any food or dino name for an in-game reference image

**Player identity**
- Pick your own marker color from a native color wheel
- Pick your playable dino from a dropdown (19 species, grouped by
  diet) — marker shows the actual dino's in-game art

### Download

**File:** `isle-overlay-v1.0.0.zip`
**Size:** 42 MB (compressed); ~104 MB when extracted
**SHA256:** `4934310392553744DE4F101A9626C58C108B76B5A2365B31D664E7F44017D174`

### How to run (non-technical friends)

1. Download the ZIP above.
2. Right-click the ZIP → **Properties** → tick **Unblock** → **OK**.
3. Extract the ZIP anywhere (Desktop, a new folder, etc.).
4. Open the extracted folder and double-click **`isle-overlay.exe`**.
5. First launch only: if Windows shows *"Windows protected your PC"*,
   click **More info → Run anyway**. One-time prompt. Windows
   remembers your choice after that.

### Why does Windows warn me?

This is a free app made by a friend. Because it isn't signed by a
paid certificate authority, Windows doesn't recognize the publisher
yet. The full source code is public at
https://github.com/aguirretim/isle-overlay — every line is
inspectable. The warning goes away after you click *Run anyway* on
your first launch.

### Per-user state

Your settings (window position, color, nickname, last Group Sync
room, layer toggles) are saved to
`%APPDATA%\isle-overlay\config.json` — separate from the extracted
folder, so you can delete or replace the app folder without losing
your settings.

### Known caveats

- **First launch SmartScreen popup** — normal for any unsigned app.
  One *Run anyway* click fixes it permanently for you.
- **Windows OCR language pack** is required for the Tab
  auto-capture feature. Most Windows 10/11 installs already have
  it; if not, Settings → Apps → Optional features → Add a feature
  → search *"OCR"* → install the English pack.
- **MQTT Group Sync** uses a public broker (broker.hivemq.com).
  Anyone with your 8-character room code can see positions and
  chat — only share codes with friends you trust.
