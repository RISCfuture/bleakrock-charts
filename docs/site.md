# Interactive chart map

The [Bleakrock map](https://riscfuture.github.io/bleakrock-charts/) displays the VFR sectional and IFR low enroute sheet in the same game-grid coordinate system. Pan or zoom, then switch charts to compare the same location. Select a plotted airfield and use its name and identifier to switch between the airport and any colocated NDB or VOR/DME. **Copy link** and **Add to route** use the selected facility.

Airport cards have four tabs. **Info** lists field data, runways and remarks. **Weather** uses an imported save. **Nearby** lists reporting points and published minimum sector altitudes. Under **Plates**, select a chart number or title to open its viewer. Only airports with published procedures have plates.

## Sharing links

These paths follow [https://riscfuture.github.io/bleakrock-charts/](https://riscfuture.github.io/bleakrock-charts/). They always open the current atlas edition. Use a [tagged release](https://github.com/RISCfuture/bleakrock-charts/releases) to refer to a particular edition.

| Destination | Path |
|---|---|
| Default map or VFR sectional | `/` or `/vfr/` |
| IFR low enroute | `/ifr/` |
| Airport | `/airport/mtn/` |
| VOR or VOR/DME | `/vor/mtn/` |
| NDB | `/ndb/mtn/` |
| Facility or plate on the IFR chart | `/airport/mtn/?chart=ifr` or `/plate/23-1/?chart=ifr` |
| Plate viewer | `/plate/23-1/` or `/plate/20-9a/` |
| One-page PDF | `/plate/23-1.pdf` |
| Full chart PDFs | `/vfr.pdf`, `/ifr.pdf`, `/terminal.pdf` |
| Map center and zoom | `/ifr/?x=-50110&z=-50960&zoom=4.5` |
| VFR reporting point | `/vp/vptcr/` or `/vp/vplnf/?chart=ifr` |
| Intersection | `/fix/tavri/` (add `?chart=ifr` for the enroute sheet) |
| Map point | `/point/?x=-10000&z=20000` (simulator metres) |
| Flight plan on any address | `?route=APT:MTN+V11+VOR:BS+V15+APT:ESL` |
| Flight plan with the FPL panel open | `?route=…&fpl=route`, `&fpl=navlog`, `&fpl=flight` or `&fpl=profile` |
| Flight settings included in a copied link | `?route=…&fpl=flight&flight=…` |

**Copy link** in a popup or plate viewer copies a short address that reopens that selection. Airport and radio links accept names as well as identifiers, including `/vor/Morton/` and `/vor/MTN/`. The address bar uses lowercase identifiers and plate numbers. VFR is the default. Browser Back and Forward revisit selections. Old query links such as `?chart=ifr&airport=MTN&plate=23-1`, gallery shortcuts and numbered PDFs still work.

**Copy map view** above the zoom buttons captures simulator X (east) and Z (north) in metres and the current zoom. It opens the map without a popup. Panning and zooming leave the address short. If the browser blocks copying, select the URL in the dialog to copy it manually.

The site builder generates static HTML, Open Graph and Twitter Card metadata, 1200 × 630 previews and PDF links from the reviewed index and PDF bookmarks. A destination shares one preview across layer and viewport variations. Set `--repository OWNER/REPOSITORY` for a fork's public GitHub Pages URLs. GitHub Pages serves the searchable `404.html` for unknown addresses. With Python’s local server, open `404.html` directly to preview it.

## Plan a flight

Select **FPL** in the upper right to open the flight plan. The **Route** tab takes the route as text. Press Enter, select Update route or leave the field to normalize it. The atlas capitalizes the route, gives shared identifiers their type and removes anything it does not recognize. A note lists each removal. **Navlog** lists every fix with the leg between each pair of fixes on its own row. Each leg row shows the airway or Direct, the grid course, the leg distance over the running total, and the minimum altitude. That is the MEA on airways or the highest OROCA crossed when flown direct. A fix shows any MCA or MTA that the airway register publishes for that transition. Drag a fix's handle, or focus it and use the arrow keys, to reorder the route. Use its × to remove it. A pair of fixes that is no longer consecutive is flown direct. The total distance appears below the log. Courses are tracks relative to grid north. With a save loaded, wind affects groundspeed and elapsed time.

Separate route elements with spaces. Fixes with no airway between them are flown direct, so the route never needs `DCT`.

| Element | Example | Notes |
|---|---|---|
| Airport, VOR or NDB | `APT:MTN`, `VOR:MTN`, `NDB:MTN` | Every Bleakrock airport shares its identifier with its NDB and sometimes a VOR. A bare `MTN` or `MORTON` is read as the airport at either end of the route and otherwise as the station type of the adjoining airway (VOR first when direct). The normalized route always shows the type. |
| VFR reporting point | `VPTCR`, `VPLNF` | Search by name or code. Use the airport identifier for an airport checkpoint, such as `APT:CW`. |
| Intersection | `TAVRI` | The four named airway fixes. |
| Airway | `BS V13 OKN` | Expands to every fix on the airway between its neighbours. Two consecutive airways join at their shared fix. A turn the airway register marks N/E stays in the route with a warning. |
| Grid position | `N2.41W11.07` | Kilometres north or south and east or west of the simulator origin, as printed on the plates. |
| VOR radial and distance | `OKN163027` | The FAA fix-radial-distance form: OKN R-163 at 27 NM. |

Reporting points appear as magenta flags on the sectional. Select a flag or its label to see bearings and distances from the airports it serves. Airport cards list their assigned checkpoints. A route can use these points on either chart. Try [Morton to Littleneck Fishery via Three Corners and Boyce](https://riscfuture.github.io/bleakrock-charts/vfr/?route=APT:MTN+VPTCR+APT:BC+VPLNF&fpl=navlog).

Reporting point, airport, VOR and NDB cards have **Add to route**, which appends that facility. Select an intersection symbol on the chart for its defining radials and distances, and any MCA or MTA published there. Select open chart to see its grid position and the nearest VORs and NDBs, then add that point to the route. While a card is open, the first click elsewhere closes it. The route is drawn as a translucent magenta line on both charts. Hover near a leg and drag the dot that appears to insert a fix on that leg. When you release it, the card for that spot opens with **Insert in route**. Closing the card without inserting puts the route back. The route travels with the address, so **Copy link** in the FPL panel shares it.

The feature index carries the airway legs, intersections, unavailable turns, directional MCA and MTA limits, and OROCA cells the planner uses. The enroute generator writes the OROCA figures to `Bleakrock-airspace.json` with the routes, and `tools/map_features.py` copies them into `features.json`.

### Flight performance

Open **FPL → Flight** to choose an aircraft, cruise altitude in feet MSL, cruise power and total takeoff weight. The **•••** button opens equipment choices. **Reset to stock** resets the equipment in the dialog. Select **Apply** to use it. Flight settings are remembered on this device when browser storage is available.

The Steed STOL starts at 5,000 ft, Normal cruise and 640 lb. Enter the loaded weight from Deadstick’s cargo screen, including installed equipment. Switching to kilograms follows the game’s display conversion (816 lb is about 370 kg). The model uses this weight throughout the flight. The game offers five active propeller upgrades and seven wheel choices. The constant-speed propeller appears disabled in this build.

| Cruise profile | Target RPM | Stock TAS at 5,000 ft and 640 lb | Target fuel flow at that setting |
|---|---:|---:|---:|
| Economy | 2,000 | 84 kt | 19.0 L/h |
| Normal | 2,300 | 97 kt | 26.1 L/h |
| Power | 2,550 | 108 kt | 36.1 L/h |

Select **?** beside Cruise power to compare RPM and fuel flow targets at the current altitude, weight, weather and equipment configuration. The model assumes a clean healthy aircraft and mixture simulation enabled. The Steed climbs at 62 kt and full throttle, and descends at 75 kt with power adjusted for 500 ft/min.

Use **Route** to edit the route. In **Navlog**, each leg shows the wind-corrected heading (**HDG**) in bold above the planned course (**CRS**). **Wind** gives the direction the wind blows from and its speed in knots. For example, `270°/10 kt` means 10 kt from the west. All three directions use grid north. With calm winds, heading equals course. **GS** is the leg distance divided by elapsed flying time, in knots.

Distance, elapsed time and fuel have running totals under the leg values or after a slash on narrow screens. Trip totals appear below the navlog. Times use minutes and seconds, adding hours for durations of an hour or longer. Elapsed time measures flying time. **Game time** advances six times as fast. Fuel flow is litres per game hour, so ten elapsed minutes at 26 L/h consume 26 L.

Only the first and last waypoints determine climb and descent. Airport endpoints use field elevation. All other endpoints use cruise altitude. Intermediate airports are overflights. If climb and descent overlap, Flight shows the highest reachable altitude. Lower the altitude or extend the route to get estimates. The chart’s MEA, OROCA and crossing restrictions remain independent references.

Fuel totals turn red when predicted burn exceeds usable tank capacity (156.4 L for the Steed). This comparison uses full usable tanks and the unrounded estimate. Intermediate airports are overflights and do not reset the cumulative burn.

These are modeled simulator estimates pending flight-test calibration. They exclude taxi, takeoff roll, reserves, loading limits and runway performance.

### Live aircraft preview

The optional [Bleakrock Connect mod](../connect/README.md) streams aircraft position from Deadstick on the same Windows PC. For a local build use port `8962` in the server command below and open the site through `http://127.0.0.1:8962`. Select the **Telemetry** gauge next to **Layers**, then **Download & install** for the ZIP and setup instructions. After installation launch Deadstick through Steam and select **Connect** in the atlas. Check the origin in the game and press **F8** within 45 seconds. Loading a flight supplies the aircraft even while the pilot is on foot.

The blue marker points along the aircraft's heading on either chart. Use the target button to center it. The bottom strip shows ground speed, ground track, heading, geometric altitude above sea level, vertical speed and the closest airport with distance. Angles use grid north. Track is blank below 1 kt. Hiding the strip keeps the marker. The unplug button disconnects. Missing or stale samples clear the marker. The connection can resume on refresh and stays out of shared links. Weather still uses the separate save import.

### Layers and ruler

**Layers** sits between the chart selector and Find. Select a background under **Shading**, then add precipitation, airport labels or runway centerlines. Expand **Legend** for the color scale. Its time is the saved game time. Zoom in to separate nearby airport labels. **Reset** clears the map layers and keeps the imported save and Profile settings.

- **Visibility** and **Relative humidity** follow the game's land regions. The current demo saves often report 0% humidity everywhere. The atlas displays the saved curve value directly. Visibility labels distinguish the 10 km cap from values rounded up to 10 km.
- **Precipitation** uses green, amber and red for light, moderate and heavy regional intensity. Patterns distinguish drizzle, rain, snow and thunder. Saves contain no calibrated radar reflectivity or storm cell positions. Missing values and areas outside the regional coverage are uncolored. Weather overlays require generated weather because scripted missions can transition between presets during play.
- **Airports** displays one of visibility, present weather, price per litre at unlocked pumps or the listed landing fee. Select a label for details. Dry stations have no present-weather symbol. Prices use the imported career's upgrades and lockdowns. The listed landing fee includes unlocked facilities. The game exempts certain landings, including same-field returns and training.
- **FPL → Profile** has separate visibility and precipitation checkboxes below the graph. Vertical shading shows regional visibility along the route centerline. A strip along the top shows precipitation intensity without inferring cloud heights. Move the profile cursor to read conditions. All samples use the save time.
- **Terrain hazards** compares the surveyed 64 m grid with the cruise altitude set in **FPL → Flight**. Red marks terrain at or above that altitude, yellow marks ground within the selected margin below. Hatching marks unsurveyed cells. This layer excludes structures and uses a single reference altitude throughout. The profile keeps its separate climb and descent strike calculation.
- **Centerlines** extends every runway 5 NM from both thresholds. Short barbs mark each nautical mile. Zoom in to separate runway numbers at the ends of the lines.

The ruler button beside Find measures horizontal nautical miles and grid bearing from A to B. Select two points on the map, then drag either end to adjust. With keyboard focus on the map, pan with the arrow keys and press Enter to place each point at the center. Clear starts another measurement. Escape exits. The ruler leaves the flight plan unchanged.

### Import weather from a Deadstick save

1. In Deadstick, **get a fresh weather briefing before making a manual career save**. Do this again after sleeping. One briefing updates all 33 stations. It records the issue and expiry times for each airport.
2. In the atlas, open **Layers**, **Weather** on an airport card or **Flight** in the planner, then select **Upload .dsg**. Until you import weather, the planner assumes ISA and calm winds.
3. Choose or drop the new career save. Check its filename and game time, then select **Apply weather**. The import updates the planner and every airport. Canceling keeps the previous weather.

You can still import regional weather if the briefing is missing or expired. The airport card shows a warning in place of the briefing times. A fresh briefing lets you compare the atlas with the in-game report. It cannot correct wind drift.

On Windows, use **Copy path** in the dialog, then **Choose a .dsg file**. Paste the path into the file picker's address bar, press Enter and open your Steam account subfolder. Supported browsers remember this folder for later imports.

```text
%USERPROFILE%\AppData\LocalLow\Mythwright\Deadstick - Bush Pilot Simulator\Saves
```

The file is read entirely in the browser. The atlas keeps derived weather and airport prices in the open page only. Refreshing the page or choosing **Remove** clears both and restores ISA. Use **Replace .dsg** after saving again in the game. If a file is incomplete, such as the initial new-game autosave, the current weather stays in effect. Shared links omit the save, weather and prices.

After import, **Flight** shows just the saved game time. The planner uses that time for the whole flight. The cruise estimates on **Flight** use conditions at the route midpoint, or at the saved player position before a route is entered.

### Airport weather

The airport card shows a snapshot at the saved game time. It stays fixed until you import another save. The atlas displays individual fields and does not generate METARs or TAFs.

- **Briefing age and expiry** use each station's saved timestamps. Deadstick records the issue time at the start of the hour and sets expiry 12 game hours later. A missing or expired briefing still permits estimates from the regional simulation.
- **Temperature and dew point** use the airport region's curves at save time. The raw briefing in game build 27120041 samples those curves at midnight, so the two displays can differ. QNH is fixed at 1013 hPa in this build.
- **Visibility** uses the game's aerosol conversion and reporting intervals. The game codes both its 10 km cap and distances rounded up from 9.5 km as `9999`. The card shows **10 km or more** at the cap and **≈10 km** for the rounded range.
- **Precipitation** uses intensity and the regional temperature at save time. The raw briefing can show a different precipitation type when temperatures cross freezing after midnight. **Thunderstorms** shows **Yes** when precipitation and the lightning flag coincide, **Possible** when the flag is set without known precipitation, and **No** when it is off. A thunderstorm report does not guarantee visible lightning. A dash means a value is unavailable.
- **Wind** gives the estimated direction from which the wind blows in grid degrees and its speed in knots. For winds that round to at least 1 kt, **Info → Runways** shows components along each surveyed runway end. Arrows point where the air moves relative to a pilot facing down that runway. ↓ HW means headwind, ↑ TW means tailwind and ← XW means crosswind from the right. Components that round to zero are omitted.

The save lacks the moving cloud texture, local cloud base, recent gust samples and wind shear locations. The card omits cloud layers, ceiling, flight category, gusts and shear.

### Winds and temperature in the planner

The planner samples wind along the route at intervals of at most 1 NM. **Navlog** averages each leg’s wind vectors by time spent in each sample and uses the resulting wind and average groundspeed to calculate a representative heading. Local corrections can vary along the leg. Time and fuel use each sample’s groundspeed, including during climb and descent.

**Check the wind in Deadstick before choosing a runway, especially after sleeping.** The game moves the centers of its weather regions while you play. The save omits their current positions, so the atlas uses their initial locations. Differences can reverse a runway's estimated headwind and tailwind. They also affect navlog headings, time and fuel.

The importer evaluates the saved regional temperature curves and blends regional wind speeds using Deadstick's 40 km influence radius. It estimates direction from the game's temperature gradients at 10 km and 1.5 km. During the intro, it uses scripted targets and estimates transitions over the first ten game minutes of an active mission when the save includes its start time. Reloading or postponing a job can change which target is active. The planner omits gusts, mountain drafts and changes after the save.

The simulator's temperature decreases by 3 °C per 1,000 ft. The planner uses the closest equivalent density within the aircraft table and adjusts fuel flow for the engine's separate intake calculation. Temperatures outside the table's density range have less accurate performance estimates.

### Terrain profile

Open **FPL → Profile** once the route contains two distinct positions. Try [Beggs to Sparks via V17](https://riscfuture.github.io/bleakrock-charts/ifr/?route=APT:BS+V17+APT:SPK&fpl=profile). Read from left to right in nautical miles and feet MSL. The magenta line follows the Navlog’s wind-adjusted climb, cruise and descent. White circles mark changes of phase. Move the pointer across the graph or use the arrow keys to compare flight altitude with the terrain and locate that point on the map. When the selected flight is infeasible, the graph keeps the terrain and shows the reason the flight path is unavailable.

Black dotted lines on the map bound a **0.5 NM wide corridor**, 0.25 NM either side of the track. The graph shows the highest ground across that width, using the sectional's elevation colors. A red X marks the first intersection of each encounter on both the graph and the route. A hill beside the centerline can trigger a warning. Gaps shorter than one terrain cell are treated as part of the same encounter. Switching tabs or closing FPL removes these map overlays.

Airport endpoints meet the runway at field elevation. The planner suppresses a shallow encounter only if it stays entirely within 0.5 NM of the departure or arrival airport, the aircraft stays within 250 ft of field elevation, and the terrain never rises more than 250 ft above the path. A deeper or longer encounter retains its original crossing. This filter does not apply to intermediate airports or non-airport endpoints.

The demo provides detailed height data in 36 of its 64 terrain tiles. Hatched areas in the north and east use relief estimated from the game map. Actual heights there can differ by thousands of feet. Gray gaps have no data. This simulator preview checks terrain only. It excludes buildings, towers, trees and any extra clearance margin.

To regenerate the grid from a matching survey, run `python tools/profile_terrain.py PATH_TO_CACHE` with the project installed. The cache must contain `data.json` with the registered regional maxima, `terrain.npz` and `island.png`. The generator reduces native ground peaks into 64 m cells. Outside that survey it estimates elevations from map colors calibrated against known ground, limits the result using regional maxima and anchors the estimates at known fields. The browser samples perpendicular sections at intervals of at most 32 m and checks the unrounded flight and terrain segments. Pages serves the versioned, compressed grid on first use of Profile.

### Share a flight

**Copy link** on **Flight** or **Profile** includes the route and aircraft settings, including defaults, and opens the corresponding tab. **Copy link** on **Route** and **Navlog** shares only the route. The receiver’s local settings apply to route-only links. Weather saves remain local.

Opening a Flight link imports the settings into that browser history entry, preserving them through refresh and Back/Forward. The address bar keeps only the ordinary route and active tab parameters alongside the map location. Use the Flight copy button to reshare the settings. Importing alone leaves the recipient’s saved preferences unchanged.

The optional `flight` query value is unpadded URL-safe Base64 of UTF-8 JSON. Schema v1 stores `v`, `aircraft`, `equipment`, `altitude` (ft), `power`, `weight` (cargo-screen lb) and `unit` (display unit). An invalid or unsupported value preserves the route and shows a warning.

### Regenerate aircraft performance

The [aircraft definitions](../src/bleakrock_charts/performance/definitions.py) control the supported build, speeds, power presets and grids. With the Python project installed and the corresponding game available, run these commands from the repository root.

```sh
python -m bleakrock_charts.performance.generate
python -m pytest -q tests/test_performance.py
node --test tests/flight.test.cjs
```

Use `--game` for a custom game path or `--output` to generate into a separate directory. The generator checks the Steam build and the managed assembly digest before reading the engine samples. Recheck the sample locations and equations when the build changes. It follows the active aircraft’s upgrade slots, reads propeller and airfoil curves and combines wheel drag and wing modifications. No game assets or saves are needed to build or serve Pages.

The [catalog](../site/map/performance/catalog.json) describes each aircraft, equipment controls, available profiles, sample axes and configuration-to-table mapping. Add an aircraft definition and register it in `AIRCRAFT`. An aircraft with a different game component layout or engine model will need its corresponding extraction or physics adapter. Browser controls use catalog metadata. A configuration key joins option values in catalog order, using 0 or 1 for switches. Identical configurations share a content-hashed table.

Each table holds phase columns for TAS, RPM, throttle and mixture percentages, L/game hour and vertical ft/min. Columns are constants, altitude-only arrays or altitude-major grids with weight varying fastest. The solver balances engine and propeller torque, approximates wing lift and drag, and solves for cruise speed, climb excess power or descent throttle. Incidence and tail drag are approximations. It omits full trim dynamics, prop wash and transient changes.

Samples include 0–18,000 ft in 1,000 ft steps plus mixture transitions and 17,500 ft, and 500–816 cargo-screen lb in 20 lb steps plus the upper endpoint. For each cruise RPM the generator solves for level speed, then finds the throttle required to sustain that RPM and calculates fuel flow. It checks interpolation at every cell center against a separate direct solve. Commit the catalog and referenced JSON files together. The site versions the catalog by digest and downloads the selected table on demand. The browser interpolates across altitude and weight and integrates climb and descent in slices no larger than 100 ft. It apportions slices to legs before rounding any totals.

## Build a local copy

You can build the map from an existing chart edition without installing the game. Unzip the pilot pack. Point `--charts` at the directory containing its three PDFs. Use Python 3.12 for the same environment as Pages.

```sh
python -m pip install --only-binary=:all: -r tools/requirements-maps.txt
python tools/build_site.py --charts path/to/unpacked-pack --output _site
python -m http.server 8000 --directory _site --bind 127.0.0.1
```

Open [the local map](http://127.0.0.1:8000/). The build verifies the three PDF hashes, rasterizes both complete map faces into zoomable WebP tiles, and extracts the individual terminal pages as PDFs and WebP images. The browser requests tiles for the visible area. Maps, metadata, plates and Leaflet are served from the same site. To preview a fork, pass `--repository OWNER/REPOSITORY` when building.

Pages tests the built site in Chrome before deployment. Pull requests run the same check against a fixture site built from synthetic PDFs and the committed feature index (`python -m pytest tests/test_tools_check_map_ui.py`). To run the browser checks locally, install the pinned driver with `python -m pip install --only-binary=:all: --require-hashes -r tools/requirements-ui.txt` and run `python tools/check_map_ui.py --url http://127.0.0.1:8000/ --browser-channel chrome`. For Microsoft Edge, use `--browser-channel msedge`. The check clicks chart symbols and printed radio labels on both layers, switches plates and opens a single-page PDF.

## Update the facilities for a new chart edition

The small file [features.json](../site/map/features.json) registers each facility against the chart frame and associates its plates with terminal-book page numbers. The release tag, effective date, Steam build and source PDF hashes travel with it. Regenerate it after changing the surveyed facilities, chart framing or terminal pagination.

1. Generate the enroute and terminal products in the same output directory with the same `--edition` and `--effective` values. Retain the extraction cache and the chart generator’s machine-readable outputs. Both JSON outputs record the edition, and the feature index takes its effective date from them; preview output is refused.
2. With the generator installed in the development environment, run the following commands against that edition. `--data` points to the extracted `data.json`. `--charts` points to the full generator output, including its procedure and airspace registers.

   ```sh
   python tools/map_features.py --data path/to/cache/data.json --charts charts --edition v1.0.0
   python tools/build_site.py --check-pack charts --edition v1.0.0 --game-build 27120041
   python tools/build_site.py --charts charts --output _site
   ```

3. Inspect airport and radio hit targets on both layers and open the new or revised plates. Commit the feature index with the edition. Pages generates the tiles and individual plates during deployment.

For the browser interface, edit [the map frontend](../site/map/). For tile density, image encoding and plate export, edit [the asset builder](../tools/map_assets.py).

## Deploy

Set the repository's **Settings → Pages → Build and deployment → Source** to **GitHub Actions**. Pushing site changes to `main` rebuilds the viewer against the published edition named in the feature index. When a new index reaches `main` before its release is public, the previous deployment stays live. A successful **Publish pilot charts** workflow triggers Pages again after the downloads become public. You can also run **Publish interactive chart map** manually.

### Refresh cached tiles

Every Pages build gives both chart layers a new directory under `map-tiles/`, even for a rebuild of the same edition. To force a refresh, run **Actions → Publish interactive chart map → Run workflow** on `main`, or run `gh workflow run pages.yml --ref main`. No chart release is needed.

The atlas revalidates `map-assets.json` and the feature index on load. The browser can reuse tiles within a deployment. Old cached files expire normally, and the new map requests different URLs. If an open tab encounters a missing tile after a rebuild, it checks for a replacement layer. When the chart edition changes, reload the atlas to pick up the matching map and navigation data.
