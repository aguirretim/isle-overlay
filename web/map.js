/* ============================================================
   Isle Overlay — map.js
   Leaflet 1.9.4 + L.CRS.Simple + imageOverlay.

   Architecture contract: PROJECT_PLAN.md §6 (calibration),
   §4 (JsApi), §8 (B2 file ownership).

   Coord system footgun (OQ-6):
     L.CRS.Simple takes L.latLng(y, x), NOT (x, y).
     worldToLatLng() encapsulates this — use it everywhere.

   ============================================================
   22-CATEGORY + 49-FOOD PALETTE TABLE (71 total)
   ------------------------------------------------------------
   Colours live in style.css as --cat-<key> custom props; this
   table is the single source of truth for design review.
   Hue families:  amber/gold · lime/green · cyan/blue ·
                  brown/mud · slate/tan · magenta · white-α · red
                  v4: orange-red (prey) · fruit-yellow · petal · stone-gray

   key                           | colour    | symbol        | default
   ------------------------------|-----------|---------------|--------
   sanctuaries                   | #f5d061   | star ★        | ON
   migrations                    | #7ecf4a   | polyline      | ON
   patrol_zones                  | #55c0a0   | polyline      | OFF
   salt_licks                    | #9ec5ff   | diamond ◆     | ON
   wallows                       | #9b6b3a   | filled dot ●  | OFF
   areas                         | #ffd966   | uppercase text| ON
   landmarks_surface             | #f2fae0   | text          | ON
   landmarks_underwater          | #8aa8bd   | italic + (uw) | OFF
   mountains                     | #a7b0b8   | triangle ▲    | OFF
   mud_pools                     | #8a5a2a   | squiggle ≈    | OFF
   tp_points                     | #e14db0   | circle ⊙      | OFF
   drinking_water_river_pond     | #4aa8d0   | drop ●        | OFF
   drinking_water_waterfall      | #8fd0e8   | tilde ~       | OFF
   caves_surface                 | #6b6b6b   | solid polyline| OFF
   caves_underwater              | #5a7a90   | dashed poly   | OFF
   cave_exits_up                 | #9ef08a   | chevron ▲     | OFF
   cave_exits_down               | #ff7d7d   | chevron ▼     | OFF
   air_currents                  | #f0f8ff   | arrow ➔ rot   | OFF
   updrafts                      | #f0f8ff   | up-arrow ⇧    | OFF
   roads                         | #d7b57a   | solid poly    | OFF
   trails                        | #b39560   | dashed poly   | OFF
   ditches                       | #d4a017   | dotted poly   | OFF
   hoists                        | #e8c048   | chevron ⋀     | OFF
   ------------------------------|-----------|---------------|--------
   v4 FOOD — terrestrial prey (letters, orange-red family, OFF by default)
   food_boar                     | #d6884a   | B             | OFF
   food_chicken                  | #e8905a   | C             | OFF
   food_deer                     | #e69e5a   | D             | OFF
   food_goat                     | #c47040   | G             | OFF
   food_rabbit                   | #f0a868   | R             | OFF
   food_taco                     | #d47c52   | T             | OFF
   v4 FOOD — aquatic (cyan family)
   food_fish                     | #4ac5d0   | ⌘             | OFF
   food_crab                     | #5ad8c5   | K             | OFF
   food_frog                     | #60b89a   | F             | OFF
   food_turtle                   | #4aa8b8   | ⬢             | OFF
   v4 FOOD — fruits (warm yellow-orange, filled ● per hue)
   food_ash / food_banana / food_coconut / food_jackfruit / food_mango
   food_melon / food_orange / food_redcurrant / food_papaya / food_pumpkin
   v4 FOOD — nuts (muted brown, ◈)
   food_brazilnuts / food_cashew
   v4 FOOD — vegetables (earthy, ▼)
   food_potato / food_radish / food_pumpkin (overlap: treated as fruit)
   v4 FOOD — flowers (petal, ✿, each unique hue)
   food_fireweed / food_marigold / food_sunchoke / food_trillium
   food_azureapol / food_crimapol / food_violetapol
   v4 FOOD — other plants (muted green, leaf glyph)
   food_agave / food_fiddlehead / food_sumac / food_dulse / food_potatovine
   v4 FOOD — mushrooms (tan/red-cap, ◎)
   food_chanterelle / food_russula
   v4 FOOD — earthworks (stone gray, ■)
   food_gastro
   Group aliases (synthetic — not rendered as their own marker set; HTML
   group-toggle checkbox multiplexes onto the 39 species):
   food_terrestrial_prey / food_aquatic / food_fruits / food_nuts
   food_vegetables / food_flowers / food_other_plants / food_mushrooms
   food_earthworks / foods_all
   ============================================================ */

(() => {
  "use strict";

  // --------------------------------------------------------------------
  // 1. CALIBRATION — Gateway_v0.21, imported from VulnonaMAP.
  //    Derivation + parity notes unchanged from v3.  The game2map
  //    transform MUST match Vulnona's js/map.js lines 2586-2593 for
  //    axis_X == "H".  Parity test locks this.
  // --------------------------------------------------------------------
  const CAL = Object.freeze({
    map_version:              "Gateway_v0.21",
    source:                   "VulnonaMAP v4.22.10 (https://vulnona.com/game/map/)",
    unreal_to_simple_divisor: 1000,
    min_X:           -607,
    max_X:            509,
    min_Y:           -505,
    max_Y:            607,
    scale:              2.5,
    axis_X:             "H",
    image_width_px:  7800,
    image_height_px: 7817,
    status:         "calibrated-from-vulnona",
  });

  const CAL_VULN_RANGE_X = CAL.max_X - CAL.min_X;
  const CAL_VULN_RANGE_Y = CAL.max_Y - CAL.min_Y;
  const CAL_PX_PER_UNIT_H = CAL.image_width_px  / CAL_VULN_RANGE_Y;
  const CAL_PX_PER_UNIT_V = CAL.image_height_px / CAL_VULN_RANGE_X;

  const WORLD_BOUND = 2_000_000;

  function worldToPixel(wx, wy) {
    const sx = wx / CAL.unreal_to_simple_divisor;
    const sy = wy / CAL.unreal_to_simple_divisor;
    const rawX = (sx - CAL.min_X) * CAL_PX_PER_UNIT_V;
    const rawY = (sy - CAL.min_Y) * CAL_PX_PER_UNIT_H;
    if (CAL.axis_X === "H") return [rawY, rawX];
    return [rawX, rawY];
  }

  function worldToLatLng(wx, wy) {
    const [px, py] = worldToPixel(wx, wy);
    return L.latLng(CAL.image_height_px - py, px);
  }

  // Inverse of worldToLatLng — used by Group Sync's shared-pin publish so
  // a Shift+Click on the local map sends real Unreal-cm coords to peers.
  function latLngToWorld(ll) {
    const lng = ll.lng;
    const invY = CAL.image_height_px - ll.lat;
    let rawX, rawY;
    if (CAL.axis_X === "H") { rawX = invY;  rawY = lng;  }
    else                    { rawX = lng;   rawY = invY; }
    const sx = rawX / CAL_PX_PER_UNIT_V + CAL.min_X;
    const sy = rawY / CAL_PX_PER_UNIT_H + CAL.min_Y;
    return { x: sx * CAL.unreal_to_simple_divisor, y: sy * CAL.unreal_to_simple_divisor };
  }

  // --------------------------------------------------------------------
  // 2. Map bootstrap
  // --------------------------------------------------------------------
  const MAP_BOUNDS = [[0, 0], [CAL.image_height_px, CAL.image_width_px]];

  const map = L.map("map", {
    crs: L.CRS.Simple,
    minZoom: -3,
    maxZoom: 2,
    zoomSnap: 0.5,
    zoomControl: true,
    attributionControl: false,
    preferCanvas: true,
    zoomAnimation: true,
    fadeAnimation: true,
  });

  map.setMaxBounds([
    [-CAL.image_height_px * 0.5, -CAL.image_width_px * 0.5],
    [ CAL.image_height_px * 1.5,  CAL.image_width_px * 1.5],
  ]);

  // --------------------------------------------------------------------
  // 3. Base image loader (unchanged probe: webp → png).
  // --------------------------------------------------------------------
  const MAP_IMAGE_CANDIDATES = ["assets/gateway.webp", "assets/gateway.png"];
  let baseLayer = null;

  (function tryLoadBaseImage(candidates = MAP_IMAGE_CANDIDATES.slice()) {
    const url = candidates.shift();
    if (!url) {
      const notice = document.getElementById("map-notice");
      if (notice) notice.classList.remove("hidden");
      map.fitBounds(MAP_BOUNDS);
      return;
    }
    const probe = new Image();
    probe.onload = () => {
      baseLayer = L.imageOverlay(url, MAP_BOUNDS, { opacity: 1.0, interactive: false }).addTo(map);
      map.fitBounds(MAP_BOUNDS);
      // If user adjusted Map transparency before the basemap loaded
      // (e.g. from a saved config), apply it now.
      if (typeof _pendingMapAlpha === "number") {
        try { baseLayer.setOpacity(_pendingMapAlpha); } catch (_) {}
      }
    };
    probe.onerror = () => tryLoadBaseImage(candidates);
    probe.src = url;
  })();
  let _pendingMapAlpha = null;

  // --------------------------------------------------------------------
  // 4. Category metadata — symbols, polyline options, defaults.
  //
  //    POINT categories use an L.divIcon with a per-category CSS class
  //    (.poi-marker-<key>) and a Unicode symbol.  Colours live in CSS
  //    (--cat-<key>) so we don't duplicate them here.
  //
  //    POLYLINE categories supply color/weight/dashArray explicitly to
  //    L.polyline via the renderer — those can't be driven by CSS.
  //
  //    LABEL categories (areas + both landmark variants) use divIcon
  //    with a styled <span>; colour and size live in style.css.
  //
  //    `default: true` → ON at first load.  Everything else OFF, user
  //    opts in.  The "Display ALL" button in the layer panel flips
  //    them on in one shot.
  // --------------------------------------------------------------------
  const POINT_SYMBOL = Object.freeze({
    sanctuaries:               "\u2605",        // ★
    salt_licks:                "\u25C6",        // ◆
    wallows:                   "\u25CF",        // ●
    drinking_water_river_pond: "\u25CF",        // ●
    drinking_water_waterfall:  "\u223C",        // ∼
    mountains:                 "\u25B2",        // ▲
    mud_pools:                 "\u2248",        // ≈
    tp_points:                 "\u229A",        // ⊙
    cave_exits_up:             "\u25B2",        // ▲
    cave_exits_down:           "\u25BC",        // ▼
    air_currents:              "\u2794",        // ➔ (rotated)
    updrafts:                  "\u21E7",        // ⇧
    hoists:                    "\u22C0",        // ⋀ (chevron up)

    // v4 food — terrestrial prey (letter abbreviations, readable @ 11px)
    food_boar:                 "B",
    food_chicken:              "C",
    food_deer:                 "D",
    food_goat:                 "G",
    food_rabbit:               "R",
    food_taco:                 "T",
    food_galli:                "g",   // Gallimimus — lowercase so it doesn't clash with Goat (G)
    // v4 food — aquatic (distinct glyphs)
    food_fish:                 "\u2318",        // ⌘
    food_crab:                 "K",
    food_frog:                 "F",
    food_turtle:               "\u2B22",        // ⬢
    // v4 food — fruits (filled dot ● tinted per hue)
    food_ash:                  "\u25CF",
    food_banana:               "\u25CF",
    food_coconut:              "\u25CF",
    food_jackfruit:            "\u25CF",
    food_mango:                "\u25CF",
    food_melon:                "\u25CF",
    food_orange:               "\u25CF",
    food_redcurrant:           "\u25CF",
    food_papaya:               "\u25CF",
    food_pumpkin:              "\u25CF",
    // v4 food — nuts (diamond ◈)
    food_brazilnuts:           "\u25C8",
    food_cashew:               "\u25C8",
    // v4 food — vegetables (triangle ▼)
    food_potato:               "\u25BC",
    food_radish:               "\u25BC",
    // v4 food — flowers (✿)
    food_fireweed:             "\u273F",
    food_marigold:             "\u273F",
    food_sunchoke:             "\u273F",
    food_trillium:             "\u273F",
    food_azureapol:            "\u273F",
    food_crimapol:             "\u273F",
    food_violetapol:           "\u273F",
    // v4 food — other plants (leaf ❧)
    food_agave:                "\u2767",
    food_fiddlehead:           "\u2767",
    food_sumac:                "\u2767",
    food_dulse:                "\u2767",
    food_potatovine:           "\u2767",
    // v4 food — mushrooms (◎)
    food_chanterelle:          "\u25CE",
    food_russula:              "\u25CE",
    // v4 food — earthworks (■)
    food_gastro:               "\u25A0",
  });

  const POLYLINE_STYLE = Object.freeze({
    migrations:       { color: "#7ecf4a", weight: 3,   opacity: 0.85, dashArray: null },
    patrol_zones:     { color: "#55c0a0", weight: 2,   opacity: 0.75, dashArray: "4 4" },
    /* Caves: thicker + dark casing so the subterranean polylines read
       clearly even over dark basemap regions (jungle / swamp / shadows).
       Neutral mid-gray on near-black matches how topo maps render caves. */
    caves_surface:    { color: "#a8a8a0", weight: 4, opacity: 1.0,
                        dashArray: null,
                        casing: { color: "#0e0e0e", weight: 7, opacity: 0.85 } },
    /* Underwater caves: cooler blue-gray, dashed pattern keeps them
       distinguishable from surface caves without needing a legend. */
    caves_underwater: { color: "#8fb0c8", weight: 4, opacity: 1.0,
                        dashArray: "8 4",
                        casing: { color: "#081220", weight: 7, opacity: 0.80 } },
    /* Roads: thicker + casing (dark underlay) so the one Vulnona test
       entry on Gateway_v0.21 is actually visible on the basemap. The
       casing is drawn by renderPolylineCategory when `casing` is set. */
    roads:            { color: "#e8c890", weight: 5,   opacity: 1.0,  dashArray: null, casing: { color: "#1a1209", weight: 9, opacity: 0.85 } },
    /* Trails: dashed tan — lighter than roads, dashed pattern sets
       expectation of footpath not vehicle road. */
    trails:           { color: "#b39560", weight: 2,   opacity: 0.90, dashArray: "6 5" },
    ditches:          { color: "#d4a017", weight: 2,   opacity: 0.90, dashArray: "1 5" },
  });

  const LABEL_CLASS = Object.freeze({
    areas:                "poi-label poi-label-area",
    landmarks_surface:    "poi-label poi-label-land-surface",
    landmarks_underwater: "poi-label poi-label-land-underwater",
  });

  // ------------------------------------------------------------------
  // Area-label tier classification (A1 Typographer pass)
  // ------------------------------------------------------------------
  // Five tiers mirror Vulnona's text-class taxonomy
  // (verified against research/vulnona_main.css.ref lines 1201-1217
  // and research/vulnona_panel.css.ref --area-* / --water-* / --land-mt
  // variables).
  //
  //   major    → single-word iconic regions (Delta, Swamps, Mudflats)
  //              rendered as TITLE style — biggest, wide tracking,
  //              brightest amber-gold. Vulnona equivalent: text.area.large
  //   sub      → compound / secondary names (Eastern Jungle, South Plains)
  //              medium amber. Vulnona equivalent: plain text.area
  //   water    → bays, pools, access-to-water (Delta Bay, Tide Pool)
  //              cyan italic, cartographic water convention.
  //              Vulnona equivalent: text.water
  //   mountain → highlands and ridges (Highland, Ridges)
  //              slate near-white. Vulnona equivalent: text.land + --land-mt
  //   coastal  → capes, beaches, coasts, ports (East Coast, NE. Cape,
  //              Southern Beach, Port(Oceanport))
  //              sand-gold. Vulnona has no exact equivalent; picked from
  //              --area-shadow palette family.
  //
  // Pure keyword-match on the POI's name string. Order of tests matters:
  // water/mountain keywords win over the "compound means sub" fallback.
  // ------------------------------------------------------------------
  const AREA_TIER_KEYWORDS = Object.freeze({
    water:    ["bay", "pool", "pond", "lake", "water access"],
    mountain: ["highland", "mount", "peak", "ridge", "plateau"],
    coastal:  ["coast", "cape", "beach", "shore", "port", "isle", "island"],
  });
  const AREA_MAJOR_SINGLETONS = Object.freeze(new Set([
    "delta", "swamps", "mudflats", "jungle", "plains", "ocean",
    "highland", "coastal",
  ]));

  function classifyAreaTier(area) {
    const raw = String((area && area.name) || "").trim();
    if (!raw) return "sub";
    const lc = raw.toLowerCase();

    // Water beats everything — "Delta Bay" is water, not sub.
    for (const kw of AREA_TIER_KEYWORDS.water) {
      if (lc.includes(kw)) return "water";
    }
    // Mountain second — "Highland" singleton → mountain (not major).
    for (const kw of AREA_TIER_KEYWORDS.mountain) {
      if (lc.includes(kw)) return "mountain";
    }
    // Coastal third — Cape/Beach/Coast/Port.
    for (const kw of AREA_TIER_KEYWORDS.coastal) {
      if (lc.includes(kw)) return "coastal";
    }
    // Major: single-word iconic name in the whitelist.
    const tokens = lc.replace(/[().,]/g, " ").split(/\s+/).filter(Boolean);
    if (tokens.length === 1 && AREA_MAJOR_SINGLETONS.has(tokens[0])) {
      return "major";
    }
    // Everything else is a sub-area (compound / descriptor).
    return "sub";
  }

  const AREA_TIER_CLASS = Object.freeze({
    major:    "poi-label-area-major",
    sub:      "poi-label-area-sub",
    water:    "poi-label-area-water",
    mountain: "poi-label-area-mountain",
    coastal:  "poi-label-area-coastal",
  });

  /**
   * Classify a drinking-water POI by its name into a subtype so we can
   * color-code more granularly than the single "river_pond" bucket.
   *
   * Explicit override: if the POI carries `renderer_subtype`, trust
   * it — that's an authoritative flag set by data-source auditors who
   * know the feature better than our regex. (e.g. wiredredman's
   * "Falls Pond" is a pond, NOT a waterfall, despite matching both
   * the `/falls/` and `/pond/` regexes.)
   *
   * Fallback: keyword regex in priority order — pond BEFORE waterfall
   * so compound names like "Falls Pond" don't trigger the waterfall
   * classifier without an override.
   *
   * Returns one of: lake | river | pond | puddle | marsh |
   *   cave_water | specialty | waterfall | default
   */
  function classifyWaterType(poi) {
    const rs = String(poi && poi.renderer_subtype || "").toLowerCase();
    if (rs) return rs;
    const n = String(poi && poi.name || "").toLowerCase();
    // Pond / lake / river checked BEFORE waterfall so compound names
    // like "Falls Pond" classify as pond (the Gateway feature named
    // Falls Pond is a pond downstream of a waterfall, not the waterfall
    // itself).
    if (/\bponds?\b/.test(n))                  return "pond";
    if (/\blakes?\b/.test(n))                  return "lake";
    if (/\briver\b/.test(n))                   return "river";
    if (/\b(falls?|cascade)\b/.test(n))        return "waterfall";
    if (/\b(puddle|shade)\b/.test(n))          return "puddle";
    if (/\b(cave|chamber|grotto)\b/.test(n))   return "cave_water";
    if (/\bendorheic\b/.test(n))               return "specialty";
    if (/\b(swamp|delta|marsh|bog|wetland)\b/.test(n)) return "marsh";
    return "default";
  }

  const WATER_TYPE_CLASS = Object.freeze({
    lake:       "poi-label-water-lake",
    river:      "poi-label-water-river",
    pond:       "poi-label-water-pond",
    puddle:     "poi-label-water-puddle",
    marsh:      "poi-label-water-marsh",
    cave_water: "poi-label-water-cave",
    specialty:  "poi-label-water-specialty",
    waterfall:  "poi-label-water-waterfall",
    default:    "poi-label-water-pond",
  });

  // Per-category label-text colour classes (B1 clarity v4).
  // Rendered by renderPointCategory when a POI has name+kind:text AND
  // belongs to a category we want labeled (mountains, water features,
  // cave exits, roads).  Does not replace the glyph; augments it.
  const TEXT_LABEL_CLASS = Object.freeze({
    mountains:                 "poi-label poi-label-mountain",
    drinking_water_river_pond: "poi-label poi-label-water-body",
    drinking_water_waterfall:  "poi-label poi-label-water-body poi-label-water-waterfall",
    caves_surface:             "poi-label poi-label-cave",
    caves_underwater:          "poi-label poi-label-cave",
    cave_exits_up:             "poi-label poi-label-cave",
    cave_exits_down:           "poi-label poi-label-cave",
    roads:                     "poi-label poi-label-road",
    trails:                    "poi-label poi-label-road",
  });

  // --- v4 FOOD group aliases (legend + HTML group toggles drive these) ---
  // Maps group-key -> array of species keys the group multiplexes onto.
  const FOOD_GROUPS = Object.freeze({
    food_terrestrial_prey: ["food_boar", "food_chicken", "food_deer", "food_goat", "food_rabbit", "food_taco", "food_galli"],
    food_aquatic:          ["food_fish", "food_crab", "food_frog", "food_turtle"],
    food_fruits:           ["food_ash", "food_banana", "food_coconut", "food_jackfruit", "food_mango", "food_melon", "food_orange", "food_redcurrant", "food_papaya", "food_pumpkin"],
    food_nuts:             ["food_brazilnuts", "food_cashew"],
    food_vegetables:       ["food_potato", "food_radish"],
    food_flowers:          ["food_fireweed", "food_marigold", "food_sunchoke", "food_trillium", "food_azureapol", "food_crimapol", "food_violetapol"],
    food_other_plants:     ["food_agave", "food_fiddlehead", "food_sumac", "food_dulse", "food_potatovine"],
    food_mushrooms:        ["food_chanterelle", "food_russula"],
    food_earthworks:       ["food_gastro"],
  });
  const FOOD_SPECIES_KEYS = Object.freeze(
    Object.values(FOOD_GROUPS).reduce((acc, arr) => acc.concat(arr), [])
  );
  const FOOD_GROUP_KEYS = Object.freeze([
    "food_terrestrial_prey", "food_aquatic", "food_fruits", "food_nuts",
    "food_vegetables", "food_flowers", "food_other_plants", "food_mushrooms",
    "food_earthworks", "foods_all",
  ]);

  // Human-readable legend labels.
  const CATEGORY_LABEL = Object.freeze({
    sanctuaries: "Sanctuaries", migrations: "Migrations", patrol_zones: "Patrol Zones",
    salt_licks: "Salt Licks", wallows: "Wallows / Mud Pools", areas: "Area Names",
    landmarks_surface: "Landmarks", landmarks_underwater: "Landmarks (uw)",
    mountains: "Mountains", mud_pools: "Mud Pools", tp_points: "Target Pins",
    drinking_water_river_pond: "River / Pond", drinking_water_waterfall: "Waterfalls",
    caves_surface: "Cave (surface)", caves_underwater: "Cave (underwater)",
    cave_exits_up: "Exit \u2192 Up", cave_exits_down: "Exit \u2192 Down",
    air_currents: "Air Current", updrafts: "Updraft",
    roads: "Road", trails: "Trail", ditches: "Ditch", hoists: "Hoist",
    food_boar: "Boar", food_chicken: "Chicken", food_deer: "Deer",
    food_goat: "Goat", food_rabbit: "Rabbit", food_taco: "Taco", food_galli: "Gallimimus",
    food_fish: "Fish", food_crab: "Crab", food_frog: "Frog", food_turtle: "Turtle",
    food_ash: "Ash", food_banana: "Banana", food_coconut: "Coconut",
    food_jackfruit: "Jackfruit", food_mango: "Mango", food_melon: "Melon",
    food_orange: "Orange", food_redcurrant: "Redcurrant",
    food_papaya: "Papaya", food_pumpkin: "Pumpkin",
    food_brazilnuts: "Brazil Nuts", food_cashew: "Cashew",
    food_potato: "Potato", food_radish: "Radish",
    food_fireweed: "Fireweed", food_marigold: "Marigold",
    food_sunchoke: "Sunchoke", food_trillium: "Trillium",
    food_azureapol: "Azureapol", food_crimapol: "Crimapol", food_violetapol: "Violetapol",
    food_agave: "Agave", food_fiddlehead: "Fiddlehead", food_sumac: "Sumac",
    food_dulse: "Dulse", food_potatovine: "Potato Vine",
    food_chanterelle: "Chanterelle", food_russula: "Russula",
    food_gastro: "Gastroliths",
  });

  // Defaults on first load — opinionated: sanctuaries/migrations/areas/
  // landmarks_surface/salt_licks are the five that make the map immediately
  // useful.  Everything else is OFF so a fresh user isn't drowned.
  const DEFAULT_ON = new Set([
    "sanctuaries",
    "migrations",
    "areas",
    "landmarks_surface",
    "salt_licks",
  ]);

  // Full list of category keys the app renders.  Kept in display order
  // so "Display ALL" flips them predictably.
  // v4 adds 39 food-species keys + 9 group aliases + foods_all = 49 new keys.
  const CATEGORY_KEYS = [
    "sanctuaries", "migrations", "patrol_zones", "salt_licks", "wallows",
    "areas",
    "landmarks_surface", "landmarks_underwater",
    "mountains", "mud_pools", "tp_points",
    "drinking_water_river_pond", "drinking_water_waterfall",
    "caves_surface", "caves_underwater", "cave_exits_up", "cave_exits_down",
    "air_currents", "updrafts",
    "roads", "trails", "ditches", "hoists",
    // v4 food — 39 species
    "food_boar", "food_chicken", "food_deer", "food_goat", "food_rabbit", "food_taco", "food_galli",
    "food_fish", "food_crab", "food_frog", "food_turtle",
    "food_ash", "food_banana", "food_coconut", "food_jackfruit", "food_mango",
    "food_melon", "food_orange", "food_redcurrant", "food_papaya", "food_pumpkin",
    "food_brazilnuts", "food_cashew",
    "food_potato", "food_radish",
    "food_fireweed", "food_marigold", "food_potatovine", "food_sumac",
    "food_sunchoke", "food_trillium",
    "food_azureapol", "food_crimapol", "food_violetapol",
    "food_agave", "food_fiddlehead", "food_dulse",
    "food_chanterelle", "food_russula",
    "food_gastro",
    // v4 food — 10 group aliases (no direct render; HTML multiplexes toggles)
    "food_terrestrial_prey", "food_aquatic", "food_fruits", "food_nuts",
    "food_vegetables", "food_flowers", "food_other_plants", "food_mushrooms",
    "food_earthworks", "foods_all",
  ];

  // --------------------------------------------------------------------
  // 5. Layer groups — one L.LayerGroup per category.
  // --------------------------------------------------------------------
  const layerGroups = {};
  for (const k of CATEGORY_KEYS) layerGroups[k] = L.layerGroup();

  // Apply defaults to the map now (even before pois.json loads, so the
  // initial zoom/paint settles correctly).
  for (const k of CATEGORY_KEYS) {
    if (DEFAULT_ON.has(k)) layerGroups[k].addTo(map);
  }

  // --------------------------------------------------------------------
  // 6. Renderers — a factory per shape.
  // --------------------------------------------------------------------

  function escapeHtml(s) {
    return String(s).replace(/[&<>"']/g, (c) => ({
      "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;",
    }[c]));
  }

  function tooltipText(poi, cat) {
    const name = poi.name || "(unnamed)";
    if (cat === "landmarks_underwater") return `${name} (uw)`;
    if (cat === "air_currents" && Number.isFinite(poi.angle_deg)) {
      return `${name} — ${poi.angle_deg.toFixed(0)}°`;
    }
    if (poi.note) return `${name} (${poi.note})`;
    return name;
  }

  /**
   * Point-style marker: divIcon with a Unicode symbol.
   * CSS class .poi-marker-<cat> owns the color + size.
   * Optional `rotateDeg` rotates the inner glyph (used for air_currents).
   */
  function renderPointCategory(poi, cat, { rotateDeg } = {}) {
    const ll = worldToLatLng(poi.x || 0, poi.y || 0);
    const symbol = POINT_SYMBOL[cat] || "\u25CF";
    const rotCss = Number.isFinite(rotateDeg)
      ? `transform: translate(-50%, -50%) rotate(${rotateDeg}deg);`
      : "";
    const html = `<span class="poi-sym" style="${rotCss}">${escapeHtml(symbol)}</span>`;
    const icon = L.divIcon({
      className: `poi-marker poi-marker-${cat}`,
      html,
      iconSize: null,
      iconAnchor: null,
    });
    const marker = L.marker(ll, { icon, keyboard: false });
    marker.bindTooltip(escapeHtml(tooltipText(poi, cat)), {
      direction: "top",
      offset: [0, -6],
      className: "poi-tip",
      opacity: 1,
    });
    return marker;
  }

  /**
   * Polyline: L.polyline with per-category color/weight/dashArray.
   * Optional `style.casing` paints a dark underlay stroke (thicker, lower
   * opacity) beneath the main line — standard cartographic treatment for
   * roads so they read clearly against varied basemap tints.
   */
  function renderPolylineCategory(poi, cat) {
    const style = POLYLINE_STYLE[cat] || { color: "#fff", weight: 2, opacity: 0.8 };
    const pts = Array.isArray(poi.polyline) ? poi.polyline : null;
    if (!pts || pts.length < 2) return null;
    const latlngs = pts.map(([wx, wy]) => worldToLatLng(wx, wy));

    const lineOpts = {
      color: style.color,
      weight: style.weight,
      opacity: style.opacity,
      interactive: true,
      lineCap: "round",
      lineJoin: "round",
    };
    if (style.dashArray) lineOpts.dashArray = style.dashArray;
    const line = L.polyline(latlngs, lineOpts);
    line.bindTooltip(escapeHtml(tooltipText(poi, cat)), {
      direction: "top",
      className: "poi-tip",
      sticky: true,
      opacity: 1,
    });

    if (!style.casing) return line;
    // Casing: dark underlay stroke, drawn first so the main line paints
    // on top. Returned as a featureGroup so layer toggles move both.
    const casing = L.polyline(latlngs, {
      color: style.casing.color,
      weight: style.casing.weight,
      opacity: style.casing.opacity,
      interactive: false,
      lineCap: "round",
      lineJoin: "round",
    });
    return L.featureGroup([casing, line]);
  }

  /**
   * Text-label marker (areas + landmarks).  Label IS the marker.
   *
   * For `areas` we additionally compute a tier (major/sub/water/mountain/
   * coastal) from the POI name and tack the tier-specific class on so the
   * CSS picks up per-tier font-size, colour, tracking, and stroke weight.
   * See classifyAreaTier() for the classification rules.
   */
  function renderLabelCategory(poi, cat) {
    const ll = worldToLatLng(poi.x || 0, poi.y || 0);
    const raw = String(poi.name || "(unnamed)");
    const parts = raw.split(/<br\s*\/?>/i).map(escapeHtml);
    const labelHtml = parts.join("<br>");
    const suffix = cat === "landmarks_underwater" ? " <em>(uw)</em>" : "";

    let className = LABEL_CLASS[cat] || "poi-label";
    if (cat === "areas") {
      const tier = classifyAreaTier(poi);
      const tierClass = AREA_TIER_CLASS[tier];
      if (tierClass) className += " " + tierClass;
    }
    // Drinking water: auto-detect lake/river/pond/puddle/marsh/cave_water/
    // specialty/waterfall and apply a subtype class so CSS can color-code
    // each water body type distinctly.
    if (cat === "drinking_water_river_pond" || cat === "drinking_water_waterfall") {
      const wtype = classifyWaterType(poi);
      const wClass = WATER_TYPE_CLASS[wtype] || WATER_TYPE_CLASS.default;
      if (wClass && !className.includes(wClass)) className += " " + wClass;
    }

    // Tunnels: when a landmark's name contains "tunnel", tag it with a
    // tunnel-specific class so CSS can render an archway glyph + distinct
    // color. Gateway ships Port Tunnel + Swamp Tunnel as landmarks, but
    // they're cave/transit entrances that deserve their own visual tier.
    let isTunnel = false;
    if ((cat === "landmarks_surface" || cat === "landmarks_underwater") &&
        /\btunnel\b/i.test(raw)) {
      className += " poi-label-tunnel";
      isTunnel = true;
    }

    // Prepend an archway glyph for tunnels, after the (uw) suffix logic.
    const prefix = isTunnel ? '<span class="tunnel-glyph">⌒</span> ' : "";

    const icon = L.divIcon({
      className,
      html: `<span class="poi-label-inner">${prefix}${labelHtml}${suffix}</span>`,
      iconSize: null,
      iconAnchor: null,
    });
    return L.marker(ll, { icon, interactive: false, keyboard: false });
  }

  /**
   * Air current composite: a short ~30-px glyph at the source point,
   * rotated by poi.angle_deg so the arrow points along the current.
   * No polyline — Vulnona draws the arrow glyph alone (see sky() + dir
   * tags in the reference code).
   */
  function renderAirCurrent(poi) {
    const rot = Number.isFinite(poi.angle_deg) ? poi.angle_deg : 0;
    return renderPointCategory(poi, "air_currents", { rotateDeg: rot });
  }

  /**
   * Build an ellipse polygon for a POI that carries `radii: {rx, ry, rot}`
   * in Vulnona simple-units. Returns null if no valid radii present.
   * Shared by food spawns (subtle, area_mode-gated) and sanctuaries
   * (prominent, always rendered when radii present).
   */
  function buildAreaEllipse(poi, cat, styleOverrides) {
    if (!poi.radii) return null;
    const { rx, ry, rot } = poi.radii;
    if (!Number.isFinite(rx) || !Number.isFinite(ry)) return null;

    const rxWorld = Math.abs(rx) * CAL.unreal_to_simple_divisor;
    const ryWorld = Math.abs(ry) * CAL.unreal_to_simple_divisor;
    const rotRad  = ((Number.isFinite(rot) ? rot : 0) * Math.PI) / 180;

    // L.ellipse isn't in core Leaflet; 40-segment polygon approximation.
    const SEGS = 40;
    const ring = [];
    for (let i = 0; i < SEGS; i++) {
      const theta = (i / SEGS) * Math.PI * 2;
      const lx = Math.cos(theta) * rxWorld;
      const ly = Math.sin(theta) * ryWorld;
      const wx = (poi.x || 0) + lx * Math.cos(rotRad) - ly * Math.sin(rotRad);
      const wy = (poi.y || 0) + lx * Math.sin(rotRad) + ly * Math.cos(rotRad);
      ring.push(worldToLatLng(wx, wy));
    }

    const rootStyles = getComputedStyle(document.documentElement);
    const catColor   = rootStyles.getPropertyValue(`--cat-${cat}`).trim() || "#d4a017";

    const baseStyle = {
      color: catColor,
      weight: 1.2,
      opacity: 0.55,
      fillColor: catColor,
      fillOpacity: 0.12,
      interactive: false,
      className: `area-ellipse area-ellipse-${cat}`,
    };
    return L.polygon(ring, Object.assign(baseStyle, styleOverrides || {}));
  }

  /**
   * Food spawn renderer — faint ellipse behind the glyph when the spawn
   * carries an area-of-effect. Area_mode gate preserves the user's intent
   * that food uses subtle shading (hundreds of overlapping spawns would
   * be visually overwhelming otherwise).
   */
  function renderFoodCategory(poi, cat) {
    const marker = renderPointCategory(poi, cat);
    if (!poi.area_mode) return marker;
    const ellipse = buildAreaEllipse(poi, cat);
    return ellipse ? L.featureGroup([ellipse, marker]) : marker;
  }

  // --------------------------------------------------------------------
  // Food Zones mode — collapses the per-species letter markers into a
  // single translucent convex-hull polygon per food group. Animals
  // wander in-game so point-precision is misleading; this "general zone"
  // view shows where each food group is CONCENTRATED without the noise.
  // Individual markers stay available (toggle off zones to see them).
  // --------------------------------------------------------------------
  // Food display mode — 3-way:
  //   'precise' — individual letter markers per spawn (deep-dive, default)
  //   'zones'   — DBSCAN cluster polygons per food group (uncluttered)
  //   'both'    — zones as context + markers on top (best of both)
  let foodDisplayMode = "precise";
  let _pendingFoodDisplayMode = null;  // set by applyConfig before data ready
  let _foodZonesReady = false;         // flipped true after rebuildFoodZones runs
  const foodZoneGroups = Object.create(null);  // one L.layerGroup per food group
  for (const g of FOOD_GROUP_KEYS) foodZoneGroups[g] = L.layerGroup();

  /** Graham-scan convex hull. Input: array of [x,y]. Output: hull in CCW order. */
  function convexHull(pts) {
    if (pts.length < 3) return pts.slice();
    const sorted = pts.slice().sort((a, b) => a[0] - b[0] || a[1] - b[1]);
    const cross = (o, a, b) =>
      (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0]);
    const lower = [];
    for (const p of sorted) {
      while (lower.length >= 2 &&
             cross(lower[lower.length - 2], lower[lower.length - 1], p) <= 0) {
        lower.pop();
      }
      lower.push(p);
    }
    const upper = [];
    for (let i = sorted.length - 1; i >= 0; i--) {
      const p = sorted[i];
      while (upper.length >= 2 &&
             cross(upper[upper.length - 2], upper[upper.length - 1], p) <= 0) {
        upper.pop();
      }
      upper.push(p);
    }
    lower.pop();
    upper.pop();
    return lower.concat(upper);
  }

  /**
   * DBSCAN — density-based spatial clustering. Returns an array of
   * clusters, each an array of point indices into `pts`. Points that
   * don't belong to any cluster are treated as noise and dropped.
   * We use this instead of a global convex hull because a single hull
   * of "all spawns of this group" just encompasses the whole island —
   * worthless as a "where it's concentrated" view.
   *
   * eps:       neighborhood radius in world-coord units (Unreal cm)
   * minPts:    minimum neighbors (incl. self) to form a core point
   */
  function dbscan(pts, eps, minPts) {
    const n = pts.length;
    const labels = new Array(n).fill(-1); // -1 = unvisited; -2 = noise; >=0 = cluster id
    const eps2 = eps * eps;
    function neighbors(i) {
      const out = [];
      const [ax, ay] = pts[i];
      for (let j = 0; j < n; j++) {
        const dx = pts[j][0] - ax, dy = pts[j][1] - ay;
        if (dx * dx + dy * dy <= eps2) out.push(j);
      }
      return out;
    }
    let clusterId = 0;
    for (let i = 0; i < n; i++) {
      if (labels[i] !== -1) continue;
      const nb = neighbors(i);
      if (nb.length < minPts) { labels[i] = -2; continue; }
      labels[i] = clusterId;
      const seeds = nb.filter((k) => k !== i);
      while (seeds.length) {
        const q = seeds.shift();
        if (labels[q] === -2) labels[q] = clusterId;
        if (labels[q] !== -1) continue;
        labels[q] = clusterId;
        const qNb = neighbors(q);
        if (qNb.length >= minPts) {
          for (const r of qNb) if (labels[r] === -1) seeds.push(r);
        }
      }
      clusterId++;
    }
    const clusters = [];
    for (let c = 0; c < clusterId; c++) clusters.push([]);
    for (let i = 0; i < n; i++) {
      if (labels[i] >= 0) clusters[labels[i]].push(i);
    }
    return clusters;
  }

  /**
   * Tune DBSCAN eps per food group based on their typical spread.
   * Smaller eps → tighter clusters (more polygons, less coverage).
   * Values here are in world-coord units (Unreal cm, so 60_000 = 60 km).
   * Gateway is roughly 1116×1112 vunit = 1116×1112 km at scale=2.5.
   */
  const FOOD_DBSCAN = Object.freeze({
    food_terrestrial_prey: { eps: 55000, minPts: 2 },
    food_aquatic:          { eps: 45000, minPts: 2 },
    food_fruits:           { eps: 40000, minPts: 2 },
    food_nuts:             { eps: 60000, minPts: 2 },
    food_vegetables:       { eps: 45000, minPts: 2 },
    food_flowers:          { eps: 40000, minPts: 2 },
    food_other_plants:     { eps: 45000, minPts: 2 },
    food_mushrooms:        { eps: 50000, minPts: 2 },
    food_earthworks:       { eps: 30000, minPts: 3 },
  });

  /**
   * Build zone layers for one food group. Runs DBSCAN on all spawn
   * coords for that group, then renders one convex-hull polygon per
   * cluster (with a small buffer outward so the polygon looks
   * generous-enough to be a "zone", not a tight point cloud).
   * Solo spawns become small circles so they aren't invisible.
   */
  function buildFoodZoneForGroup(groupKey, data) {
    const species = FOOD_GROUPS[groupKey] || [];
    const pts = [];
    for (const sp of species) {
      const entries = Array.isArray(data && data[sp]) ? data[sp] : [];
      for (const e of entries) {
        if (Number.isFinite(e.x) && Number.isFinite(e.y)) {
          pts.push([e.x, e.y]);
        }
      }
    }
    if (pts.length === 0) return null;

    const rootStyles = getComputedStyle(document.documentElement);
    const color = rootStyles.getPropertyValue(`--cat-${groupKey}`).trim() || "#d4a017";
    const label = CATEGORY_LABEL[groupKey] || groupKey;

    const tune = FOOD_DBSCAN[groupKey] || { eps: 50000, minPts: 2 };
    const clusters = dbscan(pts, tune.eps, tune.minPts);

    // Also gather "noise" points — spawns that don't fit any cluster.
    // We'll draw them as small individual dots so the user sees outliers.
    const assigned = new Set();
    for (const c of clusters) for (const i of c) assigned.add(i);
    const noise = [];
    for (let i = 0; i < pts.length; i++) if (!assigned.has(i)) noise.push(i);

    const group = L.featureGroup();

    // Density heat — scale fill opacity by cluster size so the denser
    // clusters (e.g. "40 fruits jammed in the jungle") render darker
    // than a sparse 3-spawn cluster elsewhere. Solo outliers stay on
    // their own small-dot track below.
    const sizes = clusters.map((c) => c.length);
    const maxSize = sizes.length ? Math.max(1, ...sizes) : 1;
    const FILL_MIN = 0.14;
    const FILL_MAX = 0.55;
    const STROKE_MIN = 0.55;
    const STROKE_MAX = 0.95;
    // Sqrt scaling — small bumps in count still visibly darken early,
    // but a huge cluster doesn't crush everything else to invisibility.
    function densityAlpha(count, lo, hi) {
      const t = Math.sqrt(count / maxSize);
      return lo + (hi - lo) * Math.max(0, Math.min(1, t));
    }

    // One polygon per cluster
    clusters.forEach((indices, idx) => {
      const clusterPts = indices.map((i) => pts[i]);
      const fillA   = densityAlpha(clusterPts.length, FILL_MIN, FILL_MAX);
      const strokeA = densityAlpha(clusterPts.length, STROKE_MIN, STROKE_MAX);
      const pct = Math.round((clusterPts.length / maxSize) * 100);

      if (clusterPts.length < 3) {
        // Pair → line or tiny circle around centroid
        const cx = clusterPts.reduce((s, p) => s + p[0], 0) / clusterPts.length;
        const cy = clusterPts.reduce((s, p) => s + p[1], 0) / clusterPts.length;
        const llc = worldToLatLng(cx, cy);
        const r   = worldToLatLng(cx + 20000, cy);
        const rad = Math.abs(llc.lng - r.lng);
        const circle = L.circle(llc, {
          radius: rad, color, weight: 2, opacity: strokeA,
          fillColor: color, fillOpacity: fillA,
          interactive: true,
          className: `food-zone food-zone-${groupKey}`,
        });
        circle.bindTooltip(
          `${label} cluster ${idx + 1} — ${clusterPts.length} spawns (${pct}% of densest)`,
          { direction: "top", sticky: true, className: "poi-tip" }
        );
        group.addLayer(circle);
        return;
      }
      const hull = convexHull(clusterPts);
      // Slight outward buffer from centroid so polygon feels like a zone,
      // not a tight wrapping line — expand each vertex 15% away from centroid.
      const cx = clusterPts.reduce((s, p) => s + p[0], 0) / clusterPts.length;
      const cy = clusterPts.reduce((s, p) => s + p[1], 0) / clusterPts.length;
      const BUFFER = 1.15;
      const ring = hull.map(([x, y]) => {
        const ex = cx + (x - cx) * BUFFER;
        const ey = cy + (y - cy) * BUFFER;
        return worldToLatLng(ex, ey);
      });
      const poly = L.polygon(ring, {
        color, weight: 2, opacity: strokeA,
        fillColor: color, fillOpacity: fillA,
        interactive: true, lineJoin: "round",
        className: `food-zone food-zone-${groupKey}`,
      });
      poly.bindTooltip(
        `${label} cluster ${idx + 1} — ${clusterPts.length} spawns (${pct}% of densest)`,
        { direction: "top", sticky: true, className: "poi-tip" }
      );
      group.addLayer(poly);
    });

    // Noise outliers — small dots so solo spawns aren't invisible.
    for (const i of noise) {
      const [nx, ny] = pts[i];
      const llc = worldToLatLng(nx, ny);
      const r   = worldToLatLng(nx + 8000, ny);
      const rad = Math.abs(llc.lng - r.lng);
      const dot = L.circle(llc, {
        radius: rad, color, weight: 1.5, opacity: 0.85,
        fillColor: color, fillOpacity: 0.35,
        interactive: true,
        className: `food-zone food-zone-${groupKey} food-zone-outlier`,
      });
      dot.bindTooltip(`${label} — solo spawn (outlier)`,
                      { direction: "top", sticky: true, className: "poi-tip" });
      group.addLayer(dot);
    }

    return group;
  }

  /** Populate the foodZoneGroups with polygons for the current data. */
  function rebuildFoodZones(data) {
    for (const g of FOOD_GROUP_KEYS) foodZoneGroups[g].clearLayers();
    for (const g of FOOD_GROUP_KEYS) {
      if (g === "foods_all") continue;  // already covered by component groups
      const layer = buildFoodZoneForGroup(g, data);
      if (layer) foodZoneGroups[g].addLayer(layer);
    }
  }

  /**
   * Set the food display mode.  Three valid values:
   *   'precise' — species markers only, no zones
   *   'zones'   — zone polygons only, markers hidden
   *   'both'    — zone polygons AND species markers stacked
   * User's per-species checkbox state is preserved across switches, so
   * flipping precise ↔ both ↔ zones doesn't clobber which groups you
   * have enabled.
   */
  function setFoodDisplayMode(mode, pushToPython) {
    const valid = (mode === "precise" || mode === "zones" || mode === "both")
                  ? mode : "precise";
    foodDisplayMode = valid;
    const body = document.body;
    if (body) {
      body.classList.toggle("food-zones-mode", valid === "zones");
      body.classList.toggle("food-both-mode",  valid === "both");
    }

    const showMarkers = (valid === "precise" || valid === "both");
    const showZones   = (valid === "zones"   || valid === "both");

    for (const g of FOOD_GROUP_KEYS) {
      if (g === "foods_all") continue;
      const zone = foodZoneGroups[g];
      const members = FOOD_GROUPS[g] || [];
      // "Active" = at least one species in this group is currently checked
      // ON in the Layers menu (regardless of whether it's physically on the
      // map right now — mode switches toggle that).
      const groupActive = members.some((sp) => {
        const cb = document.querySelector(
          `input.layer-toggle[data-layer="${CSS.escape(sp)}"]`
        );
        return cb && cb.checked;
      });

      // Species markers — add/remove based on checkbox + showMarkers.
      for (const sp of members) {
        const cb = document.querySelector(
          `input.layer-toggle[data-layer="${CSS.escape(sp)}"]`
        );
        const wanted = showMarkers && !!(cb && cb.checked);
        const lg = layerGroups[sp];
        if (!lg) continue;
        if (wanted && !map.hasLayer(lg)) map.addLayer(lg);
        else if (!wanted && map.hasLayer(lg)) map.removeLayer(lg);
      }

      // Zone polygon — show iff mode wants zones AND any species enabled.
      const zoneWanted = showZones && groupActive;
      if (zoneWanted && !map.hasLayer(zone)) map.addLayer(zone);
      else if (!zoneWanted && map.hasLayer(zone)) map.removeLayer(zone);
    }

    try { refreshLegendVisibility(); } catch (_) {}
    if (pushToPython) callApi("set_food_display_mode", valid);
  }

  /**
   * Sanctuary renderer — ALWAYS draw the full zone ellipse, not just the
   * star marker. Sanctuaries ship with `kind: "circle"` + radii from
   * Vulnona; a sanctuary is a zone, not a point. Use a stronger fill/
   * stroke treatment than food areas so the zone reads clearly.
   */
  function renderSanctuary(poi) {
    const marker = renderPointCategory(poi, "sanctuaries");
    const ellipse = buildAreaEllipse(poi, "sanctuaries", {
      weight: 2.5,
      opacity: 0.85,
      fillOpacity: 0.22,
      dashArray: "6,4",
      className: "area-ellipse area-ellipse-sanctuaries sanctuary-zone",
    });
    return ellipse ? L.featureGroup([ellipse, marker]) : marker;
  }

  /**
   * Migration zone renderer — Elder objective ("visit 2 migration zones"),
   * so the boundary matters. Draw as a semi-transparent lime zone with a
   * long-dash ring. When kind is 'line' or 'path' (no radii), fall back
   * to the default point/polyline rendering.
   */
  function renderMigration(poi) {
    const marker = renderPointCategory(poi, "migrations");
    const ellipse = buildAreaEllipse(poi, "migrations", {
      weight: 2.2,
      opacity: 0.80,
      fillOpacity: 0.16,
      dashArray: "10,5",
      className: "area-ellipse area-ellipse-migrations migration-zone",
    });
    return ellipse ? L.featureGroup([ellipse, marker]) : marker;
  }

  /**
   * Patrol zone renderer — smaller zones (~15 km), also an Elder objective
   * ("visit 4 patrol zones"). Teal palette, dotted ring keeps it visually
   * distinct from migrations (dashed) and sanctuaries (pulsing dashed).
   */
  function renderPatrolZone(poi) {
    const marker = renderPointCategory(poi, "patrol_zones");
    const ellipse = buildAreaEllipse(poi, "patrol_zones", {
      weight: 2.0,
      opacity: 0.80,
      fillOpacity: 0.14,
      dashArray: "2,3",
      className: "area-ellipse area-ellipse-patrol_zones patrol-zone",
    });
    return ellipse ? L.featureGroup([ellipse, marker]) : marker;
  }

  // --------------------------------------------------------------------
  // 7. Dispatch — per-category renderer map.
  // --------------------------------------------------------------------
  const RENDERERS = Object.assign(Object.create(null), {
    // points
    sanctuaries:               (p) => renderSanctuary(p),
    salt_licks:                (p) => renderPointCategory(p, "salt_licks"),
    wallows:                   (p) => renderPointCategory(p, "wallows"),
    // Drinking water renders as on-map TEXT labels (cyan italic), not
    // point dots — names like "Twin Lakes" / "Dam Lake" are directly
    // readable over the basemap's water imagery, matching Vulnona's
    // text.water convention.
    drinking_water_river_pond: (p) => renderLabelCategory(p, "drinking_water_river_pond"),
    drinking_water_waterfall:  (p) => renderLabelCategory(p, "drinking_water_waterfall"),
    mountains:                 (p) => renderPointCategory(p, "mountains"),
    mud_pools:                 (p) => renderPointCategory(p, "mud_pools"),
    tp_points:                 (p) => renderPointCategory(p, "tp_points"),
    cave_exits_up:             (p) => renderPointCategory(p, "cave_exits_up"),
    cave_exits_down:           (p) => renderPointCategory(p, "cave_exits_down"),
    updrafts:                  (p) => renderPointCategory(p, "updrafts"),
    hoists:                    (p) => renderPointCategory(p, "hoists"),
    air_currents:              (p) => renderAirCurrent(p),
    // mixed-kind: circles render as zones, lines/paths as polylines
    migrations:                (p) => p.radii ? renderMigration(p)  : renderPolylineCategory(p, "migrations"),
    patrol_zones:              (p) => p.radii ? renderPatrolZone(p) : renderPolylineCategory(p, "patrol_zones"),
    caves_surface:             (p) => renderPolylineCategory(p, "caves_surface"),
    caves_underwater:          (p) => renderPolylineCategory(p, "caves_underwater"),
    roads:                     (p) => renderPolylineCategory(p, "roads"),
    trails:                    (p) => renderPolylineCategory(p, "trails"),
    ditches:                   (p) => renderPolylineCategory(p, "ditches"),
    // labels
    areas:                     (p) => renderLabelCategory(p, "areas"),
    landmarks_surface:         (p) => renderLabelCategory(p, "landmarks_surface"),
    landmarks_underwater:      (p) => renderLabelCategory(p, "landmarks_underwater"),
  });

  // v4 food — wire every species to renderFoodCategory (ellipse + symbol).
  for (const k of FOOD_SPECIES_KEYS) {
    RENDERERS[k] = (p) => renderFoodCategory(p, k);
  }
  // v4 food — group aliases have no direct render (HTML group toggles
  // multiplex onto species).  Registered in CATEGORY_KEYS so the test
  // contract sees them wired; render is a no-op that returns null.
  for (const g of FOOD_GROUP_KEYS) {
    RENDERERS[g] = () => null;
  }
  Object.freeze(RENDERERS);

  async function loadPois() {
    try {
      const resp = await fetch("pois.json", { cache: "no-store" });
      if (!resp.ok) throw new Error(`pois.json HTTP ${resp.status}`);
      const data = await resp.json();
      for (const cat of CATEGORY_KEYS) {
        const list = Array.isArray(data[cat]) ? data[cat] : [];
        const render = RENDERERS[cat];
        if (!render) continue;
        for (const poi of list) {
          try {
            // Skip uncalibrated manual wallow stubs (x=0,y=0 is sentinel).
            if (cat === "wallows" && poi.x === 0 && poi.y === 0) continue;
            const layer = render(poi);
            if (layer) layerGroups[cat].addLayer(layer);
          } catch (e) {
            console.warn(`[isle-overlay] failed to render ${cat} poi`, poi, e);
          }
        }
      }
      applyZoomLabelVisibility();
      // Build legend once POIs are loaded so we have accurate counts.
      buildLegend(data);
      // Pre-compute food-group zone polygons so switching modes is
      // instant (no re-cluster mid-flip). Zones stay detached from the
      // map until setFoodDisplayMode mounts them.
      rebuildFoodZones(data);
      _foodZonesReady = true;
      // Apply saved food-display-mode preference now that zones exist.
      // Handles either order: applyConfig-before-loadPois (pending set)
      // or loadPois-before-applyConfig (will get applied by applyConfig).
      if (_pendingFoodDisplayMode !== null) {
        setFoodDisplayMode(_pendingFoodDisplayMode, false);
        _pendingFoodDisplayMode = null;
      }
    } catch (err) {
      console.error("[isle-overlay] loadPois failed:", err);
      jsLog("error", `loadPois failed: ${err && err.message ? err.message : err}`);
    }
  }

  // --------------------------------------------------------------------
  // 6b. Legend panel — groups + live "Visible Now" subset.
  //    - Default state is COLLAPSED: #legend-tab visible, #legend-panel hidden.
  //    - Grouping mirrors the Layers menu + Food section.
  //    - Each row: swatch + symbol + name + count.
  //    - Updates inside setLayerEnabled via refreshLegendVisibility().
  // --------------------------------------------------------------------
  const LEGEND_GROUPS = Object.freeze({
    basic:     ["sanctuaries", "migrations", "patrol_zones", "salt_licks", "wallows", "areas"],
    /* mud_pools retained in schema for forward-compat (Vulnona's menu has
       it) but visually merged with wallows — they refer to the same in-game
       feature. Dropped from the legend to avoid showing a duplicate "no data"
       row next to Wallows / Mud Pools. */
    locations: ["landmarks_surface", "landmarks_underwater", "mountains", "tp_points"],
    water:     ["drinking_water_river_pond", "drinking_water_waterfall"],
    cave:      ["caves_surface", "caves_underwater", "cave_exits_up", "cave_exits_down"],
    roads:     ["roads", "trails", "ditches", "hoists", "air_currents", "updrafts"],
    food:      null, // filled dynamically from FOOD_SPECIES_KEYS (prefixed by groups)
  });

  let LEGEND_COUNTS = Object.create(null);

  function legendSymbolFor(key) {
    // Point/food categories carry a symbol; polyline/label categories
    // fall back to em-dash (represents "line") or a coloured box.
    if (POINT_SYMBOL[key]) return POINT_SYMBOL[key];
    if (["migrations","patrol_zones","caves_surface","caves_underwater","roads","trails","ditches"].includes(key)) {
      return "\u2014"; // — (em dash for polyline)
    }
    if (["areas","landmarks_surface","landmarks_underwater"].includes(key)) {
      return "Aa";
    }
    return "\u25A0";
  }

  function legendRowHtml(key, count) {
    const label = CATEGORY_LABEL[key] || key;
    const sym   = legendSymbolFor(key);
    // Categories with 0 renderable entries get a muted "no data" tag
    // so the user understands the layer toggle exists but won't show
    // anything (wallows / mud_pools / roads / trails are the common
    // cases — upstream has no coord data for them).
    const empty = count === 0;
    const countClass = empty ? "legend-count empty" : "legend-count";
    const countText = empty ? "— no data" : String(count);
    return `<li class="legend-row${empty ? " legend-row-empty" : ""}" data-legend-key="${key}">` +
      `<span class="chip chip-${key}"></span>` +
      `<span class="legend-sym">${escapeHtml(sym)}</span>` +
      `<span class="legend-name">${escapeHtml(label)}</span>` +
      `<span class="${countClass}">${countText}</span>` +
    `</li>`;
  }

  function buildLegend(data) {
    // Cache counts for every granular key. Use the RENDERABLE count
    // (entries with non-placeholder coords) so a category with 23 raw
    // entries but all at (0,0) shows "0" in the legend, matching what
    // actually appears on the map.
    LEGEND_COUNTS = Object.create(null);
    for (const k of CATEGORY_KEYS) {
      const list = Array.isArray(data && data[k]) ? data[k] : [];
      // Count entries that would actually render — point categories
      // with non-(0,0) coords OR polyline categories with a polyline.
      const renderable = list.filter((e) => {
        if (!e || typeof e !== "object") return false;
        if (Array.isArray(e.polyline) && e.polyline.length >= 2) return true;
        const x = Number(e.x), y = Number(e.y);
        if (!Number.isFinite(x) || !Number.isFinite(y)) return false;
        // (0,0) is the sentinel for uncalibrated placeholder data.
        return !(x === 0 && y === 0);
      });
      LEGEND_COUNTS[k] = renderable.length;
    }

    // Group sections.
    for (const [groupKey, keys] of Object.entries(LEGEND_GROUPS)) {
      const ul = document.querySelector(`[data-legend-list="${groupKey}"]`);
      if (!ul) continue;
      const keyList = keys || FOOD_SPECIES_KEYS;
      ul.innerHTML = keyList
        .map((k) => legendRowHtml(k, LEGEND_COUNTS[k] || 0))
        .join("");
    }

    refreshLegendVisibility();
  }

  function refreshLegendVisibility() {
    const ul = document.getElementById("legend-visible-list");
    if (!ul) return;
    const active = CATEGORY_KEYS.filter(
      (k) => layerGroups[k] && map.hasLayer(layerGroups[k]) && (LEGEND_COUNTS[k] || 0) > 0
    );
    if (active.length === 0) {
      ul.innerHTML = `<li class="legend-empty">No layers visible. Open Layers panel to enable.</li>`;
    } else {
      ul.innerHTML = active
        .map((k) => legendRowHtml(k, LEGEND_COUNTS[k] || 0))
        .join("");
    }
    const countEl = document.getElementById("legend-visible-count");
    if (countEl) countEl.textContent = `(${active.length})`;

    // Grey-out inactive rows in the grouped sections for quick scan.
    document.querySelectorAll(".legend-section:not(.legend-visible-now) .legend-row").forEach((row) => {
      const k = row.dataset.legendKey;
      const isActive = layerGroups[k] && map.hasLayer(layerGroups[k]);
      row.classList.toggle("inactive", !isActive);
    });
  }

  function openLegend(open) {
    const panel = document.getElementById("legend-panel");
    const tab   = document.getElementById("legend-tab");
    if (!panel || !tab) return;
    const shouldOpen = typeof open === "boolean" ? open : panel.classList.contains("hidden");
    panel.classList.toggle("hidden", !shouldOpen);
    tab.classList.toggle("hidden",   shouldOpen);
    tab.setAttribute("aria-expanded", String(!!shouldOpen));
  }

  function wireLegend() {
    const tab   = document.getElementById("legend-tab");
    const close = document.getElementById("legend-close");
    const pin   = document.getElementById("legend-pin");
    const showAll = document.getElementById("legend-show-all");
    const hideAll = document.getElementById("legend-hide-all");

    if (tab)   tab.addEventListener("click", () => openLegend(true));
    if (close) close.addEventListener("click", () => openLegend(false));
    if (pin) {
      pin.addEventListener("click", () => {
        const pressed = pin.getAttribute("aria-pressed") === "true";
        pin.setAttribute("aria-pressed", String(!pressed));
        pin.classList.toggle("active", !pressed);
      });
    }
    if (showAll) {
      showAll.addEventListener("click", () => {
        for (const cat of CATEGORY_KEYS) setLayerEnabled(cat, true, true);
      });
    }
    if (hideAll) {
      hideAll.addEventListener("click", () => {
        for (const cat of CATEGORY_KEYS) setLayerEnabled(cat, false, true);
      });
    }

    // Click any legend row to toggle its layer. Rows get rebuilt by
    // buildLegend() / refreshLegendVisibility(), so we delegate at the
    // panel root (capture phase doesn't matter; ordinary bubble is fine).
    const panel = document.getElementById("legend-panel");
    if (panel) {
      panel.addEventListener("click", (ev) => {
        const row = ev.target.closest(".legend-row[data-legend-key]");
        if (!row) return;
        const key = row.dataset.legendKey;
        if (!key || !layerGroups[key]) return;
        const currentlyOn = map.hasLayer(layerGroups[key]);
        setLayerEnabled(key, !currentlyOn, true);
        // Mirror to the Layers-menu checkbox so both UIs stay in sync.
        const cb = document.querySelector(
          `input.layer-toggle[data-layer="${CSS.escape(key)}"]`
        );
        if (cb) cb.checked = !currentlyOn;
      });
    }
  }

  // Zoom-gated visibility for text labels.
  // Area names are the PRIMARY geographic labels — never zoom-gate them.
  // The default fitBounds lands us at zoom ~-3 (7800 px into a ~500 px
  // viewport), which was below the old -1 threshold and hiding EVERY area
  // label on first load. Set far below any reachable zoom so they stay on.
  // Landmarks stay gated to reduce clutter when zoomed out (44 of them).
  const LABEL_ZOOM_MIN = Object.freeze({ areas: -99, landmarks: -1 });

  function applyZoomLabelVisibility() {
    const z = map.getZoom();
    const cont = map.getContainer();
    cont.classList.toggle("labels-hide-areas",     z < LABEL_ZOOM_MIN.areas);
    cont.classList.toggle("labels-hide-landmarks", z < LABEL_ZOOM_MIN.landmarks);
  }

  map.on("zoomend", applyZoomLabelVisibility);

  // --------------------------------------------------------------------
  // 7b. User-placed Target Pins — Shift+Click to drop, click pin to remove.
  // Persisted to localStorage under "isle-overlay:user-pins" as an array
  // of { lat, lng, name, ts } objects. Rendered into the tp_points layer
  // so the existing toggle controls visibility.
  // --------------------------------------------------------------------
  const PIN_STORAGE_KEY = "isle-overlay:user-pins";

  function loadUserPins() {
    try {
      const raw = localStorage.getItem(PIN_STORAGE_KEY);
      return raw ? JSON.parse(raw) : [];
    } catch (e) { return []; }
  }

  function saveUserPins(pins) {
    try { localStorage.setItem(PIN_STORAGE_KEY, JSON.stringify(pins)); } catch (e) {}
  }

  function renderUserPin(pinData) {
    const marker = L.marker([pinData.lat, pinData.lng], {
      icon: L.divIcon({
        className: "poi-marker poi-marker-tp_points user-pin",
        html: `<span class="poi-sym">⊙</span>`,
        iconSize: [18, 18], iconAnchor: [9, 9],
      }),
      title: pinData.name || "Target Pin — click to remove",
    });
    marker.bindTooltip(
      `${pinData.name || "Target Pin"}<br><small>Shift+Click map to add &middot; Click pin to remove</small>`,
      { direction: "top", offset: [0, -6], className: "poi-tip" }
    );
    marker.on("click", () => {
      const pins = loadUserPins().filter(p => p.ts !== pinData.ts);
      saveUserPins(pins);
      layerGroups.tp_points.removeLayer(marker);
      if (typeof refreshLegendVisibility === "function") refreshLegendVisibility();
    });
    return marker;
  }

  // Hydrate existing pins on load
  for (const pin of loadUserPins()) {
    layerGroups.tp_points.addLayer(renderUserPin(pin));
  }

  // Shift+Click to drop a new pin. Plain click is reserved for future use.
  map.on("click", (ev) => {
    if (!ev.originalEvent || !ev.originalEvent.shiftKey) return;
    const name = (typeof prompt === "function"
      ? prompt("Pin label (optional):", "")
      : "") || "Target Pin";
    const pinData = {
      lat: ev.latlng.lat,
      lng: ev.latlng.lng,
      name: name.slice(0, 80),
      ts: Date.now(),
    };
    const pins = loadUserPins();
    pins.push(pinData);
    saveUserPins(pins);
    layerGroups.tp_points.addLayer(renderUserPin(pinData));
    // Ensure layer is visible when user adds a pin
    if (!map.hasLayer(layerGroups.tp_points)) {
      setLayerEnabled("tp_points", true);
      const cb = document.querySelector('input.layer-toggle[data-layer="tp_points"]');
      if (cb) cb.checked = true;
    }
    if (typeof refreshLegendVisibility === "function") refreshLegendVisibility();
    // Group sync: also broadcast the pin so peers see it.
    if (api && api.ready && groupConnected) {
      const wxy = latLngToWorld(ev.latlng);
      callApi("group_publish_pin", wxy.x, wxy.y, name);
    }
  });

  // --------------------------------------------------------------------
  // 8. Player marker + trail + heading
  //
  // The Isle's "Copy Location" payload is (X, Y, Z) — it does NOT include
  // facing/yaw. So heading is INFERRED from motion: atan2(Δy, Δx) of the
  // last pair of trail points that are >=HEADING_MIN_CM apart. That means
  // heading is accurate while moving and stale-but-dimmed while stationary.
  // --------------------------------------------------------------------
  let playerMarker = null;
  let playerLL = null;
  let lastCoordTs = 0;

  // Breadcrumb trail state. Per-point timestamp lets us expire old points
  // by age even if the user stays on the overlay for hours.
  const TRAIL_MAX_POINTS    = 240;
  const TRAIL_MAX_AGE_MS    = 20 * 60 * 1000;  // 20 minutes
  const TRAIL_MIN_DIST_CM   = 300;             // drop sub-3m micro-jitter
  const HEADING_MIN_DIST_CM = 2000;            // heading needs a 20m baseline

  let playerTrail = [];           // [{wx, wy, ts}]
  let trailLayer  = L.layerGroup();  // mounted on map below
  let trailEnabled = true;
  let playerHeading = null;       // degrees clockwise from screen-up; null if unknown

  trailLayer.addTo(map);

  // Player identity (color, species avatar, label) is rebuilt on demand
  // by _makePlayerIcon — called whenever the user picks a new color/dino
  // in the Group panel, or when the nickname changes. CSS reads from the
  // inline `--player-color` style on .player-icon for the kite + dot.
  let _playerIdentity = {
    color: "#ff3dc0",
    nickname: "",
    species: "",
  };
  function _makePlayerIcon(ident) {
    const color = ident.color || "#ff3dc0";
    const nick  = ident.nickname || "";
    const species = ident.species || "";
    const avatar = species
      ? `<div class="player-avatar" style="--peer-color:${color};background-image:url('assets/dinos/${species}.jpg')"></div>`
      : "";
    const label  = nick
      ? `<div class="player-self-label" style="--player-color:${color}">${escapeHtml(nick)}</div>`
      : "";
    return L.divIcon({
      className: "player-icon",
      html:
        // GPS-style directional kite arrow (SVG) — rotated via CSS on
        // .player-heading. Kite is wide at front, tapered at tail, so it
        // reads unambiguously as "moving this way." Inline --player-color
        // is consumed by .player-kite-fill / .player-dot CSS rules.
        `<div class="player-heading" style="--player-color:${color}">` +
          '<svg class="player-kite" viewBox="-18 -26 36 38" xmlns="http://www.w3.org/2000/svg" aria-hidden="true">' +
            '<path class="player-kite-shadow" d="M 0 -22 L 14 6 L 0 0 L -14 6 Z"/>' +
            '<path class="player-kite-fill"   d="M 0 -22 L 14 6 L 0 0 L -14 6 Z"/>' +
          '</svg>' +
        '</div>' +
        `<div class="player-dot" style="--player-color:${color}"></div>` +
        avatar +
        label,
      iconSize: [60, 80],
      iconAnchor: [30, 30],
    });
  }
  let PLAYER_ICON = _makePlayerIcon(_playerIdentity);

  // Apply identity changes — also bumps the inline style on body so any
  // global selectors using --player-color update immediately.
  function setPlayerIdentity(opts) {
    if (opts && typeof opts === "object") {
      Object.assign(_playerIdentity, opts);
    }
    document.body.style.setProperty("--player-color", _playerIdentity.color);
    PLAYER_ICON = _makePlayerIcon(_playerIdentity);
    if (playerMarker) {
      playerMarker.setIcon(PLAYER_ICON);
      // Re-apply the heading rotation (setIcon clobbers the inline transform).
      try { applyHeadingToIcon(); } catch (_) {}
    }
  }
  window.setPlayerIdentity = setPlayerIdentity;

  function compassBearing(deg) {
    if (deg == null) return null;
    const n = ((deg % 360) + 360) % 360;
    const dirs = [
      "N", "NNE", "NE", "ENE",
      "E", "ESE", "SE", "SSE",
      "S", "SSW", "SW", "WSW",
      "W", "WNW", "NW", "NNW",
    ];
    const idx = Math.round(n / 22.5) % 16;
    return { compass: dirs[idx], deg: Math.round(n) };
  }

  function appendTrailPoint(wx, wy, ts) {
    const last = playerTrail[playerTrail.length - 1];
    if (last) {
      const dx = wx - last.wx;
      const dy = wy - last.wy;
      if (dx * dx + dy * dy < TRAIL_MIN_DIST_CM * TRAIL_MIN_DIST_CM) return false;
    }
    playerTrail.push({ wx: wx, wy: wy, ts: ts });
    // Cap by count
    while (playerTrail.length > TRAIL_MAX_POINTS) playerTrail.shift();
    // Cap by age
    while (playerTrail.length > 0 &&
           (ts - playerTrail[0].ts) > TRAIL_MAX_AGE_MS) {
      playerTrail.shift();
    }
    return true;
  }

  function updateHeading() {
    if (playerTrail.length < 2) return;
    const tail = playerTrail[playerTrail.length - 1];
    for (let i = playerTrail.length - 2; i >= 0; i--) {
      const p = playerTrail[i];
      const dx = tail.wx - p.wx;
      const dy = tail.wy - p.wy;
      if (dx * dx + dy * dy >= HEADING_MIN_DIST_CM * HEADING_MIN_DIST_CM) {
        // Convert both world coords to latlng and compute screen-space
        // delta. Leaflet's CRS.Simple with our flip has lat growing UP
        // on screen, so atan2(Δlng, Δlat) gives heading clockwise from
        // screen-up (standard compass convention).
        const a = worldToLatLng(p.wx, p.wy);
        const b = worldToLatLng(tail.wx, tail.wy);
        const deg = Math.atan2(b.lng - a.lng, b.lat - a.lat) * 180 / Math.PI;
        playerHeading = deg;
        return;
      }
    }
  }

  function rebuildTrail() {
    trailLayer.clearLayers();
    if (!trailEnabled || playerTrail.length < 2) return;
    const n = playerTrail.length;
    // Per-segment opacity fade: newest 1.0, oldest ~0.12, power curve so
    // recent path is clearly visible and the tail gracefully dissolves.
    for (let i = 1; i < n; i++) {
      const a = playerTrail[i - 1];
      const b = playerTrail[i];
      const aLL = worldToLatLng(a.wx, a.wy);
      const bLL = worldToLatLng(b.wx, b.wy);
      const t = Math.pow(i / n, 0.65);  // newer → more opaque
      const alpha = 0.12 + 0.80 * t;
      // Hot pink — stays distinct against migrations (lime), sanctuaries
      // (amber), water (cyan), prey (orange). Also stroke-weight slightly
      // heavier than any POI polyline so it reads as "primary/you."
      L.polyline([aLL, bLL], {
        color: "#ff3dc0",
        weight: 4,
        opacity: alpha,
        interactive: false,
        lineCap: "round",
        lineJoin: "round",
        className: "player-trail",
      }).addTo(trailLayer);
    }

    // "Came-from" START marker — small faded dot at the oldest trail
    // point so the user sees where their breadcrumb began.
    if (n >= 2) {
      const start = playerTrail[0];
      const startLL = worldToLatLng(start.wx, start.wy);
      L.marker(startLL, {
        icon: L.divIcon({
          className: "trail-start-marker",
          html: '<div class="trail-start-dot"></div><div class="trail-start-label">START</div>',
          iconSize: [44, 32],
          iconAnchor: [22, 16],
        }),
        interactive: false,
        keyboard: false,
        zIndexOffset: 500,
      }).addTo(trailLayer);
    }

    // Flow arrows ALONG the trail — every ~6 segments drop a small
    // arrowhead rotated to match segment direction. Makes the path
    // explicitly read "came FROM start, going TOWARD player" rather
    // than being an ambiguous line.
    const ARROW_STRIDE = 6;
    for (let i = ARROW_STRIDE; i < n; i += ARROW_STRIDE) {
      const a = playerTrail[i - 1];
      const b = playerTrail[i];
      const aLL = worldToLatLng(a.wx, a.wy);
      const bLL = worldToLatLng(b.wx, b.wy);
      const hdg = Math.atan2(bLL.lng - aLL.lng, bLL.lat - aLL.lat) * 180 / Math.PI;
      const midLL = L.latLng((aLL.lat + bLL.lat) / 2, (aLL.lng + bLL.lng) / 2);
      const segAlpha = 0.25 + 0.70 * Math.pow(i / n, 0.65);
      L.marker(midLL, {
        icon: L.divIcon({
          className: "trail-flow-arrow",
          html: `<div class="trail-flow-inner" style="transform:rotate(${hdg}deg);opacity:${segAlpha.toFixed(2)}">\u25B2</div>`,
          iconSize: [14, 14],
          iconAnchor: [7, 7],
        }),
        interactive: false,
        keyboard: false,
        zIndexOffset: 600,
      }).addTo(trailLayer);
    }
  }

  function applyHeadingToIcon() {
    if (!playerMarker) return;
    const el = playerMarker.getElement();
    if (!el) return;
    const cone = el.querySelector(".player-heading");
    if (!cone) return;
    if (playerHeading == null) {
      cone.style.opacity = "0";
    } else {
      const age = Date.now() - lastCoordTs;
      // Active (<5s) → 1.0, idle → 0.4. Keeps a faint cone so the
      // last-known direction is visible without pretending to be live.
      cone.style.opacity = age < 5000 ? "1" : "0.40";
      cone.style.transform = `rotate(${playerHeading}deg)`;
    }
    // Compass readout in the status strip — concrete direction name +
    // degrees. "NE 047°" reads clearer than a rotated glyph.
    const bearingEl = document.getElementById("st-bearing");
    if (bearingEl) {
      const b = compassBearing(playerHeading);
      const age = Date.now() - lastCoordTs;
      if (b && age < 60000) {
        bearingEl.textContent = `${b.compass} ${String(b.deg).padStart(3, "0")}°`;
        bearingEl.classList.toggle("st-bearing-idle", age >= 5000);
      } else {
        bearingEl.textContent = "—";
        bearingEl.classList.add("st-bearing-idle");
      }
    }
  }

  function setTrailEnabled(on, pushToPython) {
    trailEnabled = !!on;
    const cb = document.getElementById("trail-toggle");
    if (cb && cb.checked !== trailEnabled) cb.checked = trailEnabled;
    rebuildTrail();
    if (pushToPython) callApi("set_trail_enabled", trailEnabled);
  }

  function clearPlayerTrail() {
    playerTrail = [];
    playerHeading = null;
    rebuildTrail();
    applyHeadingToIcon();
  }
  // Exposed globally so the Clear-trail button can call it uniformly.
  window.clearTrail = clearPlayerTrail;

  /**
   * Wipe every piece of live-location data on the map:
   *   • Breadcrumb trail + heading
   *   • Current player marker (removed from map; reappears on next Copy Location)
   *   • All Shift+Click Target Pins (localStorage wiped too, so they don't
   *     reappear after a relaunch)
   * Does NOT touch: map POIs, layer visibility, zoom/position, calibration.
   */
  function clearAllLiveData() {
    clearPlayerTrail();
    // Remove the live player marker — next Copy Location re-creates it.
    if (playerMarker) {
      try { map.removeLayer(playerMarker); } catch (_) {}
      playerMarker = null;
      playerLL = null;
      lastCoordTs = 0;
    }
    // Reset status strip readouts so they don't linger on stale data.
    const stDot    = document.getElementById("st-dot");
    const stText   = document.getElementById("st-text");
    const stCoord  = document.getElementById("st-coords");
    const stBear   = document.getElementById("st-bearing");
    if (stDot)   stDot.classList.remove("live");
    if (stText)  stText.textContent = "Waiting for coords\u2026";
    if (stCoord) stCoord.textContent = "(no player fix yet)";
    if (stBear)  { stBear.textContent = "\u2014"; stBear.classList.add("st-bearing-idle"); }
    // Wipe user-placed Target Pins.
    try {
      localStorage.removeItem(PIN_STORAGE_KEY);
      if (layerGroups.tp_points) layerGroups.tp_points.clearLayers();
    } catch (_) {}
  }
  window.clearAllLiveData = clearAllLiveData;

  window.updatePlayer = function updatePlayer(wx, wy) {
    const x = Number(wx), y = Number(wy);
    if (!Number.isFinite(x) || !Number.isFinite(y)) return false;
    if (Math.abs(x) > WORLD_BOUND || Math.abs(y) > WORLD_BOUND) return false;

    const now = Date.now();
    const ll  = worldToLatLng(x, y);
    playerLL  = ll;
    lastCoordTs = now;

    if (!playerMarker) {
      playerMarker = L.marker(ll, {
        icon: PLAYER_ICON,
        interactive: false,
        keyboard: false,
        zIndexOffset: 1000,
      }).addTo(map);
    } else {
      playerMarker.setLatLng(ll);
    }

    // Append to trail, re-infer heading, redraw.
    const appended = appendTrailPoint(x, y, now);
    if (appended) updateHeading();
    if (trailEnabled) rebuildTrail();
    applyHeadingToIcon();

    const stDot   = document.getElementById("st-dot");
    const stText  = document.getElementById("st-text");
    const stCoord = document.getElementById("st-coords");
    if (stDot)   stDot.classList.add("live");
    if (stText)  stText.textContent = "Live";
    if (stCoord) stCoord.textContent = `x=${x.toFixed(0)}  y=${y.toFixed(0)}`;
    // Group sync: relay our position to the room (if any). Throttling is
    // server-side in Python so spamming this is fine.
    if (api && api.ready) callApi("group_publish_position", x, y);
    return true;
  };

  window.recenter = function recenter() {
    if (playerLL) {
      map.panTo(playerLL, { animate: true, duration: 0.25 });
    } else {
      map.fitBounds(MAP_BOUNDS);
    }
  };

  window.toggleVisible = function toggleVisible() {
    const tb = document.getElementById("top-bar");
    const st = document.getElementById("status-strip");
    const hidden = tb && tb.classList.toggle("hidden");
    if (st) st.classList.toggle("hidden", !!hidden);
    return !hidden;
  };

  // --------------------------------------------------------------------
  // 9. pywebview bridge — unchanged.
  // --------------------------------------------------------------------
  const api = { ready: false, queue: [] };

  function callApi(method, ...args) {
    if (!api.ready || !window.pywebview || !window.pywebview.api || !window.pywebview.api[method]) {
      api.queue.push([method, args]);
      return Promise.resolve(undefined);
    }
    try {
      return Promise.resolve(window.pywebview.api[method](...args));
    } catch (err) {
      console.warn(`[isle-overlay] pywebview.api.${method} threw:`, err);
      return Promise.resolve(undefined);
    }
  }

  function jsLog(level, msg) {
    try { console[level === "error" ? "error" : "log"](`[isle-overlay]`, msg); } catch (_) {}
    callApi("log", String(level), String(msg));
  }

  function flushApiQueue() {
    const q = api.queue.splice(0);
    for (const [m, a] of q) callApi(m, ...a);
  }

  async function onPywebviewReady() {
    api.ready = true;
    flushApiQueue();
    try {
      const cfg = await callApi("get_config");
      if (cfg && typeof cfg === "object") applyConfig(cfg);
    } catch (err) {
      console.warn("[isle-overlay] get_config failed:", err);
    }
  }

  if (window.pywebview && window.pywebview.api) {
    onPywebviewReady();
  } else {
    window.addEventListener("pywebviewready", onPywebviewReady, { once: true });
  }

  // --------------------------------------------------------------------
  // 10. UI wiring — layer panel, checkboxes, display toggles.
  // --------------------------------------------------------------------
  function clamp(n, lo, hi, fallback) {
    if (!Number.isFinite(n)) return fallback;
    return Math.max(lo, Math.min(hi, n));
  }

  // Floor for document.body.style.opacity so the top-bar (slider + buttons)
  // never fades below readable. The Win32 SetLayeredWindowAttributes alpha
  // still scales 1:1 with the slider, so the "see through the overlay"
  // effect is preserved — this floor only caps the extra CSS dim that used
  // to double-dim the UI into invisibility at slider ~0.10.
  const UI_OPACITY_FLOOR = 0.5;

  function setBodyOpacity(v, pushToPython) {
    document.body.style.opacity = String(Math.max(UI_OPACITY_FLOOR, v));
    const opVal = document.getElementById("opacity-val");
    if (opVal) opVal.textContent = Number(v).toFixed(2);
    if (pushToPython) callApi("set_opacity", Number(v));
  }

  /**
   * Map transparency — fades ONLY the basemap image (via L.imageOverlay's
   * opacity), leaving POI markers, labels, and UI chrome fully visible.
   * Useful as an in-game "see through the map" mode without killing
   * readability the way whole-window Opacity does at low values.
   * Persisted to config via set_map_alpha; reapplied on next launch.
   */
  function setMapAlpha(v, pushToPython) {
    const alpha = Math.max(0, Math.min(1, Number(v)));
    const valEl = document.getElementById("map-alpha-val");
    if (valEl) valEl.textContent = alpha.toFixed(2);
    // Also fade the Leaflet container's CSS background gradient (the
    // fallback when basemap is missing) so the two stay in sync.
    const cont = map.getContainer();
    if (cont) cont.style.setProperty("--map-alpha", String(alpha));
    if (baseLayer) {
      try { baseLayer.setOpacity(alpha); } catch (_) {}
    } else {
      _pendingMapAlpha = alpha;
    }
    if (pushToPython) callApi("set_map_alpha", alpha);
  }

  function setLayerEnabled(cat, enabled, pushToPython) {
    const g = layerGroups[cat];
    if (!g) return;
    // Food-mode aware: species markers only mount when mode allows
    // ('precise' or 'both'); zones mount when mode allows ('zones' or
    // 'both') AND the group has at least one enabled member.
    const inFoodGroup = Object.entries(FOOD_GROUPS).find(
      ([_, members]) => members.includes(cat)
    );
    if (inFoodGroup) {
      const [groupKey] = inFoodGroup;
      const zone = foodZoneGroups[groupKey];
      const showMarkers = (foodDisplayMode === "precise" || foodDisplayMode === "both");
      const showZones   = (foodDisplayMode === "zones"   || foodDisplayMode === "both");

      // Species marker
      if (enabled && showMarkers && !map.hasLayer(g)) map.addLayer(g);
      else if ((!enabled || !showMarkers) && map.hasLayer(g)) map.removeLayer(g);

      // Group zone: show iff mode wants zones AND any species in the
      // group is enabled (after this toggle flip).
      const members = FOOD_GROUPS[groupKey] || [];
      const groupActive = members.some((sp) => {
        if (sp === cat) return enabled;
        const cb = document.querySelector(
          `input.layer-toggle[data-layer="${CSS.escape(sp)}"]`
        );
        return cb && cb.checked;
      });
      const zoneWanted = showZones && groupActive;
      if (zone) {
        if (zoneWanted && !map.hasLayer(zone)) map.addLayer(zone);
        else if (!zoneWanted && map.hasLayer(zone)) map.removeLayer(zone);
      }
    } else {
      if (enabled && !map.hasLayer(g)) map.addLayer(g);
      if (!enabled && map.hasLayer(g)) map.removeLayer(g);
    }
    const cb = document.querySelector(`.layer-toggle[data-layer="${cat}"]`);
    if (cb && cb.checked !== !!enabled) cb.checked = !!enabled;
    if (pushToPython) callApi("save_layer_state", cat, !!enabled);
    // Keep the legend's "Visible Now" subset and grey-out state accurate.
    try { refreshLegendVisibility(); } catch (_) { /* legend not ready yet */ }
  }

  // ------------------------------------------------------------------- //
  //  Profile auto-filter (Status Report -> map)                          //
  //                                                                       //
  //  When OCR captures the Status Report, Python pushes the parsed Diet   //
  //  + Preferred Food list here via window.updateProfile.  We:            //
  //    1. Stash it for the chip renderer.                                 //
  //    2. If the user has "Auto-filter from Status Report" checked,       //
  //       turn ON each food layer that matches an AI prey species         //
  //       (food_boar, food_deer, food_galli, ...).  Player-only species   //
  //       (Pachy, Tenonto, Herrera, etc.) have no AI spawn data so we     //
  //       just list them in the chip as "hunt other players".             //
  //    3. Re-render the chip in the top bar.                              //
  // ------------------------------------------------------------------- //
  let lastProfile = null;

  function profileAutoFilterEnabled() {
    const cb = document.getElementById("profile-autofilter-toggle");
    return !cb || cb.checked;  // default ON if checkbox missing
  }

  function applyProfileAutoFilter(profile) {
    if (!profile || !Array.isArray(profile.food_keys)) return;
    if (!profileAutoFilterEnabled()) return;
    for (const key of profile.food_keys) {
      try { setLayerEnabled(key, true, true); } catch (_) {}
    }
  }

  function renderProfileChip(profile) {
    const chip = document.getElementById("profile-chip");
    if (!chip) return;
    if (!profile || (!profile.diet && !(profile.preferred_food || []).length)) {
      chip.classList.add("hidden");
      chip.innerHTML = "";
      return;
    }
    const diet = profile.diet || "";
    const dietClass = diet ? `diet-${diet.toLowerCase()}` : "";
    const ai     = profile.ai_prey     || [];
    const player = profile.player_prey || [];
    const tierGlyph = (t) => ({ sanctuary: "★", alpha: "α", beta: "β", gamma: "γ" })[t] || "?";
    const dataAttrs = (p, kind) =>
      `data-species="${escapeHtml(p.species)}" ` +
      `data-tier="${escapeHtml(p.tier)}" ` +
      `data-biomes="${escapeHtml(p.biomes.join(', ') || 'Anywhere')}" ` +
      `data-kind="${kind}"`;
    const aiList = ai.map(p =>
      `<span class="prey-tag prey-${p.tier}" ${dataAttrs(p, "ai")}>${tierGlyph(p.tier)} ${escapeHtml(p.species)}</span>`
    ).join("");
    const playerList = player.map(p =>
      `<span class="prey-tag prey-${p.tier} prey-player" ${dataAttrs(p, "player")}>${tierGlyph(p.tier)} ${escapeHtml(p.species)}</span>`
    ).join("");
    const aiBlock = aiList
      ? `<div class="prey-line"><span class="prey-line-label">Food sources:</span>${aiList}</div>`
      : "";
    const playerBlock = playerList
      ? `<div class="prey-line prey-line-players"><span class="prey-line-label">Players:</span>${playerList}</div>`
      : "";
    // Server info: "Official US 12 · 74/115 · 1:24"
    const serverBits = [];
    if (profile.server) serverBits.push(escapeHtml(profile.server));
    if (profile.players_current != null && profile.players_max != null) {
      serverBits.push(`${profile.players_current}/${profile.players_max}`);
    }
    if (profile.time_str) serverBits.push(`<span title="In-game time">⏱ ${escapeHtml(profile.time_str)}</span>`);
    const serverBlock = serverBits.length
      ? `<div class="profile-chip-server">${serverBits.join(" &middot; ")}</div>`
      : "";

    chip.classList.remove("hidden");
    chip.classList.add(dietClass);
    chip.innerHTML =
      `<span class="profile-chip-diet">${escapeHtml(diet || "?")}</span>` +
      `${serverBlock}${aiBlock}${playerBlock}`;
  }

  function escapeHtml(s) {
    return String(s).replace(/[&<>"']/g, c => ({
      "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;",
    })[c]);
  }

  // ---- Species tooltip (hover image + biomes) -------------------- //
  // Single floating element appended to body on first use. Image URL
  // is lazy-fetched from Wikipedia REST API (returns thumbnail) and
  // cached per species. Falls back to a plain "no image" stub if the
  // species has no Wikipedia page or image load fails.
  const speciesImageCache = new Map();  // species -> url|null|"loading"
  let _speciesTooltipEl = null;
  function _ensureSpeciesTooltip() {
    if (_speciesTooltipEl) return _speciesTooltipEl;
    const t = document.createElement("div");
    t.className = "species-tooltip";
    t.innerHTML =
      '<div class="stt-head"><span class="stt-name"></span><span class="stt-tier"></span></div>' +
      '<div class="stt-img-wrap"><span class="stt-img-fallback">loading...</span></div>' +
      '<div class="stt-line"><span class="stt-label">Biomes:</span><span class="stt-biomes"></span></div>' +
      '<div class="stt-line stt-status"></div>';
    document.body.appendChild(t);
    _speciesTooltipEl = t;
    return t;
  }
  // Local image lookup: we ship pre-fetched thumbnails in both
  // web/assets/dinos/<species>.jpg (dinos) and web/assets/food/<species>.jpg
  // (plants). Lowercased species name = filename slug. The tooltip img
  // element tries each in turn and swaps to the "no image" stub if
  // neither exists.
  function _localSpeciesImageUrls(species) {
    const slug = String(species).toLowerCase().replace(/[^a-z0-9]/g, "");
    return [
      `assets/dinos/${slug}.jpg`,
      `assets/food/${slug}.jpg`,
    ];
  }
  // Legacy single-URL accessor kept for the player/peer marker icons
  // (those still only point into the dinos/ folder).
  function _localSpeciesImageUrl(species) {
    return _localSpeciesImageUrls(species)[0];
  }
  function _showSpeciesTooltip(el, e) {
    const species = el.dataset.species;
    const tier    = el.dataset.tier || "?";
    const biomes  = el.dataset.biomes || "?";
    const isAi    = el.dataset.kind === "ai";
    if (!species) return;
    const tip = _ensureSpeciesTooltip();
    tip.querySelector(".stt-name").textContent  = species;
    const tierEl = tip.querySelector(".stt-tier");
    tierEl.textContent =
      tier === "sanctuary" ? "★" :
      tier === "alpha" ? "α" : tier === "beta" ? "β" : tier === "gamma" ? "γ" : "?";
    tierEl.className = "stt-tier tier-" + tier;
    tip.querySelector(".stt-biomes").textContent = " " + biomes;
    const status = tip.querySelector(".stt-status");
    if (isAi) {
      status.innerHTML = '<span class="stt-label">Status:</span><span class="stt-status-ai">Food source — spawn markers on map</span>';
    } else {
      status.innerHTML = '<span class="stt-label">Status:</span><span class="stt-status-player">Player-controlled — hunt other players</span>';
    }
    // Image: try assets/dinos/<slug>.jpg first, fall back to
    // assets/food/<slug>.jpg (plants), then "no image" stub.
    const wrap = tip.querySelector(".stt-img-wrap");
    const urls = _localSpeciesImageUrls(species);
    wrap.innerHTML = '<img class="stt-img" alt="" loading="lazy">';
    const img = wrap.querySelector("img");
    let tried = 0;
    img.onerror = () => {
      tried += 1;
      if (tried < urls.length) {
        img.src = urls[tried];
      } else {
        wrap.innerHTML = '<span class="stt-img-fallback">no image</span>';
      }
    };
    img.src = urls[0];
    // Position: anchor below-right of the hovered element, clamp to viewport.
    const r = el.getBoundingClientRect();
    const tw = 240, th = 200;
    let left = r.left + r.width / 2 - tw / 2;
    let top  = r.bottom + 6;
    if (left < 4) left = 4;
    if (left + tw > window.innerWidth - 4) left = window.innerWidth - tw - 4;
    if (top + th > window.innerHeight - 4) top = r.top - th - 6;
    tip.style.left = left + "px";
    tip.style.top  = top + "px";
    tip.classList.add("visible");
  }
  function _hideSpeciesTooltip() {
    if (_speciesTooltipEl) _speciesTooltipEl.classList.remove("visible");
  }
  // Delegate hover events from anywhere in the doc — works for chip
  // tags AND the test panel rows since both carry [data-species].
  document.addEventListener("mouseover", (e) => {
    const tag = e.target.closest("[data-species]");
    if (tag) _showSpeciesTooltip(tag, e);
  });
  document.addEventListener("mouseout", (e) => {
    const tag = e.target.closest("[data-species]");
    if (tag && !tag.contains(e.relatedTarget)) _hideSpeciesTooltip();
  });

  window.updateProfile = function updateProfile(profile) {
    lastProfile = profile || null;
    applyProfileAutoFilter(profile);
    renderProfileChip(profile);
    // Group sync: piggyback species/diet so peers can label our marker.
    if (api && api.ready && profile) {
      const sp = (profile.preferred_food && profile.preferred_food.length)
        ? "" : "";  // we don't know our OWN species from preferred-food
      callApi("group_publish_profile", sp, profile.diet || "");
    }
  };

  // ------------------------------------------------------------------- //
  //  Group Sync — peer markers, shared pins, chat                        //
  //                                                                       //
  //  Python side (GroupSyncManager) calls these window.* functions when  //
  //  MQTT messages arrive. We render colored peer dots, fade them when   //
  //  they go stale, and drop them on clean leave or 2-min timeout.       //
  // ------------------------------------------------------------------- //
  const peers = new Map();        // id -> {marker, trailLine, trail[], color, nick, species, diet, lastTs, stale}
  const peerPinMarkers = new Map();  // pinId -> Leaflet marker
  // 8 colors picked for contrast against basemap and each other; never
  // includes hot-pink (#ff3dc0) which is reserved for the LOCAL player.
  const PEER_COLORS = ["#00d4ff","#ffae00","#7cff5b","#c26bff","#ff7aa8","#34e2b4","#ffdd33","#6fa8ff"];
  let chatUnreadCount = 0;
  let groupConnected = false;
  let groupRoom = "";
  let groupNickname = "";
  const groupChatHistory = [];   // {nick, text, ts, mine, color}
  const CHAT_HISTORY_MAX = 100;

  function _peerColorForId(peerId) {
    // Linear-probe a free color slot; fall back to hash-mod if all 8 taken.
    const used = new Set();
    for (const p of peers.values()) used.add(p.color);
    for (const c of PEER_COLORS) if (!used.has(c)) return c;
    let h = 0;
    for (let i = 0; i < peerId.length; i++) h = (h * 31 + peerId.charCodeAt(i)) >>> 0;
    return PEER_COLORS[h % PEER_COLORS.length];
  }

  function _makePeerIcon(color, nick, species) {
    // If we have a local image for this species, use it as the avatar
    // icon — otherwise fall back to a colored dot.
    const slug = (species || "").toLowerCase().replace(/[^a-z0-9]/g, "");
    const avatar = slug
      ? `<div class="peer-avatar" style="--peer-color:${color};background-image:url('assets/dinos/${slug}.jpg')"></div>`
      : `<div class="peer-dot" style="--peer-color:${color}"></div>`;
    const labelExtra = species ? ` <small>${escapeHtml(species)}</small>` : "";
    return L.divIcon({
      className: "peer-icon" + (slug ? " peer-has-avatar" : ""),
      html: avatar +
            `<div class="peer-label" style="--peer-color:${color}">${escapeHtml(nick || "?")}${labelExtra}</div>`,
      iconSize: slug ? [28, 44] : [16, 30],
      iconAnchor: slug ? [14, 14] : [8, 8],
    });
  }

  window.applyPeerUpdate = function applyPeerUpdate(payload) {
    if (!payload || !payload.id) return;
    const id = String(payload.id);
    const x = Number(payload.x), y = Number(payload.y);
    if (!Number.isFinite(x) || !Number.isFinite(y)) return;
    const ll = worldToLatLng(x, y);
    let p = peers.get(id);
    // Validate user-broadcast color (#rgb or #rrggbb).
    const broadcastColor = (typeof payload.color === "string" &&
      /^#(?:[0-9a-fA-F]{3}|[0-9a-fA-F]{6})$/.test(payload.color))
      ? payload.color : null;
    if (!p) {
      p = {
        marker: null, trailLine: null, trail: [],
        color: broadcastColor || _peerColorForId(id),
        nick: payload.nick || id.slice(0,4),
        species: payload.species || "", diet: payload.diet || "",
        lastTs: Date.now(), stale: false,
      };
      peers.set(id, p);
    } else {
      // Apply changes from this update; re-render icon if anything changed.
      if (payload.nick && payload.nick !== p.nick) p.nick = payload.nick;
      if ((payload.species || "") !== p.species) p.species = payload.species || "";
      if (broadcastColor && broadcastColor !== p.color) p.color = broadcastColor;
      p.diet = payload.diet || p.diet;
    }
    p.lastTs = Date.now();
    p.stale = false;
    // Build/refresh marker icon.
    const icon = _makePeerIcon(p.color, p.nick, p.species);
    if (!p.marker) {
      p.marker = L.marker(ll, { icon, interactive: false, keyboard: false, zIndexOffset: 800 }).addTo(map);
    } else {
      p.marker.setIcon(icon);
      p.marker.setLatLng(ll);
      const el = p.marker.getElement();
      if (el) el.classList.remove("peer-stale");
    }
    // Trail (cap 60 points).
    p.trail.push(ll);
    if (p.trail.length > 60) p.trail.shift();
    if (!p.trailLine) {
      p.trailLine = L.polyline(p.trail, {
        color: p.color, weight: 2, opacity: 0.6, dashArray: "3,5",
        interactive: false,
      }).addTo(map);
    } else {
      p.trailLine.setLatLngs(p.trail);
    }
    _renderPeerList();
    _updateGroupButtonLabel();
  };

  window.applyPeerFade = function applyPeerFade(idList) {
    if (!Array.isArray(idList)) return;
    for (const id of idList) {
      const p = peers.get(id);
      if (!p || !p.marker) continue;
      p.stale = true;
      const el = p.marker.getElement();
      if (el) el.classList.add("peer-stale");
      if (p.trailLine) p.trailLine.setStyle({ opacity: 0.25 });
    }
    _renderPeerList();
  };

  window.applyPeerDrop = function applyPeerDrop(idList) {
    if (!Array.isArray(idList)) return;
    for (const id of idList) {
      const p = peers.get(id);
      if (!p) continue;
      try { if (p.marker)    map.removeLayer(p.marker);    } catch(_) {}
      try { if (p.trailLine) map.removeLayer(p.trailLine); } catch(_) {}
      peers.delete(id);
    }
    _renderPeerList();
    _updateGroupButtonLabel();
  };

  window.applyPeerClear = function applyPeerClear() {
    for (const id of Array.from(peers.keys())) {
      const p = peers.get(id);
      try { if (p && p.marker)    map.removeLayer(p.marker);    } catch(_) {}
      try { if (p && p.trailLine) map.removeLayer(p.trailLine); } catch(_) {}
    }
    peers.clear();
    for (const m of peerPinMarkers.values()) {
      try { map.removeLayer(m); } catch(_) {}
    }
    peerPinMarkers.clear();
    _renderPeerList();
    _updateGroupButtonLabel();
  };

  window.applyPeerPin = function applyPeerPin(payload) {
    if (!payload || !payload.id) return;
    const x = Number(payload.x), y = Number(payload.y);
    if (!Number.isFinite(x) || !Number.isFinite(y)) return;
    const ll = worldToLatLng(x, y);
    const p = peers.get(payload.id);
    const color = (p && p.color) || PEER_COLORS[0];
    const pinId = `${payload.id}-${payload.ts || Date.now()}`;
    const icon = L.divIcon({
      className: "peer-pin",
      html: `<div class="peer-pin-glyph" style="--peer-color:${color}">!</div>` +
            `<div class="peer-pin-label" style="--peer-color:${color}">${escapeHtml(payload.label || payload.nick || "pin")}</div>`,
      iconSize: [16, 30],
      iconAnchor: [8, 8],
    });
    const m = L.marker(ll, { icon, interactive: false, keyboard: false, zIndexOffset: 750 }).addTo(map);
    peerPinMarkers.set(pinId, m);
    // Auto-expire the pin after 5 minutes to keep the map clean.
    setTimeout(() => {
      try { map.removeLayer(m); } catch(_) {}
      peerPinMarkers.delete(pinId);
    }, 5 * 60 * 1000);
  };

  window.applyChatMessage = function applyChatMessage(payload) {
    if (!payload || !payload.text) return;
    const id = String(payload.id || "");
    const p = peers.get(id);
    const color = (p && p.color) || "#bbbbbb";
    const entry = {
      nick: payload.nick || id.slice(0,4),
      text: String(payload.text).slice(0, 500),
      ts: payload.ts || Date.now() / 1000,
      mine: false,
      color,
    };
    groupChatHistory.push(entry);
    if (groupChatHistory.length > CHAT_HISTORY_MAX) groupChatHistory.shift();
    _renderChatMessage(entry);
    // Unread badge if the modal is closed.
    const panel = document.getElementById("group-panel");
    if (!panel || panel.classList.contains("hidden")) {
      chatUnreadCount += 1;
      _updateGroupButtonLabel();
    }
  };

  window.applyGroupStatus = function applyGroupStatus(s) {
    if (!s) return;
    groupConnected = !!s.connected;
    groupRoom = s.room || "";
    groupNickname = s.nickname || "";
    _renderGroupStatusUi(s);
    _updateGroupButtonLabel();
  };

  function _renderChatMessage(entry) {
    const log = document.getElementById("group-chat-log");
    if (!log) return;
    const row = document.createElement("div");
    row.className = "group-chat-row-msg" + (entry.mine ? " mine" : "");
    row.innerHTML =
      `<span class="chat-nick" style="color:${entry.color}">${escapeHtml(entry.nick)}</span>` +
      `<span class="chat-text">${escapeHtml(entry.text)}</span>`;
    log.appendChild(row);
    while (log.childElementCount > CHAT_HISTORY_MAX) log.removeChild(log.firstChild);
    log.scrollTop = log.scrollHeight;
  }

  function _renderPeerList() {
    const ul = document.getElementById("group-peer-list");
    const counter = document.getElementById("group-peer-count");
    if (counter) counter.textContent = `(${peers.size})`;
    if (!ul) return;
    ul.innerHTML = "";
    for (const [id, p] of peers.entries()) {
      const li = document.createElement("li");
      li.className = "group-peer-item" + (p.stale ? " peer-stale" : "");
      li.innerHTML =
        `<span class="peer-swatch" style="background:${p.color}"></span>` +
        `<span class="peer-nick">${escapeHtml(p.nick)}</span>` +
        (p.species ? `<span class="peer-species">${escapeHtml(p.species)}</span>` : "") +
        (p.diet    ? `<span class="peer-diet">${escapeHtml(p.diet)}</span>` : "");
      ul.appendChild(li);
    }
  }

  function _renderGroupStatusUi(s) {
    const statusEl = document.getElementById("group-status");
    const display  = document.getElementById("group-room-display");
    const code     = document.getElementById("group-room-code");
    const actions  = document.getElementById("group-actions-not-connected");
    const chatSec  = document.getElementById("group-chat-section");
    const nickIn   = document.getElementById("group-nickname-input");
    const arBox    = document.getElementById("group-auto-rejoin");
    if (s.connected) {
      if (statusEl) statusEl.textContent = `Connected as ${s.nickname || s.peer_id.slice(0,4)}`;
      if (display)  display.classList.remove("hidden");
      if (code)     code.textContent = s.room;
      if (actions)  actions.classList.add("hidden");
      if (chatSec)  chatSec.classList.remove("hidden");
    } else {
      if (statusEl) statusEl.textContent = s.available === false
        ? "Group sync unavailable (paho-mqtt missing)"
        : "Not connected";
      if (display)  display.classList.add("hidden");
      if (actions)  actions.classList.remove("hidden");
      if (chatSec)  chatSec.classList.add("hidden");
    }
    if (nickIn && document.activeElement !== nickIn && s.nickname) nickIn.value = s.nickname;
    if (arBox && typeof s.auto_rejoin === "boolean") arBox.checked = s.auto_rejoin;
  }

  function _updateGroupButtonLabel() {
    const btn = document.getElementById("btn-group");
    if (!btn) return;
    btn.classList.toggle("is-connected", groupConnected);
    let label = "Group";
    if (groupConnected && peers.size > 0) label = `Group (${peers.size})`;
    else if (groupConnected) label = "Group";
    if (chatUnreadCount > 0) label += " •";
    btn.textContent = label;
    btn.setAttribute("aria-pressed", groupConnected ? "true" : "false");
  }
  // Hook into the existing Shift+Click pin so clicks also push to the group.
  // (Only fires if connected; harmless otherwise.)
  if (typeof window._origAddTargetPin === "undefined") {
    // Wire later in the existing pin handler — see wireUi() additions below.
  }

  function applyConfig(cfg) {
    const op = clamp(Number(cfg.opacity), 0.10, 1.00, 0.85);
    setBodyOpacity(op, false);
    const slider = document.getElementById("opacity-slider");
    if (slider) slider.value = String(op);
    const opVal = document.getElementById("opacity-val");
    if (opVal) opVal.textContent = op.toFixed(2);

    // Player identity (color, species avatar, nickname) — restore from
    // persisted config so the marker re-renders in the saved color and
    // the inputs in the Group panel reflect the saved state.
    const playerCfg = cfg.player || {};
    const ident = {
      color:    playerCfg.color    || "#ff3dc0",
      species:  playerCfg.species  || "",
      nickname: (cfg.group_sync && cfg.group_sync.nickname) || "",
    };
    setPlayerIdentity(ident);
    const colorInput = document.getElementById("player-color-input");
    if (colorInput) colorInput.value = ident.color;
    const spInput = document.getElementById("player-species-select");
    if (spInput) spInput.value = ident.species;

    // Map transparency (separate from window opacity)
    const mapAlpha = clamp(Number(cfg.map_alpha), 0.10, 1.00, 1.00);
    setMapAlpha(mapAlpha, false);
    const mSlider = document.getElementById("map-alpha-slider");
    if (mSlider) mSlider.value = String(mapAlpha);

    // Food display mode — race-free restore. Either callback order works:
    //   A) loadPois runs first → zones ready → applyConfig immediately
    //      calls setFoodDisplayMode with the saved mode.
    //   B) applyConfig runs first → zones not yet built → we park the
    //      mode in _pendingFoodDisplayMode and loadPois picks it up.
    // The previous implementation only handled (B), which broke when
    // pywebviewready fired AFTER DOMContentLoaded+fetch completed —
    // user had to toggle Precise→Zones by hand to "kick" it on reboot.
    // Accept both the new `food_display_mode` string and the legacy
    // boolean `food_zones_mode` for existing user configs.
    let mode = cfg.food_display_mode;
    if (typeof mode !== "string" || !["precise", "zones", "both"].includes(mode)) {
      mode = cfg.food_zones_mode ? "zones" : "precise";
    }
    const radio = document.querySelector(
      `input[name="food-mode"][value="${CSS.escape(mode)}"]`
    );
    if (radio) radio.checked = true;
    if (_foodZonesReady) {
      // Data + zones already loaded — apply now.
      setFoodDisplayMode(mode, false);
    } else {
      // Data still loading — loadPois will pick this up when ready.
      _pendingFoodDisplayMode = mode;
    }

    // Compact mode — restore last saved state.
    setCompactMode(!!cfg.compact_mode, false);

    // Trail visibility (default true for new users)
    const trailOn = cfg.trail_enabled !== false;
    setTrailEnabled(trailOn, false);

    // Tab-status sync (OCR on Tab press)
    const ts = cfg.tab_status_sync || {};
    const tabCb = document.getElementById("tab-sync-toggle");
    if (tabCb) tabCb.checked = !!ts.enabled;

    // Attach-to-game — restore last saved state. We call the Python
    // attach API rather than just flipping the UI, because the follower
    // thread has to actually start to track the game. If The Isle isn't
    // running we gracefully fail back to detached (button flashes failure).
    if (cfg.attached) {
      (async () => {
        try {
          const res = await pywebview.api.attach_to_isle(!!cfg.attach_fit);
          setAttachedUi(!!(res && res.ok));
        } catch (_) {
          setAttachedUi(false);
        }
      })();
    } else {
      setAttachedUi(false);
    }

    const layers = cfg.layers || {};
    for (const cat of CATEGORY_KEYS) {
      // If config has an explicit value, honour it; otherwise fall back
      // to the DEFAULT_ON set (do NOT default-on every unknown key).
      const enabled = Object.prototype.hasOwnProperty.call(layers, cat)
        ? !!layers[cat]
        : DEFAULT_ON.has(cat);
      setLayerEnabled(cat, enabled, false);
    }
  }

  function openLayersPanel(open) {
    const panel = document.getElementById("layers-panel");
    const btn   = document.getElementById("btn-layers");
    if (!panel) return;
    const shouldOpen = typeof open === "boolean" ? open : panel.classList.contains("hidden");
    panel.classList.toggle("hidden", !shouldOpen);
    if (btn) btn.setAttribute("aria-expanded", String(!!shouldOpen));
  }

  /**
   * Detect-and-correct rescue for an unusably small window. Defense in
   * depth on top of the resize_window/grip floors — any path that ever
   * leaves the window below a usable size (corrupt config from an old
   * version, weird OS interaction, snap layouts, etc.) gets auto-
   * expanded so the user can always reach the controls again.
   *
   * Skips:
   *   - while the user is mid-grip-drag (body.classList "resizing")
   *   - when in legitimate compact mode AND the window is at/above the
   *     compact floor (340x46) — that's an intentional small state
   *
   * Otherwise: in compact mode below the compact floor → snap up to
   * the compact floor; out of compact mode below the user floor →
   * expand to a known-good default. Fires once on load (after layout
   * settles) and on every subsequent resize event (debounced).
   */
  // Must match overlay_app.py JsApi.MIN_W_USER / MIN_H_USER and the
  // compact-mode dimensions COMPACT_W / COMPACT_H above.
  const RESCUE_MIN_W_USER    = 340;
  const RESCUE_MIN_H_USER    = 220;
  const RESCUE_MIN_W_COMPACT = 340;
  const RESCUE_MIN_H_COMPACT = 46;
  const RESCUE_DEFAULT_W     = 520;
  const RESCUE_DEFAULT_H     = 620;

  function rescueIfTooSmall(reason) {
    if (document.body.classList.contains("resizing")) return;
    // Use outerWidth/outerHeight when available — they report the OS
    // window size, which is what the Python-side floor compares against.
    // innerWidth/Height is smaller by WebView2's internal chrome (~16x40
    // px on a frameless window) which would cause false-positive rescues.
    const w = (window.outerWidth  > 0) ? window.outerWidth  : window.innerWidth  + 16;
    const h = (window.outerHeight > 0) ? window.outerHeight : window.innerHeight + 40;
    const inCompact = document.body.classList.contains("compact-mode");
    if (inCompact) {
      if (w >= RESCUE_MIN_W_COMPACT && h >= RESCUE_MIN_H_COMPACT) return;
      const targetW = Math.max(w, RESCUE_MIN_W_COMPACT);
      const targetH = Math.max(h, RESCUE_MIN_H_COMPACT);
      try { callApi("resize_window", targetW, targetH, true); } catch (_) {}
      jsLog("warn",
            `[rescue] compact too small ${w}x${h} -> ` +
            `${targetW}x${targetH} (${reason})`);
      return;
    }
    if (w >= RESCUE_MIN_W_USER && h >= RESCUE_MIN_H_USER) return;
    const targetW = Math.max(w, RESCUE_DEFAULT_W);
    const targetH = Math.max(h, RESCUE_DEFAULT_H);
    try { callApi("resize_window", targetW, targetH); } catch (_) {}
    jsLog("warn",
          `[rescue] window too small ${w}x${h} -> ` +
          `${targetW}x${targetH} (${reason})`);
  }

  function wireSizeRescue() {
    // One-shot post-load — give the layout 700ms to settle so we don't
    // race compact-mode restoration or pywebview's own min_size apply.
    setTimeout(() => rescueIfTooSmall("post-load"), 700);

    // Continuous: any resize that leaves us too small triggers rescue.
    // Debounced so a fast drag doesn't spam the bridge, and skipped
    // entirely while the user is mid-drag (handled inside rescueIfTooSmall).
    let rescueTimer = null;
    window.addEventListener("resize", () => {
      if (rescueTimer) clearTimeout(rescueTimer);
      rescueTimer = setTimeout(() => rescueIfTooSmall("post-resize"), 250);
    });
  }

  /**
   * Bottom-right corner resize grip. pywebview's frameless windows hide
   * the OS resize border, so we drag the grip and call
   * pywebview.api.resize_window(w, h) on each move. Throttled to ~60 Hz
   * via requestAnimationFrame so the bridge doesn't get spammed.
   * Final size is persisted via save_window_geometry on mouseup.
   */
  function wireResizeGrip() {
    const grip = document.getElementById("resize-grip");
    if (!grip) return;

    let dragging = false;
    let startX = 0, startY = 0;
    let startW = 0, startH = 0;
    let pending = null;  // rAF handle
    let latestW = 0, latestH = 0;

    function pushResize() {
      pending = null;
      try { callApi("resize_window", latestW, latestH); } catch (_) {}
    }

    grip.addEventListener("mousedown", (e) => {
      // Left-click only; don't interfere with drag-handle / menu clicks
      if (e.button !== 0) return;
      dragging = true;
      startX = e.screenX;
      startY = e.screenY;
      startW = window.innerWidth;
      startH = window.innerHeight;
      document.body.classList.add("resizing");
      e.preventDefault();
      e.stopPropagation();
    });

    window.addEventListener("mousemove", (e) => {
      if (!dragging) return;
      const dw = e.screenX - startX;
      const dh = e.screenY - startY;
      // Clamp client-side too so we don't bridge-spam out-of-range values.
      // Floors must match overlay_app.py's JsApi.MIN_W_USER/MIN_H_USER so
      // the grip can't drag past what Python would reject anyway.
      latestW = Math.max(340, Math.min(3840, startW + dw));
      latestH = Math.max(220, Math.min(2160, startH + dh));
      if (!pending) pending = requestAnimationFrame(pushResize);
    });

    window.addEventListener("mouseup", (e) => {
      if (!dragging) return;
      dragging = false;
      document.body.classList.remove("resizing");
      // Final commit + persist so next launch restores this size.
      try {
        const finalW = latestW || window.innerWidth;
        const finalH = latestH || window.innerHeight;
        callApi("resize_window", finalW, finalH);
        // Persist along with current position (screen-relative).
        callApi("save_window_geometry",
          window.screenX || 0, window.screenY || 0, finalW, finalH);
      } catch (_) {}
    });
  }

  function wireUi() {
    // Window opacity slider — fades whole overlay including controls.
    const slider = document.getElementById("opacity-slider");
    if (slider) {
      slider.addEventListener("input", (e) => {
        const v = clamp(Number(e.target.value), 0.10, 1.00, 0.85);
        setBodyOpacity(v, false);
      });
      slider.addEventListener("change", (e) => {
        const v = clamp(Number(e.target.value), 0.10, 1.00, 0.85);
        setBodyOpacity(v, true);
      });
    }

    // Map-transparency slider — fades ONLY the basemap image.
    const mapAlpha = document.getElementById("map-alpha-slider");
    if (mapAlpha) {
      mapAlpha.addEventListener("input", (e) => {
        setMapAlpha(Number(e.target.value), false);
      });
      mapAlpha.addEventListener("change", (e) => {
        setMapAlpha(Number(e.target.value), true);
      });
    }

    // Layer-panel open/close
    const btnLayers = document.getElementById("btn-layers");
    if (btnLayers) btnLayers.addEventListener("click", () => openLayersPanel());
    const btnLayersClose = document.getElementById("btn-layers-close");
    if (btnLayersClose) btnLayersClose.addEventListener("click", () => openLayersPanel(false));

    // Outside-click to dismiss.  Panel itself + "Layers" button are
    // the only safe areas; everything else closes.
    document.addEventListener("mousedown", (e) => {
      const panel = document.getElementById("layers-panel");
      if (!panel || panel.classList.contains("hidden")) return;
      if (panel.contains(e.target)) return;
      if (e.target.closest("#btn-layers")) return;
      openLayersPanel(false);
    });
    // Esc to dismiss
    document.addEventListener("keydown", (e) => {
      if (e.key === "Escape") openLayersPanel(false);
    });

    // Layer toggles (22 of them — delegated via class)
    document.querySelectorAll(".layer-toggle").forEach((cb) => {
      // Initialise the DOM checkbox to reflect the actual layer state
      const cat = cb.dataset.layer;
      if (cat && layerGroups[cat]) {
        cb.checked = map.hasLayer(layerGroups[cat]);
      }
      cb.addEventListener("change", (e) => {
        const c = e.target.dataset.layer;
        setLayerEnabled(c, e.target.checked, true);
      });
    });

    // Display section — POI names, coords, backdrop
    const namesCb = document.getElementById("display-names");
    if (namesCb) {
      namesCb.addEventListener("change", (e) => {
        map.getContainer().classList.toggle("labels-hide-names", !e.target.checked);
      });
    }
    const coordsCb = document.getElementById("display-coords");
    if (coordsCb) {
      coordsCb.addEventListener("change", (e) => {
        // Tooltip text already includes the name; coord mode flips the
        // tooltip to "x, y" by setting a body class consumed by later
        // tooltip rebinds (cheap: we just store the flag).
        window.__isleOverlay && (window.__isleOverlay.showCoords = !!e.target.checked);
      });
    }
    const backdropCb = document.getElementById("display-backdrop");
    if (backdropCb) {
      backdropCb.addEventListener("change", (e) => {
        map.getContainer().classList.toggle("labels-backdrop", !!e.target.checked);
      });
    }
    const foodModeRadios = document.querySelectorAll('input[name="food-mode"]');
    foodModeRadios.forEach((r) => {
      r.addEventListener("change", (e) => {
        if (!e.target.checked) return;
        setFoodDisplayMode(e.target.value, true);
      });
    });

    // Close-app button — invokes JsApi.quit_app which calls
    // window.destroy on the pywebview side. beforeunload fires naturally
    // so the final save_window_geometry still runs.
    const closeBtn = document.getElementById("btn-close");
    if (closeBtn) {
      closeBtn.addEventListener("click", () => {
        try {
          pywebview.api.quit_app();
        } catch (_) {
          // Fallback in case the bridge is down for some reason —
          // window.close() requests a close event from the browser side
          // which pywebview hooks for a graceful shutdown.
          try { window.close(); } catch (__) {}
        }
      });
    }

    // Trail + heading
    const trailCb = document.getElementById("trail-toggle");
    if (trailCb) {
      trailCb.addEventListener("change", (e) => {
        setTrailEnabled(!!e.target.checked, true);
      });
    }

    // Tab→OCR capture — user toggles on, overlay grabs a screenshot and
    // runs Windows OCR each Tab press. Needs a Python-side hotkey rebind
    // after toggling, so we only push the config setting; the hook
    // activates on next overlay launch.
    const tabCb = document.getElementById("tab-sync-toggle");
    if (tabCb) {
      tabCb.addEventListener("change", (e) => {
        callApi("set_tab_status_sync", !!e.target.checked, "");
      });
    }

    // Auto-filter checkbox: when re-enabled, apply the most recent profile
    // immediately so the user sees an instant effect without needing a new
    // Tab capture.
    const profileFilterCb = document.getElementById("profile-autofilter-toggle");
    if (profileFilterCb) {
      profileFilterCb.addEventListener("change", () => {
        if (profileFilterCb.checked && lastProfile) {
          applyProfileAutoFilter(lastProfile);
        }
      });
    }

    // "Test OCR now" — runs the full pipeline immediately and shows
    // timing + parsed coords (or the failure stage + text preview) in a
    // small inline readout. Full trace always goes to debug.log.
    const testOcrBtn = document.getElementById("btn-test-ocr");
    const testOcrOut = document.getElementById("ocr-test-result");
    if (testOcrBtn && testOcrOut) {
      testOcrBtn.addEventListener("click", async () => {
        testOcrBtn.disabled = true;
        const origLabel = testOcrBtn.textContent;
        testOcrBtn.textContent = "Running...";
        testOcrOut.className = "ocr-test-result ocr-running";
        testOcrOut.textContent = "Capturing screen + running OCR (~1s)...";
        try {
          const r = await pywebview.api.test_ocr();
          const esc = (s) => String(s).replace(/[&<>"']/g, c => ({
            "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;",
          })[c]);
          const fmtMatches = (m) => {
            if (!m) return "";
            const rows = [
              ["Lat",  m.lat_match,  m.lat_value],
              ["Long", m.long_match, m.long_value],
              ["Alt",  m.alt_match,  m.alt_value],
            ].map(([label, mat, val]) => {
              if (mat == null) return `<div class="ocr-row miss"><b>${label}</b>: <span class="muted">no match</span></div>`;
              return `<div class="ocr-row hit"><b>${label}</b>: <code>${esc(mat)}</code> &rarr; ${val}</div>`;
            });
            return `<div class="ocr-matches">${rows.join("")}</div>`;
          };
          // Profile breakdown: shows everything else OCR pulled off the
          // Status Report — Diet line, AI prey w/ tier+biomes, player-only
          // prey w/ biomes, and which food layers will auto-toggle.
          const fmtProfile = (p) => {
            if (!p || (!p.diet && !(p.preferred_food || []).length && !p.server)) return "";
            const tierGlyph = (t) => ({ sanctuary: "★", alpha: "α", beta: "β", gamma: "γ" })[t] || "?";
            const dietLine = p.diet
              ? `<div class="ocr-row hit"><b>Diet</b>: <code>${esc(p.diet)}</code></div>`
              : `<div class="ocr-row miss"><b>Diet</b>: <span class="muted">no match</span></div>`;
            const serverLine = p.server
              ? `<div class="ocr-row hit"><b>Server</b>: <code>${esc(p.server)}</code></div>`
              : `<div class="ocr-row miss"><b>Server</b>: <span class="muted">no match</span></div>`;
            const playersLine = (p.players_current != null && p.players_max != null)
              ? `<div class="ocr-row hit"><b>Players</b>: <code>${p.players_current}/${p.players_max}</code></div>`
              : `<div class="ocr-row miss"><b>Players</b>: <span class="muted">no match</span></div>`;
            const timeLine = p.time_str
              ? `<div class="ocr-row hit"><b>Time</b>: <code>${esc(p.time_str)}</code></div>`
              : `<div class="ocr-row miss"><b>Time</b>: <span class="muted">no match</span></div>`;
            const layerLine = (p.food_keys && p.food_keys.length)
              ? `<div class="ocr-row hit"><b>Auto-enable</b>: ${p.food_keys.map(k => `<code>${esc(k)}</code>`).join(" ")}</div>`
              : `<div class="ocr-row miss"><b>Auto-enable</b>: <span class="muted">no map-tracked food in list</span></div>`;
            const dataA = (prey, kind) =>
              `data-species="${esc(prey.species)}" ` +
              `data-tier="${esc(prey.tier)}" ` +
              `data-biomes="${esc(prey.biomes.join(', ') || 'Anywhere')}" ` +
              `data-kind="${kind}"`;
            const aiRows = (p.ai_prey || []).map(prey =>
              `<div class="ocr-row hit prey-detail prey-${prey.tier}" ${dataA(prey, "ai")}>` +
              `<b>${tierGlyph(prey.tier)} ${esc(prey.species)}</b> ` +
              `<span class="prey-meta">Food &middot; ${esc(prey.key)} &middot; ${esc(prey.biomes.join(', ') || 'Anywhere')}</span>` +
              `</div>`
            ).join("");
            const playerRows = (p.player_prey || []).map(prey =>
              `<div class="ocr-row hit prey-detail prey-${prey.tier} prey-player-row" ${dataA(prey, "player")}>` +
              `<b>${tierGlyph(prey.tier)} ${esc(prey.species)}</b> ` +
              `<span class="prey-meta">Player &middot; ${esc(prey.biomes.join(', ') || '?')}</span>` +
              `</div>`
            ).join("");
            return `<div class="ocr-matches ocr-profile">` +
                   `<div class="ocr-section-head">Profile</div>` +
                   `${dietLine}${serverLine}${playersLine}${timeLine}${layerLine}${aiRows}${playerRows}</div>`;
          };
          if (r && r.ok && r.coords) {
            testOcrOut.className = "ocr-test-result ocr-ok";
            const tot = (r.timings_ms && r.timings_ms.total) || 0;
            testOcrOut.innerHTML =
              `<strong>OK</strong> — coords: x=${r.coords.x.toFixed(1)}, ` +
              `y=${r.coords.y.toFixed(1)} (${tot} ms total). ` +
              `Player dot updated.${fmtMatches(r.matches)}${fmtProfile(r.profile)}`;
          } else {
            testOcrOut.className = "ocr-test-result ocr-fail";
            const stage = r && r.stage ? r.stage : "unknown";
            const err = r && r.error ? r.error : "no result returned";
            let preview = "";
            if (r && r.text_preview) {
              const p = r.text_preview.length > 120
                ? r.text_preview.slice(0, 120) + "..."
                : r.text_preview;
              preview = `<br><span class="ocr-preview">OCR saw: ${p.replace(/</g,"&lt;")}</span>`;
            }
            testOcrOut.innerHTML =
              `<strong>FAIL</strong> at stage <code>${stage}</code>:<br>${err}` +
              `${fmtMatches(r.matches)}${fmtProfile(r.profile)}${preview}`;
          }
        } catch (e) {
          testOcrOut.className = "ocr-test-result ocr-fail";
          testOcrOut.textContent = "Bridge error: " + (e && e.message || e);
        } finally {
          testOcrBtn.disabled = false;
          testOcrBtn.textContent = origLabel;
        }
      });
    }
    const clearTrailBtn = document.getElementById("btn-clear-trail");
    if (clearTrailBtn) {
      clearTrailBtn.addEventListener("click", () => clearPlayerTrail());
    }
    const clearAllBtn = document.getElementById("btn-clear-all");
    if (clearAllBtn) {
      clearAllBtn.addEventListener("click", () => {
        // Fast-confirm via button double-press within 2s — first click
        // arms the button (label changes to "Confirm?"), second click
        // within the window fires. Prevents accidental nuking of pins
        // you spent a session placing.
        if (clearAllBtn.dataset.armed === "1") {
          clearAllBtn.dataset.armed = "0";
          clearAllBtn.classList.remove("btn-clear-all-armed");
          clearAllBtn.textContent = "Clear ALL";
          clearAllLiveData();
          return;
        }
        clearAllBtn.dataset.armed = "1";
        clearAllBtn.classList.add("btn-clear-all-armed");
        clearAllBtn.textContent = "Confirm?";
        setTimeout(() => {
          if (clearAllBtn.dataset.armed === "1") {
            clearAllBtn.dataset.armed = "0";
            clearAllBtn.classList.remove("btn-clear-all-armed");
            clearAllBtn.textContent = "Clear ALL";
          }
        }, 2000);
      });
    }

    // Backdrop intensity radios (off / soft / solid).  Mutually exclusive with
    // the simple checkbox above — the radios drive the two CSS body classes
    // .labels-backdrop and .labels-backdrop-solid directly.
    document.querySelectorAll('input[name="backdrop-intensity"]').forEach((r) => {
      r.addEventListener("change", (e) => {
        if (!e.target.checked) return;
        const mode = e.target.value;
        const cont = map.getContainer();
        cont.classList.toggle("labels-backdrop",       mode === "soft");
        cont.classList.toggle("labels-backdrop-solid", mode === "solid");
        // Keep the simple checkbox in sync for backwards-compat.
        if (backdropCb) backdropCb.checked = (mode !== "off");
      });
    });

    // Food-group toggles — multiplex a single checkbox onto N species.
    document.querySelectorAll(".food-group-toggle").forEach((cb) => {
      cb.addEventListener("change", (e) => {
        const key = e.target.dataset.layer;
        const on  = e.target.checked;
        const targets = key === "foods_all" ? FOOD_SPECIES_KEYS : (FOOD_GROUPS[key] || []);
        for (const species of targets) {
          setLayerEnabled(species, on, true);
        }
      });
    });

    // Display ALL button — flips every category ON
    const btnAll = document.getElementById("btn-display-all");
    if (btnAll) {
      btnAll.addEventListener("click", () => {
        for (const cat of CATEGORY_KEYS) setLayerEnabled(cat, true, true);
      });
    }

    // Recenter / Hide
    const recenterBtn = document.getElementById("btn-recenter");
    if (recenterBtn) recenterBtn.addEventListener("click", () => window.recenter());

    // Top-bar Clear-location button — same nuke-all-live-data action as
    // the "Clear ALL" button in Layers→Display, surfaced here so it's
    // one click away instead of two. Two-click confirm so you don't
    // accidentally wipe Target Pins you spent a session placing.
    const clearLocBtn = document.getElementById("btn-clear-loc");
    if (clearLocBtn) {
      clearLocBtn.addEventListener("click", () => {
        if (clearLocBtn.dataset.armed === "1") {
          clearLocBtn.dataset.armed = "0";
          clearLocBtn.classList.remove("btn-clear-loc-armed");
          clearLocBtn.textContent = "Clear";
          clearAllLiveData();
          return;
        }
        clearLocBtn.dataset.armed = "1";
        clearLocBtn.classList.add("btn-clear-loc-armed");
        clearLocBtn.textContent = "Sure?";
        setTimeout(() => {
          if (clearLocBtn.dataset.armed === "1") {
            clearLocBtn.dataset.armed = "0";
            clearLocBtn.classList.remove("btn-clear-loc-armed");
            clearLocBtn.textContent = "Clear";
          }
        }, 2000);
      });
    }
    const hideBtn = document.getElementById("btn-hide");
    if (hideBtn) {
      hideBtn.addEventListener("click", () => {
        if (api.ready) callApi("toggle_visible");
        else window.toggleVisible();
      });
    }

    // Compact-mode toggle — collapses the top-bar controls, legend,
    // status strip, and layers popover to a minimal drag-handle +
    // expand-button strip. Clicking again restores everything.
    const compactBtn = document.getElementById("btn-compact");
    if (compactBtn) {
      compactBtn.addEventListener("click", () => {
        const nowCompact = !document.body.classList.contains("compact-mode");
        setCompactMode(nowCompact, true);
      });
    }

    // Attach / detach to The Isle — starts an EAC-safe window follower
    // in Python that moves our HWND to match the game's rect. Toggle
    // button reads "Attach" when detached, "Detach" when attached.
    const attachBtn = document.getElementById("btn-attach");
    if (attachBtn) {
      let attaching = false;
      attachBtn.addEventListener("click", async () => {
        if (attaching) return;
        attaching = true;
        try {
          const currentlyAttached =
            attachBtn.getAttribute("aria-pressed") === "true";
          if (currentlyAttached) {
            // Detach
            try { await pywebview.api.detach_from_isle(); } catch (_) {}
            setAttachedUi(false);
          } else {
            // Attach — default mode is "follow" (keep overlay size,
            // track game's top-left with current offset).
            let result = null;
            try { result = await pywebview.api.attach_to_isle(false); } catch (_) {}
            if (result && result.ok) {
              setAttachedUi(true);
            } else {
              const msg = (result && result.error)
                ? result.error
                : "Couldn't find The Isle. Launch the game (Borderless Windowed recommended) and try again.";
              // Flash the button red briefly so user knows it failed.
              attachBtn.classList.add("btn-attach-failed");
              attachBtn.title = msg;
              setTimeout(() => attachBtn.classList.remove("btn-attach-failed"), 1500);
              console.warn("[isle-overlay]", msg);
            }
          }
        } finally {
          attaching = false;
        }
      });
    }

    // ----- Group sync modal wiring ----- //
    const groupBtn       = document.getElementById("btn-group");
    const groupPanel     = document.getElementById("group-panel");
    const groupCloseBtn  = document.getElementById("btn-group-close");
    const createBtn      = document.getElementById("btn-create-room");
    const joinBtn        = document.getElementById("btn-join-room");
    const roomInput      = document.getElementById("group-room-input");
    const leaveBtn       = document.getElementById("btn-leave-room");
    const copyBtn        = document.getElementById("btn-copy-room");
    const nickInput      = document.getElementById("group-nickname-input");
    const arBox          = document.getElementById("group-auto-rejoin");
    const chatInput      = document.getElementById("group-chat-input");
    const chatSendBtn    = document.getElementById("btn-chat-send");

    function openGroupPanel(open) {
      if (!groupPanel) return;
      const willOpen = (typeof open === "boolean") ? open : groupPanel.classList.contains("hidden");
      groupPanel.classList.toggle("hidden", !willOpen);
      if (willOpen) {
        chatUnreadCount = 0;
        _updateGroupButtonLabel();
        // Refresh status from Python so the panel shows current state.
        callApi("group_status").then((s) => { if (s) window.applyGroupStatus(s); });
      }
    }
    if (groupBtn)      groupBtn.addEventListener("click", () => openGroupPanel());
    if (groupCloseBtn) groupCloseBtn.addEventListener("click", () => openGroupPanel(false));
    if (createBtn) {
      createBtn.addEventListener("click", async () => {
        createBtn.disabled = true;
        try {
          const r = await callApi("group_create_room");
          if (!r || !r.ok) {
            alert("Create room failed: " + (r && r.error ? r.error : "unknown"));
          }
        } finally { createBtn.disabled = false; }
      });
    }
    if (joinBtn && roomInput) {
      const doJoin = async () => {
        const code = (roomInput.value || "").trim().toLowerCase();
        if (!/^[a-z0-9]{8}$/.test(code)) {
          alert("Room code must be exactly 8 letters/digits");
          return;
        }
        joinBtn.disabled = true;
        try {
          const r = await callApi("group_join_room", code);
          if (!r || !r.ok) alert("Join failed: " + (r && r.error ? r.error : "unknown"));
        } finally { joinBtn.disabled = false; }
      };
      joinBtn.addEventListener("click", doJoin);
      roomInput.addEventListener("keydown", (e) => { if (e.key === "Enter") doJoin(); });
    }
    if (leaveBtn) {
      leaveBtn.addEventListener("click", () => callApi("group_leave_room"));
    }
    if (copyBtn) {
      copyBtn.addEventListener("click", () => {
        const code = document.getElementById("group-room-code");
        if (!code || !code.textContent) return;
        if (navigator.clipboard && navigator.clipboard.writeText) {
          navigator.clipboard.writeText(code.textContent).then(() => {
            copyBtn.textContent = "Copied";
            setTimeout(() => { copyBtn.textContent = "Copy"; }, 1500);
          });
        }
      });
    }
    if (nickInput) {
      const commitNick = () => {
        const v = (nickInput.value || "").trim();
        if (v) {
          callApi("group_set_nickname", v);
          setPlayerIdentity({ nickname: v });
        }
      };
      nickInput.addEventListener("blur", commitNick);
      nickInput.addEventListener("keydown", (e) => { if (e.key === "Enter") { commitNick(); nickInput.blur(); } });
    }
    // Color picker — applies always (in or out of room) and broadcasts
    // when connected so peers see the chosen color, not the auto-assigned.
    const colorInput = document.getElementById("player-color-input");
    if (colorInput) {
      colorInput.addEventListener("input", () => {
        const c = colorInput.value;
        setPlayerIdentity({ color: c });
        callApi("set_player_color", c);
      });
    }
    // Species dropdown — controls the dino avatar shown on the player
    // marker, also broadcast to peers when in a room.
    const spInput = document.getElementById("player-species-select");
    if (spInput) {
      spInput.addEventListener("change", () => {
        const s = spInput.value || "";
        setPlayerIdentity({ species: s });
        callApi("set_player_species", s);
      });
    }
    if (arBox) {
      arBox.addEventListener("change", () => callApi("group_set_auto_rejoin", !!arBox.checked));
    }
    if (chatInput && chatSendBtn) {
      const sendChat = async () => {
        const text = (chatInput.value || "").trim().slice(0, 500);
        if (!text) return;
        const r = await callApi("group_send_chat", text);
        if (r && r.ok) {
          // Echo locally — peers also receive via MQTT but the sender
          // doesn't get its own publish back, so add it here.
          const entry = {
            nick: groupNickname || "you", text, ts: Date.now()/1000,
            mine: true, color: "#ff3dc0",
          };
          groupChatHistory.push(entry);
          if (groupChatHistory.length > CHAT_HISTORY_MAX) groupChatHistory.shift();
          _renderChatMessage(entry);
          chatInput.value = "";
        } else {
          alert("Send failed: " + (r && r.error ? r.error : "unknown"));
        }
      };
      chatInput.addEventListener("keydown", (e) => { if (e.key === "Enter") sendChat(); });
      chatSendBtn.addEventListener("click", sendChat);
    }
    // Outside-click + Esc dismissal for the group panel (mirrors layers).
    document.addEventListener("click", (e) => {
      if (!groupPanel || groupPanel.classList.contains("hidden")) return;
      if (groupPanel.contains(e.target)) return;
      if (groupBtn && groupBtn.contains(e.target)) return;
      openGroupPanel(false);
    });
    document.addEventListener("keydown", (e) => {
      if (e.key === "Escape" && groupPanel && !groupPanel.classList.contains("hidden")) {
        openGroupPanel(false);
      }
    });
  }

  /** Update the Attach button + body class to reflect attach state. */
  function setAttachedUi(on) {
    const btn = document.getElementById("btn-attach");
    if (btn) {
      btn.setAttribute("aria-pressed", String(!!on));
      btn.textContent = on ? "Detach" : "Attach";
      btn.title = on
        ? "Detach from The Isle — overlay becomes free-floating again"
        : "Attach overlay to The Isle window (follows it as you move/resize the game)";
    }
    document.body.classList.toggle("attached-to-game", !!on);
  }

  /**
   * Compact mode — shrinks the ENTIRE overlay window (Win32 resize via
   * pywebview) down to a thin toolbar strip, not just hiding internal
   * UI. Clicking again restores the previous window size. The pre-compact
   * size is stashed in localStorage so we can restore exactly back on
   * expand or on next launch.
   */
  const COMPACT_W = 340;   // wide enough for drag handle + compact btn
  const COMPACT_H = 46;    // one toolbar row's worth of pixel height
  const PRECOMPACT_KEY = "isle-overlay:precompact-size";

  function setCompactMode(on, pushToPython) {
    const body = document.body;
    if (!body) return;
    const already = body.classList.contains("compact-mode");
    if (already === !!on) {
      // No-op (already in requested state) — but still flush UI in case
      // a restart put us in a half-applied state.
    }
    body.classList.toggle("compact-mode", !!on);

    const btn = document.getElementById("btn-compact");
    if (btn) {
      btn.setAttribute("aria-pressed", String(!!on));
      btn.innerHTML = on ? "&#x2B;" : "&#x2212;";
      btn.title = on
        ? "Expand to full-size window"
        : "Collapse to compact toolbar (shrinks the window)";
    }

    if (on) {
      // Stash the current window size before shrinking so we can restore
      // exactly back. Stored in localStorage so a relaunch-while-compact
      // still has the expanded size to restore to.
      try {
        const payload = JSON.stringify({
          w: window.innerWidth,
          h: window.innerHeight,
        });
        localStorage.setItem(PRECOMPACT_KEY, payload);
      } catch (_) {}
      // allow_compact=true is required to bypass the user-grip floor
      // (340x220) imposed by resize_window — without it, COMPACT_H=46
      // gets clamped up to 220 and compact mode stops being compact.
      callApi("resize_window", COMPACT_W, COMPACT_H, true);
    } else {
      // Restore previous size. Fall back to a reasonable default if the
      // stash is missing (first run, cleared storage, etc.).
      let w = 520, h = 620;
      try {
        const raw = localStorage.getItem(PRECOMPACT_KEY);
        if (raw) {
          const parsed = JSON.parse(raw);
          if (Number.isFinite(parsed.w) && parsed.w >= 300) w = parsed.w;
          if (Number.isFinite(parsed.h) && parsed.h >= 360) h = parsed.h;
        }
      } catch (_) {}
      callApi("resize_window", w, h);
    }

    // Let Leaflet re-measure after the window has had a chance to resize.
    setTimeout(() => map.invalidateSize(), 120);
    if (pushToPython) callApi("set_compact_mode", !!on);
  }

  // --------------------------------------------------------------------
  // 11. Staleness indicator
  // --------------------------------------------------------------------
  setInterval(() => {
    if (!lastCoordTs) return;
    const stale = Date.now() - lastCoordTs > 5000;
    const stDot = document.getElementById("st-dot");
    const stText = document.getElementById("st-text");
    if (stale) {
      if (stDot) stDot.classList.remove("live");
      if (stText) stText.textContent = "Idle";
      // Dim the heading arrow too, since a held heading from 2 min ago
      // is actively misleading. applyHeadingToIcon reads lastCoordTs.
      applyHeadingToIcon();
    }
  }, 1000);

  // --------------------------------------------------------------------
  // 12. Persist window state + opacity on unload.
  // --------------------------------------------------------------------
  window.addEventListener("beforeunload", () => {
    if (!api.ready) return;
    // Read from the slider, not body.style.opacity — the latter is clamped
    // to UI_OPACITY_FLOOR for readability and no longer reflects user intent.
    const sliderEl = document.getElementById("opacity-slider");
    const op = sliderEl ? Number(sliderEl.value) : 0.85;
    try { callApi("set_opacity", op); } catch (_) {}
    try {
      callApi(
        "save_window_position",
        Math.round(window.screenX || 0),
        Math.round(window.screenY || 0),
        Math.round(window.innerWidth || 0),
        Math.round(window.innerHeight || 0)
      );
    } catch (_) {}
  });

  // --------------------------------------------------------------------
  // 13. Kick off.
  // --------------------------------------------------------------------
  document.addEventListener("DOMContentLoaded", () => {
    wireUi();
    wireLegend();
    wireResizeGrip();
    wireSizeRescue();
    loadPois();
    setTimeout(() => map.invalidateSize(), 50);
  });

  // Debug handle — extended with categoryKeys so I1's smoke-test can
  // iterate every category without duplicating the list.
  window.__isleOverlay = {
    map,
    layerGroups,
    worldToLatLng,
    worldToPixel,
    CAL,
    CATEGORY_KEYS,
    DEFAULT_ON: Array.from(DEFAULT_ON),
    classifyAreaTier,
    AREA_TIER_CLASS,
    classifyWaterType,
    WATER_TYPE_CLASS,
    version: "0.2.0",
  };
})();
