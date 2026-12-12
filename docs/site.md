# Interactive chart map

The [Bleakrock map](https://riscfuture.github.io/bleakrock-charts/) displays the VFR sectional and IFR low enroute sheet in the same game-grid coordinate system. Pan or zoom, then switch charts to compare the same location. Select a plotted airfield to read its runway data and choose an airport diagram, approach or departure. At a shared symbol you can also select the NDB or VOR/DME to see its identifier and tuning frequency. Only airports with published procedures offer plates.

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
| Flight plan with the FPL panel open | `?route=…&fpl=route` or `&fpl=navlog` |

**Copy link** in a popup or plate viewer copies a short address that reopens that selection. Airport and radio links accept names as well as identifiers, including `/vor/Morton/` and `/vor/MTN/`. The address bar uses lowercase identifiers and plate numbers. VFR is the default. Browser Back and Forward revisit selections. Old query links such as `?chart=ifr&airport=MTN&plate=23-1`, gallery shortcuts and numbered PDFs still work.

**Copy map view** above the zoom buttons captures simulator X (east) and Z (north) in metres and the current zoom. It opens the map without a popup. Panning and zooming leave the address short. If the browser blocks copying, select the URL in the dialog to copy it manually.

The site builder generates static HTML, Open Graph and Twitter Card metadata, 1200 × 630 previews and PDF links from the reviewed index and PDF bookmarks. A destination shares one preview across layer and viewport variations. Set `--repository OWNER/REPOSITORY` for a fork's public GitHub Pages URLs. GitHub Pages serves the searchable `404.html` for unknown addresses. With Python’s local server, open `404.html` directly to preview it.

## Plan a flight

Select **FPL** in the upper right to open the flight plan. The **Route** tab takes the route as text. Press Enter, select Update route or leave the field to normalize it. The atlas capitalizes the route, gives shared identifiers their type and removes anything it does not recognize. A note lists each removal. **Navlog** lists every fix with the leg between each pair of fixes on its own row. Each leg row shows the airway or Direct, the grid course, the leg distance over the running total, and the minimum altitude. That is the MEA on airways. A leg flown direct shows a 91.177 altitude instead: 2,000 ft above the highest terrain or obstruction within 4 NM of the course, rounded up to 100 ft, as 14 CFR 91.177(a)(2) requires in mountainous areas. If the feature index has no obstacle grid, a direct leg shows the highest OROCA it crosses. A fix shows any MCA or MTA that the airway register publishes for that transition. Drag a fix's handle, or focus it and use the arrow keys, to reorder the route. Use its × to remove it. A pair of fixes that is no longer consecutive is flown direct. The total distance appears below the log. Courses use grid north and assume no wind.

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

The feature index carries the airway legs, intersections, unavailable turns, directional MCA and MTA limits, OROCA cells and obstacle grid the planner uses. The enroute generator writes the OROCA figures and the obstacle grid to `Bleakrock-airspace.json` with the routes, and `tools/map_features.py` copies them into `features.json`. The obstacle grid divides the chart into 0.5 NM squares from its south-west corner, rows from the south. Each square holds one byte, base64 encoded: the highest obstacle top in hundreds of feet, rounded up, where terrain counts with the same 300 ft allowance as the OROCA and a built obstruction counts at its top. 0 marks open water and 255 marks unmeasured terrain, which leaves a leg near it without a figure.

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
