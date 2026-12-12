"""Generate Bleakrock VFR and IFR planning sheets from a local Deadstick installation."""

import csv
import json
import tempfile
from importlib.resources import files
from pathlib import Path

import numpy as np
from PIL import Image
from shapely.geometry import GeometryCollection

from bleakrock_charts.cartography.sheets import render_chart
from bleakrock_charts.edition import ChartEdition
from bleakrock_charts.enroute.network import design_airspace, design_features
from bleakrock_charts.enroute.register import write_register
from bleakrock_charts.game.installation import load_or_extract
from bleakrock_charts.game.paths import find_game


def stamp_register(path, edition):
    """Add the chart edition below the register's heading."""
    heading, rest = path.read_text(encoding="utf-8").split("\n", 1)
    path.write_text(f"{heading}\n\n{edition.register_text()}\n{rest}", encoding="utf-8")


def run(args):
    cache = args.from_cache
    if cache is None:
        game = (args.game or find_game()).resolve()
        cache = load_or_extract(
            game, args.cache, args.terrain_step, getattr(args, "build", None)
        )
    print(f"Chart data: {cache}", flush=True)
    data = json.loads((cache / "data.json").read_text(encoding="utf-8"))
    from bleakrock_charts.game.radios import apply_receiver_data

    apply_receiver_data(data)
    # The renderers print this revision, effective date and build in each margin.
    edition = data["edition"] = ChartEdition.from_args(args, data["build"])
    print(f"Chart edition: {edition.line()}", flush=True)
    if not args.source_only and args.chart in ("both", "ifr"):
        local = args.out / "Bleakrock-terminal-procedures.json"
        catalog = args.terminal_procedures or (
            local
            if local.is_file()
            else files("bleakrock_charts.data").joinpath("published-approaches.json")
        )
        if catalog.is_file():
            records = json.loads(catalog.read_text(encoding="utf-8"))
            if str(records["build"]) != str(data["build"]):
                raise ValueError(
                    "The terminal catalog and game builds differ. Generate terminal charts for this build first."
                )
            names = {
                row["name"] for row in records["airports"] if row.get("approaches")
            }
            for site in data["airports"]:
                site["published_approach"] = site["name"] in names
        elif args.terminal_procedures:
            raise ValueError(f"Missing terminal procedure register: {catalog}")
    with np.load(cache / "terrain.npz", allow_pickle=False) as npz:
        elev = npz["elevation"]
        native_peaks = "max_elevation" in npz
        # Native closed-cell maxima give sectional spot heights and MEFs.
        maxima = npz["max_elevation"] if native_peaks else None
        route_heights = maxima if native_peaks and not args.source_only else elev
    with Image.open(cache / "island.png") as im:
        basemap = im.convert("RGB")
    if args.source_only:
        design = ([], [], GeometryCollection(), GeometryCollection())
    else:
        if args.chart in ("vfr", "both"):
            from bleakrock_charts.reporting import resolve

            data["checkpoints"] = resolve(data, maxima)
        design = design_airspace(
            data["airports"], route_heights, data, native_peaks=native_peaks
        )
    del route_heights
    out = args.out.resolve()
    out.mkdir(parents=True, exist_ok=True)
    stem = "Bleakrock-" if not args.source_only else "Bleakrock-native-"
    kinds = ["vfr", "ifr"] if args.chart == "both" else [args.chart]
    with tempfile.TemporaryDirectory(prefix=".chart-build-", dir=out) as tmp:
        tmp = Path(tmp)
        published = {}
        for kind in kinds:
            file = tmp / (
                stem + ("VFR-Sectional" if kind == "vfr" else "IFR-Enroute") + ".pdf"
            )
            print(f"Drawing {file.name} ...", flush=True)
            toponyms = render_chart(
                kind,
                data,
                elev,
                basemap,
                file,
                design,
                not args.source_only,
                args.dpi,
                maxima=maxima,
                published=published,
            )
            if kind == "vfr":
                with (tmp / (stem + "geographic-names.csv")).open(
                    "w", encoding="utf-8-sig", newline=""
                ) as handle:
                    writer = csv.DictWriter(
                        handle,
                        fieldnames=[
                            "name",
                            "kind",
                            "source",
                            "x",
                            "z",
                            "angle",
                            "reference",
                        ],
                    )
                    writer.writeheader()
                    writer.writerows(toponyms)
        if not args.source_only:
            register = tmp / "Bleakrock-airway-register.md"
            write_register(register, design[0], data["build"])
            stamp_register(register, edition)
            features = design_features(design[0], design[1], design[3])
            features["game_build"] = data["build"]
            # The atlas navlog reports the highest OROCA along direct legs.
            features["oroca"] = published.get("oroca", [])
            # Obstacle tops on a 0.5 NM grid for per-leg 14 CFR 91.177 altitudes.
            features["obstacle_grid"] = published.get("obstacle_grid")
            if "checkpoints" in data:
                features["reporting_points"] = data["checkpoints"]
            features["edition"] = edition.as_json()
            features["vor_stations"] = [
                dict(
                    name=s["name"],
                    ident=s["ident"],
                    mhz=s["vor"],
                    scene_type=s.get("vor_kind"),
                    chart_type=s["charted_vor_kind"],
                    dme=s["dme_available"],
                )
                for s in data["airports"]
                if s.get("vor")
            ]
            (tmp / "Bleakrock-airspace.json").write_text(
                json.dumps(features, indent=2), encoding="utf-8"
            )
        for p in list(tmp.iterdir()):
            p.replace(out / p.name)
            print(out / p.name, flush=True)
