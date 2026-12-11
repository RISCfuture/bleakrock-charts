"""Fictional conventional airways and terminal airspace, in the game's metre grid."""

import itertools
import math
from collections import defaultdict

from shapely.geometry import LineString, Point, mapping
from shapely.ops import unary_union

from bleakrock_charts.data.catalog import AIRWAYS
from bleakrock_charts.enroute.assessment import (
    LOW_CEILING,
    AssessmentGrid,
    airway_alignments,
    airway_area,
    airway_floors,
    assess_movements,
    corridor_terrain,
    evaluate_routes,
    raise_for_airway_floor,
)
from bleakrock_charts.enroute.vor_profile import dogleg_segments, radio_fix

__all__ = [
    "FT",
    "NM",
    "corridor_terrain",
    "course",
    "design_airspace",
    "design_features",
    "distance",
    "evaluate_routes",
    "runway_ends",
    "xy",
]

NM = 1852.0
FT = 3.280839895013123


def xy(site):
    return site["x"], site["z"]


def distance(a, b):
    return math.dist(xy(a), xy(b))


def course(a, b):
    return math.degrees(math.atan2(b["x"] - a["x"], b["z"] - a["z"])) % 360


def runway_ends(site, runway):
    angle = math.radians(runway["heading"])
    dx = math.sin(angle) * runway["length_m"] / 2
    dz = math.cos(angle) * runway["length_m"] / 2
    x, z = runway.get("x", site["x"]), runway.get("z", site["z"])
    return [(x - dx, z - dz), (x + dx, z + dz)]


def _station(site, family):
    key = family.lower()
    if not site.get(key):
        raise ValueError(f"{site['name']} has no {family} frequency")
    return {
        **site,
        "x": site.get(key + "_x", site["x"]),
        "z": site.get(key + "_z", site["z"]),
        "radio_elevation_m": site.get(key + "_elevation_m", site["elevation_m"]),
        "radio_position_verified": key + "_x" in site and key + "_z" in site,
    }


def _candidate(by_name, ident, title, family, names, *, direct_limit=True):
    if any(
        name not in by_name or not by_name[name].get(family.lower()) for name in names
    ):
        return []
    stations = [_station(by_name[name], family) for name in names]
    total = sum(distance(a, b) / NM for a, b in itertools.pairwise(stations))
    legs = []
    for i, (a, b) in enumerate(itertools.pairwise(stations), 1):
        length = distance(a, b) / NM
        if length <= 0 or (direct_limit and length >= 49.6):
            return []
        legs.append(
            dict(
                name=ident,
                route_title=title,
                family=family,
                sequence=i,
                a=a,
                b=b,
                nm=length,
                mileage_nm=math.floor(length + 0.5),
                route_total_nm=total,
                course=course(a, b),
                shape=LineString([xy(a), xy(b)]),
            )
        )
    return legs


def _usable(legs):
    if not legs or any(
        leg["mea_ft"] is None or leg["mea_ft"] >= LOW_CEILING for leg in legs
    ):
        return False
    moves = [m for leg in legs for m in leg["turns"]]
    # Each interior station must admit an assessed through-turn in each direction.
    return (
        len(moves) == 2 * (len(legs) - 1)
        and all(
            m["available_below_18000"] and (m["mta_ft"] or 0) < LOW_CEILING
            for m in moves
        )
        and all(
            (m["mca_ft"] or 0) < LOW_CEILING
            for leg in legs
            for m in leg["mca_evaluations"]
        )
    )


def _victor_dogleg(by_name, grid, meta, route):
    """A station-to-station Victor segment with a changeover at crossed radials."""
    legs = _candidate(
        by_name, route.ident, route.title, "VOR", route.stations, direct_limit=False
    )
    if not legs:
        return []
    leg = legs[0]
    a, b = leg["a"], leg["b"]
    bearings = route.radials_deg
    rb = bearings[1]
    stations = (a, b)
    fix = radio_fix(route.fix, stations, bearings)
    if fix is None:
        return []
    extra = None
    cut_fix = route.altitude_change_fix
    if cut_fix and by_name.get(cut_fix.cross_station, {}).get("vor"):
        cross = _station(by_name[cut_fix.cross_station], "VOR")
        cut = radio_fix(
            cut_fix.name, (b, cross), (rb, cut_fix.cross_radial_deg), off_route=1
        )
        if cut is not None:
            extra = (cut, cross)
    profiles = dogleg_segments(
        stations, fix, bearings, grid, meta["ocean_world_y_m"], extra
    )
    if not profiles and extra:
        profiles = dogleg_segments(
            stations, fix, bearings, grid, meta["ocean_world_y_m"]
        )
    total = sum(p["nm"] for p in profiles)
    legs = []
    for seq, p in enumerate(profiles, 1):
        start, end = p["start"], p["end"]
        legs.append(
            dict(
                leg,
                a=start,
                b=end,
                sequence=seq,
                shape=LineString([xy(start), xy(end)]),
                nm=p["nm"],
                mileage_nm=math.floor(p["nm"] + 0.5),
                route_total_nm=total,
                station_total_nm=total,
                radial_station=p["station"],
                course=course(start, end),
                mea_ft=p["mea_ft"],
                moca_ft=p["moca_ft"],
                terrain_ft=p["terrain_high_ft"],
                controlling_cell=p["controlling_cell"],
                mra_ft=None,
                mra_status="Both defining signals available at adjacent MEA",
                radio_status="continuous modeled course and fix reception",
                terrain_basis="native maxima"
                + (
                    f" with registered game map maxima (+{meta['map_maxima']['allowance_ft']} ft)"
                    if p["uses_coarse"]
                    else ""
                ),
                status="ESTABLISHED (simulator)",
                _crossing_a=p["crossing_a"],
                _crossing_b=p["crossing_b"],
            )
        )
    # The 1,200 ft AGL airway floor covers the full 4 NM width and the miter
    # at the bend, wider than the island obstacle corridor assessed above.
    airway_floors(legs, grid)
    if not all(raise_for_airway_floor(leg) for leg in legs):
        return []
    assess_movements(legs, grid)
    return legs if _usable(legs) else []


def design_airspace(airports, heights=None, data=None, *, native_peaks=False):
    """Publish full, assessed low airways and the five fictional terminal areas."""
    legs = []
    if heights is not None and data is not None and native_peaks:
        by_name = {s["name"]: s for s in airports}
        grid = AssessmentGrid(heights, data["terrain"], data.get("towers", []))
        for route in AIRWAYS.station_routes:
            for names in route.alignments:
                candidate = _candidate(
                    by_name, route.ident, route.title, route.family, names
                )
                evaluate_routes(candidate, heights, data, native_peaks=True, grid=grid)
                if _usable(candidate):
                    legs.extend(candidate)
                    break
        for proposal in AIRWAYS.intersection_routes:
            legs.extend(_victor_dogleg(by_name, grid, data["terrain"], proposal))
        # Only published legs participate in junctions, mileage and airspace.
        assess_movements(legs, grid)
    terminals = []
    for site in sorted(airports, key=lambda s: s["name"]):
        if not site.get("vor") or site["kind"] != "Major" or not site["runways"]:
            continue
        ends = [p for rw in site["runways"] for p in runway_ends(site, rw)]
        distance_to_end = max(math.dist(xy(site), p) for p in ends) / NM
        radius = math.ceil(10 * (6 + distance_to_end)) / 10
        surface_radius = math.ceil(10 * (3.5 + distance_to_end)) / 10
        center = Point(xy(site))
        terminals.append(
            {
                "airport": site,
                "radius": radius,
                "shape": center.buffer(radius * NM, quad_segs=90),
                "surface_radius": surface_radius,
                "surface_shape": center.buffer(surface_radius * NM, quad_segs=90),
            }
        )
    # Each airway is one centerline: its boundaries meet at a miter where it
    # changes direction and it ends in a circle (JO 7400.2S 20-3-3.b(1), (4)).
    return (
        legs,
        terminals,
        unary_union([t["shape"] for t in terminals]),
        unary_union([airway_area(points) for _, points in airway_alignments(legs)]),
    )


def design_features(legs, terminals, enroute):
    result = {
        "coordinate_system": "Deadstick X east / Z north, metres",
        "status": "Fictional simulator planning design. Routes, controlled floors and minima are authored.",
        "routes": [],
        "route_summaries": [],
        "terminal_areas": [],
        "surface_areas": [],
    }
    summaries = defaultdict(list)
    for leg in legs:
        summaries[leg["name"]].append(leg)
        record = {
            "id": leg["name"],
            "route_title": leg["route_title"],
            "family": leg["family"],
            "sequence": leg["sequence"],
            "nm": round(leg["nm"], 3),
            "mileage_nm": leg["mileage_nm"],
            "grid_course_deg": round(leg["course"], 2),
            "geometry": mapping(leg["shape"]),
        }
        record["from"], record["to"] = leg["a"]["name"], leg["b"]["name"]
        if "station_total_nm" in leg:
            record["station_to_station_nm"] = round(leg["station_total_nm"], 3)
            record["course_station"] = leg["radial_station"]
            record["controlling_cell"] = leg["controlling_cell"]
            record["fixes"] = [
                {k: v for k, v in fix.items() if not k.startswith("_")}
                for fix in (leg["a"], leg["b"])
                if fix.get("intersection")
            ]
        record["from_ident"], record["to_ident"] = leg["a"]["ident"], leg["b"]["ident"]
        record["terrain_high_ft_rounded_up_100"] = leg.get("terrain_ft")
        for field in (
            "terrain_ft",
            "mea_ft",
            "mea_basis",
            "airway_floor_ft",
            "moca_ft",
            "mra_ft",
            "mra_status",
            "mca_at_a_ft",
            "mca_at_b_ft",
            "mca_at_a_status",
            "mca_at_b_status",
            "mta_at_a_ft",
            "mta_at_b_ft",
            "mta_at_a_status",
            "mta_at_b_status",
            "mca_evaluations",
            "turns",
            "radio_status",
            "status",
            "terrain_basis",
        ):
            record[field] = leg.get(field)
        result["routes"].append(record)
    for ident, group in summaries.items():
        result["route_summaries"].append(
            {
                "id": ident,
                "name": group[0]["route_title"],
                "family": group[0]["family"],
                "sequence": [group[0]["a"]["name"]]
                + [leg["b"]["name"] for leg in group],
                "station_idents": [group[0]["a"]["ident"]]
                + [leg["b"]["ident"] for leg in group],
                "total_nm": round(group[0]["route_total_nm"], 3),
            }
        )
    for t in terminals:
        for bucket, floor, radius, shape in [
            ("terminal_areas", 700, "radius", "shape"),
            ("surface_areas", 0, "surface_radius", "surface_shape"),
        ]:
            result[bucket].append(
                {
                    "name": t["airport"]["name"],
                    "floor_agl_ft": floor,
                    "radius_nm": t[radius],
                    "center": xy(t["airport"]),
                    "geometry": mapping(t[shape]),
                }
            )
    result["enroute_area"] = {
        "floor_agl_ft": 1200,
        "half_width_nm": 4,
        "geometry": mapping(enroute),
    }
    return result
