# Interactive chart map

The [Bleakrock map](https://riscfuture.github.io/bleakrock-charts/) displays the VFR sectional and IFR low enroute sheet in the same game-grid coordinate system. Pan or zoom, then switch charts to compare the same location. Select a plotted airfield to read its runway data and choose an airport diagram, approach or departure. At a shared symbol you can also select the NDB or VOR/DME to see its identifier and tuning frequency. Only airports with published procedures offer plates.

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
