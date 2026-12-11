"""Evaluate the two altitude segments of a VOR dogleg on the registered terrain."""

import math

import numpy as np
from shapely.geometry import LineString

from bleakrock_charts.enroute.assessment import (
    FT,
    LOW_CEILING,
    NM,
    VOR_OUTER_SPLAY,
    _backward_climb,
    _radio,
    _up,
    radial_intersection,
    victor_clearance,
    victor_widths,
)


def radio_fix(name, stations, bearings, *, off_route=None):
    vertex = radial_intersection(stations[0], bearings[0], stations[1], bearings[1])
    if vertex is None:
        return None
    refs = []
    corners = []
    for i, s in enumerate(stations):
        p = np.array([s["x"], s["z"]])
        dis = np.linalg.norm(vertex - p) / NM
        dme = s.get("dme_available", False) and i != off_route
        refs.append(
            dict(
                station=s["name"],
                ident=s["ident"],
                radial=bearings[i],
                x=s["x"],
                z=s["z"],
                nm=float(dis),
                dme=dme,
                on_route=i != off_route,
            )
        )
        # The off-route radial is only a cross bearing, never a tracked course.
        if i != off_route:
            for h in (-4.5, 4.5):
                for k in (-3.6, 3.6):
                    c = radial_intersection(
                        s, bearings[i] + h, stations[1 - i], bearings[1 - i] + k
                    )
                    if c is None:
                        return None
                    corners.append(c)
        if dme:
            displayed = math.floor(dis + 0.5)
            error = max(0.5, 0.03 * displayed)
            tx = s["radio_elevation_m"] * FT
            dh = max(abs(tx), abs(LOW_CEILING - tx)) / (FT * NM)
            near = math.sqrt(max(0, (displayed - error) ** 2 - dh**2))
            for radius in (near, displayed + error):
                for offset in np.linspace(-4.5, 4.5, 11):
                    a = math.radians(bearings[i] + offset)
                    corners.append(
                        p + NM * radius * np.array([math.sin(a), math.cos(a)])
                    )
    angle = abs((bearings[0] - bearings[1] + 180) % 360 - 180)
    farther = max(r["nm"] for r in refs)
    required = 30 + min(15, max(0, farther - 30)) + max(0, farther - 45) / 2
    if min(angle, 180 - angle) < required or farther >= 49.6:
        return None
    return dict(
        name=name,
        ident=name,
        x=float(vertex[0]),
        z=float(vertex[1]),
        intersection=True,
        makeups=refs,
        divergence_deg=min(angle, 180 - angle),
        min_divergence_deg=required,
        _corners=np.array(corners),
    )


def dogleg_segments(stations, fix, bearings, grid, ocean, extra=None):
    points = np.array([[s["x"], s["z"]] for s in stations])
    vertex = np.array([fix["x"], fix["z"]])
    lengths = np.linalg.norm(vertex - points, axis=1)
    units = (vertex - points) / lengths[:, None]
    # This normal points from leg 1 to leg 2. The outer offset boundaries
    # meet at their miter on the perpendicular line through the changeover.
    normal = units[0] - units[1]
    normal /= np.linalg.norm(normal)
    corners = fix["_corners"]
    delta = np.asarray(corners) - vertex
    path = LineString([points[0], vertex, points[1]])
    longest = max(lengths) / NM
    # An outside miter extends the along-track distance by width * cot(angle/2).
    # Bound the splayed edge out to that corner when requesting terrain cells.
    angle = math.acos(np.clip(units[0] @ units[1], -1, 1))
    miter_run = 1 / math.tan(angle / 2)
    max_slope = VOR_OUTER_SPLAY * max(lengths) / min(lengths)
    if miter_run * max_slope >= 1:
        return []  # The extrapolated splay would not close at the outside miter.
    outer_limit = max(
        3,
        (longest * VOR_OUTER_SPLAY + 2 * grid.margin / NM * max_slope)
        / (1 - miter_run * max_slope),
    )
    window = grid.window(
        path.buffer(outer_limit * NM + grid.margin, join_style=2).bounds
    )
    if window is None:
        return []
    x, z, ground, obstacles, coarse = window
    side = (x - vertex[0]) * normal[0] + (z - vertex[1]) * normal[1]
    along, lateral = [], []
    for (px, pz), (ux, uz) in zip(points, units):
        dx, dz = x - px, z - pz
        t = dx * ux + dz * uz
        along.append(t / NM)
        # Only a terminating station has a semicircular end. At the bend
        # continue the straight offset lines until they meet the bisector.
        lateral.append(np.where(t < 0, np.hypot(dx, dz), np.abs(dx * uz - dz * ux)))
    # Widen the shorter radial toward the same protection as the longer one
    # at the bend. Continue the same splay through the outside miter.
    clearances = []
    distances = []
    for i, half in enumerate((side <= grid.margin, side >= -grid.margin)):
        along_nm = np.maximum(0, along[i] + grid.margin / NM)
        exposure = along_nm * max(lengths) / lengths[i]
        primary, outer = victor_widths(exposure)
        dist = np.maximum(0, lateral[i] - grid.margin) / NM
        clearances.append(
            np.where(
                half & (dist <= outer), victor_clearance(dist, primary, outer), -np.inf
            )
        )
        distances.append(dist)
    clearance = np.maximum(*clearances)
    lateral_nm = np.where(clearances[0] >= clearances[1], distances[0], distances[1])
    displacement = delta @ normal
    memberships = (
        side <= displacement.max() + grid.margin,
        side >= displacement.min() - grid.margin,
    )
    # At either published MEA, the bend must be identifiable on both radials
    # over its full displacement footprint. Include the primary corridor edge.
    radios = [
        dict(
            a=s,
            family="VOR",
            nm=np.linalg.norm(np.asarray(corners) - points[i], axis=1).max() / NM,
        )
        for i, s in enumerate(stations)
    ]
    result = []
    intervals = [(0, stations[0], fix, memberships[0])]
    if extra:
        cut, cross_station = extra
        q = (cut["_corners"] - points[1]) @ units[1] / NM
        cutdist = (
            np.linalg.norm([cut["x"] - points[1, 0], cut["z"] - points[1, 1]]) / NM
        )
        if not 0 < q.min() < cutdist < q.max() < lengths[1] / NM:
            return []
        intervals.extend(
            [
                (
                    1,
                    fix,
                    cut,
                    memberships[1] & (along[1] >= q.min() - grid.margin / NM),
                ),
                (
                    1,
                    cut,
                    stations[1],
                    memberships[1] & (along[1] <= q.max() + grid.margin / NM),
                ),
            ]
        )
        if (
            max(
                np.linalg.norm(
                    cut["_corners"]
                    - np.array([cross_station["x"], cross_station["z"]]),
                    axis=1,
                )
            )
            / NM
            >= 51
        ):
            return []
    else:
        intervals.append((1, fix, stations[1], memberships[1]))
    for i, start, end, member in intervals:
        s = stations[i]
        inside = np.isfinite(clearance) & member
        if not inside.any() or not np.isfinite(obstacles[inside]).all():
            return []
        iz, ix = np.nonzero(inside)
        dist = lateral_nm[inside]
        roc = clearance[inside]
        required = obstacles[inside] + roc
        k = int(np.argmax(required))
        moca = _up(required[k])
        signals = [radios[i]]
        if start is fix or end is fix:
            signals.append(radios[1 - i])
        if extra and (start is cut or end is cut):
            signals.append(
                dict(
                    a=cross_station,
                    family="VOR",
                    nm=float(
                        np.linalg.norm(
                            cut["_corners"] - [cross_station["x"], cross_station["z"]],
                            axis=1,
                        ).max()
                        / NM
                    ),
                )
            )
        mea = next(
            (
                h
                for h in range(moca, LOW_CEILING, 100)
                if all(_radio(rad, h, ocean, full_radial=True) for rad in signals)
            ),
            None,
        )
        if mea is None:
            return []
        t = along[i][inside]

        def crossing(at, sign):
            if at.get("intersection"):
                limit = np.max(sign * ((at["_corners"] - points[i]) @ units[i]) / NM)
            else:
                limit = 2
            miles = sign * t - limit - grid.margin / NM
            return _backward_climb(required, miles)

        sign = 1 if i == 0 else -1
        ground_ft = float(ground[inside][k])
        result.append(
            dict(
                start=start,
                end=end,
                station=s["name"],
                nm=math.hypot(start["x"] - end["x"], start["z"] - end["z"]) / NM,
                mea_ft=mea,
                moca_ft=moca,
                terrain_high_ft=_up(max(0, float(ground[inside].max()))),
                uses_coarse=bool(coarse[inside].any()),
                crossing_a=crossing(start, sign),
                crossing_b=crossing(end, -sign),
                controlling_cell=dict(
                    x=float(x[ix[k]]),
                    z=float(z[iz[k], 0]),
                    terrain_ft=round(ground_ft),
                    obstacle_ft=round(float(obstacles[inside][k])),
                    lateral_nm=round(float(dist[k]), 3),
                    roc_ft=math.ceil(float(roc[k])),
                    source="registered map cell maximum"
                    if coarse[inside][k]
                    else "native terrain or surveyed ocean",
                ),
            )
        )
    return result
