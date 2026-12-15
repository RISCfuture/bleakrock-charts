# <img src="src/bleakrock_charts/data/app-icon.svg" width="42" height="42" align="absmiddle" alt=""> Bleakrock charts for Deadstick

Plan a flight across Bleakrock with a VFR sectional, a low-altitude IFR enroute chart and a bookmarked terminal book. The charts use the terrain, runways and radio facilities in *Deadstick – Bush Pilot Simulator Demo*. The airways, Class E areas and instrument procedures were designed for the simulator.

**[Download the latest pilot chart pack](https://github.com/RISCfuture/bleakrock-charts/releases/latest/download/Bleakrock-Pilot-Chart-Pack.zip)** · [Open the interactive chart map](https://riscfuture.github.io/bleakrock-charts/) · [Browse editions](https://github.com/RISCfuture/bleakrock-charts/releases)

Switch between VFR and IFR at the same position on the map. Select any of the 33 airports to see runway information and available plates. Fourteen airports also have operational remarks. Select a radio aid for its tuning information. Use **FPL** to enter a route over airways, navaids, intersections and chart points, read its navlog with grid courses, distances and MEA or OROCA, and see it drawn on the chart. See [Plan a flight](docs/site.md#plan-a-flight) for the route syntax.

Select **FPL → Flight** to configure the Steed STOL, choose a cruise profile and estimate airborne time and fuel. Open **Profile** to compare the flight path with terrain across a 0.5 NM corridor and see possible terrain strikes on the map. The [flight planning guide](docs/site.md#flight-performance) explains the game clock, terrain coverage, assumptions and sharing controls.

Use **Layers** to explore winds, clouds, precipitation, terrain and airport services. [Bleakrock Connect](connect/README.md) adds the aircraft, a configurable instrument strip, live weather and position on terminal plates. For an iPad, open **F7** in Deadstick and follow the [tablet instructions](connect/README.md#connect-an-ipad-or-a-second-computer). A local career save supplies a subset when disconnected. See the [atlas guide](docs/site.md#layers-and-ruler) for coverage and limits.

The sectional marks 19 visual reporting points with magenta flags. Select [Three Corners](https://riscfuture.github.io/bleakrock-charts/vp/vptcr/) to see its bearing and distance from Morton and Boyce, or [open an example flight plan](https://riscfuture.github.io/bleakrock-charts/vfr/?route=APT:MTN+VPTCR+APT:BC+VPLNF&fpl=navlog). The [pilot guide](pilot/README.md#vfr-reporting-points) lists every assignment.

Use **Copy link** to share an airport, navaid, reporting point or plate, or **Copy map view** to share the current center and zoom. Try [Morton](https://riscfuture.github.io/bleakrock-charts/airport/mtn/), its [VOR/DME on IFR](https://riscfuture.github.io/bleakrock-charts/vor/mtn/?chart=ifr) or [plate 23-1](https://riscfuture.github.io/bleakrock-charts/plate/23-1/). See the [link guide](docs/site.md#sharing-links) for direct PDFs and other addresses.

The ZIP includes all three PDFs, a pilot guide and the airway and runway decision registers. The current edition covers game build **27120041**. The 15-page terminal book has six daylight Category A circling approaches across Oakden, Morton, Beggs and Jones. The pilot guide in the ZIP links directly to each chart and register.

## Generate the charts

Use Python 3.11 or later and a local Deadstick installation. From a checkout, install the tool into a virtual environment.

```sh
python -m venv .venv
```

Activate it with `.\.venv\Scripts\Activate.ps1` in PowerShell or `source .venv/bin/activate` in bash. Install and run the generator in that environment.

```sh
python -m pip install -e .
bleakrock-charts terminal --out charts --edition v1.6.1 --effective 2026-12-15
bleakrock-charts enroute --out charts --dpi 200 --edition v1.6.1 --effective 2026-12-15
```

Windows Steam library discovery includes secondary drives. Supply `--game "path/to/Deadstick"` to either command for a custom location. The first run builds a local extraction cache and needs several GB of memory and temporary storage. Running terminal first lets the IFR sheet use the published approach list for its airport colors. Every sheet and plate prints its edition line (revision, effective date and game build). `--edition` takes the release tag and `--effective` the UTC date the release will be published. Omit both for a draft marked `PREVIEW  NOT FOR RELEASE`. Use `bleakrock-charts survey --help` to save a reusable ground survey and `--help` on either generator for cache and rendering options.

## Maintain the charts

| Location | What belongs there |
|---|---|
| [Chart definitions](src/bleakrock_charts/data/) | Authored routes, terminal settings and the build-specific published approach list. See the [input guide](docs/design/generator-inputs.md) for field definitions and examples. |
| [Generator](src/bleakrock_charts/) | Game extraction and survey, terrain and radio evaluation, chart design and PDF drawing. |
| [Design notes](docs/design/) | Data provenance, airspace and TERPS assumptions, real chart references and rendering conventions. |
| [Pilot guide source](pilot/README.md) | The introduction and flying notes included in each downloaded pack. Its relative chart links target the assembled edition. |
| [Release guide](docs/releases.md) | Assemble an edition from locally generated charts, validate the pilot files and publish a tagged GitHub Release. |
| [Interactive map](docs/site.md) | Update the facility index and build the chart tiles, plate viewer and GitHub Pages site. |

Install the development dependencies to run the same lint and tests as CI.

```sh
python -m pip install -e ".[dev]"
python -m pip install -r tools/requirements-release.txt
python -m ruff check .
python -m ruff format --check .
python -m pytest -q
python -m build
```

The hosted checks use fixtures and the packaged definitions. A maintainer generates the full edition from a local game install, reviews the PDFs and stages the ZIP for release. The release tag identifies the chart edition, and the release notes identify the compatible Steam build.

After a refactor, compare the new output with a previously unpacked edition using `python tools/compare_charts.py path/to/previous-pack charts`. This checks every PDF page, the index links and both registers while allowing PDF creation timestamps to differ. A changed edition line is masked and reported separately.
