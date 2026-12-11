"""Evaluate conventional fixed-wing simulator departure routes in the game grid."""

import math
from collections import Counter
from fractions import Fraction

import numpy as np
from shapely import intersects_xy
from shapely.geometry import LineString, MultiPoint, Point, Polygon

from bleakrock_charts.enroute.assessment import _turn_polygon

NM = 1852.0
FT = 1 / 0.3048
MAX_CG = 500
TURN_KIAS = 120
SPLAY = math.tan(math.radians(15))
# 40:1 OCS rise per NM (Order 8260.3G Formulas 13-1-4/13-1-7, d/s with s = 40).
# §2-1-4.b derives the slope from a 152-ft rounded rise; the surface itself is
# exactly 40:1, i.e. 1852 m / 40 = 151.9 ft/NM, and 303.8 ft at the 2-NM ICAE.
OCS_FT_NM = NM * FT / 40
ICAE_FT = 303.8
CROSSING_CENTERLINE_FT = 100
# Next-higher reportable surface visibilities, 1 to 3 SM (§3-5-2.a(2)).
REPORTABLE_SM = (1, 1.125, 1.25, 1.375, 1.5, 1.625, 1.75, 1.875, 2, 2.25, 2.5, 2.75, 3)
SM = 1609.344


def _ceil100(value):
    return int(math.ceil(value / 100) * 100)


def _vec(bearing):
    a = math.radians(bearing)
    return np.array((math.sin(a), math.cos(a)))


def _bearing(v):
    return math.degrees(math.atan2(v[0], v[1])) % 360


def _delta(start, end):
    return (end - start + 180) % 360 - 180


def _wp(name, p, **extra):
    return {
        "name": name,
        "x": round(float(p[0]), 2),
        "z": round(float(p[1]), 2),
        **extra,
    }


def _ica_area(end):
    p = np.array([end["der_x"], end["der_z"]])
    u = _vec(end["course"])
    n = _vec(end["course"] + 90)
    w = 500 / FT
    finish = p + 2 * NM * u
    wide = w + 2 * NM * SPLAY
    poly = Polygon([p - w * n, p + w * n, finish + wide * n, finish - wide * n])
    return p, u, n, finish, poly


def _sides(cross, margin):
    """8260.46K §2-1-3.c(2)(f): within ±100 ft of the extended RCL is crossing."""
    return np.where(
        np.abs(cross) - margin <= CROSSING_CENTERLINE_FT / FT,
        "crossing",
        np.where(cross < 0, "left", "right"),
    )


def _group(mask, x, z, along, side, h, base, penetration, margin):
    """Summarize documented obstacle cells for an 8260.46K §2-1-3.c(2) note."""
    idx = np.flatnonzero(mask)
    i = idx[np.argmax(h[idx])]
    return {
        "count": int(len(idx)),
        "sides": sorted({str(v) for v in side[idx]}),
        "nearest_distance_ft": max(
            0, math.floor(float(along[idx].min() - margin) * FT)
        ),
        "farthest_distance_ft": max(
            0, math.ceil(float(along[idx].max() + margin) * FT)
        ),
        "highest_top_ft": math.ceil(float(h[idx].max())),
        "height_above_der_ft": math.ceil(float(h[idx].max() - base)),
        "penetration_ft": math.ceil(float(penetration[idx].max())),
        "x": round(float(x[i]), 1),
        "z": round(float(z[i]), 1),
    }


def reportable_visibility(sm):
    """§3-5-2.a(2): next higher reportable value, 1 SM minimum; None past 3 SM."""
    return next((v for v in REPORTABLE_SM if v >= max(1, sm) - 1e-9), None)


def _initial(end, terrain, airport_ft=None):
    """Current §13-1-4a section 1/2 surfaces; evaluate closed native cell maxima.

    ``airport_ft`` is the airport elevation for the §3-5-2.a ceiling; without
    it the DER elevation is used, which can only raise the ceiling.
    """
    p, u, n, finish, poly = _ica_area(end)
    grid = terrain.fine
    samples = grid.samples(poly, with_coarse=True)
    base = end["der_elevation_ft"]
    result = {
        "coverage": "native",
        "gradient_ft_nm": 200,
        "low_close_in": [],
        "status": "checked",
    }
    if base is None or samples is None:
        result.update(
            status="unknown",
            reason="Initial climb area is missing terrain or DER elevation.",
        )
        return result
    x, z, h, coarse = samples
    # Coarse map-cell maxima and envelope bounds cannot locate a specific
    # runway-end obstruction. Use the terrain window's own mask, which also
    # marks interior cells filled from regional maxima; verified ocean cells
    # outside the native extent are not coarse.
    if coarse.any():
        result.update(coverage="coarse")
    dx, dz = x - p[0], z - p[1]
    along = dx * u[0] + dz * u[1]
    cross = dx * n[0] + dz * n[1]
    near = np.maximum(along - grid.margin, 0) / NM
    # Account for cell radius twice in independent along/across limits, always
    # choosing the lower of the surfaces a cell could intersect.
    secwidth = max(1.0, 500 / FT - end["width_m"] / 2)
    sec2 = np.clip(
        (abs(cross) - grid.margin - end["width_m"] / 2 - (along + grid.margin) * SPLAY)
        / secwidth,
        0,
        1,
    )
    bonus = np.minimum(150 * sec2, np.maximum(0, ICAE_FT - OCS_FT_NM * near))
    rise = h - base - bonus
    penetration = rise - OCS_FT_NM * near
    # Terrain/mesh below the live runway is not a penetrator; no arbitrary
    # above-ground allowance is placed on the departure surface at the DER.
    penetrates = penetration > 0
    if (coarse & penetrates).any():
        i = int(np.argmax(np.where(coarse, penetration, -np.inf)))
        result.update(
            status="unresolved-close-in",
            gradient_ft_nm=None,
            reason="The regional terrain upper bound penetrates the initial surface. Its resolution cannot locate or clear the close-in obstacle.",
            coarse_bound=_wp(
                "Regional terrain bound",
                (x[i], z[i]),
                top_bound_ft=math.ceil(float(h[i])),
                distance_nm=round(float(near[i]), 2),
                penetration_bound_ft=math.ceil(float(penetration[i])),
            ),
        )
        return result
    side = _sides(cross, grid.margin)

    def group(mask):
        return _group(mask, x, z, along, side, h, base, penetration, grid.margin)

    # §13-1-1.d(1): a CG to 200 ft or less above DER (CGTA = E + CG·D, §3-5-3).
    low = penetrates & (bonus + rise / 0.76 <= 200)
    if low.any():
        # §13-2-2.b(2)(a): the greatest penetration, rounded up to the next
        # foot, is the DER crossing height when it is 150 ft or less.
        crossing = math.ceil(float(penetration[low].max()))
        result["low_close_in_penetration_ft"] = crossing
        if crossing <= 150:
            result["low_obstacle_der_crossing_ft"] = crossing
        # 8260.46K §2-1-3.c(1)/(3): when any low, close-in obstacle penetrates
        # by more than 35 ft, document only those; otherwise all are "35 FT AND
        # BELOW" and need no description.
        over = low & (penetration > 35)
        documented = group(over if over.any() else low)
        documented["over_35_ft"] = bool(over.any())
        result["low_close_in"].append(documented)
    severe = penetrates & ~low
    if severe.any():
        blocked = severe & (near == 0)
        if blocked.any():
            i = int(np.argmax(np.where(blocked, rise, -np.inf)))
            result.update(
                status="blocked-at-der",
                gradient_ft_nm=None,
                reason="Raised terrain or a stock obstacle footprint intersects the DER starting surface.",
                controlling=_wp(
                    "Initial climb obstacle",
                    (x[i], z[i]),
                    top_ft=math.ceil(float(h[i])),
                    distance_nm=0,
                    side=str(side[i]),
                    lateral_ft=round(abs(cross[i]) * FT),
                ),
            )
            return result
        # Formula 3-5-2 inside the ICA: E is the section 1/2 OCS start
        # elevation and D the along-RCL distance from the ICAB.
        requirement = np.divide(
            rise, 0.76 * near, out=np.zeros_like(near), where=severe
        )
        i = int(np.argmax(requirement))
        result.update(
            gradient_ft_nm=math.ceil(float(requirement[i])),
            controlling=_wp(
                "Initial climb obstacle",
                (x[i], z[i]),
                top_ft=math.ceil(float(h[i])),
                distance_nm=round(float(near[i]), 2),
                side=str(side[i]),
                lateral_ft=round(abs(cross[i]) * FT),
            ),
        )
        # Takeoff minimums obstacles (§13-1-1.d(2)): §13-2-2.b(3)(a) and
        # 8260.46K §2-1-3.d(2) options. All lie inside the ≤ 2.3 SM ICA.
        tom = group(severe)
        reference = base if airport_ft is None else airport_ft
        # §3-5-2.a(1): 100-ft increments upward and never 200 ft or less.
        tom["ceiling_ft"] = max(300, _ceil100(float(h[severe].max()) - reference))
        # §3-5-2.a(2): direct distance DER to the farthest point of any cell.
        reach = float(np.max(np.hypot(dx[severe], dz[severe]))) + grid.margin
        tom["visibility_sm"] = reportable_visibility(reach / SM)
        crossing = math.ceil(float(penetration[severe].max()))
        # §3-5-4 / §13-2-2.b(3)(a): DER crossing height of 150 ft or less.
        tom["der_crossing_ft"] = crossing if crossing <= 150 else None
        result["takeoff_minimums_obstacles"] = tom
    return result


def airport_elevation(ends):
    """Airport elevation: the highest measured point of the landing surfaces.

    Formula 13-2-2 (diverse B) and §3-5-2 use airport elevation, not a
    threshold. Both pavement ends and a surveyed touchdown-zone maximum of
    every runway are the measured landing-surface points available here.
    """
    values = []
    for e in ends:
        values += [e.get("elevation_ft"), e.get("der_elevation_ft")]
        if e.get("tdz_pavement_coverage", 0) >= 0.85:
            values.append(e.get("tdz_pavement_max_ft"))
    values = [v for v in values if v is not None]
    return max(values) if values else None


def _diverse(end, field_alt, terrain):
    """A single measured penetration rejects unrestricted diverse flight.

    ``field_alt`` is the airport elevation, ``b`` in Formula 13-2-2.
    """
    if field_alt is None or end["der_elevation_ft"] is None:
        return {"status": "unassessed"}
    p, u, _, _, _ = _ica_area(end)
    drp = p + (2000 / FT - end["length_m"]) * u
    # Ground lattice points are exact native samples. The sparse index can
    # prove a penetration but cannot prove an area clear.
    stride = max(1, round(512 / terrain.step))
    h = terrain.elev[::stride, ::stride] * FT
    z = terrain.z0 + np.arange(h.shape[0])[:, None] * stride * terrain.step
    x = terrain.x0 + np.arange(h.shape[1]) * stride * terrain.step
    d = np.hypot(x - p[0], z - p[1]) / NM
    dr = np.hypot(x - drp[0], z - drp[1]) / NM
    # Upper bound on both A/B OCS. For A, the DER belongs to the starting
    # line; for B the distance is to the DRP. Exclude the complete ICA.
    upper = np.maximum(
        end["der_elevation_ft"] + ICAE_FT + OCS_FT_NM * d,
        field_alt + 400 + OCS_FT_NM * dr,
    )
    delta = np.where(
        (d > 3) & (np.maximum(d, dr) < 44) & np.isfinite(h), h - upper, -np.inf
    )
    iz, ix = np.unravel_index(np.argmax(delta), delta.shape)
    if delta[iz, ix] > 0:
        return {
            "status": "penetrated",
            "radius_nm": 46,
            "witness": _wp(
                "Measured terrain",
                (x[ix], z[iz, 0]),
                top_ft=math.floor(float(h[iz, ix])),
                distance_nm=round(float(d[iz, ix]), 1),
                minimum_penetration_ft=math.floor(float(delta[iz, ix])),
            ),
        }
    return {"status": "unresolved", "radius_nm": 46}


def _stations(data, airspace):
    sites = {s["name"]: s for s in data["airports"]}
    stations = {}
    for leg in airspace.get("routes", []):
        if not leg.get("mea_ft") or "ESTABLISHED" not in leg.get("status", ""):
            continue
        coords = leg["geometry"]["coordinates"]
        for start, far, i, j in (("from", "to", 0, 1), ("to", "from", -1, -2)):
            site = sites.get(leg[start])
            family = leg["family"]
            radio = "vor" if family == "VOR" else "ndb"
            if not site or not site.get(radio) or site.get(radio + "_x") is None:
                continue
            key = (leg[start], family)
            station = stations.setdefault(
                key,
                {
                    "name": site["name"],
                    "ident": leg[start + "_ident"],
                    "family": family,
                    "x": site[radio + "_x"],
                    "z": site[radio + "_z"],
                    "frequency": site[radio],
                    "height_m": site.get(radio + "_elevation_m", 0),
                    "range_nm": site.get("ndb_range_nm"),
                    "exits": [],
                },
            )
            station["exits"].append(
                {
                    "airway": leg["id"],
                    "toward": leg[far + "_ident"],
                    "mea_ft": leg["mea_ft"],
                    "course": _bearing(np.asarray(coords[j]) - np.asarray(coords[i])),
                }
            )
    return stations


def _radio_reaches(station, distance_nm, altitude, sea_m):
    # Conservative starting-height test for continuous inbound reception.
    if station["family"] == "NDB":
        limit = station.get("range_nm") or 0
    else:
        tx = max(0, (station["height_m"] + sea_m) * FT)
        rx = max(0, altitude + sea_m * FT)
        limit = 1.23 * (math.sqrt(tx) + math.sqrt(rx))
    return (
        math.hypot(distance_nm, (altitude - station["height_m"] * FT) / (FT * NM))
        < limit
    )


def published_gradient(*requirements):
    """The standard 200 ft/NM or the highest requirement, rounded up to 1 ft/NM.

    Order 8260.3G Formula 3-5-4 example: 355.8 rounds to 356 ft/NM; 8260.46K
    publishes whole-foot gradients (204, 238, 251 FT/NM). Returns None when
    the requirement exceeds the 500 ft/NM design cap.
    """
    required = math.ceil(max(200, *requirements) - 1e-9)
    if required > MAX_CG:
        return None
    return int(required)


def outside_ica_gradient(top, der_ft, distance_nm):
    """Formula 3-5-2 for obstacles beyond the ICA, per §13-3-5.a / 13-2-1.d.

    The OCS origin outside the ICA is the closest point on the ICA boundary
    (or the RCL from DRP to ICAB) at the ICAE OCS elevation, so E is the DER
    elevation plus 303.8 ft and D the shortest distance from that boundary.
    """
    rise = np.asarray(top, dtype=float) - der_ft - ICAE_FT
    d = np.maximum(np.asarray(distance_nm, dtype=float), 1e-5)
    return np.where(rise > 0, rise / (0.76 * d), 0.0)


def _halfwidth(station, distance_nm):
    # Treat the entire secondary area as primary, omitting its 12:1 relief.
    if station["family"] == "VOR":
        return (1 + 0.0833 * distance_nm) * NM
    return (1.25 + 0.1499 * distance_nm) * NM


def _pcg(start, finish, station):
    v = finish - start
    length = float(np.linalg.norm(v))
    u = v / length
    n = np.array([u[1], -u[0]])
    a, b = _halfwidth(station, length / NM), _halfwidth(station, 0)
    return Polygon([start - a * n, start + a * n, finish + b * n, finish - b * n])


def _tangent_arc(turn, heading, to, direction, radius):
    center = turn + direction * radius * _vec(heading + 90)
    v = to - center
    d = float(np.linalg.norm(v))
    if d <= radius:
        return None
    alpha = math.atan2(v[1], v[0]) + direction * math.acos(radius / d)
    first = math.atan2(turn[1] - center[1], turn[0] - center[0])
    extent = ((first - alpha) * direction) % (2 * math.pi)
    if extent > math.radians(125):
        return None
    a = first - direction * np.linspace(
        0, extent, max(3, math.ceil(math.degrees(extent) / 4) + 1)
    )
    return center + radius * np.column_stack([np.cos(a), np.sin(a)])


def _handoff(station, inbound):
    # Keep the destination fix in the enroute primary and limit the turn at
    # the common station. Other exit tracks are not authorized by this design.
    options = [r for r in station["exits"] if abs(_delta(inbound, r["course"])) <= 120]
    return sorted(
        options, key=lambda r: (r["mea_ft"], abs(_delta(inbound, r["course"])))
    )


def _geometry(end, station):
    p, u, n, finish, ica = _ica_area(end)
    dest = np.array([station["x"], station["z"]])
    if np.linalg.norm(dest - finish) < 3 * NM:
        return None
    heading = _bearing(dest - finish)
    change = _delta(end["course"], heading)
    turn = abs(change) > 15
    if abs(change) > 113:
        return None
    direction = 1 if change >= 0 else -1
    # 120 KIAS applies to the initial turn only, below 10,000 ft.
    if turn and end["der_elevation_ft"] + 1000 >= 10000:
        return None
    drp = p + (2000 / FT - end["length_m"]) * u
    wide = 500 / FT + 2 * NM * SPLAY
    if turn:
        arc = _tangent_arc(finish, end["course"], dest, direction, 1.2 * NM)
        if arc is None or 2 + LineString(arc).length / NM > 10:
            return None
        track_start = arc[-1]
        path = [p, *arc, dest]
        # Envelope starts at the DRP for an early turn and includes the ICA end
        # and the enlarged outer-arc radius for late turns (§13-3-3.c).
        early = np.array([drp, drp - 500 / FT * n, drp + 500 / FT * n])
        protected = MultiPoint(
            [*early, *list(ica.exterior.coords), *arc]
        ).convex_hull.buffer((1.4 - 1.2) * NM + wide, quad_segs=12)
    else:
        track_start = finish
        path = [p, finish, dest]
        # Include both sides of a possible sub-15-degree correction inside ICA.
        farw = 500 / FT + 2 * NM * math.tan(math.radians(15 + abs(change)))
        protected = Polygon(
            [p - 500 / FT * n, p + 500 / FT * n, finish + farw * n, finish - farw * n]
        )
    pcg = _pcg(track_start, dest, station)
    # A convex enclosure conservatively allows every track between early/late
    # turn positions and the facility corridor instead of crediting secondary ROC.
    route = protected.union(pcg).convex_hull
    return p, drp, ica, dest, route, path, change, _bearing(dest - track_start)


def _seg_dist(x, z, a, b):
    v = b - a
    t = np.clip(((x - a[0]) * v[0] + (z - a[1]) * v[1]) / max(1, np.dot(v, v)), 0, 1)
    return np.hypot(x - a[0] - t * v[0], z - a[1] - t * v[1])


def _join(station, exit, alt):
    return {
        **_wp(station["name"], (station["x"], station["z"])),
        "id": station["name"],
        "ident": station["ident"],
        "altitude_ft": int(alt),
        "airway": exit["airway"],
        "toward": exit["toward"],
        "course_deg": round(exit["course"]) % 360 or 360,
        "family": station["family"],
        "frequency": station["frequency"],
        "mea_ft": int(exit["mea_ft"]),
    }


def _join_altitude(terrain, station, inbound, ex, minimum):
    """Use the same overhead turn templates and terrain policy as the airway."""
    delta = math.radians(_delta(inbound, ex["course"]))
    floor = max(minimum, ex["mea_ft"])
    if abs(delta) < math.radians(1):
        return _ceil100(floor)
    u, v = _vec(inbound), _vec(ex["course"])
    primary, outer = (4, 6) if station["family"] == "VOR" else (4.34, 8.68)
    for low in [True, False] if floor < 10000 else [False]:
        inner = _turn_polygon(station, u, v, delta, 2 if low else 6, 2, primary)
        secondary = _turn_polygon(station, u, v, delta, 4 if low else 8, 4, outer)
        a, b = terrain.peak(inner), terrain.peak(secondary)
        if a is None or b is None:
            return None
        alt = _ceil100(max(a + 2000, b + 1500, floor))
        if not low or alt < 10000:
            return alt
    return None


def _climb_hold(terrain, station, inbound, target, min_entry, sea):
    """Require full level-hold clearance at entry and throughout the climb."""
    from bleakrock_charts.terminal.approach import hold_bounds

    cap = next((v for v in (6000, 8000, 10000, 12000, 14000) if target <= v), None)
    if cap is None:
        return None
    p = np.array([station["x"], station["z"]])
    options = []
    for side in ("left", "right"):
        shape = hold_bounds(p, inbound, side, 0, cap, climb=True)
        peak = terrain.peak(shape)
        if peak is None:
            continue
        # §16-2-4 -> §2-4-3.c 1,000 ft ROC plus the largest Appendix C holding
        # precipitous adjustment (1.5 x 250 = 375, rounded up to 380 ft).
        start = _ceil100(max(min_entry, peak + 1380))
        if start >= target:
            continue
        reach = (
            max(np.linalg.norm(p - np.asarray(v)) for v in shape.exterior.coords) / NM
        )
        if _radio_reaches(station, reach, start, sea):
            options.append((start, side))
    if options:
        start, side = min(options)
        return {
            "fix": station["ident"],
            "facility": station["family"],
            "inbound_deg": round(inbound) % 360 or 360,
            "turns": side,
            "minutes": 1,
            "speed_limit_kt": 175,
            "entry_ft": start,
            "climb_to_ft": target,
            "maximum_altitude_ft": cap,
        }
    return None


def _instrument(terrain, end, station, geometry, initial, sea, allow_hold=False):
    p, drp, ica, dest, shape, path, change, inbound = geometry
    exits = _handoff(station, inbound)
    if not exits:
        return None, "Enroute turn exceeds 120 degrees."
    join_dist = max(0.01, float(np.linalg.norm(dest - p)) / NM - 2)
    base = end["der_elevation_ft"]
    if not allow_hold and (exits[0]["mea_ft"] - base) / join_dist > MAX_CG:
        return (
            None,
            "Airway MEA cannot be reached by the conservative early-fix distance.",
        )
    worst_range = max(np.linalg.norm(dest - p), np.linalg.norm(dest - path[-2])) / NM
    if not _radio_reaches(
        station, worst_range + _halfwidth(station, worst_range) / NM, base, sea
    ):
        return None, "Continuous modeled guidance to the station is unavailable."
    values = terrain.samples(shape)
    if values is None:
        return None, "Departure protection contains unassessed terrain."
    x, z, top = values
    edges = [np.array(a) for a in ica.exterior.coords]
    # Inside ICA is assessed separately; its full footprint is also covered by
    # the lower starting surface except where the explicit ICA controls.
    outside = ~intersects_xy(ica, x, z)
    dist = _seg_dist(x, z, drp, p)
    for a, b in zip(edges, edges[1:]):
        np.minimum(dist, _seg_dist(x, z, a, b), out=dist)
    d = np.maximum(0, dist - terrain.margin) / NM
    ratios = np.where(outside, outside_ica_gradient(top, base, d), 0)
    idx = int(np.argmax(ratios))
    terrain_cg = math.ceil(float(ratios[idx]))
    # Protect a conservative course-change disk and the two-mile early-crossing
    # allowance at the joining facility, including the documented onward direction.
    for ex in exits:
        turn = abs(_delta(inbound, ex["course"]))
        join_alt = _join_altitude(
            terrain, station, inbound, ex, float(top.max()) + 2000
        )
        if join_alt is None:
            continue
        hold = None
        entry = join_alt
        if allow_hold:
            hold = _climb_hold(
                terrain, station, inbound, join_alt, float(top.max()) + 2000, sea
            )
            if hold is None:
                continue
            entry = hold["entry_ft"]
        join_cg = (entry - base) / join_dist
        gradient = published_gradient(terrain_cg, initial["gradient_ft_nm"], join_cg)
        if join_alt >= 18000 or gradient is None:
            continue
        points = [
            _wp("DER", p, elevation_ft=round(base)),
            _wp("400 FT", path[1], altitude_ft=math.ceil(base + 400)),
        ]
        if abs(change) > 15:
            points.extend(_wp("TURN", v) for v in path[2:-1:2])
        points.append(_wp(station["ident"], dest, altitude_ft=entry))
        return {
            "format": "graphic" if abs(change) > 15 or hold else "textual",
            "kind": "instrument",
            "hold": hold,
            "course_deg": round(end["course"]) % 360 or 360,
            "gradient_ft_nm": gradient,
            "gradient_until_ft": entry,
            "join": _join(station, ex, join_alt),
            "waypoints": points,
            "turn_direction": "right" if change >= 0 else "left",
            "turn_degrees": round(change, 1),
            "speed_limit_kt": TURN_KIAS if abs(change) > 15 else None,
            "initial_turn_altitude_ft": math.ceil(base + 400),
            "design": {
                "path_kind": "turn direct to facility"
                if abs(change) > 15
                else "straight direct to facility",
                "terrain_gradient_ft_nm": terrain_cg,
                "outside_ica_gradient_ft_nm": published_gradient(terrain_cg, join_cg),
                "join_distance_credit_nm": round(join_dist, 2),
                "join_turn_deg": round(turn, 1),
                "controlling_cell": _wp(
                    "Routed obstacle",
                    (x[idx], z[idx]),
                    top_ft=math.ceil(float(top[idx])),
                ),
                "ica": initial,
            },
            "low_close_in": initial["low_close_in"],
        }, None
    return (
        None,
        "Routed terrain, protected turn or enroute crossing needs over 500 ft/NM or reaches Class A.",
    )


def _vcoa(site, ends, terrain, stations, sea):
    center = np.array([site["x"], site["z"]])
    # §3-5-2.b(1): the ceiling is a height above airport elevation.
    field = airport_elevation(ends)
    # Table 13-4-1 R1 = 2 NM for the charted 120 KIAS limitation, at all
    # altitude bands. Expand until every corner of every evaluated ICA is inside.
    radius = max(
        2 * NM + max(np.linalg.norm(center - [e["der_x"], e["der_z"]]) for e in ends),
        max(
            np.linalg.norm(center - xy)
            for e in ends
            for xy in _ica_area(e)[4].exterior.coords
        ),
    )
    radius = math.ceil(radius / NM * 10) * NM / 10
    # Conservative circumscription for polygonal circle chord approximation.
    vca = Point(*center).buffer(radius / math.cos(math.pi / 192), quad_segs=48)
    vca_peak = terrain.peak(vca)
    if vca_peak is None:
        return None, "Visual climb area contains unassessed terrain."
    # The mountainous scenario uses 1,000 ft ROC across the visual climb area
    # and its rising continuation, well above the 250-ft basic §13-4 ROC.
    design_floor = _ceil100(vca_peak + 1000)
    if design_floor >= 18000:
        return None, "Visual climb area reaches the 18,000 ft chart ceiling."
    radio = "vor" if site.get("vor") else "ndb"
    if site.get(radio + "_x") is None:
        return None, "No located departure radio station within the visual climb area."
    local = np.array([site[radio + "_x"], site[radio + "_z"]])
    if np.linalg.norm(local - center) > radius:
        return None, "Origin radio aid falls outside the visual climb area."
    best = None
    for station in stations.values():
        dest = np.array([station["x"], station["z"]])
        length = float(np.linalg.norm(dest - local))
        same = (
            station["name"] == site["name"]
            and station["family"] == radio.upper()
            and length <= 10
        )
        if same:
            exits = station["exits"]
            length = 0
        elif length < 4 * NM:
            continue
        else:
            inbound = _bearing(dest - local)
            exits = _handoff(station, inbound)
        if not exits:
            continue
        ex = min(exits, key=lambda e: e["mea_ft"])
        # A local, already established airway can be entered overhead at/above
        # its MEA; the pilot completes the visual maneuver aligned outbound.
        join_alt = ex["mea_ft"]
        if same:
            floor = max(design_floor, join_alt)
            highest = vca_peak
            centerline_rise = 0.0
        else:
            if not _radio_reaches(
                station,
                length / NM + _halfwidth(station, length / NM) / NM,
                design_floor,
                sea,
            ):
                continue
            lower = max(
                design_floor,
                _ceil100(join_alt - 200 * max(0, length / NM - radius / NM - 2)),
            )
            if best and lower >= best[0]:
                continue
            shape = _pcg(local, dest, station)
            vals = terrain.samples(shape)
            if vals is None:
                continue
            x, z, h = vals
            u = (dest - local) / length
            d = (
                np.maximum(
                    0,
                    (x - center[0]) * u[0]
                    + (z - center[1]) * u[1]
                    - radius
                    - terrain.margin,
                )
                / NM
            )
            highest = max(vca_peak, float(np.max(h - OCS_FT_NM * d)))
            minimum = max(_ceil100(highest + 1000), design_floor, float(h.max()) + 1000)
            options = []
            for onward in exits:
                crossing = _join_altitude(terrain, station, inbound, onward, minimum)
                if crossing is not None:
                    options.append(
                        (crossing, abs(_delta(inbound, onward["course"])), onward)
                    )
            if not options:
                continue
            join_alt, _, ex = min(options, key=lambda option: option[:2])
            centerline_rise = max(
                0, float(np.dot(dest - center, u)) / NM - radius / NM - 2
            )
            floor = max(
                design_floor,
                _ceil100(highest + 1000),
                _ceil100(join_alt - 200 * centerline_rise),
            )
        join_alt = max(join_alt, floor)
        if max(floor, join_alt) >= 18000:
            continue
        rank = (floor, not same, length)
        if best and rank >= best[:3]:
            continue
        join = _join(station, ex, join_alt)
        local_name = site.get("ident", site["name"])
        points = [_wp(local_name, local, altitude_ft=floor)]
        if not same:
            points.append(_wp(station["ident"], dest, altitude_ft=join_alt))
        vis = 5 if floor >= 10000 else 3
        permitted_radius = min(radius / NM, math.floor(10 * vis * 1609.344 / NM) / 10)
        ceiling = max(1000, _ceil100(floor - field + 100))
        desc = _vcoa_text(
            site,
            local_name,
            radio.upper(),
            station,
            ex,
            floor,
            join_alt,
            ex["course"] if same else inbound,
            permitted_radius,
            same,
        )
        best = (
            *rank,
            {
                "kind": "vcoa",
                "format": "textual",
                "join": join,
                "waypoints": points,
                "course_deg": round(ex["course"] if same else inbound) % 360 or 360,
                "gradient_ft_nm": 200,
                "gradient_until_ft": join_alt,
                "speed_limit_kt": 120,
                "low_close_in": [],
                "instructions": desc,
                "origin": {
                    **_wp(site["name"], local),
                    "ident": local_name,
                    "frequency": site[radio],
                    "family": radio.upper(),
                },
                "vcoa": {
                    "center_x": float(center[0]),
                    "center_z": float(center[1]),
                    "radius_nm": round(permitted_radius, 1),
                    "assessed_radius_nm": round(radius / NM, 1),
                    "climb_to_ft": floor,
                    "ceiling_agl_ft": ceiling,
                    "visibility_sm": vis,
                    "speed_kt": 120,
                },
                "design": {
                    "vca_peak_ft": math.ceil(vca_peak),
                    "routed_ois_base_ft": math.ceil(highest),
                    "visual_area_roc_ft": 1000,
                    "credited_join_distance_nm": round(centerline_rise, 2),
                    "entry": "Visual maneuver over airport; no instrument holding pattern prescribed.",
                },
            },
        )
    if best is None:
        return (
            None,
            "No assessed conventional VCOA exit below Class A to an established airway.",
        )
    return best[-1], None


_BOUND = (
    "NORTH",
    "NORTHEAST",
    "EAST",
    "SOUTHEAST",
    "SOUTH",
    "SOUTHWEST",
    "WEST",
    "NORTHWEST",
)


def _bound(course):
    """Direction of flight word for a VCOA crossing, from a grid course."""
    return _BOUND[round(course % 360 / 45) % 8] + "BOUND"


def _sm(value):
    """Visibility in the 8260.46K form: 3, 1 3/4, 2 1/2."""
    n = Fraction(value).limit_denominator(8)
    whole, rest = divmod(n.numerator, n.denominator)
    if not rest:
        return str(whole)
    return (f"{whole} " if whole else "") + f"{rest}/{n.denominator}"


def _vcoa_text(site, local, family, station, ex, floor, join_alt, course, radius, same):
    """8260.46K §2-1-2.i(1) and §2-1-3.e(3)(c)-(d) VCOA instructions.

    The caller prefixes the runway list ("VCOA RWY 18, 36:"). Simulator
    allowances (the 120-KIAS visual area radius) follow the prescribed text.
    """
    target = facility_name(station)
    origin = facility_name({"ident": local, "family": family})
    if same:
        route = f"THEN ON {ex['airway']} TO {ex['toward']}"
    else:
        route = f"THEN DIRECT {target}"
    out = [
        "OBTAIN ATC APPROVAL FOR VCOA WHEN REQUESTING IFR CLEARANCE.",
        f"CLIMB IN VISUAL CONDITIONS TO CROSS {origin} {_bound(course)} "
        f"AT OR ABOVE {floor}, {route}.",
    ]
    if not same:
        out.append(
            f"CROSS {target} AT OR ABOVE {join_alt}, "
            f"THEN ON {ex['airway']} TO {ex['toward']}."
        )
    out.append(
        f"REMAIN WITHIN {radius:.1f} NM OF {site['name'].upper()} AIRPORT. "
        f"DO NOT EXCEED 120 KIAS UNTIL {origin}."
    )
    return out


def facility_name(station):
    """A station as 8260.46K route text names it: every game VOR has DME."""
    return f"{station['ident']} " + (
        "VOR/DME" if station["family"] == "VOR" else station["family"]
    )


def _instrument_text(proc, end):
    """8260.46K route description text (FAA Form 8260-15 upper-case form).

    ¶2-1-5 and Appendix D: "CLIMB ON HEADING 185 TO 7700, THEN CLIMBING LEFT
    TURN DIRECT MKM VOR/DME". The minimum climb is published only in the
    takeoff minimums (¶2-1-3.e). Courses are simulator grid courses.
    """
    join = proc["join"]
    station = facility_name(join)
    turn = (
        f"CLIMBING {proc['turn_direction'].upper()} TURN "
        if abs(proc["turn_degrees"]) > 15
        else ""
    )
    out = [
        f"CLIMB ON HEADING {proc['course_deg']:03d}° TO "
        f"{proc['initial_turn_altitude_ft']}, THEN {turn}DIRECT {station}."
    ]
    if proc["speed_limit_kt"]:
        # 8260.46K ¶2-1-5.c(4)(a) standard note after the instructions.
        out.append(f"DO NOT EXCEED {proc['speed_limit_kt']} KIAS UNTIL {station}.")
    onward = (
        f"THEN ON {join['airway']} OUTBOUND {join['course_deg']:03d}° "
        f"TO {str(join['toward']).upper()}."
    )
    h = proc.get("hold")
    if h:
        out.append(f"CROSS {station} AT OR ABOVE {proc['gradient_until_ft']}.")
        out.append(
            f"HOLD AT {station}, {h['turns'].upper()} TURNS, "
            f"{h['inbound_deg']:03d}° INBOUND, 1 MINUTE LEGS, MAXIMUM 175 KIAS. "
            f"CLIMB IN HOLDING TO {h['climb_to_ft']}, {onward}"
        )
    else:
        out.append(f"CROSS {station} AT OR ABOVE {proc['gradient_until_ft']}, {onward}")
    return out


_QUARTERS = {1: "1/4 NM", 2: "1/2 NM", 3: "3/4 NM", 4: "1 NM"}


def obstacle_distance(ft, up):
    """8260.46K §2-1-3.c(2)(b)-(e) distance bands from DER.

    Feet in 500-ft steps below 1/4 NM, quarter miles to 1 NM, then tenths to a
    2.6-NM maximum. Inner limits round down (None means "WITHIN 500 FT"),
    outer limits and single obstacles round up.
    """
    nm = NM * FT
    quarter = nm / 4
    if up:
        if ft <= 1500:
            return f"{max(500, math.ceil(ft / 500) * 500)} FT"
        if ft <= nm:
            return _QUARTERS[max(1, math.ceil(ft / quarter - 1e-9))]
        return f"{min(2.6, math.ceil(ft / nm * 10 - 1e-9) / 10):g} NM"
    if ft < 500:
        return None
    if ft < quarter:
        return f"{min(1000, int(ft // 500) * 500)} FT"
    if ft < nm:
        return _QUARTERS[int(ft // quarter)]
    return f"{min(2.5, math.floor(ft / nm * 10) / 10):g} NM"


def _lateral(sides):
    """8260.46K §2-1-3.c(2)(f) horizontal limits."""
    words = [w.upper() for w in ("left", "right") if w in sides]
    if "crossing" not in sides:
        return " AND ".join(words) + " OF CENTERLINE"
    if not words:
        return "CROSSING CENTERLINE"
    return (
        ", ".join(words) + ("," if len(words) > 1 else "") + " AND CROSSING CENTERLINE"
    )


def _obstacle_text(g):
    """Type, distance band, lateral limits, MSL and height above DER (§2-1-3.c(2))."""
    single = g["count"] == 1
    inner = obstacle_distance(g["nearest_distance_ft"], up=single)
    if single:
        where = (
            f"{inner} FROM DER"
            if g["nearest_distance_ft"] >= 500
            else "WITHIN 500 FT FROM DER"
        )
        height = (
            f"{g['highest_top_ft']} FT MSL, {g['height_above_der_ft']} FT ABOVE DER"
        )
    else:
        outer = obstacle_distance(g["farthest_distance_ft"], up=True)
        if inner is None:
            where = "WITHIN 500 FT FROM DER" + (
                f" EXTENDING TO {outer}" if g["farthest_distance_ft"] > 500 else ""
            )
        else:
            where = f"BEGINNING {inner} FROM DER EXTENDING TO {outer}"
        height = f"UP TO {g['highest_top_ft']} FT MSL, {g['height_above_der_ft']} FT ABOVE DER"
    kind = "TERRAIN/OBSTACLE" if single else "TERRAIN/OBSTACLES"
    return f"{kind} {where}, {_lateral(g['sides'])}, {height}."


def _obstacle_notes(rw, initial):
    """8260.46K §2-1-3.a(3): low, close-in and takeoff minimums notes apart."""
    notes = []
    if initial.get("coverage") == "coarse":
        notes.append(f"RWY {rw} CLOSE-IN TERRAIN HAS REGIONAL ELEVATION COVERAGE ONLY.")
    for g in initial["low_close_in"]:
        body = (
            _obstacle_text(g) if g.get("over_35_ft") else "OBSTACLES 35 FT AND BELOW."
        )
        crossing = initial.get("low_obstacle_der_crossing_ft")
        if crossing is not None:
            body += f" CROSSING DER {crossing} FT ABOVE DER ELEV CLEARS LOW, CLOSE-IN OBSTACLES."
        notes.append(f"RWY {rw} LOW, CLOSE-IN OBSTACLES: {body}")
    tom = initial.get("takeoff_minimums_obstacles")
    if tom:
        body = _obstacle_text(tom)
        if tom["der_crossing_ft"] is not None:
            body += f" CROSSING DER {tom['der_crossing_ft']} FT ABOVE DER ELEV CLEARS TAKEOFF MINIMUMS OBSTACLES."
        notes.append(f"RWY {rw} TAKEOFF MINIMUMS OBSTACLES: {body}")
    return notes


def takeoff_options(proc, initial):
    """Instrument takeoff minimums options (8260.46K §2-1-3.b, d(2), e(2), f).

    With ICA takeoff minimums obstacles controlling the CG (§2-1-3.f(2)) the
    §13-2-2.b(3)(a) ceiling and visibility, standard-with-CG and DER crossing
    options are given, each with the CG still needed beyond the ICA; otherwise
    the route CG alone (§2-1-3.f(3)). ``gradient_ft_nm`` is None for standard.
    """
    grad, until = proc["gradient_ft_nm"], proc["gradient_until_ft"]
    outside = proc.get("design", {}).get("outside_ica_gradient_ft_nm") or grad

    def option(kind, g, **extra):
        return {
            "kind": kind,
            "gradient_ft_nm": g if g > 200 else None,
            "until_ft": until if g > 200 else None,
            **extra,
        }

    tom = initial.get("takeoff_minimums_obstacles")
    ica = bool(tom) and initial["gradient_ft_nm"] >= outside
    options = []
    if ica and tom["visibility_sm"] is not None:
        options.append(
            option(
                "ceiling",
                outside,
                ceiling_ft=tom["ceiling_ft"],
                visibility_sm=tom["visibility_sm"],
            )
        )
    options.append(option("standard", grad))
    if ica and tom["der_crossing_ft"] is not None:
        options.append(option("der", outside, der_crossing_ft=tom["der_crossing_ft"]))
    return options


def takeoff_minimums(proc, initial, vcoa=None):
    """Takeoff minimums text after "RWY xx:" in the 8260.46K §2-1-3 format.

    A VCOA option is appended in the §2-1-3.e(3)(a) form.
    """
    text = []
    for o in takeoff_options(proc, initial) if proc is not None else []:
        climb = (
            f" WITH MINIMUM CLIMB OF {o['gradient_ft_nm']} FT/NM TO {o['until_ft']}"
            if o["gradient_ft_nm"]
            else ""
        )
        if o["kind"] == "ceiling":
            text.append(f"{o['ceiling_ft']}-{_sm(o['visibility_sm'])}{climb}")
        elif o["kind"] == "standard":
            text.append("STANDARD" + climb)
        else:
            text.append(
                f"STANDARD AND CROSSING DER {o['der_crossing_ft']} FT ABOVE DER ELEV "
                f"CLEARS TAKEOFF MINIMUMS OBSTACLES{climb}"
            )
    text = " OR ".join(text)
    if vcoa is not None:
        v = vcoa["vcoa"]
        visual = f"{v['ceiling_agl_ft']}-{_sm(v['visibility_sm'])} FOR VCOA"
        text = f"{text}, OR {visual}" if text else visual
    return text + "."


def design_departures(data, terrain, runway_ends_by_airport, airspace, candidates=None):
    """Screen all submitted runway ends, preserving rejected and unknown results."""
    stations = _stations(data, airspace)
    sea = data["terrain"]["ocean_world_y_m"]
    wanted = None if candidates is None else set(candidates)
    procedures = []
    runways = []
    for site in data["airports"]:
        field = site["name"]
        if wanted is not None and field not in wanted:
            continue
        ends = runway_ends_by_airport.get(field, [])
        if not ends:
            continue
        ends = [
            {
                **e,
                "elevation_ft": e["pavement_threshold_ft"]
                if e.get("pavement_threshold_ft") is not None
                else e.get("elevation_ft"),
                "der_elevation_ft": e["der_pavement_ft"]
                if e.get("der_pavement_ft") is not None
                else e.get("der_elevation_ft"),
            }
            for e in ends
        ]
        viable = [
            e
            for e in ends
            if e.get("elevation_ft") is not None
            and e.get("der_elevation_ft") is not None
        ]
        visual, vs_reason = (
            _vcoa(site, viable, terrain, stations, sea)
            if viable
            else (None, "No runway elevation.")
        )
        visual_ends = []
        visual_obstacles = []
        visual_notes = []
        visual_minimums = {}
        field_ft = airport_elevation(viable)
        for end in ends:
            rw = end["ident"]
            record = {"airport": field, "airport_ident": site["ident"], "runway": rw}
            result = None
            initial = _initial(end, terrain, field_ft)
            diverse = _diverse(end, field_ft, terrain)
            notes = _obstacle_notes(rw, initial)
            causes = Counter()
            checked = Counter()
            if initial["status"] != "checked":
                causes[initial["reason"]] += 1
            elif initial["gradient_ft_nm"] > MAX_CG:
                causes["Initial climb gradient exceeds 500 ft/NM."] += 1
            else:
                choices = []
                for station in stations.values():
                    if station["name"] == field:
                        continue
                    geom = _geometry(end, station)
                    if geom is None:
                        continue
                    change = abs(geom[-2])
                    dist = np.linalg.norm(geom[3] - geom[0]) / NM
                    choices.append((change > 15, change, dist, station, geom))
                # A successful simple route takes precedence over a routed turn.
                for turning, _, _, station, geom in sorted(
                    choices, key=lambda v: v[:3]
                ):
                    if result and (turning and result["format"] == "textual"):
                        break
                    checked["turning" if turning else "straight"] += 1
                    proc, reason = _instrument(
                        terrain, end, station, geom, initial, sea
                    )
                    if proc is None:
                        causes[reason] += 1
                        continue
                    if proc["gradient_ft_nm"] > 200 and visual is None:
                        causes[
                            "Nonstandard gradient lacks an assessed visual-climb alternative."
                        ] += 1
                        continue
                    rank = (
                        proc["gradient_ft_nm"],
                        proc["join"]["altitude_ft"],
                        abs(proc["turn_degrees"]),
                    )
                    if result is None or rank < result["_rank"]:
                        result = {**proc, "_rank": rank}
                if not result and site.get("vor"):
                    from bleakrock_charts.terminal.departure_radial import design_radial

                    checked["radial_dme"] = 1
                    radial = design_radial(site, end, terrain, initial, stations, sea)
                    if radial and (
                        radial["gradient_ft_nm"] == 200 or visual is not None
                    ):
                        result = {**radial, "_rank": ()}
                    else:
                        causes[
                            "Runway-aligned VOR radial and DME turn lacked a screened airway exit."
                        ] += 1
                if not result:
                    for _, _, _, station, geom in sorted(choices, key=lambda v: v[:3]):
                        checked["climb_in_hold"] += 1
                        proc, _ = _instrument(
                            terrain, end, station, geom, initial, sea, allow_hold=True
                        )
                        if proc and (
                            proc["gradient_ft_nm"] == 200 or visual is not None
                        ):
                            rank = (
                                proc["gradient_ft_nm"],
                                proc["join"]["altitude_ft"],
                                abs(proc["turn_degrees"]),
                            )
                            if result is None or rank < result["_rank"]:
                                result = {**proc, "_rank": rank}
                    if checked["climb_in_hold"] and not result:
                        causes[
                            "No protected level-hold entry and climb provided a usable airway connection."
                        ] += 1
            if result:
                del result["_rank"]
                result.update(
                    id=f"{site['ident']}-{rw}-{result['join']['ident']}-DEP",
                    title=f"{result['join']['name'].upper()} DEPARTURE",
                    airport=field,
                    airport_ident=site["ident"],
                    runway=rw,
                    runways=[rw],
                    instructions=result.get("instructions")
                    or _instrument_text(result, end),
                    obstacle_notes=notes,
                    # A DER crossing height is published only in the
                    # §2-1-3.c/d obstacle notes and takeoff minimums.
                    notes=[
                        "Courses use the simulator grid. Follow the charted route to the stated airway.",
                    ],
                )
                if result["gradient_ft_nm"] > 200:
                    visual_ends.append(rw)
                result["takeoff_options"] = takeoff_options(result, initial)
                result["takeoff_minimums"] = {
                    rw: takeoff_minimums(
                        result, initial, visual if rw in visual_ends else None
                    )
                }
                procedures.append(result)
                record.update(
                    status="instrument",
                    procedure_id=result["id"],
                    reason="Routed initial climb, facility track, climb and airway handoff passed the simulator screen.",
                )
            elif visual is not None and end in viable:
                visual_ends.append(rw)
                visual_minimums[rw] = takeoff_minimums(None, initial, visual)
                record.update(
                    status="visual-climb-only",
                    procedure_id=site["ident"] + "-VCOA",
                    reason=causes.most_common(1)[0][0]
                    if causes
                    else "No straight or turning instrument path qualified.",
                )
            else:
                record.update(
                    status="not-established",
                    reason=(causes.most_common(1)[0][0] + " " if causes else "")
                    + (vs_reason or "No usable departure."),
                )
            if rw in visual_ends:
                visual_notes.extend(notes)
                visual_obstacles.extend(
                    dict(runway=rw, **o) for o in initial["low_close_in"]
                )
            record.update(
                ica=initial,
                diverse=diverse,
                screened_routes=dict(checked),
                rejection_counts=dict(causes),
            )
            runways.append(record)
        if visual_ends:
            every = {e["ident"] for e in ends} <= set(visual_ends)
            label = (
                "VCOA ALL RWYS: " if every else f"VCOA RWY {', '.join(visual_ends)}: "
            )
            visual["instructions"] = [label + visual["instructions"][0]] + visual[
                "instructions"
            ][1:]
            visual.update(
                takeoff_minimums=visual_minimums,
                id=site["ident"] + "-VCOA",
                title=f"{field.upper()} VISUAL CLIMB",
                airport=field,
                airport_ident=site["ident"],
                runway=", ".join(visual_ends),
                runways=visual_ends,
                low_close_in=visual_obstacles,
                obstacle_notes=visual_notes,
                notes=[
                    "VMC required throughout the visual climb. Maintain visual contact with the airport and avoid terrain and obstacles.",
                    "The terminal procedure ends on the specified airway only. No instrument hold or diverse departure authorization.",
                ],
            )
            procedures.append(visual)
    return {
        "method": "Simulator conventional routed departures and routed VCOAs; FAA Order 8260.3G Chapters 3, 13. No unrestricted diverse departure or real-world approval.",
        "procedures": procedures,
        "runways": runways,
    }
