"""Daylight Category A visual-circuit feasibility in the simulator's weather envelope."""

import math

import numpy as np

FT = 1 / 0.3048
NM = 1852.0
SM = 1609.344
DEG = math.pi / 180


def _route(end, side, car, orbit):
    cr = end["course"] * DEG
    along = np.array([math.sin(cr), math.cos(cr)])
    across = side * np.array([along[1], -along[0]])
    ltp = np.array([end["x"], end["z"]])
    length = end["length_m"] / NM
    # 80 KIAS, ISA+15 at the circling altitude. Bank is at most 25 degrees.
    radius = min(0.44, (car - 0.12) / 2.3)
    extension = max(
        0, math.sqrt(max(0, (car - 0.12) ** 2 - (2 * radius) ** 2)) - radius
    )
    pts = []

    def line(a, b):
        n = max(2, math.ceil(np.linalg.norm(np.array(a) - b) * NM / 15))
        pts.extend(np.linspace(a, b, n, endpoint=False))

    def arc(center, low, high):
        angles = np.linspace(
            low, high, math.ceil((high - low) * radius * NM / 15), endpoint=False
        )
        pts.extend(
            np.column_stack(
                [
                    center[0] + radius * np.sin(angles),
                    center[1] - radius * np.cos(angles),
                ]
            )
        )

    if orbit:
        arc((0, radius), 0, 2 * math.pi)
    line((0, 0), (length + extension, 0))
    arc((length + extension, radius), 0, math.pi)
    line((length + extension, 2 * radius), (-extension, 2 * radius))
    arc((-extension, radius), math.pi, 2 * math.pi)
    line((-extension, 0), (0, 0))
    pts.append((0, 0))
    local = np.array(pts)
    return (
        ltp + NM * (local[:, 0, None] * along + local[:, 1, None] * across),
        local,
        radius,
    )


def _terrain_under(grid, xy):
    west, south = xy.min(axis=0)
    east, north = xy.max(axis=0)
    margin = grid.spacing
    window = grid.window(
        (west - 3 * margin, south - 3 * margin, east + 3 * margin, north + 3 * margin)
    )
    if window is None:
        return None
    x, z, _, top, _ = window
    ix = np.rint((xy[:, 0] - x[0]) / grid.spacing).astype(int)
    iz = np.rint((xy[:, 1] - z[0, 0]) / grid.spacing).astype(int)
    # Check the track plus a cell to either side, including modeled stock obstructions.
    return np.maximum.reduce(
        [top[iz + j, ix + i] for i in (-1, 0, 1) for j in (-1, 0, 1)]
    )


def _runway_sight(grid, route, end):
    # Along the visual path, test line of sight to three reference points on
    # the landing surface. Reuse the resulting minimum observer altitudes.
    ids = np.unique(np.r_[np.arange(0, len(route), 5), len(route) - 1])
    origins = route[ids]
    runway = np.array([end["x"], end["z"]])
    der = np.array([end["der_x"], end["der_z"]])
    result = np.full(len(ids), np.inf)
    u = np.linspace(0, 1, 241)
    west, south = np.vstack((route, runway, der)).min(axis=0)
    east, north = np.vstack((route, runway, der)).max(axis=0)
    s = grid.spacing
    window = grid.window((west - 2 * s, south - 2 * s, east + 2 * s, north + 2 * s))
    if window is None:
        return ids, result
    x, z, _, top, _ = window
    for part in (0, 0.5, 1):
        pt = runway + part * (der - runway)
        target = (
            end["elevation_ft"]
            + part
            * (
                (end.get("der_elevation_ft") or end["elevation_ft"])
                - end["elevation_ft"]
            )
            + 10
        )
        ray = origins[:, None, :] + (pt - origins)[:, None, :] * u[None, :, None]
        ix = np.rint((ray[:, :, 0] - x[0]) / s).astype(int)
        iz = np.rint((ray[:, :, 1] - z[0, 0]) / s).astype(int)
        h = top[iz, ix]
        far = (1 - u)[None, :] * np.linalg.norm(pt - origins, axis=1)[:, None] > 2 * s
        required = (h - u * target) / np.maximum(1e-9, 1 - u)
        required = np.where(
            far & np.isfinite(h), required, np.where(far, np.inf, -np.inf)
        )
        result = np.minimum(result, np.max(required, axis=1))
    return ids, result


def check_circuit(procedure, ends, grid, cache):
    m = procedure["minima"]
    mda = m["mda_ft"]
    if m["visibility_sm"] * SM > 10000:
        return None, "weather visibility exceeds 10 km"
    altitude = max(mda, mda - m["hat_ft"] + 1000)
    tas = (
        80
        * 171233
        * math.sqrt(303 - 0.00198 * altitude)
        / (288 - 0.00198 * altitude) ** 2.628
    )
    speed_ms = tas * 0.514444
    # Single circuit, optionally preceded by one visual orbit in calm air.
    # Keep a stable 3.5-degree maximum or 500 ft/min, whichever is more restrictive.
    gradient = min(math.tan(3.5 * DEG) * FT, 500 / 60 / speed_ms)
    car_tas = 90 / 80 * tas
    car = max(1.30, 2 * (car_tas + 25) ** 2 / (math.tan(25 * DEG) * 68625.4) + 0.4)
    car = math.floor(car * 20) / 20
    candidates = []
    mp = next(f for f in procedure["fixes"] if f["role"] == "MAP")
    map_xy = np.array([mp["x"], mp["z"]])
    for end in ends:
        if end.get("elevation_ft") is None:
            continue
        runway = np.array([end["x"], end["z"]])
        delta = runway - map_xy
        join_range = np.linalg.norm(delta)
        join_vis = math.hypot(join_range, (mda - end["elevation_ft"]) / FT) / SM
        if join_vis > 10000 / SM:
            continue
        key = ("join", tuple(map_xy), end["x"], end["z"])
        if key not in cache:
            u = np.linspace(0, 1, max(3, math.ceil(join_range / 16) + 1))
            xy = map_xy + u[:, None] * delta
            obstacles = _terrain_under(grid.fine, xy)
            cache[key] = (u, obstacles)
        u, obs = cache[key]
        if obs is None or not np.isfinite(obs).all() or obs.max() + 300 > mda:
            continue
        # Check that a visible runway reference exists at the MAP. Each ray
        # targets a different part of the modeled runway, 10 ft above pavement.
        sight = False
        for part in (0, 0.5, 1):
            target = runway + part * (np.array([end["der_x"], end["der_z"]]) - runway)
            sk = ("sight", tuple(map_xy), tuple(target))
            if sk not in cache:
                fraction = np.linspace(
                    0, 1, max(3, math.ceil(np.linalg.norm(target - map_xy) / 16) + 1)
                )
                tops = _terrain_under(
                    grid.fine, map_xy + fraction[:, None] * (target - map_xy)
                )
                cache[sk] = (fraction, tops)
            fraction, tops = cache[sk]
            if tops is None or not np.isfinite(tops).all():
                continue
            sight_target = (
                end["elevation_ft"]
                + part
                * (
                    (end.get("der_elevation_ft") or end["elevation_ft"])
                    - end["elevation_ft"]
                )
                + 10
            )
            # Drop the last two grid postings at the target pavement.
            if np.all(
                tops[:-2] <= (mda * (1 - fraction) + sight_target * fraction)[:-2]
            ):
                sight = True
                break
        if not sight:
            continue
        for orbit in (False, True):
            for side in (-1, 1):
                key = (procedure["airport"], end["ident"], car, side, orbit)
                if key not in cache:
                    xy, local, radius = _route(end, side, car, orbit)
                    top = _terrain_under(grid.fine, xy)
                    remain = np.cumsum(
                        np.r_[0, np.linalg.norm(np.diff(xy[::-1], axis=0), axis=1)]
                    )[::-1]
                    off = (
                        np.hypot(
                            local[:, 0] - np.clip(local[:, 0], 0, end["length_m"] / NM),
                            local[:, 1],
                        )
                        * NM
                    )
                    cache[key] = (remain, off, radius, top, xy)
                remain, off, radius, obstacles, xy = cache[key]
                if obstacles is None or not np.isfinite(obstacles).all():
                    continue
                if math.degrees(math.atan(speed_ms**2 / (9.80665 * radius * NM))) > 25:
                    continue
                threshold_ft = end["elevation_ft"]
                if mda > threshold_ft + 40 + gradient * remain[0]:
                    continue
                # Fly level until a stable descent is possible. Protect the model
                # track by 75 ft away from the landing end, tapering to zero within 0.4 NM.
                heights = np.minimum(mda, threshold_ft + 40 + gradient * remain)
                spare = heights - obstacles - 75 * np.clip(remain / (0.4 * NM), 0, 1)
                if np.min(spare) < 0:
                    continue
                sight_key = ("circuit sight", key)
                if sight_key not in cache:
                    cache[sight_key] = _runway_sight(grid.fine, xy, end)
                ids, required = cache[sight_key]
                if np.any(heights[ids] < required):
                    continue
                visual_range = np.max(
                    np.hypot(off, np.maximum(0, heights - threshold_ft) / FT)
                )
                vis = max(
                    m["visibility_sm"],
                    math.ceil(max(visual_range / SM, join_vis) * 4) / 4,
                )
                if vis > 3:
                    vis = math.ceil(vis)
                if vis * SM > 10000:
                    continue
                candidates.append(
                    (
                        orbit,
                        vis,
                        -float(np.min(spare)),
                        end["ident"],
                        side,
                        float(remain[0] / NM),
                        car,
                        round(join_range / NM, 2),
                    )
                )
    if not candidates:
        return None, "no terrain-clear normal Category A circuit within visual area"
    orbit, vis, _, end, side, length, radius, join_nm = min(candidates)
    return {
        "example_runway": end,
        "turns": "right" if side > 0 else "left",
        "one_extra_orbit": orbit,
        "path_nm": round(length, 2),
        "radius_nm": radius,
        "map_to_circuit_nm": join_nm,
        "runway_visible_from_map": True,
        "circuit_sight_sample_m": 75,
        "speed_kias": 80,
        "true_airspeed_kt": round(tas, 1),
        "descent_fpm_max": 500,
        "visibility_sm": vis,
    }, None
