"""Publish the map's click targets from the same chart inputs and finished PDFs."""

import argparse
import hashlib
import json
import math
import re
from collections import defaultdict
from pathlib import Path

DEFAULT_OUTPUT = Path(__file__).resolve().parents[1] / "site/map/features.json"
SHEETS = ("Bleakrock-VFR-Sectional.pdf", "Bleakrock-IFR-Enroute.pdf")
BOOK = "Bleakrock-Terminal-Charts.pdf"
FT_PER_M = 1 / 0.3048


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def sha256(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def chart_map(data, airspace):
    from shapely.geometry import shape
    from shapely.ops import unary_union

    from bleakrock_charts.cartography.sheets import Map, chart_bounds

    shelves = unary_union([shape(t["geometry"]) for t in airspace["terminal_areas"]])
    enroute = shape(airspace["enroute_area"]["geometry"])
    return Map(chart_bounds(data, ([], [], shelves, enroute)), 250000)


def plate_index(procedures, document, register):
    """Use registered chart titles and resolve their actual PDF bookmark pages."""
    airports = {a["ident"]: a for a in procedures["airports"]}
    titles = {}
    for ident, airport in airports.items():
        expected = {
            # Second sheet title as printed on 10-9 and in its 10-9A band.
            idx: "Take-off & obstacle departure notes" if i else "Airport diagram"
            for i, idx in enumerate(airport["diagram_indices"])
        }
        expected.update(
            (p["index"], p["title"])
            for p in airport["approaches"] + airport["departures"]
            if p.get("index")
        )
        # The printed register also lists graphic DPs by computer code and plate ID.
        row = next(
            (
                r
                for r in register.splitlines()
                if r.startswith(f"| {airport['name']} ({ident}) |")
            ),
            "",
        )
        if set(re.findall(r"\b\d+-\d+[A-Z]?\b", row)) != set(expected) or (
            f"(p. {airport['page']})" not in row
        ):
            raise ValueError(
                f"Terminal register disagrees with the catalog for {ident}"
            )
        titles[ident] = expected

    result = defaultdict(list)
    ident = None
    for depth, label, page in document.get_toc():
        if depth == 1:
            ident = label.rsplit(" ", 1)[-1]
            if ident in airports and (
                label.split() != [*airports[ident]["name"].split(), ident]
                or page != airports[ident]["page"]
            ):
                raise ValueError(f"Incorrect airport bookmark for {label}")
        elif depth == 2:
            index, title = label.split(" ", 1)
            if titles.get(ident, {}).pop(index, None) != title:
                raise ValueError(f"Unexpected terminal bookmark {label} under {ident}")
            result[ident].append({"index": index, "title": title, "page": page})
    pages = sorted(p["page"] for plates in result.values() for p in plates)
    if pages != list(range(2, len(document) + 1)) or any(titles.values()):
        raise ValueError(
            "Each terminal plate must resolve to its own non-index PDF page"
        )
    return result


def runways(site, registered_ends):
    result = []
    for r in site["runways"]:
        # Runway.GetRunwayHeadings rounds the angle to degrees, then truncates tens.
        # The Unity object's name can be unrelated to its displayed runway numbers.
        heading = (round(r["heading"]) // 10) % 36
        ends = sorted((heading or 36, (heading + 18) % 36 or 36))
        # Use the surveyed course in the direction of the first displayed end.
        offset = 0 if ends[0] == (heading or 36) else 180
        result.append(
            {
                "ends": "/".join(f"{n:02}" for n in ends),
                "course_deg": round((r["heading"] + offset) % 360, 3),
                "length_ft": round(r["length_m"] * FT_PER_M),
                **(
                    {"center_m": [r["x"], r["z"]], "length_m": r["length_m"]}
                    if "x" in r and "z" in r
                    else {}
                ),
                "width_ft": round(r["width_m"] * FT_PER_M),
                "surface": r["surface"],
            }
        )
    ends = sorted(end for r in result for end in r["ends"].split("/"))
    if ends != sorted(registered_ends):
        raise ValueError(f"Runway ends disagree with the register at {site['name']}")
    return sorted(result, key=lambda r: r["ends"])


def economy(site, build):
    """World2 AirportParams and the order of Airport.UpgradableFacilities."""
    if str(build) != "27120041":
        return {}
    # Airport.Awake chooses northern prices for regions above REGION_THREE.
    north = site["region"] in {"Flint", "The Barrens", "Shalehead"}
    fee, price = {
        "Major": (50, 5.25 if north else 3.25),
        "Minor": (25, 5.75 if north else 4.75),
        "Strip": (10, 6 if north else 5),
    }[site["kind"]]
    nine = {"Ball", "Tinman", "Earl", "Patel", "Rickman", "Sparks", "Halsall", "Jones"}
    lockdown = {"Eastell", "Oakden", "Sparks", "Morton", "Tinman", "Rickman"}
    return {
        "economy": {
            "landing": fee,
            "litre": price if site["fuel_upgrade"] else None,
            "slots": 9 if site["name"] in nine else 8,
            "lockdown": site["name"] in lockdown,
        }
    }


def feature_groups(data, airspace, plates, register, projection):
    from bleakrock_charts.data.catalog import airport_remarks
    from bleakrock_charts.game.radios import apply_receiver_data

    apply_receiver_data(data)
    stations = {s["ident"]: s for s in airspace["vor_stations"]}
    ends = defaultdict(list)
    for name, end in re.findall(r"^\| ([^|]+?) \| (\d\d) \|", register, re.MULTILINE):
        ends[name].append(end)

    groups = {}

    def at(x, z):
        # The cache rounds the airport reference to centimetres but retains the
        # full radio transform. Normalize both to that precision for colocation.
        point = round(x, 2), round(z, 2)
        if point not in groups:
            px, py = projection.point(*point)
            groups[point] = {
                "id": None,
                "x": round((px - projection.left) / projection.width, 10),
                "y": round((projection.top - py) / projection.height, 10),
                "airport": None,
                "navaids": [],
            }
        return groups[point]

    for site in sorted(data["airports"], key=lambda s: s["name"]):
        name, ident = site["name"], site["ident"]
        if site["runways"]:
            group = at(site["x"], site["z"])
            if group["airport"] is not None:
                raise ValueError(f"Ambiguous airport position at {name}")
            group["id"] = ident.lower()
            group["airport"] = {
                "name": name,
                "ident": ident,
                "elevation_ft": round(site["elevation_m"] * FT_PER_M),
                "runways": runways(site, ends[name]),
                "unicom": site["unicom_mhz"],
                "fuel": site["fuel_stock"],
                "lighting": site["runway_lighting"],
                **economy(site, data.get("build")),
                "remarks": airport_remarks(name),
                "plates": plates.get(ident, []),
            }
        for key in ("ndb", "vor"):
            frequency = site.get(key)
            if not frequency:
                continue
            kind = "NDB"
            if key == "vor":
                kind = site["charted_vor_kind"]
                published = stations.pop(ident)
                if (published["mhz"], published["chart_type"]) != (frequency, kind):
                    raise ValueError(
                        f"VOR data differs from airspace publication at {name}"
                    )
            group = at(site[key + "_x"], site[key + "_z"])
            group["id"] = group["id"] or f"{ident.lower()}-{key}"
            group["navaids"].append(
                {"name": name, "ident": ident, "type": kind, "frequency": frequency}
            )
    idents = [g["airport"]["ident"] for g in groups.values() if g["airport"]]
    if stations or set(plates) - set(idents):
        raise ValueError("Published facilities are missing from the extraction")
    if len({g["id"] for g in groups.values()}) != len(groups):
        raise ValueError("Duplicate feature group ID")
    return list(groups.values())


def navigation(airspace, groups, projection):
    """Airways, their intersections, unavailable turns and OROCA cells for the
    atlas flight planner, in the same normalized frame as the facilities."""

    def uv(x, z):
        px, py = projection.point(x, z)
        return (
            round((px - projection.left) / projection.width, 10),
            round((projection.top - py) / projection.height, 10),
        )

    idents = {
        f["name"]: f["ident"]
        for g in groups
        for f in [g["airport"], *g["navaids"]]
        if f
    }
    airways, fixes, turns, limits = {}, {}, [], []
    for leg in airspace["routes"]:
        route = airways.setdefault(
            leg["id"],
            {
                "id": leg["id"],
                "title": leg["route_title"],
                "family": leg["family"],
                "fixes": [leg["from_ident"]],
                "legs": [],
            },
        )
        if route["fixes"][-1] != leg["from_ident"]:
            raise ValueError(f"Airway {leg['id']} legs are not contiguous")
        route["fixes"].append(leg["to_ident"])
        route["legs"].append({"mea_ft": leg["mea_ft"], "moca_ft": leg["moca_ft"]})
        for fix in leg.get("fixes", []):
            u, v = uv(fix["x"], fix["z"])
            idents[fix["name"]] = fix["ident"]
            fixes[fix["ident"]] = {
                "name": fix["name"],
                "ident": fix["ident"],
                "x": u,
                "y": v,
                "radials": [
                    {
                        "ident": m["ident"],
                        "radial": m["radial"],
                        "nm": round(m["nm"], 1),
                    }
                    for m in fix["makeups"]
                ],
            }

    # A turn onto another airway can name a fix defined much later in the
    # register (e.g. V12 references TAVRI on V13). Resolve after indexing.
    for leg in airspace["routes"]:
        crossings = leg.get("mca_evaluations") or [{}] * len(leg.get("turns", []))
        for turn, crossing in zip(leg.get("turns", []), crossings, strict=True):
            row = {
                "at": idents[turn["at"]],
                "from": idents[turn["from"]],
                "via": turn["from_route"],
                "to": idents[turn["to"]],
                "onto": turn["to_route"],
            }
            if not turn["available_below_18000"]:
                turns.append(row)
            elif crossing.get("mca_ft") or turn.get("mta_ft"):
                # The register's directional MCA and MTA for this transition.
                limits.append(
                    row
                    | {"mca_ft": crossing.get("mca_ft"), "mta_ft": turn.get("mta_ft")}
                )
    oroca = []
    for cell in airspace.get("oroca", []):
        west, south, east, north = cell["bounds_m"]
        u0, v1 = uv(west, south)
        u1, v0 = uv(east, north)
        oroca.append({"bounds": [u0, v0, u1, v1], "ft": cell["ft"]})
    return {
        "fixes": list(fixes.values()),
        "airways": list(airways.values()),
        "unavailable_turns": sorted(turns, key=lambda t: (t["at"], t["from"], t["to"])),
        "crossing_limits": sorted(limits, key=lambda t: (t["at"], t["from"], t["to"])),
        "oroca": sorted(oroca, key=lambda o: (o["bounds"][1], o["bounds"][0])),
    }


def reporting_points(airspace, bounds):
    """Convert the generator's reviewed positions and printed hits to atlas coordinates."""
    west, south, east, north = bounds
    result = []
    for p in airspace.get("reporting_points", []):
        if len(p.get("hits", [])) != 3:
            raise ValueError(f"Missing printed checkpoint artwork for {p['ident']}")
        result.append(
            {
                "ident": p["ident"],
                "name": p["name"],
                "kind": p["kind"],
                "x": round((p["x"] - west) / (east - west), 10),
                "y": round((north - p["z"]) / (north - south), 10),
                "hits": p["hits"],
                "airports": [
                    {key: a[key] for key in ("ident", "bearing", "nm")}
                    for a in p["airports"]
                ],
            }
        )
    return result


def add_radio_hits(page, frame, groups, layer):
    """Locate the radio label's actual printed name, frequency and callsign."""
    import pymupdf

    from bleakrock_charts.cartography.aviation_symbols import channel_text
    from bleakrock_charts.frequencies import mhz

    spans = defaultdict(set)
    flags = pymupdf.TEXTFLAGS_DICT & ~pymupdf.TEXT_PRESERVE_IMAGES
    for block in page.get_text("dict", clip=frame, flags=flags)["blocks"]:
        for line in block["lines"]:
            for span in line["spans"]:
                # Sectional text halos repeat some strings at the same position.
                spans[" ".join(span["text"].split())].add(tuple(span["bbox"]))

    def boxes(label):
        return [pymupdf.Rect(r) for r in spans[label]]

    def center_x(rect):
        return (rect.x0 + rect.x1) / 2

    def only(matches, station):
        if len(matches) != 1:
            raise ValueError(
                f"Expected one printed {station} label on {layer}, found {len(matches)}"
            )
        return matches[0]

    def store_hit(aid, rect):
        aid.setdefault("hits", {})[layer] = [
            round((rect.x0 - frame.x0) / frame.width, 10),
            round((rect.y0 - frame.y0) / frame.height, 10),
            round((rect.x1 - frame.x0) / frame.width, 10),
            round((rect.y1 - frame.y0) / frame.height, 10),
        ]

    for group in groups:
        radios = group["navaids"]
        if not radios:
            continue
        # EnroutePlate and _NavLabel use a common name/ident for paired
        # stations. The shared title selects VHF; the separate LF value selects NDB.
        primary = next((r for r in radios if r["type"] != "NDB"), radios[0])
        lf = next((r for r in radios if r is not primary), None)
        value, ident = primary["frequency"], primary["ident"]
        number = str(int(value)) if primary["type"] == "NDB" else mhz(value)
        channel = channel_text(value) if primary["type"] == "VOR/DME" else ""
        token = number
        if layer == "ifr":
            token = " ".join(filter(None, [number, ident, channel.removeprefix("Ch ")]))
        # A chart includes other numbers (altitudes, courses and UNICOM).
        # Match the station's printed name immediately above its tuning row.
        # Ede's name and ident coincide, so verify their vertical order as well.
        title, tuning = only(
            [
                (name, freq)
                for name in boxes(primary["name"].upper())
                for freq in boxes(token)
                if 4 < freq.y0 - name.y0 < 12
                and abs(center_x(name) - center_x(freq)) < 45
            ],
            ident,
        )
        main = title | tuning
        if layer == "vfr":
            # The sectional prints channel (when present) and ID after the frequency.
            previous = tuning
            for field in filter(None, [channel, ident]):
                previous = only(
                    [
                        rect
                        for rect in boxes(field)
                        if abs(rect.y1 - previous.y1) < 1
                        and 0 <= rect.x0 - previous.x1 < 5
                    ],
                    ident,
                )
                main |= previous
        if lf:
            lf_boxes = boxes(str(int(lf["frequency"])))
            if layer == "vfr":
                other = only(
                    [
                        rect
                        for rect in lf_boxes
                        if abs(rect.y1 - tuning.y1) < 1 and 0 <= tuning.x0 - rect.x1 < 5
                    ],
                    ident,
                )
            else:
                other = only(
                    [
                        rect
                        for rect in lf_boxes
                        if abs(center_x(rect) - center_x(title)) < 1
                        and 4 < rect.y0 - tuning.y0 < 12
                    ],
                    ident,
                )
                # PDF font boxes extend above/below the capital letters. Split
                # their shared whitespace between the two measured tuning rows.
                if main.y1 > other.y0:
                    main.y1 = other.y0 = (main.y1 + other.y0) / 2
            if not (main & other).is_empty:
                raise ValueError(f"Overlapping radio labels at {ident} on {layer}")
            store_hit(lf, other)
        store_hit(primary, main)


def sheet_frame(path, projection, groups, layer):
    import pymupdf

    with pymupdf.open(path) as document:
        if len(document) != 1:
            raise ValueError(f"Expected a single map sheet in {path.name}")
        page = document[0]
        # The full-size terrain image is the map frame. Later images may be
        # small local underprints around field symbols on the sectional.
        frame = max((pymupdf.Rect(i["bbox"]) for i in page.get_image_info()), key=abs)
        expected = (
            projection.left,
            page.rect.height - projection.top,
            projection.right,
            page.rect.height - projection.bottom,
        )
        if max(abs(a - b) for a, b in zip(frame, expected)) > 0.002:
            raise ValueError(
                f"Published map frame differs from projection in {path.name}"
            )

        # Filled vector paths include the field symbols on both sheets. Match
        # their ink centres to PDF precision, independently of label placement.
        centers = []
        for typ, (x0, y0, x1, y1) in page.get_bboxlog():
            if typ == "fill-path" and x1 - x0 > 1 and y1 - y0 > 1:
                centers.append(((x0 + x1) / 2, (y0 + y1) / 2))
        for group in groups:
            x, y = group["x"], group["y"]
            point = frame.x0 + x * frame.width, frame.y0 + y * frame.height
            if not (0 <= x <= 1 and 0 <= y <= 1) or not any(
                math.dist(point, center) < 0.02 for center in centers
            ):
                raise ValueError(f"No printed symbol at {group['id']} on {path.name}")
        add_radio_hits(page, frame, groups, layer)
        return list(frame)


def source_edition(edition, build, airspace, procedures):
    """Require both generator runs to print this release; return its effective date."""
    printed = [source.get("edition") for source in (airspace, procedures)]
    if (
        printed[0] != printed[1]
        or not printed[0]
        or printed[0]["revision"] != edition[1:]
        or str(printed[0]["build"]) != build
        or not printed[0]["effective"]
    ):
        raise ValueError(
            "The enroute and terminal outputs must print one chart edition "
            f"{edition} for build {build}. Generate both with --edition {edition} "
            "--effective YYYY-MM-DD"
        )
    return printed[0]["effective"]


def generate(data_path, charts, edition):
    import pymupdf

    if not re.fullmatch(r"v\d+\.\d+\.\d+", edition):
        raise ValueError("Use a chart edition tag such as v1.0.0")
    data = read_json(data_path)
    airspace = read_json(charts / "Bleakrock-airspace.json")
    procedures = read_json(charts / "Bleakrock-terminal-procedures.json")
    register = (charts / "Bleakrock-terminal-register.md").read_text(encoding="utf-8")
    build = data["build"]
    if not re.fullmatch(r"\d+", build) or (
        {build, airspace["game_build"], procedures["build"]} != {build}
        or f"Deadstick game build {build}." not in register
    ):
        raise ValueError("Source game build mismatch")
    effective = source_edition(edition, build, airspace, procedures)
    with pymupdf.open(charts / BOOK) as document:
        plates = plate_index(procedures, document, register)
    projection = chart_map(data, airspace)
    groups = feature_groups(data, airspace, plates, register, projection)
    airports = {g["airport"]["ident"]: g["airport"] for g in groups if g["airport"]}
    for entry in procedures["airports"]:
        references = []
        for procedure in entry["approaches"] + entry["departures"]:
            msa = procedure.get("reference_msa")
            if not msa:
                continue
            reference = {
                "facility": msa["facility"],
                "radius_nm": msa["radius_nm"],
                "sectors": [
                    {k: sector[k] for k in ("start_deg", "end_deg", "altitude_ft")}
                    for sector in msa["sectors"]
                ],
            }
            if reference not in references:
                references.append(reference)
        if references:
            airports[entry["ident"]]["reference_msas"] = references
    vfr, ifr = [
        sheet_frame(charts / name, projection, groups, layer)
        for name, layer in zip(SHEETS, ("vfr", "ifr"), strict=True)
    ]
    if vfr != ifr:
        raise ValueError("VFR and IFR chart frames differ")
    return {
        "edition": edition,
        "effective": effective,
        "game_build": build,
        "pdfs": {name: sha256(charts / name) for name in (*SHEETS, BOOK)},
        "frame": vfr,
        "world_bounds_m": list(projection.bounds),
        "groups": groups,
        "reporting_points": reporting_points(airspace, projection.bounds),
        **navigation(airspace, groups, projection),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--data", type=Path, required=True, help="Extracted cache data.json"
    )
    parser.add_argument(
        "--charts",
        type=Path,
        required=True,
        help="Final chart generator output directory",
    )
    parser.add_argument(
        "--edition", required=True, help="Pilot release tag (vX.Y.Z), e.g. v1.0.0"
    )
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument(
        "--check", action="store_true", help="Compare with the existing feature file"
    )
    args = parser.parse_args()
    try:
        features = generate(args.data, args.charts, args.edition)
        if args.check:
            if read_json(args.output) != features:
                raise ValueError(f"{args.output} differs from the chart inputs")
        else:
            args.output.parent.mkdir(parents=True, exist_ok=True)
            args.output.write_text(
                json.dumps(features, indent=2) + "\n", encoding="utf-8", newline="\n"
            )
        print(f"Verified {len(features['groups'])} map positions for {args.edition}")
    except (KeyError, OSError, ValueError) as exc:
        parser.exit(1, f"{exc}\n")


if __name__ == "__main__":
    main()
