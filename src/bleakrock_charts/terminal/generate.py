"""Generate the Deadstick airport diagrams, approach plates, departures and runway register."""

import json
import tempfile
import warnings
from pathlib import Path

from bleakrock_charts.edition import ChartEdition
from bleakrock_charts.game.installation import load_or_extract
from bleakrock_charts.game.paths import find_game
from bleakrock_charts.game.radios import apply_receiver_data
from bleakrock_charts.terminal.approach import design_approaches
from bleakrock_charts.terminal.departure import design_departures
from bleakrock_charts.terminal.fix_names import assign_fix_names
from bleakrock_charts.terminal.plates.book import build_book
from bleakrock_charts.terminal.terrain import TerminalTerrain


def read(path):
    return json.loads(Path(path).read_text(encoding="utf-8-sig"))


def airways(data, cache):
    import numpy as np

    from bleakrock_charts.enroute.network import design_airspace, design_features

    with np.load(cache / "terrain.npz", allow_pickle=False) as dem:
        lines, areas, _, enroute = design_airspace(
            data["airports"], dem["max_elevation"], data, native_peaks=True
        )
    return design_features(lines, areas, enroute)


def decision_register(path, catalog, approaches, departures, data):
    report = [
        "# Bleakrock terminal procedure register",
        "",
        data["edition"].register_text(),
        "",
        f"Deadstick game build {data['build']}. Only airports with a published approach receive charts. Each surveyed runway end appears below. Pages refer to the terminal chart book.",
        "",
        "All paved airports were selected for procedure design. Gravel fields qualified through operating facilities, the regional airport classification plus permanent hangars, or a permanent hangar and fuel installation together. A scenery fuel tank does not establish that fuel service is enabled. Only procedures with a supported route were published.",
        "",
        "The procedures use Category A aircraft and simulator grid courses. Altitudes are feet MSL. A visual climb requires the published ceiling, visibility and radius. Airports without an assessed instrument departure have no implied diverse departure. An alternate with an instrument procedure requires local weather and an altimeter setting under the simulated operating assumptions.",
        "",
        "| Airport | Airport charts (first PDF page) | Qualification | Approach plates | Departures |",
        "|---|---|---|---|---|",
    ]

    def titles(items):
        return ", ".join(f"{p['index']} {p['title']}" for p in items) or "—"

    for e in catalog:
        aa = e["a"]
        diagrams = (
            ", ".join(e["diagram_indices"]) + f" (p. {e['page']})" if e["page"] else "—"
        )
        dd = ", ".join(
            "RWY "
            + p["runway"]
            + " "
            + (
                p.get("computer_code")
                or ("visual climb" if p["kind"] == "vcoa" else "textual ODP")
            )
            + (f" ({p['index']})" if p["format"] == "graphic" else "")
            for p in e["deps"]
        )
        report.append(
            f"| {aa['name']} ({aa['ident']}) | {diagrams} | {e['why'] or 'Below gravel-field facility threshold'} | {titles(e['apps'])} | {dd or '—'} |"
        )
    report += [
        "",
        "## Minimum safe altitudes",
        "",
        "The plates show local 12.5 NM emergency sectors with 2 NM buffers. The 25 NM reference sectors use 4 NM buffers. Both include 1,000 ft of vertical clearance. Bearings run clockwise on the simulator compass.",
        "",
        "| Facility | Radius (NM) | Sector from facility | Boundary courses to facility | MSA (ft MSL) |",
        "|---|---:|---|---|---:|",
    ]
    seen = set()
    for entry in catalog:
        for procedure in entry["apps"] + entry["graphics"]:
            for msa in (procedure["msa"], procedure["reference_msa"]):
                if (
                    not msa
                    or (msa["facility"], msa["family"], msa["radius_nm"]) in seen
                ):
                    continue
                seen.add((msa["facility"], msa["family"], msa["radius_nm"]))
                for s in msa["sectors"]:
                    start, end = s["start_deg"], s["end_deg"]
                    outbound = (
                        "All bearings"
                        if end - start == 360
                        else f"{start or 360:03d}°–{end or 360:03d}°"
                    )
                    inbound = (
                        "—"
                        if end - start == 360
                        else f"{(start + 180) % 360 or 360:03d}°–{(end + 180) % 360 or 360:03d}°"
                    )
                    report.append(
                        f"| {msa['facility']} {msa['family']} | {msa['radius_nm']:g} | {outbound} | {inbound} | {s['altitude_ft']:,} |"
                    )
    report += [
        "",
        "## Runway-end decisions",
        "",
        "Circling procedures appear in the airport summary. They do not authorize a straight-in landing to an individually screened runway.",
        "",
        "| Airport | RWY | Straight-in approach | Departure |",
        "|---|---|---|---|",
    ]
    for e in catalog:
        n = e["a"]["name"]
        for end in sorted(e["g"]["ends"], key=lambda f: f["ident"]):
            r = end["ident"]
            if not e["why"]:
                app = dep = "Below facility threshold"
            else:
                pp = [
                    p for p in e["apps"] if p.get("runway") == r and not p["circling"]
                ]
                s = [
                    s
                    for s in approaches["screening"]
                    if s["airport"] == n and s["runway"] == r
                ]
                if pp:
                    app = titles(pp)
                else:
                    outcomes = {}
                    for row in s:
                        for k, count in row.get("outcomes", {}).items():
                            if k.lower() not in ("supported", "accepted", "ok"):
                                outcomes[k] = outcomes.get(k, 0) + count

                    def reason_rank(item):
                        # When a candidate reached landing assessment, its final
                        # rejection is more informative than failed early variants.
                        reason, count = item
                        landing = any(
                            k in reason
                            for k in (
                                "visual area",
                                "visibility exceeds",
                                "visual circuit",
                                "runway in sight",
                                "runway visibility",
                                "visual join",
                            )
                        )
                        return landing, count

                    ranked = sorted(outcomes.items(), key=reason_rank, reverse=True)
                    main = [reason for reason, _ in ranked[:2]]
                    app = "No straight-in published" + (
                        ". Candidate limits include " + ", ".join(main) if main else ""
                    )
                records = [p for p in e["deps"] if r in p["runways"]]
                dep = ", ".join(
                    (
                        "Visual climb"
                        if p["kind"] == "vcoa"
                        else p["format"].capitalize() + " ODP"
                    )
                    + " to "
                    + p["join"]["ident"]
                    + " / "
                    + p["join"]["airway"]
                    for p in records
                )
                if not e["apps"]:
                    dep = "No terminal publication at this airport"
                elif not dep:
                    screen = next(
                        (
                            row
                            for row in departures["runways"]
                            if row["airport"] == n and row["runway"] == r
                        ),
                        {},
                    )
                    dep = screen.get("reason", "No assessed route to an airway")
            report.append(f"| {n} | {r} | {app} | {dep} |")
    path.write_text("\n".join(report) + "\n", encoding="utf-8")


def envelope_verification(ground):
    """The survey stores ``"terrain_envelope": None`` when no envelope was found."""
    envelope = ground.get("terrain_envelope")
    return envelope.get("verification") if isinstance(envelope, dict) else None


def check_ground_build(data, ground):
    """Require the ground survey to come from the extracted game build."""
    build = data["build"]
    surveyed = ground.get("build")
    if surveyed is None:
        warnings.warn(
            f"Ground survey records no game build; assuming it matches build {build}.",
            stacklevel=2,
        )
    elif str(surveyed) != str(build):
        raise ValueError(
            f"Ground survey is from game build {surveyed}, but the extraction is build {build}."
        )


def publish(out, data, ground, terrain, approaches, departures):
    out.mkdir(parents=True, exist_ok=True)
    assign_fix_names(approaches["procedures"])
    with tempfile.TemporaryDirectory(dir=out, prefix=".terminal-") as temp:
        stage = Path(temp)
        catalog = build_book(
            stage / "Bleakrock-Terminal-Charts.pdf",
            data,
            ground,
            terrain,
            approaches,
            departures,
        )
        decision_register(
            stage / "Bleakrock-terminal-register.md",
            catalog,
            approaches,
            departures,
            data,
        )
        published = [
            {
                "name": e["a"]["name"],
                "ident": e["a"]["ident"],
                "page": e["page"],
                "chart_series": e["chart_series"],
                "diagram_indices": e["diagram_indices"],
                "qualification": e["why"],
                "approaches": e["apps"],
                "departures": e["deps"],
            }
            for e in catalog
            if e["apps"]
        ]
        charted_departures = {}
        for airport in published:
            for procedure in airport["departures"]:
                for runway in procedure["runways"]:
                    charted_departures.setdefault((airport["name"], runway), []).append(
                        procedure["id"]
                    )
        payload = {
            "build": data["build"],
            "edition": data["edition"].as_json(),
            "coordinates": "Simulator x east, z north in metres. Elevations are MSL feet.",
            "approach_method": approaches.get("criteria"),
            "departure_method": departures.get("method"),
            "terrain_envelope_verification": envelope_verification(ground),
            "obstacle_survey": ground["obstacle_method"],
            "airports": published,
            "approach_screening": approaches["screening"],
            "departure_screening": [
                {
                    **record,
                    "published_ids": charted_departures.get(
                        (record["airport"], record["runway"]), []
                    ),
                }
                for record in departures["runways"]
            ],
        }
        (stage / "Bleakrock-terminal-procedures.json").write_text(
            json.dumps(payload, indent=1, allow_nan=False), encoding="utf-8"
        )
        for f in stage.iterdir():
            f.replace(out / f.name)
            print(out / f.name, flush=True)


def run(args):
    game = args.game
    if game is None and (args.from_cache is None or args.ground is None):
        game = find_game()
    cache = args.from_cache or load_or_extract(
        game, args.cache, 4, getattr(args, "build", None)
    )
    data = read(cache / "data.json")
    apply_receiver_data(data)
    # The plates print this revision, effective date and build on every page.
    data["edition"] = ChartEdition.from_args(args, data["build"])
    print(f"Chart edition: {data['edition'].line()}", flush=True)
    print("Reading airport geometry and obstacle survey ...", flush=True)
    if args.ground:
        ground = read(args.ground)
    else:
        from bleakrock_charts.game.ground import extract_ground

        ground = extract_ground(game, getattr(args, "build", None))
    check_ground_build(data, ground)
    terrain = TerminalTerrain(cache, data, ground)
    air = read(args.airspace) if args.airspace else airways(data, cache)
    if air.get("game_build", data["build"]) != data["build"]:
        raise ValueError("Enroute and terminal game builds differ")
    fields = {n: g["ends"] for n, g in ground["airports"].items()}
    print("Checking approach, missed, holding and feeder areas ...", flush=True)
    apps = design_approaches(data, terrain, fields, air)
    print("Checking runway departures and airway entries ...", flush=True)
    deps = design_departures(data, terrain, fields, air)
    publish(args.out.resolve(), data, ground, terrain, apps, deps)
