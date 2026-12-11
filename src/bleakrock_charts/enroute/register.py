"""Write the pilot-readable companion to the simulated low-enroute sheet."""

from collections import Counter, defaultdict
from heapq import heappop, heappush
from itertools import groupby, permutations


def victor_itineraries(legs):
    """Shortest usable published Victor itinerary between each pair of game VORs."""
    links = defaultdict(list)
    turns = set()
    stations = {}
    airports = set()
    for leg in legs:
        if leg["family"] != "VOR":
            continue
        airports.update(
            s["name"] for s in (leg["a"], leg["b"]) if not s.get("intersection")
        )
        a, b = leg["a"]["name"], leg["b"]["name"]
        stations[a], stations[b] = leg["a"]["ident"], leg["b"]["ident"]
        links[a].append((b, leg["name"], leg["nm"]))
        links[b].append((a, leg["name"], leg["nm"]))
        for move in leg["turns"]:
            if move["available_below_18000"]:
                key = (
                    move["from"],
                    move["from_route"],
                    move["at"],
                    move["to_route"],
                    move["to"],
                )
                turns.add(key)
    for start, end in permutations(sorted(airports), 2):
        queue = [(0.0, (start,), ())]
        while queue:
            nm, path, routes = heappop(queue)
            at = path[-1]
            if at == end:
                itinerary = stations[start] + "".join(
                    f" · {route} · {stations[site]}"
                    for route, site in zip(routes, path[1:], strict=True)
                )
                yield start, end, itinerary, nm
                break
            for dest, route, length in links[at]:
                if dest in path:
                    continue
                if routes and (path[-2], routes[-1], at, route, dest) not in turns:
                    continue
                heappush(queue, (nm + length, (*path, dest), (*routes, route)))


def write_register(path, legs, build):
    def value(alt):
        return f"{alt:,}" if alt is not None else "N/E"

    rows = [
        "# Bleakrock airway register",
        "",
        f"Deadstick build {build} · Fictional low enroute chart · Distances in NM and altitudes in feet MSL.",
        "",
        "Every published airway has a modeled MEA below 18,000 ft MSL on each leg and an assessed through-turn in each direction. When changing airways, check the incoming and outgoing stations in the directional table. An unavailable transfer requires a different routing. Each MEA is also at least 500 ft (300 ft at a thousand-foot MEA) above the 1,200 ft AGL airway floor across the full 4 NM airway width. The assessment column notes any MEA raised for that floor.",
        "",
        "Victor routes use VORs. Amber, Blue, Green and Red routes use NDBs. Boxed mileage spans successive facilities. The segment rows also give the plain mileage to intermediate fixes. Route totals use the unrounded segment lengths. Courses below run from the first listed station to the second and are clockwise from game-grid north.",
        "",
    ]
    if not legs:
        rows += [
            "## Airway coverage",
            "",
            "The available terrain and radio data establish no complete low airway. Regenerate from the installed game if this cache predates native terrain-maximum extraction.",
        ]
        path.write_text("\n".join(rows) + "\n", encoding="utf-8")
        return
    detours = list(victor_itineraries(legs))
    if detours:
        rows += [
            "## Victor itineraries",
            "",
            "Shortest charted Victor itineraries between the game VORs. Identifiers match the simulator. The mileage uses the full unrounded path and each change of airway uses an available directional turn.",
            "",
            "| From | To | Station and airway sequence | NM |",
            "| --- | --- | --- | ---: |",
        ]
        rows += [
            f"| {a} | {b} | {itinerary} | {int(nm + 0.5)} |"
            for a, b, itinerary, nm in detours
        ]
        rows.append("")
    for name, group in groupby(legs, key=lambda leg: leg["name"]):
        items = list(group)
        first = items[0]
        rows += [
            f"## {name} · {first['route_title']} · {int(first['route_total_nm'] + 0.5)} NM",
            "",
            " → ".join(
                (s["name"] if s.get("intersection") else f"{s['name']} ({s['ident']})")
                for s in [first["a"], *(leg["b"] for leg in items)]
            ),
            "",
            "| From | To | NM | Course | MEA | MOCA | Assessment |",
            "| --- | --- | ---: | ---: | ---: | ---: | --- |",
        ]
        for leg in items:
            status = leg["status"]
            detail = (
                leg["radio_status"]
                if leg["mea_ft"] is not None
                else status.removeprefix("NE: ")
            )
            if leg["mea_ft"] is not None and leg.get("mea_basis"):
                detail += "; " + leg["mea_basis"]
            course = round(leg["course"]) % 360 or 360
            rows.append(
                f"| {leg['a']['name']} | {leg['b']['name']} | {leg['mileage_nm']} | "
                f"{course:03d}° | {value(leg['mea_ft'])} | {value(leg['moca_ft'])} | {detail} |"
            )
        fixes = {
            s["name"]: s
            for leg in items
            for s in (leg["a"], leg["b"])
            if s.get("intersection")
        }
        if fixes:
            rows.extend(
                [
                    "",
                    "| Fix | Defining radials | Nominal distance from facility |",
                    "| --- | --- | --- |",
                ]
            )
            for name, fix in fixes.items():
                refs = fix["makeups"]
                radial = " / ".join(
                    f"{ref['ident']} R-{ref['radial']:03d}" for ref in refs
                )
                ranges = " / ".join(
                    f"{ref['ident']} {ref['nm']:.1f} NM" for ref in refs
                )
                rows.append(f"| {name} | {radial} | {ranges} |")
            rows.extend(
                [
                    "",
                    "Route distances are horizontal. The in-game DME displays slant range. Both defining radials are receivable at the adjoining minima.",
                ]
            )
        rows.append("")
    rows += [
        "## Directional crossing and turn limits",
        "",
        "MCA is the minimum crossing altitude at the fix for that transition. MTA is a minimum turning altitude for that direction, published wherever the turn assessment needs more than the outbound MEA. A descent toward a lower outbound MEA may begin at the fix, so the higher inbound MEA never substitutes for an MTA. A dash under MCA means the inbound MEA covers the crossing. A dash under MTA means the outbound MEA covers the turn. The same figure is never given as both an MCA and an MTA. N/E marks an unavailable transition. On a dogleg the MEA includes reception of both radials throughout the changeover-fix displacement area. The chart prints each MCA in the FAA form of route, altitude and grid direction of flight (V15 8700NE), giving the highest value below for that route and direction, and each MTA as inbound route and direction to outbound route and direction (V11 S to V15 NE 9600).",
        "",
    ]
    movements = []
    for leg in legs:
        for turn, crossing in zip(leg["turns"], leg["mca_evaluations"], strict=True):
            movements.append((turn, crossing))
    for fix, group in groupby(
        sorted(movements, key=lambda p: (p[0]["at"], p[0]["from"], p[0]["to"])),
        key=lambda p: p[0]["at"],
    ):
        rows += [
            f"### {fix}",
            "",
            "| Arriving from | Via | Departing to | Via | Turn | MCA | MTA | Assessment |",
            "| --- | --- | --- | --- | ---: | ---: | ---: | --- |",
        ]
        for turn, crossing in group:
            status = turn["status"]
            ne = status.startswith("NE")

            def restriction(num):
                return value(num) if num is not None or ne else "—"

            detail = (
                "Unavailable — " + status.removeprefix("NE: ")
                if ne
                else "Turn available"
            )
            rows.append(
                f"| {turn['from']} | {turn['from_route']} | {turn['to']} | {turn['to_route']} | "
                f"{turn['turn_deg']:.0f}° | {restriction(crossing['mca_ft'])} | {restriction(turn['mta_ft'])} | {detail} |"
            )
        rows.append("")
    counts = Counter(turn["status"].split(":")[0] for turn, _ in movements)
    rows += [
        "## Coverage",
        "",
        f"{sum(leg['mea_ft'] is not None for leg in legs)} of {len(legs)} fix-to-fix segments have a modeled MEA. "
        f"{len(movements) - counts['NE']} of {len(movements)} directional fix transitions are available below 18,000 ft. "
        "The calculations use the game’s terrain and radio model, a mountainous-terrain clearance model, and an assumed obstacle allowance. The calculation notes ship in the chart-tool package.",
    ]
    path.write_text("\n".join(rows) + "\n", encoding="utf-8")
