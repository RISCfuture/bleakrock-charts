"""Climb-out on an airport VOR radial to a DME turn, then direct to an airway."""

import math

import numpy as np
from shapely import intersects_xy
from shapely.geometry import Point, Polygon

from bleakrock_charts.terminal.departure import (
    FT,
    MAX_CG,
    NM,
    _bearing,
    _delta,
    _halfwidth,
    _handoff,
    _ica_area,
    _join,
    _join_altitude,
    _pcg,
    _radio_reaches,
    _seg_dist,
    _vec,
    _wp,
)


def design_radial(site, end, terrain, initial, stations, sea):
    if (
        not site.get("vor")
        or initial["status"] != "checked"
        or initial["gradient_ft_nm"] > MAX_CG
    ):
        return None
    local = np.array([site["vor_x"], site["vor_z"]])
    source = {"family": "VOR", "height_m": site["vor_elevation_m"]}
    p, u, _, finish, ica = _ica_area(end)
    radial = round(end["course"]) % 360 or 360
    along = _vec(radial)
    normal = _vec(radial + 90)
    # Start with a runway-aligned radial and an explicit 15-degree intercept.
    # Only use this design where early and late intercepts remain on one side.
    offset = float((finish - local) @ normal)
    if abs(offset) > 0.25 * NM or float((p - local) @ normal) * offset < 0:
        return None
    intercept = (radial + (15 if offset < 0 else -15)) % 360 or 360
    intercept_range = (finish - local) @ along + abs(offset) / math.tan(
        math.radians(15)
    )
    capture = local + intercept_range * along
    if np.linalg.norm(capture - p) > 9 * NM:
        return None
    edges = [np.array(v) for v in ica.exterior.coords]
    base = end["der_elevation_ft"]
    drp = p + (2000 / FT - end["length_m"]) * u
    best = None
    # Integral DME gives reproducible cockpit fixes, including the slant-range correction.
    for distance in (6, 9, 12, 15, 18):
        q = local + distance * NM * along
        if (q - capture) @ along < 2 * NM:
            continue
        wa = _halfwidth(source, intercept_range / NM)
        wb = _halfwidth(source, distance + 1)
        start = capture
        long = Polygon(
            [start - wa * normal, start + wa * normal, q + wb * normal, q - wb * normal]
        )
        splay = 2 * NM * math.tan(math.radians(30)) + 500 / FT
        intercept_area = Polygon(
            [
                p - 500 / FT * normal,
                p + 500 / FT * normal,
                finish + splay * normal,
                finish - splay * normal,
            ]
        )
        first = long.union(intercept_area).convex_hull
        vals = terrain.samples(first)
        if vals is None or not _radio_reaches(source, distance + 2, base, sea):
            continue
        x, z, h = vals
        away = _seg_dist(x, z, drp, p)
        for a, b in zip(edges, edges[1:]):
            np.minimum(away, _seg_dist(x, z, a, b), out=away)
        outside = ~intersects_xy(ica, x, z)
        credit = np.maximum(0, away - terrain.margin) / NM
        # Apply the selected gradient from the DER on this straight, outward
        # course. Cap credit at both actual along-track advancement and the
        # two-mile ICA plus the shortest §13-3-5 distance past its boundary.
        advancement = ((x - p[0]) * u[0] + (z - p[1]) * u[1] - terrain.margin) / NM
        credit = np.maximum(0, np.minimum(2 + credit, advancement))
        first_gradient = np.max(
            np.where(
                outside, np.maximum(0, h - base) / (0.76 * np.maximum(credit, 1e-5)), 0
            )
        )
        if first_gradient > MAX_CG:
            continue
        # One NM exceeds 0.5 NM DME tolerance plus worst slant displacement
        # below Class A at the selected ranges; calculate the latter explicitly.
        vertical = max(
            abs(18000 - source["height_m"] * FT), abs(base - source["height_m"] * FT)
        ) / (NM * FT)
        tol = (
            max(0.5, 0.03 * distance)
            + distance
            - math.sqrt(max(0, distance**2 - vertical**2))
        )
        # Early-turn allowance includes DME displacement and full lateral OEA.
        displacement = wb / NM + tol
        d1 = max(0, float((q - finish) @ along) / NM - displacement)
        for st in stations.values():
            if st["name"] == site["name"]:
                continue
            dest = np.array([st["x"], st["z"]])
            inbound = _bearing(dest - q)
            delta = _delta(radial, inbound)
            if abs(delta) > 119 or np.linalg.norm(dest - q) < 5 * NM:
                continue
            exits = _handoff(st, inbound)
            length = np.linalg.norm(dest - q) / NM
            # Four NM encloses both 120 KIAS radii including the high altitude
            # outside radius, around every early and late fix position.
            ring = Point(*q).buffer((displacement + 4.05) * NM, quad_segs=32)
            shape = ring.union(_pcg(q, dest, st)).convex_hull
            if not _radio_reaches(st, length + displacement + 4.05, base, sea):
                continue
            later = terrain.samples(shape)
            if later is None:
                continue
            xx, zz, hh = later
            d2 = d1 + np.maximum(
                0,
                np.hypot(xx - q[0], zz - q[1]) / NM
                - displacement
                - 4.05
                - terrain.margin / NM,
            )
            g = np.max(np.maximum(0, hh - base - 303.8) / (0.76 * np.maximum(d2, 1e-5)))
            if g > MAX_CG:
                continue
            minimum = max(float(h.max()), float(hh.max())) + 2000
            # Earliest possible path via any point in the DME turn area.
            early = max(0.1, d1 + 2 + length - displacement - 4.05 - 2)
            for ex in exits:
                alt = _join_altitude(terrain, st, inbound, ex, minimum)
                if alt is None or alt >= 18000:
                    continue
                grad = int(
                    math.ceil(
                        max(
                            200,
                            initial["gradient_ft_nm"],
                            first_gradient,
                            g,
                            (alt - base) / early,
                        )
                        / 5
                    )
                    * 5
                )
                if grad > MAX_CG:
                    continue
                rank = (grad, alt, distance)
                if best and rank >= best[0]:
                    continue
                side = "right" if delta > 0 else "left"
                local_id = site["ident"]
                fixname = f"{local_id} {distance} DME"
                join = _join(st, ex, alt)
                instructions = [
                    f"Climb on runway course {round(end['course']) % 360 or 360:03d}°G to {math.ceil(base + 400):,} ft MSL, then heading {intercept:03d}°G to intercept {local_id} R-{radial:03d} outbound.",
                    f"At {fixname}, turn {side} direct {st['ident']} {st['family']}. Maximum 120 KIAS through the turn.",
                    f"Maintain at least {grad} ft/NM to {alt:,} ft MSL. Cross {st['ident']} at or above {alt:,} ft MSL, then join {ex['airway']} toward {ex['toward']}.",
                ]
                best = (
                    rank,
                    {
                        "kind": "instrument",
                        "format": "graphic",
                        "course_deg": round(end["course"]) % 360 or 360,
                        "speed_limit_kt": 120,
                        "turn_direction": side,
                        "turn_degrees": round(delta, 1),
                        "gradient_ft_nm": grad,
                        "gradient_until_ft": alt,
                        "initial_turn_altitude_ft": math.ceil(base + 400),
                        "join": join,
                        "waypoints": [
                            _wp("DER", p, elevation_ft=round(base)),
                            _wp("400 FT", finish, altitude_ft=math.ceil(base + 400)),
                            _wp(
                                fixname,
                                q,
                                radial_deg=radial,
                                dme_nm=distance,
                                facility=local_id,
                            ),
                            _wp(st["ident"], dest, altitude_ft=alt),
                        ],
                        "instructions": instructions,
                        "low_close_in": initial["low_close_in"],
                        "design": {
                            "path_kind": "outbound VOR radial / DME turn and direct facility",
                            "ica": initial,
                            "first_leg_gradient_ft_nm": math.ceil(first_gradient),
                            "second_leg_gradient_ft_nm": math.ceil(g),
                            "dme_displacement_nm": round(tol, 2),
                            "join_distance_credit_nm": round(early, 2),
                            "origin_facility": dict(
                                ident=local_id,
                                frequency=site["vor"],
                                x=local[0],
                                z=local[1],
                            ),
                        },
                    },
                )
    return best[1] if best else None
