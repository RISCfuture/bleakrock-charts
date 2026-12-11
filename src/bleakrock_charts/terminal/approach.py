"""Conventional simulator approaches, in metres horizontally and feet MSL vertically."""

import copy
import math
from collections import Counter

import numpy as np
from shapely.geometry import LineString, MultiPoint, Point, Polygon

from bleakrock_charts.data.catalog import TERMINAL
from bleakrock_charts.frequencies import mhz
from bleakrock_charts.terminal.visual import check_circuit

NM = 1852.0
FT = 1 / 0.3048
FNM = NM * FT
SM = 1609.344
DEG = math.pi / 180
# Appendix C caps the base at 250 ft. Use maximum adjustments on every approach.
FINAL_ROC = 250 + 250
INTER_ROC = 500 + 320
HOLD_ROC = 1000 + 380
# Table 2-6-1, Category A 81-90 kt.
MAX_VDA_CAT_A = 5.70
# Table 3-4-1 standard NPA alternate minimums.
STANDARD_ALTERNATE = (800, 2)


def up(value, step=100):
    return int(math.ceil(value / step) * step)


def excess_length_roc(final_nm, stepdown_to_map_nm=None):
    """Order 8260.3G ¶3-2-2.d, formula 3-2-5: 5 ft per 0.1 NM of PFAF-to-MAP
    length over 6 NM, added to the final primary ROC before rounding.

    ``stepdown_to_map_nm`` gives the exception: between a stepdown fix and
    the MAP the basic ROC applies when that remaining length is under 6 NM.
    """
    if stepdown_to_map_nm is not None and stepdown_to_map_nm < 6:
        return 0.0
    return 50 * max(0.0, final_nm - 6)


def alternate_minima(hat_ft, visibility_sm):
    """Order 8260.3G ¶3-4-1 and 8260.19K ¶8-6-12.b(4) for one category.

    The alternate ceiling is the approach height rounded up to 100 ft. When
    neither ceiling nor visibility exceeds Table 3-4-1 (800-2), no numeric
    alternate minimums are published and the entry is "Standard".
    """
    ceiling = up(hat_ft)
    standard = ceiling <= STANDARD_ALTERNATE[0] and (
        visibility_sm <= STANDARD_ALTERNATE[1]
    )
    return {
        "alternate_standard": standard,
        "alternate_ceiling_ft": None if standard else max(800, ceiling),
        "alternate_visibility_sm": None
        if standard
        else max(STANDARD_ALTERNATE[1], visibility_sm),
    }


def surfaces(ends):
    """Landing surfaces as (threshold, far end, half width in m) per runway end.
    An end without departure-end coordinates is treated as a point."""
    out = []
    for e in ends:
        a = pos(e)
        b = np.array([e["der_x"], e["der_z"]], float) if "der_x" in e else a
        out.append((a, b, float(e.get("width_m", 0.0)) / 2))
    return out


def surface_distance_nm(xy, ends):
    """Distance from a point to the nearest edge of any usable landing surface."""
    p = Point(np.asarray(xy, float))
    best = math.inf
    for a, b, half in surfaces(ends):
        line = LineString([a, b]) if np.any(a != b) else Point(a)
        best = min(best, max(0.0, line.distance(p) - half))
    return best / NM


def on_airport(st, ends):
    """Order 8260.3G ¶4-1-1: a facility within 1 NM of the nearest portion of
    the landing runway (straight-in) or usable landing surface (circling)."""
    return surface_distance_nm(pos(st), ends) <= 1.0


def first_surface_along_nm(start, course, ends, limit_nm=30):
    """Distance along a course from ``start`` to the first landing surface it
    crosses, or None when the course meets no surface."""
    ray = LineString([start, shift(start, course, limit_nm)])
    best = None
    for a, b, half in surfaces(ends):
        geom = (LineString([a, b]) if np.any(a != b) else Point(a)).buffer(
            max(half, 1.0)
        )
        hit = ray.intersection(geom)
        if hit.is_empty:
            continue
        parts = getattr(hit, "geoms", [hit])
        d = min(ray.project(Point(c)) for g in parts for c in g.coords)
        best = d if best is None else min(best, d)
    return None if best is None else best / NM


def pt_mda_allowance(distance_nm, pt_nm=5):
    """Order 8260.3G ¶4-2-4.d (applied by ¶6-2-4.d): maximum PT completion
    altitude above MDA, 1,000 ft for a 5 NM PT (1,500 ft for 10 NM), less
    25 ft for each tenth of a mile (or part) the applicable distance exceeds 2 NM."""
    base = 1000 if pt_nm <= 5 else 1500
    tenths = max(0, math.ceil(round((distance_nm - 2) * 10, 6)))
    return max(0, base - 25 * tenths)


def pt_distance_straight_nm(st, end, course):
    """¶4-2-4.d(1): facility to where the FAC meets the extended centerline; the
    3,000 ft point when that is not within 5,200 ft of the threshold."""
    v, w = unit(course), unit(end["course"])
    cross = v[0] * w[1] - v[1] * w[0]
    delta = pos(st) - pos(end)
    point = shift(pos(end), end["course"], -3000 / FNM)
    if abs(cross) > 1e-6:
        t = (delta[0] * v[1] - delta[1] * v[0]) / cross
        if -5200 / FT <= t <= 0:
            point = pos(end) + w * t
    return float(np.linalg.norm(point - pos(st))) / NM


def pt_distance_circling_nm(st, ends, course, pt_nm=5):
    """¶4-2-4.d(2): facility to where the FAC meets the first usable landing
    surface; otherwise facility to the FAC point as far from the PT completion
    point as the nearest landing surface (no reduction when that exceeds the PT
    distance)."""
    start = shift(pos(st), course, -pt_nm)
    along = first_surface_along_nm(start, course, ends, pt_nm + 5)
    if along is not None:
        return abs(along - pt_nm)
    nearest = surface_distance_nm(start, ends)
    return 0.0 if nearest >= pt_nm else pt_nm - nearest


def quarter_sm(miles):
    """Round a visibility in statute miles up to the next quarter mile."""
    # Round away binary noise first so an exact quarter is not bumped upward.
    return math.ceil(round(miles * 4, 9)) / 4


def sea_offset_ft(data):
    """The game's ocean world height, which the VOR horizon test adds to MSL heights."""
    return data["terrain"]["ocean_world_y_m"] * FT


def circling_vda(faf_ft, cmda_ft, faf_xy, map_xy, thresholds, steps=()):
    """Descent angle to the circling MDA (8260.3G ¶2-6-4.d, formula 2-6-3).

    The descent must be complete by the MAP and no later than the first usable
    landing surface (the circling FEP of ¶2-6-4.b), so the shorter of the
    fix-to-MAP and fix-to-nearest-landing-surface distances is used. This is
    the conservative reading of the PFAF-to-CMDA angle for the 5.70 degree
    Category A limit. ``steps`` holds (altitude, position) for each final
    stepdown fix; ¶2-6-4.e(2) requires the angle from each to be within the
    maximum too, and the greatest angle is returned.
    """

    def angle(alt, xy):
        xy = np.asarray(xy, float)
        run_nm = min(
            np.linalg.norm(np.asarray(map_xy) - xy) / NM,
            surface_distance_nm(xy, thresholds),
        )
        return math.degrees(math.atan2(alt - cmda_ft, max(run_nm, 1e-9) * FNM))

    return max(angle(alt, xy) for alt, xy in [(faf_ft, faf_xy), *steps])


def straight_in_map_ok(map_xy, end, path_nm):
    """A straight-in MAP must lie at or before the threshold and no farther out
    than the modeled visual descent point (``path_nm`` from the threshold)."""
    offset = np.asarray(map_xy, dtype=float) - pos(end)
    along = float(offset @ unit(end["course"])) / NM
    if along > 0:
        return False
    return float(np.linalg.norm(offset)) / NM <= path_nm + 0.05


def unit(course):
    return np.array([math.sin(course * DEG), math.cos(course * DEG)])


def bearing(vec):
    return math.degrees(math.atan2(vec[0], vec[1])) % 360


def diff(a, b):
    return (a - b + 180) % 360 - 180


def pos(rec):
    return np.array([rec["x"], rec["z"]], dtype=float)


def shift(at, track, nm):
    return at + unit(track) * nm * NM


def trap(a, b, wa, wb, track):
    cross = unit(track + 90) * NM
    return Polygon([a - wa * cross, a + wa * cross, b + wb * cross, b - wb * cross])


def station(site, family):
    key = family.lower()
    return {
        "name": site["name"],
        "ident": site["ident"],
        "family": family,
        "frequency": site[key],
        "x": site.get(key + "_x", site["x"]),
        "z": site.get(key + "_z", site["z"]),
        "elevation_ft": site.get(key + "_elevation_m", site["elevation_m"]) * FT,
        "range_nm": site.get("ndb_range_nm") if family == "NDB" else None,
    }


def broad_grid(terrain):
    if not hasattr(terrain, "native") or terrain.spacing >= 256:
        return terrain
    grid = copy.copy(terrain)
    h, w = terrain.native.shape
    n = 16
    grid.block = n
    grid.spacing = grid.step * n
    grid.margin = grid.spacing / math.sqrt(2)
    grid.values = grid.native.reshape(h // n, n, w // n, n).max((1, 3))
    return grid


def field_ends(data, ends):
    if ends:
        return ends
    raise ValueError(
        "Approach screening needs verified threshold ends, courses and elevations."
    )


def hold_bounds(point, inbound, side, distance_nm, cap_ft=10000, climb=False):
    """Holding protection for a pattern restricted to 175 KIAS.

    With ``climb`` the area is sized for a climb-in-hold: 8260.3G ¶16-7-2.a
    requires the 200 KIAS pattern at 6000 ft and below and the 230 KIAS
    pattern above 6000 ft for holds restricted to 175 KIAS.
    """
    # Table 16-6-1. Bounds enclose the manual template, including its entry lobes.
    # Include both outward arc bulges on all sides. L is the holding fix.
    # A centered radius equal to the total pattern diagonal would also work, but
    # loses the marked longitudinal asymmetry of an inbound course to the fix.
    col = 0 if distance_nm < 15 else 1 if distance_nm < 30 else 2
    # Restricted 175 kt patterns, Table 16-3-1. Altitude ceilings are inclusive.
    levels = [
        (6000, (4, 4, 4)),
        (8000, (4, 4, 5)),
        (10000, (4, 5, 6)),
        (12000, (5, 6, 7)),
        (14000, (6, 7, 8)),
    ]
    if climb:
        # Table 16-3-1: 200 KIAS through 6000 ft, then the 230 KIAS rows.
        levels = [
            (2000, (4, 4, 5)),
            (4000, (4, 5, 6)),
            (6000, (5, 6, 7)),
            (8000, (8, 9, 10)),
            (10000, (9, 10, 11)),
            (12000, (9, 10, 11)),
            (14000, (10, 11, 12)),
            (16000, (12, 13, 14)),
        ]
    pattern = next(numbers[col] for limit, numbers in levels if cap_ft <= limit)
    dims = {
        4: (4.5, 4.3, 5.6, 3.5, 5.3),
        5: (4.9, 4.5, 6.1, 3.8, 5.7),
        6: (5.6, 4.8, 6.5, 4.2, 6.4),
        7: (6, 6.6, 8.2, 4.6, 7.2),
        8: (6.5, 6.8, 9.3, 4.9, 7.7),
        9: (7.0, 7.0, 9.7, 5.3, 8.3),
        10: (7.6, 7.3, 10.4, 5.7, 8.9),
        11: (8.0, 7.5, 11.1, 6.2, 9.6),
        12: (8.7, 7.8, 11.7, 6.5, 10.2),
        13: (9.2, 8.6, 12.1, 7.0, 10.9),
        14: (9.9, 8.9, 12.8, 7.5, 11.6),
    }
    al, lm, mg, li, me = dims[pattern]
    front = shift(point, inbound, al)
    aft = shift(point, inbound, -lm - mg)
    side_vec = unit(inbound + 90) * (1 if side == "right" else -1) * NM
    box = Polygon(
        [
            front + side_vec * me,
            aft + side_vec * me,
            aft - side_vec * li,
            front - side_vec * li,
        ]
    )
    return box.buffer((2 + max(0.7, dme_error(distance_nm) + 0.2)) * NM, quad_segs=16)


def level_hold(grid, point, inbound, distance, min_alt=0, st=None):
    best = None
    for side in ("right", "left"):
        for cap in (6000, 8000, 10000, 12000, 14000):
            if cap < min_alt:
                continue
            area = hold_bounds(point, inbound, side, distance, cap)
            if st is not None and st["family"] == "VOR":
                cone = max(0, cap - st["elevation_ft"]) / FT / math.tan(35 * DEG)
                away = (point - pos(st)) @ unit(inbound) > 0
                clearance = area.distance(Point(pos(st))) if away else distance * NM
                if clearance < cone + max(0.7, dme_error(distance)) * NM:
                    continue
            h = peak(grid, area, HOLD_ROC)
            if h is None:
                break
            if max(min_alt, h) <= cap:
                record = (max(min_alt, h), side, cap)
                if best is None or record[0] < best[0]:
                    best = record
                break
    return best


def dme_error(d_nm):
    return max(0.5, 0.03 * abs(d_nm))


def published_dme(point, st, altitude):
    return round(
        math.hypot(
            np.linalg.norm(point - pos(st)) / NM, (altitude - st["elevation_ft"]) / FNM
        ),
        1,
    )


def fix(role, label, point, alt, description):
    return {
        "role": role,
        "label": label,
        "x": round(float(point[0]), 2),
        "z": round(float(point[1]), 2),
        "altitude_ft": alt,
        "description": description,
    }


def course_leg(kind, a, b, alt):
    v = pos(b) - pos(a)
    return {
        "kind": kind,
        "course_deg": round(bearing(v), 1),
        "distance_nm": round(float(np.linalg.norm(v) / NM), 2),
        "points": [[a["x"], a["z"]], [b["x"], b["z"]]],
        "altitude_ft": alt,
    }


def can_receive(st, pts, lo, hi, sea_offset):
    far = max(np.linalg.norm(p - pos(st)) / NM for p in pts)
    far_slant = math.hypot(
        far, max(abs(lo - st["elevation_ft"]), abs(hi - st["elevation_ft"])) / FNM
    )
    if st["family"] == "NDB":
        return far_slant < (st["range_nm"] or 0)
    horizon = 1.23 * (
        math.sqrt(max(0, lo + sea_offset))
        + math.sqrt(max(0, st["elevation_ft"] + sea_offset))
    )
    return far_slant < horizon


def peak(grid, poly, roc):
    top = grid.peak(poly)
    if top is None:
        return None
    return up(top + roc)


def named_routes(airspace):
    access = {}
    if isinstance(airspace, dict):
        features = airspace.get("features", [])
        if not features:
            features = airspace.get("routes", airspace.get("legs", []))
        for ft in features:
            p = ft.get("properties", ft)
            if p.get("mea_ft") is None:
                continue
            for name in (p.get("from"), p.get("to"), p.get("a"), p.get("b")):
                if isinstance(name, dict):
                    name = name.get("name")
                if name:
                    access.setdefault(name, []).append(
                        (
                            p.get("id")
                            or p.get("name")
                            or p.get("route")
                            or p.get("airway"),
                            p["mea_ft"],
                        )
                    )
    return access


def feeder(st, target, grid, access):
    """A flyable course from an airway station, DME/radial or direct to NDB."""
    if st["name"] not in access:
        return None
    candidates = [(a, h) for a, h in access[st["name"]] if a]
    if not candidates:
        return None
    best = min(candidates, key=lambda t: t[1])
    dist = np.linalg.norm(target - pos(st)) / NM
    peak_ft = peak(
        grid, LineString([pos(st), target]).buffer(6 * NM, cap_style="round"), 2000
    )
    if peak_ft is None:
        return None
    return best[0], max(peak_ft, best[1]), dist, peak_ft


def visual_min(grid, end, fac, mda, circling=False):
    # Daylight-only scenario; explicitly screen the 20:1 and 34:1 visual fans.
    cr = end["course"]
    hd = end["elevation_ft"]
    origin = shift(pos(end), cr, -200 / FNM)
    distance = max(10000 / FNM, (mda - hd) / (math.tan(3 * DEG) * FNM))
    if circling:
        distance = 10000 / FNM
    ext = shift(origin, cr, -distance)
    wide = 200 / FNM + 0.15 * distance + distance * abs(math.sin(diff(fac, cr) * DEG))
    surface = trap(origin, ext, 200 / FNM, wide, cr)
    sample = grid.fine.samples(surface)
    if sample is None:
        return "unknown"
    x, z, t = sample
    d = (
        np.maximum(
            0,
            (origin[0] - x) * unit(cr)[0]
            + (origin[1] - z) * unit(cr)[1]
            - grid.fine.margin,
        )
        * FT
    )
    if np.any(t > hd + d / 20):
        return "20:1 penetration"
    if np.any(t > hd + d / 34):
        return "34:1 penetration"
    return "clear"


def straight_missed(grid, map_pt, course, length, width0, roc):
    a = shift(map_pt, course, -0.65)
    b = shift(map_pt, course, length + 0.65)
    width1 = width0 + (6 - width0) * min(1, (length + 1.3) / 15)
    poly = trap(a, b, width0, width1, course)
    vals = grid.samples(poly)
    if vals is None:
        return None
    x, z, top = vals
    d = np.maximum(
        0,
        (
            (x - map_pt[0]) * unit(course)[0]
            + (z - map_pt[1]) * unit(course)[1]
            - grid.margin
        )
        / NM
        - 0.65,
    )
    # Treat the entire secondary area as primary. The standard CG is 200 ft/NM.
    return float(np.max(top + roc - d * FNM / 40)), float(np.max(top))


def circle_min(grid, ends, field_ft, floor=0):
    area = MultiPoint([pos(end) for end in ends]).convex_hull
    mda = max(field_ft + 1000, floor)
    for _ in range(8):
        h = max(field_ft + 1000, mda)
        tas = (
            90
            * 171233
            * math.sqrt(288 + 0.00198 * 0 + 15 - 0.00198 * h)
            / (288 - 0.00198 * h) ** 2.628
        )
        radius = max(1.3, 2 * (tas + 25) ** 2 / (math.tan(25 * DEG) * 68625.4) + 0.4)
        highest = grid.peak(
            area.buffer(math.ceil(100 * radius) / 100 * NM, quad_segs=36)
        )
        if highest is None:
            return None
        required = up(max(floor, field_ft + 350, highest + 300), 20)
        if required <= mda:
            return required, radius
        mda = required
    return None


def radial_paths(end, st):
    """The on-field convergence point is 3,000 ft before threshold; off-field uses threshold."""
    on = (
        LineString([pos(end), [end["der_x"], end["der_z"]]]).distance(Point(pos(st)))
        <= NM
    )
    aim = shift(pos(end), end["course"], -3000 / FNM) if on else pos(end)
    v = aim - pos(st)
    if np.linalg.norm(v) < 25:
        return []
    hd = bearing(v)
    courses = [hd, (hd + 180) % 360]
    courses = [c for c in courses if abs(diff(c, end["course"])) <= 30]
    return [(c, on) for c in courses]


def proc_altitudes(grid, st, end, cr, fac_distance, inter_length, map_advance=1.15):
    # Use signed line coordinates relative to the guiding facility for exact radials.
    direction = unit(cr)
    s = float((pos(end) - pos(st)) @ direction / NM)
    # MAP no later than runway/FEP. Minimum marker distance avoids the DME cone.
    map_s = s - map_advance
    if abs(map_s) < 0.8:
        map_s = -0.8
    if map_s > s - 0.1:
        map_s = s - map_advance
    if s - map_s > 5.1 or fac_distance - (s - map_s) < 1.5:
        return None
    map_pt = pos(st) + direction * map_s * NM
    faf_s = s - fac_distance
    if abs(faf_s) < 1.2:
        return None
    faf = pos(st) + direction * faf_s * NM
    if_s = faf_s - inter_length
    if abs(if_s) < 2 or (if_s * faf_s < 0):
        return None
    ifp = pos(st) + direction * if_s * NM
    if abs(if_s) > 30:
        return None
    err_f = dme_error(faf_s) + 0.40
    err_i = dme_error(if_s) + 0.40

    # Expand DME fixes for receiver tolerance and the SEL nominal altitude slant difference.
    def width(v):
        return 1 + abs(v) * (0.05 + 1 / 30)

    final = trap(
        shift(faf, cr, -err_f),
        shift(pos(st) + direction * s * NM, cr, 0.10),
        width(faf_s - err_f),
        width(s + 0.10),
        cr,
    )
    final_nm = float(np.linalg.norm(map_pt - faf)) / NM
    excess = excess_length_roc(final_nm)
    final_ft = peak(grid, final, FINAL_ROC + excess)
    if final_ft is None:
        return None
    inter = trap(
        shift(ifp, cr, -err_i), shift(faf, cr, err_f), 6, width(faf_s) + 0.2, cr
    )
    inter_ft = peak(grid, inter, INTER_ROC)
    if inter_ft is None:
        return None
    return {
        "course": cr,
        "fac": fac_distance,
        "inter": inter_length,
        "ifp": ifp,
        "faf": faf,
        "map_pt": map_pt,
        "finals": final_ft,
        "final_nm": final_nm,
        "excess_roc": excess,
        "inter_ft": inter_ft,
        "width": width(map_s) + 0.15,
        "signed_if": if_s,
        "signed_faf": faf_s,
        "signed_map": map_s,
    }


def missed_options(grid, st, geom, ndbs, sea_ft):
    cr = geom["course"]
    at = geom["map_pt"]
    choices = []
    for length in (6, 10, 15, 20):
        hold_fix = shift(at, cr, length)
        r = np.linalg.norm(hold_fix - pos(st)) / NM
        if r < 2 or r > 30:
            continue
        result = straight_missed(grid, at, cr, length, geom["width"], FINAL_ROC)
        if result is None:
            continue
        miss_mda, miss_peak = result
        for inbound in (cr, (cr + 180) % 360):
            hold = level_hold(grid, hold_fix, inbound, r, up(miss_peak + HOLD_ROC), st)
            if not hold:
                continue
            base, side, cap = hold
            top = up(max(base, miss_peak + HOLD_ROC))
            if top > 14000:
                continue
            # Level holding only; enter at MHA, no clearance premised on climb in hold.
            floor = max(
                miss_mda,
                top - 200 * (length - 1.3),
                top - HOLD_ROC + FINAL_ROC - (length - 1.3) * FNM / 40,
            )
            choices.append(
                (up(floor, 20), top, length, inbound, hold_fix, side, cap, st, None)
            )
    for other in ndbs:
        if other["name"] == st["name"]:
            continue
        delta = pos(other) - at
        direct = np.linalg.norm(delta) / NM
        if not 5 <= direct <= 24:
            continue
        newcr = bearing(delta)
        if abs(diff(newcr, cr)) <= 15 or abs(diff(newcr, cr)) > 87:
            continue
        sign = 1 if diff(newcr, cr) > 0 else -1
        # Iterate the tangent heading from the end of the 1.30 NM CAT A turn
        # to the named station. The specified operation is turn direct to it.
        center = at + sign * unit(cr + 90) * 1.30 * NM
        for _ in range(6):
            turn_end = center - sign * unit(newcr + 90) * 1.30 * NM
            newcr = bearing(pos(other) - turn_end)
        theta = diff(newcr, cr)
        if not 15 < abs(theta) <= 90:
            continue
        tangent = shift(center, newcr + 90, -sign * 1.30)
        length = abs(theta) * DEG * 1.30 + np.linalg.norm(pos(other) - tangent) / NM
        if not can_receive(other, [at, pos(other)], 100, 14000, sea_ft):
            continue
        w = geom["width"]
        outer = at - sign * unit(cr + 90) * w * NM
        arc_center = outer + sign * unit(cr + 90) * 2.6 * NM
        arc = [
            arc_center - sign * unit(cr + k + 90) * 2.6 * NM
            for k in np.linspace(0, theta, 32)
        ]
        inner = shift(at + sign * unit(cr + 90) * w * NM, cr, -1.6)
        far = shift(tangent, newcr, max(0, 15 - abs(theta) * DEG * 1.30))
        end = pos(other)
        lateral = unit(newcr + 90) * 6 * NM
        coords = [
            outer,
            inner,
            shift(outer, cr, -1.6),
            *arc,
            far + lateral,
            far - lateral,
        ]
        # Over-enclose short missed approaches through the full 15 NM station;
        # longer routes retain full width along the remaining straight track.
        if length > 15:
            coords.extend((end + lateral, end - lateral))
        poly = MultiPoint(coords).convex_hull.buffer(0.85 * NM, quad_segs=24)
        sample = grid.samples(poly)
        if sample is None:
            continue
        x, z, top = sample
        datum_error = math.hypot(w + 0.85, 1.6 + 0.85) + grid.margin / NM
        credit = np.maximum(0, np.hypot(x - at[0], z - at[1]) / NM - datum_error)
        # Zone 1/4 level surfaces are protected with zero climb credit over
        # the complete A-D-B origin box. All further distances are lower bounds.
        credit = np.where(
            ((x - at[0]) * unit(cr)[0] + (z - at[1]) * unit(cr)[1]) < 0, 0, credit
        )
        required = float(np.max(top + FINAL_ROC - credit * FNM / 40))
        mh = up(float(top.max()) + HOLD_ROC)
        for hin in (newcr, (newcr + 180) % 360):
            hold = level_hold(grid, end, hin, 0, mh)
            if hold is None:
                continue
            level, side, cap = hold
            slen = max(0, direct - datum_error)
            floor = max(
                required,
                level - 200 * slen,
                level - HOLD_ROC + FINAL_ROC - slen * FNM / 40,
            )
            track_pts = (
                [at]
                + [
                    center - sign * unit(cr + k + 90) * 1.3 * NM
                    for k in np.linspace(0, theta, 13)
                ]
                + [end]
            )
            turn = {
                "direction": "right" if sign > 0 else "left",
                "course_deg": round(newcr, 1),
                "points": [
                    [round(float(x), 2), round(float(z), 2)] for x, z in track_pts
                ],
                "length_nm": round(length, 2),
            }
            choices.append(
                (up(floor, 20), level, length, hin, end, side, cap, other, turn)
            )
    return min(choices, key=lambda t: (t[0], t[1], t[2])) if choices else None


def make_vor(grid, st, site, end, ends, geom, access, cache, field):
    cr = geom["course"]
    ifp = geom["ifp"]
    faf = geom["faf"]
    map_pt = geom["map_pt"]
    inter, fac = geom["inter"], geom["fac"]
    gt = end["elevation_ft"]
    if gt is None:
        return None, "unmeasured threshold"
    # Both IF and missed hold envelopes include the secondary area and a displacement allowance.
    fk = (st["name"], tuple(ifp))
    if fk not in cache:
        cache[fk] = feeder(st, ifp, grid, access)
    feed = cache[fk]
    if feed:
        airway, feed_ft, feed_len, feed_floor = feed
        entry_alt = up(max(feed_floor, feed_ft - 500 * max(0, feed_len - 1.8)))
    else:
        airway, feed_ft, entry_alt = None, 18000, 18000
    hold_d = np.linalg.norm(ifp - pos(st)) / NM
    hkey = ("HILPT", st["name"], tuple(ifp), round(cr, 3), geom["inter_ft"])
    if hkey not in cache:
        cache[hkey] = level_hold(
            grid, ifp, cr, hold_d, max(entry_alt, geom["inter_ft"]), st
        )
    held = cache[hkey]
    arc_key = ("arc", st["name"], tuple(ifp), round(cr, 3))
    if arc_key not in cache:
        cache[arc_key] = arc_entry(st, geom, grid, cache["airspace"])
    arc = cache[arc_key]
    if not held and not arc:
        return None, "no suitable HILPT or inbound airway DME arc"
    if held:
        _, ifside, ifcap = held
        hold_ft = peak(grid, hold_bounds(ifp, cr, ifside, hold_d, ifcap), HOLD_ROC)
        if_alt = up(max(hold_ft, geom["inter_ft"]))
    else:
        if_alt = math.inf
    if arc and max(arc["level"], geom["inter_ft"]) <= if_alt:
        if_alt = up(
            max(
                arc["level"],
                geom["inter_ft"],
                arc["entry"] - 500 * max(0, arc["distance"] - 1.8),
            )
        )
        ifcap = 17900
        airway = arc["airway"]
        feed_ft = arc["entry"]
    else:
        arc = None
    if not arc and not held:
        return None, "no suitable airway entry geometry"
    min_faf = up(max(geom["inter_ft"], if_alt - 318 * max(0.1, inter - 1.8)))
    # Same MAP for all FAF/IF variants on this runway/radial.
    mk = ("MISSED", st["name"], tuple(map_pt), round(cr, 3))
    if mk not in cache:
        cache[mk] = missed_options(grid, st, geom, cache["ndbs"], cache["sea_ft"])
    miss = cache[mk]
    if miss is None:
        return (
            None,
            "straight missed/hold lacks surveyed terrain or low-altitude return",
        )
    (
        miss_mda,
        miss_alt,
        _miss_dist,
        inbound,
        hfix,
        miss_side,
        miss_cap,
        mstation,
        turn,
    ) = miss
    # Straight-in alignment is a property of the course, kept even when the
    # candidate is later published with circling minimums only.
    aligned = not geom.get("force_circle")
    tdze = end.get("tdze_ft") or _tdze(grid, end)
    # ¶2-8-5: the missed surface starts at MDA less final ROC and adjustments,
    # including the excess-length adjustment that applies at the MAP.
    map_excess = geom.get("map_excess", geom.get("excess_roc", 0.0))
    mda = up(
        max(
            (geom["step"][2] if geom.get("step") else geom["finals"]),
            miss_mda + map_excess,
            # ¶3-2-1.c: minimum NPA HAT is the final primary ROC above TDZE.
            round(tdze) + 250,
        ),
        20,
    )
    # Match recovered PAPI switch angles and touchdown reference where available.
    papi = end.get("papi") or {}
    threshold_height = papi.get("pavement_tch_ft") or papi.get("nominal_tch_ft", 40)
    base_angle = papi.get("nominal_angle_deg", 3.00)
    max_angle = min(5.70, base_angle + 0.20) if papi.get("nominal_angle_deg") else 5.70
    floor = max(
        min_faf, mda, gt + threshold_height + math.tan(base_angle * DEG) * fac * FNM
    )
    if geom.get("step"):
        d, alt, _after, point = geom["step"]
        floor = max(
            floor, gt + threshold_height + fac / d * (alt - gt - threshold_height)
        )
    min_faf = up(floor)
    vda = math.degrees(math.atan2(min_faf - gt - threshold_height, fac * FNM))
    total_vis = max(
        1 if mda - tdze <= 880 else 1.25, quarter_sm(math.dist(map_pt, pos(end)) / SM)
    )
    # Set enough visibility to acquire the threshold at the calculated descent point.
    # The allowable descent is more meaningful here than a one-mile visibility under a high MDA.
    path_nm = max(0, (mda - gt - threshold_height) / (FNM * math.tan(vda * DEG)))
    total_vis = max(total_vis, quarter_sm(path_nm * NM / SM))
    circle = False
    if total_vis * SM > 10000:
        geom = {**geom, "force_circle": True}
    if not geom.get("force_circle") and not straight_in_map_ok(map_pt, end, path_nm):
        return None, "MAP ahead of modeled visual descent point"
    if (
        geom.get("force_circle")
        or vda > max_angle
        or path_nm > fac - 0.5
        or mda >= min_faf
    ):
        if field is None:
            return (
                None,
                "straight-in VDA or FAF altitude outside limits; circling survey missing",
            )
        field = circle_min(grid, ends, site["elevation_m"] * FT, mda)
        if not field:
            return None, "circling area incomplete at final height"
        cmin, car = field
        mda = up(max(mda, cmin), 20)
        min_faf = up(max(min_faf, mda))
        steps = [(geom["step"][1], geom["step"][3])] if geom.get("step") else []
        cvda = circling_vda(min_faf, mda, faf, map_pt, ends, steps)
        if cvda > MAX_VDA_CAT_A:
            return None, "straight-in and circling angle exceed CAT A limit"
        circle = True
        # ¶5-2-5.a(2)/§5-3-5: off-airport, the MAP may be no farther from the
        # PFAF than the circling FEP (the first usable landing surface).
        if (
            not on_airport(st, ends)
            and np.linalg.norm(map_pt - faf) / NM
            > surface_distance_nm(faf, ends) + 0.01
        ):
            return None, "circling MAP beyond first usable landing surface"
        total_vis = max(
            1.25,
            quarter_sm(math.dist(map_pt, pos(end)) / SM),
            quarter_sm(car * NM / SM),
        )
    # ¶5-2-5.b: with an on-airport facility (¶4-1-1) the MAP may be no farther
    # from the PFAF than the facility.
    if on_airport(st, ends if circle else [end]) and geom["signed_map"] > 0.01:
        return None, "MAP beyond on-airport facility"
    # ¶2-6-4.c(2) and 8260.19K ¶8-6-11.o(1): a straight-in aligned course keeps
    # its formula 2-6-1 angle and TCH even with circling-only minimums.
    straight_vda = (
        math.degrees(math.atan2(min_faf - gt - threshold_height, fac * FNM))
        if aligned
        else None
    )
    min_map_dist = abs(geom["signed_map"]) * NM
    if min_map_dist < abs(mda - st["elevation_ft"]) / FT / math.tan(35 * DEG):
        return None, "DME MAP inside no-course cone"
    if_alt = up(max(if_alt, min_faf))
    if if_alt > ifcap or max(miss_alt, up(mda)) > miss_cap or mda >= 14000:
        return None, "approach exceeds holding altitude block"
    miss_alt = max(miss_alt, up(mda))
    if not can_receive(
        st,
        [ifp, faf, map_pt] + ([] if turn else [hfix]),
        min(mda, if_alt),
        max(feed_ft, if_alt, miss_alt),
        cache["sea_ft"],
    ):
        return None, "modeled VOR/DME reception unavailable"
    fid = st["ident"]

    def dfix(role, xy, alt):
        radial = round(bearing(xy - pos(st))) % 360
        d = published_dme(xy, st, alt)
        msg = f"{fid} R-{radial:03d} / {d:.1f} DME"
        return fix(role, f"D{d:.1f}", xy, alt, msg)

    ff = fix(
        "FEEDER",
        fid,
        pos(st),
        max(feed_ft, if_alt),
        f"{airway} at {st['name']} {fid} VOR/DME",
    )
    iff = dfix("IAF/IF", ifp, if_alt)
    fa = dfix("FAF", faf, min_faf)
    mapfix = dfix("MAP", map_pt, mda)
    hf = (
        fix(
            "MAHF",
            mstation["ident"],
            hfix,
            miss_alt,
            f"{mstation['name']} NDB {mstation['ident']} {mstation['frequency']} kHz",
        )
        if turn
        else dfix("MAHF", hfix, miss_alt)
    )
    hf["description"] += "; hold at or above assigned altitude"
    missed = {
        "text": f"Climb on {cr:03.0f}° to {miss_alt:,} ft at {hf['description'].split(';')[0]}; hold {inbound:03.0f}° inbound, {miss_side} turns, one minute.",
        "altitude_ft": miss_alt,
        "gradient_ft_nm": 200,
        "hold": {
            "fix": hf["label"],
            "inbound_deg": round(inbound, 1),
            "turns": miss_side,
            "minutes": 1,
            "altitude_ft": miss_alt,
            "maximum_altitude_ft": miss_cap,
            "facility": mstation["ident"],
            "name": mstation["name"],
            "family": mstation["family"],
            "frequency": mstation["frequency"],
        },
    }
    if turn:
        missed["turn"] = turn["direction"]
        missed["text"] = (
            f"Climbing {turn['direction']} turn direct {hf['description'].split(';')[0]}, climb to {miss_alt:,} ft. Hold {inbound:03.0f}° inbound, {miss_side} turns, one minute."
        )
    hat = mda - round(site["elevation_m"] * FT if circle else tdze)
    # ¶2-8-6: below 400 ft HAT/HAA a combination straight and turning missed
    # area is required. This design builds only the turning area.
    if turn and hat < 400:
        return None, "turning missed below 400 ft HAT/HAA needs combination area"
    if total_vis > 3:
        total_vis = math.ceil(total_vis)
    minima = {
        "mda_ft": mda,
        "hat_ft": hat,
        "visibility_sm": total_vis,
        "night": False,
        "reference": "HAA" if circle else "HAT",
        **alternate_minima(hat, total_vis),
    }
    ifhold = (
        None
        if arc
        else {
            "fix": iff["label"],
            "inbound_deg": round(cr, 1),
            "turns": ifside,
            "minutes": 1,
            "altitude_ft": if_alt,
            "maximum_ias_kt": 175,
            "maximum_altitude_ft": ifcap,
        }
    )
    if arc:
        ff = dfix("IAF", arc["start"], max(feed_ft, if_alt))
        ff["description"] += f" on {airway}"
        iff["role"] = "IF"
        initial_note = f"Enter from {airway} inbound at {ff['description']}. Fly the {arc['radius']:.1f} NM DME arc {'clockwise' if arc['sweep'] > 0 else 'counterclockwise'}. Lead inbound turn at {fid} R-{arc['lead']:03d}. NoPT."
    else:
        initial_note = f"Enter the one-minute {ifside} HILPT at {iff['description']} at or above {max(entry_alt, if_alt):,} ft, descend in holding to {if_alt:,} ft before proceeding inbound."
    p = {
        "airport": site["name"],
        "title": "VOR/DME-A" if circle else f"VOR/DME RWY {end['ident']}",
        "runway": None if circle else end["ident"],
        "screened_runway": end["ident"],
        "category": "A",
        "facility": st,
        "fixes": [ff, iff, fa, mapfix, hf],
        "course_deg": round(cr, 2),
        "feeder_airway": airway,
        "if_hold": ifhold,
        "legs": [
            course_leg("feeder", ff, iff, ff["altitude_ft"]),
            course_leg("intermediate", iff, fa, if_alt),
            course_leg("final", fa, mapfix, min_faf),
            course_leg("missed", mapfix, hf, miss_alt),
        ],
        "missed": missed,
        "minima": minima,
        "circling": circle,
        "straight_in_aligned": aligned,
        "vda_deg": None if straight_vda is None else round(straight_vda, 2),
        "tch_ft": round(threshold_height, 1) if aligned else None,
        "circling_vda_deg": round(cvda, 2) if circle else None,
        "notes": [
            "Local altimeter setting required. Day only. No approach-light credit. Maximum 175 KIAS in holds.",
            initial_note,
            "Simulated field weather, current local altimeter and station monitoring are assumed for approach and alternate planning.",
            "DME values use cockpit slant range at charted altitudes. Identify each fix by the stated radial and distance.",
            "Cross the missed holding fix at the published altitude. Climb-in-hold is excluded.",
        ],
    }
    if arc:
        p["legs"][0].update(
            kind="initial DME arc",
            points=arc["points"].round(2).tolist(),
            distance_nm=round(arc["distance"], 2),
            altitude_ft=if_alt,
        )
        p["initial_arc"] = {
            "radius_nm": arc["radius"],
            "lead_radial": arc["lead"],
            "clockwise": arc["sweep"] > 0,
        }
    if not arc:
        p["legs"][0]["altitude_ft"] = min(ff["altitude_ft"], max(entry_alt, if_alt))
        p["legs"][0]["entry_altitude_ft"] = ff["altitude_ft"]
        p["if_hold"]["entry_altitude_ft"] = max(entry_alt, if_alt)
        p["notes"].append(
            f"From {ff['label']} at {ff['altitude_ft']:,} ft, descend on the outbound feeder to {max(entry_alt, if_alt):,} ft at the IAF/IF."
        )
    if turn:
        p["legs"][-1].update(
            kind="turning missed",
            points=turn["points"],
            course_deg=turn["course_deg"],
            distance_nm=turn["length_nm"],
        )
    if geom.get("step"):
        d, alt, _after, point = geom["step"]
        sf = dfix("SDF", point, alt)
        p["fixes"].insert(3, sf)
        p["legs"][2:3] = [
            course_leg("final", fa, sf, min_faf),
            course_leg("final after stepdown", sf, mapfix, alt),
        ]
    if papi.get("nominal_angle_deg") and not circle:
        p["notes"].append(
            f"Modeled PAPI {base_angle:.2f}°, threshold crossing {threshold_height:.0f} ft."
        )
    return p, "supported"


def stepdown_variants(grid, st, geom, flen, counts=None):
    """Optional DME stepdown fixes 3, 4.5 or 6 NM before the threshold.

    8260.3G ¶2-9-9.c(1): at least 1 NM between fixes, here the stepdown fix
    and the MAP; ¶2-9-9.c(4)(c): the last stepdown fix error must not exceed
    2 NM or the distance to the MAP. The stepdown-to-MAP area takes the basic
    ROC when under 6 NM long (¶3-2-2.d exception).
    """
    cr = geom["course"]
    out = []
    for d in (3.0, 4.5, 6.0):
        if flen < d + 2:
            continue
        sdf = shift(geom["faf"], cr, flen - d)
        dme = np.linalg.norm(sdf - pos(st)) / NM
        if dme < 1.5:
            continue
        sd = dme_error(dme) + 0.40
        to_map = float((geom["map_pt"] - sdf) @ unit(cr)) / NM
        if to_map < max(1.0, sd) or sd > 2:
            if counts is not None:
                counts["stepdown fix within 1 NM or fix error of MAP"] += 1
            continue
        excess = excess_length_roc(geom.get("final_nm", 0.0), to_map)
        near = shift(sdf, cr, -sd)
        far = shift(geom["map_pt"], cr, 1.5)
        low = peak(
            grid,
            trap(near, far, 1 + (dme + sd) / 12, geom["width"] + 0.15, cr),
            FINAL_ROC + excess,
        )
        if low is None or low >= geom["finals"]:
            continue
        out.append(
            {**geom, "step": (d, geom["finals"], low, sdf), "map_excess": excess}
        )
    return out


def stepdown_pays(p, base, variant):
    """¶2-9-9.c(4)(b): a stepdown fix needs a 60 ft lower MDA or lower visibility.

    Without a valid no-stepdown candidate, compare with the lowest MDA the
    final segment alone would allow."""
    mda = p["minima"]["mda_ft"]
    if base is None:
        return up(variant["finals"], 20) - mda >= 60
    b = base["minima"]
    return b["mda_ft"] - mda >= 60 or p["minima"]["visibility_sm"] < b["visibility_sm"]


def _rank(p):
    m = p["minima"]
    # Prefer straight-in approaches, then lower height and visibility.
    return (
        p["circling"],
        m["hat_ft"],
        m["visibility_sm"],
        p["fixes"][1]["altitude_ft"],
        sum(leg["distance_nm"] for leg in p["legs"]),
    )


def design_approaches(
    data, terrain, runway_ends_by_airport=None, airspace=None, candidates=None
):
    """Return chart procedures plus an audit of the conventional designs examined."""
    from bleakrock_charts.terminal.ndb import remote_options

    grid = broad_grid(terrain)
    ends_by = field_ends(data, runway_ends_by_airport)
    vs = [station(a, "VOR") for a in data["airports"] if a.get("vor")]
    ns = [station(a, "NDB") for a in data["airports"] if a.get("ndb")]
    access = named_routes(airspace)
    out = []
    screening = []
    cache = {"ndbs": ns, "airspace": airspace or {}, "sea_ft": sea_offset_ft(data)}
    for site in data["airports"]:
        name = site["name"]
        if name not in ends_by or (candidates is not None and name not in candidates):
            continue
        ends = [dict(e) for e in ends_by[name]]
        ground_levels = []
        for e in ends:
            if e.get("pavement_threshold_ft") is not None and e[
                "pavement_threshold_distance_m"
            ] <= max(15, e["width_m"] / 2):
                e["elevation_ft"] = e["pavement_threshold_ft"]
                if e.get("der_pavement_ft") is not None:
                    e["der_elevation_ft"] = e["der_pavement_ft"]
            if e.get("elevation_ft") is None:
                continue
            surveyed = (
                e.get("tdz_pavement_coverage", 0) >= 0.85
                and e.get("tdz_pavement_max_ft") is not None
            )
            e["tdze_ft"] = e["tdz_pavement_max_ft"] if surveyed else _tdze(grid, e)
            ground_levels.extend((e["tdze_ft"], _tdze(grid, e, e["length_m"])))
        if ground_levels:
            site = {**site, "elevation_m": max(ground_levels) / FT}
        known = [e for e in ends if e.get("elevation_ft") is not None]
        field = (
            circle_min(grid, known, site["elevation_m"] * FT)
            if len(known) == len(ends) and known
            else None
        )
        pool = []
        # (candidate, index of the screening row whose "best" it is)
        best_rows = []
        for end in ends:
            counts = Counter()
            options = []
            for st in vs:
                dist = np.linalg.norm(pos(st) - pos(end)) / NM
                if dist > 30:
                    continue
                paths = radial_paths(end, st)
                forced = False
                if not paths:
                    if dist <= 1 and st["name"] != name:
                        counts["on-airport radial misses straight-in alignment"] += 1
                        continue
                    toward = bearing(pos(site) - pos(st))
                    cr = min(
                        (toward, (toward + 180) % 360),
                        key=lambda c: abs(diff(c, end["course"])),
                    )
                    paths = [(cr, False)]
                    forced = True
                if end.get("elevation_ft") is None:
                    counts["unmeasured threshold"] += 1
                    continue
                choices = [(cr, forced, False) for cr, on in paths]
                # ¶4-1-1.b: any radial only for a facility within 1 NM of the
                # usable landing surface, not merely one sharing the field name.
                if end is ends[0] and on_airport(st, ends):
                    choices.extend((cr, True, True) for cr in range(0, 360, 15))
                for cr, forced, sweep in choices:
                    search = TERMINAL.approach_search
                    sizes = (
                        search.radial_sweep_segment_lengths_nm
                        if sweep
                        else search.segment_lengths_nm
                    )
                    for flen, ilen in sizes:
                        for advance in search.advances(name, sweep):
                            geom = proc_altitudes(
                                grid, st, end, cr, flen, ilen, advance
                            )
                            if not geom:
                                counts[
                                    "incomplete terrain, DME fix geometry or service envelope"
                                ] += 1
                                continue
                            geom["force_circle"] = forced
                            variants = [
                                geom,
                                *stepdown_variants(grid, st, geom, flen, counts),
                            ]
                            base = None
                            for variant in variants:
                                p, reason = make_vor(
                                    grid,
                                    st,
                                    site,
                                    end,
                                    ends,
                                    variant,
                                    access,
                                    cache,
                                    field,
                                )
                                if variant is geom:
                                    base = p
                                elif p and not stepdown_pays(p, base, variant):
                                    p, reason = (
                                        None,
                                        "stepdown lowers MDA < 60 ft and not visibility",
                                    )
                                counts[reason] += 1
                                if p:
                                    options.append(p)
            options = practical_options(options, ends, grid, cache, counts)
            if options:
                options.sort(key=_rank)
                pool.append(options[0])
                best_rows.append((options[0], len(screening)))
            screening.append(
                {
                    "airport": name,
                    "runway": end["ident"],
                    "course_deg": end["course"],
                    "family": "VOR/DME",
                    "examined": sum(counts.values()),
                    "outcomes": dict(counts),
                    "best": None
                    if not options
                    else {
                        "title": options[0]["title"],
                        "facility": options[0]["facility"]["ident"],
                        "minima": options[0]["minima"],
                    },
                }
            )
            if site.get("ndb"):
                nopts, reasons = _ndb_attempts(
                    site,
                    end,
                    ends,
                    station(site, "NDB"),
                    ns,
                    grid,
                    access,
                    field,
                    cache,
                )
                nopts = practical_options(nopts, ends, grid, cache, reasons)
                nopts.sort(key=_rank)
                if nopts:
                    pool.append(nopts[0])
                    best_rows.append((nopts[0], len(screening)))
                screening.append(
                    {
                        "airport": name,
                        "runway": end["ident"],
                        "course_deg": end["course"],
                        "family": "NDB",
                        "examined": sum(reasons.values()),
                        "outcomes": dict(reasons),
                        "best": None
                        if not nopts
                        else {
                            "title": nopts[0]["title"],
                            "facility": site["ident"],
                            "minima": nopts[0]["minima"],
                        },
                    }
                )
                ropts, rcounts, stations = remote_options(
                    site, end, ends, ns, {v["name"]: v for v in vs}, access, grid, cache
                )
                ropts = practical_options(ropts, ends, grid, cache, rcounts)
                ropts.sort(key=_rank)
                if ropts:
                    pool.append(ropts[0])
                    best_rows.append((ropts[0], len(screening)))
                screening.append(
                    {
                        "airport": name,
                        "runway": end["ident"],
                        "course_deg": end["course"],
                        "family": "Remote NDB FAF",
                        "remote_station_idents": stations,
                        "passing_guidance": dict(
                            Counter(p["final_guidance"] for p in ropts)
                        ),
                        "examined": sum(rcounts.values()),
                        "outcomes": dict(rcounts),
                        "best": None
                        if not ropts
                        else {
                            "title": ropts[0]["title"],
                            "facility": ropts[0]["facility"]["ident"],
                            "faf": ropts[0]["remote_faf"]["ident"],
                            "minima": ropts[0]["minima"],
                        },
                    }
                )
        pool.sort(key=_rank)
        if pool:
            keep = [pool[0]]
            for p in pool[1:]:
                if p["circling"]:
                    if all(
                        q["facility"]["family"] != p["facility"]["family"] for q in keep
                    ):
                        keep.append(p)
                elif p["runway"] not in {q["runway"] for q in keep}:
                    keep.append(p)
            # Keep the established VOR/DME-A title when adding an NDB circle.
            # TERPS 1-6-3 assigns successive letters across navigation systems.
            circles = sorted(
                (p for p in keep if p["circling"]),
                key=lambda p: p["facility"]["family"] != "VOR",
            )
            for i, p in enumerate(circles):
                p["title"] = p["title"].rsplit("-", 1)[0] + "-" + chr(ord("A") + i)
            # Retitle only the screening rows whose best candidate is the kept
            # procedure itself; other rows keep their own candidate's title.
            relabel_screening(screening, best_rows, circles)
            for p in keep:
                end = next(e for e in ends if e["ident"] == p["screened_runway"])
                if p["circling"]:
                    p["circling_visual_ois"] = {
                        e["ident"]: visual_min(
                            terrain, e, e["course"], p["minima"]["mda_ft"], True
                        )
                        for e in ends
                        if e.get("elevation_ft") is not None
                    }
                    p["visual_ois"] = "circling; day only"
                else:
                    p["visual_ois"] = visual_min(
                        terrain, end, p["course_deg"], p["minima"]["mda_ft"]
                    )
                p["weather_source"] = (
                    "Airport weather METAR QNH when available and current; no local setting, procedure and alternate use unavailable."
                )
                p["alternate_monitoring"] = (
                    "Continuous monitoring of the facility and assumed communications are scenario requirements."
                )
                p["notes"].append("No VDP published.")
            out.extend(keep)
    return {
        "procedures": out,
        "screening": screening,
        "criteria": "Conventional simulator design. FAA Order 8260.3G chapters 2, 3, 5, 6 (with ¶4-2-4 as applied by ¶6-2-4), 7 and 16; charting data per Order 8260.19K ¶¶8-6-11 and 8-6-12. Grid courses and altitudes in feet MSL.",
    }


def relabel_screening(screening, best_rows, kept):
    """Copy the final title of each kept procedure to the screening row(s)
    whose best candidate is that same procedure object."""
    kept_ids = {id(p): p for p in kept}
    for candidate, row in best_rows:
        p = kept_ids.get(id(candidate))
        if p is not None and screening[row]["best"]:
            screening[row]["best"]["title"] = p["title"]


def _ndb_attempts(site, end, ends, st, radios, grid, access, field, cache):
    """Five-mile Category A procedure turn; station passage marks the MAP."""
    counts = Counter()
    accepted = []
    if end.get("elevation_ft") is None:
        return [], Counter({"unmeasured threshold": 1})
    if (
        LineString([pos(end), np.array([end["der_x"], end["der_z"]])]).distance(
            Point(pos(st))
        )
        > NM
    ):
        return [], Counter({"NDB not on runway airport under 4-1-1": 1})
    ndbs = [r for r in radios if r["family"] == "NDB"]
    fk = ("NDB ACCESS", st["name"])
    if fk not in cache:
        # Single ADF crews identify the feeder origin over its beacon, then retune
        # the destination NDB and track the inbound bearing.
        origins = [
            r
            for r in ndbs
            if r["name"] in access and np.linalg.norm(pos(r) - pos(st)) < 24 * NM
        ]
        options = []
        for o in origins:
            routes = [(h, ident) for ident, h in access[o["name"]] if ident]
            if not routes:
                continue
            mea, ident = min(routes)
            leg_nm = np.linalg.norm(pos(st) - pos(o)) / NM
            if leg_nm < 0.1:
                bound = mea
            else:
                bound = peak(
                    grid, LineString([pos(o), pos(st)]).buffer(8.68 * NM), 3500
                )
            if bound is None or max(mea, bound) >= 18000:
                continue
            if not can_receive(
                st, [pos(st), pos(o)], bound, max(mea, bound), cache["sea_ft"]
            ):
                continue
            options.append((max(mea, bound), leg_nm, o, ident))
        cache[fk] = min(options, key=lambda t: (t[0], t[1])) if options else None
    feed = cache[fk]
    if not feed:
        return [], Counter({"no assessed airway feeder to NDB": 1})
    initial, _, source, airway = feed
    crs = radial_paths(end, st)
    # The on-airport facility permits any circling radial. Include a family of
    # coastal and valley directions even when no runway-aligned miss works.
    courses = [(c, True) for c, _ in crs] + [(c, False) for c in range(0, 360, 15)]
    for cr, aligned in courses:
        # ¶4-2-4.d via ¶6-2-4.d: PT completion altitude to MDA difference.
        allow_circ = pt_mda_allowance(pt_distance_circling_nm(st, ends, cr))
        allow = (
            pt_mda_allowance(pt_distance_straight_nm(st, end, cr))
            if aligned
            else allow_circ
        )
        key = ("NDB COMPLETE", st["name"], round(cr, 3), allow)
        if key not in cache:
            rev = (cr + 180) % 360
            unitr = unit(rev)
            pt_alt = None
            pt_side = None
            for side, sg in [("right", 1), ("left", -1)]:
                sl = unit(rev + 90) * sg
                circle_a = Point(pos(st) + sl * NM).buffer(6.01 * NM, quad_segs=24)
                circle_b = Point(pos(st) + unitr * 5 * NM + sl * 2 * NM).buffer(
                    7.01 * NM, quad_segs=24
                )
                assessed = peak(grid, circle_a.union(circle_b).convex_hull, HOLD_ROC)
                if assessed is not None and (pt_alt is None or assessed < pt_alt):
                    pt_alt = assessed
                    pt_side = side
            faf = shift(pos(st), rev, 5)
            final = trap(
                faf, shift(pos(st), cr, 0.12), 1.25 + 5 * (0.175 + 0.134), 1.30, cr
            )
            min_final = peak(grid, final, 600)
            contenders = []
            if pt_alt is not None and min_final is not None:
                for n in ndbs:
                    if n["name"] == st["name"]:
                        continue
                    vec = pos(n) - pos(st)
                    length = np.linalg.norm(vec) / NM
                    newcr = bearing(vec)
                    if length < 2 or length > 24 or abs(diff(newcr, cr)) > 15:
                        continue
                    if not can_receive(
                        n, [pos(st), pos(n)], min_final, 14000, cache["sea_ft"]
                    ):
                        continue
                    cross_angle = abs(diff(newcr, cr))
                    # Enclose the outward corner at a small MAP course change.
                    w = 1.3 / math.cos(cross_angle * DEG) + 0.15
                    res = straight_missed(grid, pos(st), newcr, length, w, 600)
                    if res is None:
                        continue
                    miss_mda, miss_peak = res
                    for inbound in (newcr, (newcr + 180) % 360):
                        held = level_hold(
                            grid, pos(n), inbound, 0, up(miss_peak + HOLD_ROC)
                        )
                        if held is None:
                            continue
                        mha, side, cap = held
                        pts = [
                            pos(n),
                            shift(pos(n), inbound, -10),
                            shift(pos(n), inbound, 5),
                        ]
                        if not can_receive(n, pts, mha, cap, cache["sea_ft"]):
                            continue
                        mda = up(
                            max(
                                miss_mda,
                                min_final,
                                pt_alt - allow,
                                mha - 200 * (length - 1.3),
                                mha - HOLD_ROC + 600 - (length - 1.3) * FNM / 40,
                            ),
                            20,
                        )
                        if max(mha, up(mda)) > cap:
                            continue
                        contenders.append(
                            (
                                mda,
                                max(mha, up(mda)),
                                length,
                                n,
                                newcr,
                                inbound,
                                side,
                                cap,
                            )
                        )
            if site.get("vor") and pt_alt is not None and min_final is not None:
                for floor, alt, distance, n, outbound, hin, side, cap in radial_escape(
                    grid, station(site, "VOR"), cr, cache
                ):
                    mda = up(max(min_final, pt_alt - allow, floor), 20)
                    if max(up(mda), alt) <= cap:
                        contenders.append(
                            (
                                mda,
                                max(alt, up(mda)),
                                distance,
                                n,
                                outbound,
                                hin,
                                side,
                                cap,
                            )
                        )
            best = (
                min(contenders, key=lambda t: (t[0], t[1], t[2]))
                if contenders
                else None
            )
            cache[key] = (pt_alt, pt_side, min_final, best)
        pt_alt, pt_side, final, best = cache[key]
        if pt_alt is None or final is None:
            counts["NDB PT or final reaches terrain gap"] += 1
            continue
        if best is None:
            counts[
                "no surveyed straight missed to eligible receiving NDB and hold"
            ] += 1
            continue
        mda, mha, length, n, miss_cr, inbound, side, cap = best
        pt_alt = up(max(pt_alt, initial - 500 * 5))
        mda = up(max(mda, pt_alt - allow), 20)
        elev = end["elevation_ft"]
        tdze = end.get("tdze_ft") or _tdze(grid, end)
        straight_mda = up(max(mda, round(tdze) + 350), 20)
        if aligned:
            # ¶3-2-1.c: minimum straight-in HAT is the 350 ft primary ROC of ¶6-2-4.c.
            mda = straight_mda
        nominal = (end.get("papi") or {}).get("nominal_angle_deg", 3.0)
        # A no-FAF procedure does not publish advisory vertical descent. For
        # straight-in operation retain a plausible visual path from 5 NM at 5.70°.
        aligned = aligned and (mda - elev - 40) < math.tan(5.7 * DEG) * 5 * FNM
        if aligned and (mda - elev - 40) / math.tan(nominal * DEG) / FT > 10000:
            aligned = False
        # As for VOR/DME finals, the station-passage MAP must lie at or before
        # the threshold and no farther out than the modeled visual descent point.
        if aligned and not straight_in_map_ok(
            pos(st), end, max(0, (mda - elev - 40) / (FNM * math.tan(nominal * DEG)))
        ):
            aligned = False
        if not aligned:
            mda = up(max(mda, pt_alt - allow_circ), 20)
            circle = circle_min(grid, ends, site["elevation_m"] * FT, mda)
            if circle is None:
                counts["circling footprint incomplete"] += 1
                continue
            mda = max(mda, circle[0])
            car = circle[1]
        if max(mha, up(mda)) > cap:
            counts["climb-to hold block exceeded"] += 1
            continue
        mha = max(mha, up(mda))
        pt_alt = up(max(pt_alt, mda))
        if max(pt_alt, initial) > 14000:
            counts["PT entry above surveyed holding class"] += 1
            continue
        src = fix(
            "FEEDER",
            source["ident"],
            pos(source),
            max(initial, pt_alt),
            f"{airway} at {source['name']} NDB {source['ident']} {source['frequency']} kHz",
        )
        iaf = fix(
            "IAF",
            st["ident"],
            pos(st),
            up(max(pt_alt, initial)),
            f"{st['name']} NDB, {st['ident']} {st['frequency']} kHz",
        )
        pt = fix(
            "PT LIMIT",
            "5 NM",
            shift(pos(st), cr, -5),
            pt_alt,
            "Depicted maneuvering limit, not a fix",
        )
        mp = fix(
            "MAP",
            st["ident"],
            pos(st),
            mda,
            "Station passage; switch to missed NDB after crossing",
        )
        hh = fix(
            "MAHF",
            n["ident"],
            pos(n),
            mha,
            f"{n['name']} NDB {n['ident']} {n['frequency']} kHz",
        )
        ref = round(site["elevation_m"] * FT if not aligned else tdze)
        hat = mda - ref
        if n.get("direction") and hat < 400:
            # ¶2-8-6: below 400 ft a combination straight and turning area is needed.
            counts["turning missed below 400 ft HAT/HAA needs combination area"] += 1
            continue
        vis = (
            max(1.25, quarter_sm((mda - elev - 40) / math.tan(nominal * DEG) / 5280))
            if aligned
            else max(1.25, quarter_sm(car * NM / SM))
        )
        vis = math.ceil(vis) if vis > 3 else vis
        mins = {
            "mda_ft": mda,
            "hat_ft": hat,
            "visibility_sm": vis,
            "night": False,
            "reference": "HAT" if aligned else "HAA",
            **alternate_minima(hat, vis),
        }
        legs = (
            []
            if source["name"] == st["name"]
            else [course_leg("feeder", src, iaf, src["altitude_ft"])]
        )
        legs.extend(
            [
                course_leg("procedure turn outbound", iaf, pt, pt_alt),
                course_leg("final", pt, mp, pt_alt),
                course_leg("missed", mp, hh, mha),
            ]
        )
        fixes = ([src] if source["name"] != st["name"] else []) + [iaf, pt, mp, hh]
        proc = {
            "airport": site["name"],
            "title": f"NDB RWY {end['ident']}" if aligned else "NDB-A",
            "runway": end["ident"] if aligned else None,
            "screened_runway": end["ident"],
            "category": "A",
            "facility": st,
            "course_deg": round(cr, 2),
            "circling": not aligned,
            "feeder_airway": airway,
            "fixes": fixes,
            "legs": legs,
            "vda_deg": None,
            "tch_ft": None,
            "if_hold": None,
            "procedure_turn": {
                "outbound_deg": round((cr + 180) % 360, 1),
                "side": pt_side,
                "limit_nm": 5,
                "altitude_ft": pt_alt,
            },
            "missed": {
                "text": f"Climb on {miss_cr:03.0f}° to {mha:,} ft direct {hh['description']}. Hold {inbound:03.0f}° inbound, {side} turns, one minute.",
                "altitude_ft": mha,
                "gradient_ft_nm": 200,
                "hold": {
                    "fix": n["ident"],
                    "facility": n["ident"],
                    "name": n["name"],
                    "family": n["family"],
                    "frequency": n["frequency"],
                    "inbound_deg": round(inbound, 1),
                    "turns": side,
                    "minutes": 1,
                    "altitude_ft": mha,
                    "maximum_altitude_ft": cap,
                },
            },
            "minima": mins,
            "notes": [
                f"Enter at {st['ident']} via {airway} / {source['ident']}. Cross IAF at or above {iaf['altitude_ft']:,} ft.",
                f"Fly {((cr + 180) % 360):03.0f}° outbound. Procedure turn on the {pt_side} of outbound course within 5 NM, complete at {pt_alt:,} ft. After intercepting {cr:03.0f}° inbound, descend to MDA.",
                "The 5 NM maneuver limit includes the reversal. Allow for wind and use elapsed time plus groundspeed to remain within it.",
                "No FAF or separate intermediate segment. Station passage is the MAP. Local altimeter required. Day only. Maximum holding speed 175 KIAS.",
                "Simulated local weather, local altimeter and NDB monitoring are assumed for approach and alternate planning.",
            ],
        }
        if n.get("transmitter"):
            ident = n["ident"]
            d = published_dme(pos(n), n["transmitter"], mha)
            label = f"D{d:.1f}"
            markup = f"{ident} R-{n['escape_radial']:03d} / {d:.1f} DME"
            hh.update(label=label, description=markup)
            proc["missed"]["hold"]["fix"] = label
            if n["direction"]:
                instruct = f"Climbing {n['direction']} turn heading {n['escape_heading']:03d}° to intercept {ident} R-{n['escape_radial']:03d} outbound"
            else:
                instruct = f"Climb on {ident} R-{n['escape_radial']:03d} outbound"
            proc["missed"]["text"] = (
                f"{instruct} to {mha:,} ft at {markup}. Hold {inbound:03.0f}° inbound, {side} turns, one minute."
            )
            proc["legs"][-1].update(
                kind="turning missed" if n["direction"] else "missed",
                points=n["points"],
                course_deg=miss_cr,
            )
            proc["legs"][-1]["distance_nm"] = round(
                LineString(n["points"]).length / NM, 2
            )
            proc["notes"].append(
                f"Missed requires {ident} VOR/DME {mhz(n['frequency'])} MHz in addition to the approach ADF."
            )
            mp["description"] = "NDB station passage; then use VOR/DME for the missed."
        counts["supported"] += 1
        accepted.append(proc)
    return accepted, counts


def _tdze(grid, end, length_m=None):
    # Highest elevation in the first 3,000 ft of the landing surface.
    course = end["course"]
    length = (
        length_m if length_m is not None else min(3000 / FT, float(end["length_m"]))
    )
    a = pos(end)
    b = a + unit(course) * length
    v = grid.fine.window(
        trap(
            a, b, float(end["width_m"]) / 2 / NM, float(end["width_m"]) / 2 / NM, course
        )
        .buffer(grid.fine.margin)
        .bounds
    )
    if v is None:
        return end["elevation_ft"]
    x, z, h, _, coarse = v
    dx = x - a[0]
    dz = z - a[1]
    d = dx * unit(course)[0] + dz * unit(course)[1]
    cross = abs(dx * unit(course + 90)[0] + dz * unit(course + 90)[1])
    mask = (
        (d >= -grid.fine.margin)
        & (d <= length + grid.fine.margin)
        & (cross <= end["width_m"] / 2 + grid.fine.margin)
    )
    if coarse[mask].any():
        # A 512 m maximum can represent a hillside alongside the actual pavement.
        # Use the modeled plane/mesh instead of a block maximum for the runway datum.
        return max(
            end["elevation_ft"], end.get("der_elevation_ft") or end["elevation_ft"]
        )
    sel = h[mask]
    return (
        max(end["elevation_ft"], float(np.max(sel)))
        if sel.size and np.isfinite(sel).all()
        else end["elevation_ft"]
    )


def arc_entry(st, geom, grid, airspace):
    """Find a charted inbound airway radial intersecting a DME arc at the IAF."""
    radius = abs(geom["signed_if"])
    if not 7.2 <= radius <= 25 or geom["signed_if"] >= 0:
        return None
    airport = st["name"]
    cp = pos(st)
    ifp = geom["ifp"]
    end_rad = bearing(ifp - cp)
    choices = []
    for leg in airspace.get("routes", []):
        if (
            leg.get("family") != "VOR"
            or not leg.get("mea_ft")
            or airport not in (leg["from"], leg["to"])
        ):
            continue
        if leg.get("course_station") not in (None, airport, st["ident"]):
            continue
        coords = leg["geometry"]["coordinates"]
        if leg["to"] == airport:
            coords = coords[::-1]
        v = np.array(coords[-1]) - cp
        if np.linalg.norm(v) / NM < radius + 1.3:
            continue
        start = bearing(v)
        sweep = diff(end_rad, start)
        if not 12 <= abs(sweep) <= 145:
            continue
        nm = abs(sweep) * DEG * radius
        if nm < 3 or nm > 50:
            continue
        points = np.array(
            [
                shift(cp, d, radius)
                for d in np.linspace(
                    start, start + sweep, 1 + math.ceil(abs(sweep) / 2)
                )
            ]
        )
        area = LineString(points).buffer((6 + dme_error(radius) + 0.15) * NM)
        ceiling = peak(grid, area, HOLD_ROC)
        if ceiling is None or max(ceiling, leg["mea_ft"]) >= 18000:
            continue
        lead = end_rad - math.copysign(2 / radius / DEG, sweep)
        choices.append(
            {
                "level": ceiling,
                "entry": max(leg["mea_ft"], ceiling),
                "airway": leg["id"],
                "start": points[0],
                "points": points,
                "sweep": sweep,
                "lead": round(lead) % 360,
                "radius": radius,
                "distance": nm,
                "start_rad": round(start) % 360,
            }
        )
    return (
        min(choices, key=lambda a: (a["level"], a["entry"], a["distance"]))
        if choices
        else None
    )


def practical_options(options, ends, grid, cache, counts):
    chosen = []
    for p in options:
        mins = p["minima"]
        reason = None
        if mins["visibility_sm"] * SM > 10000:
            reason = "weather visibility exceeds 10 km"
        elif p["circling"]:
            circuit_cache = cache.setdefault("circuit_profiles", {})
            mp = next(f for f in p["fixes"] if f["role"] == "MAP")
            ref = (
                p["airport"],
                mp["x"],
                mp["z"],
                mins["mda_ft"],
                mins["hat_ft"],
                mins["visibility_sm"],
            )
            if ref not in cache:
                cache[ref] = check_circuit(p, ends, grid, circuit_cache)
            profile, reason = cache[ref]
            if profile:
                p["visual_circuit"] = profile
                mins["visibility_sm"] = profile["visibility_sm"]
                mins.update(alternate_minima(mins["hat_ft"], mins["visibility_sm"]))
                p["notes"].append(
                    f"Evaluated daylight circuit to RWY {profile['example_runway']}, {profile['turns']} turns, 80 KIAS. Use the circling maneuver only when the runway remains continuously in sight."
                )
        if reason:
            counts["supported"] -= 1
            counts[reason] += 1
        else:
            chosen.append(p)
    return chosen


def radial_escape(grid, st, cr, cache):
    """Evaluate a station-passage missed with an identified outbound VOR/DME fix."""
    start = pos(st)
    choices = []
    for offset in (0, 30, -30, 60, -60, 80, -80):
        radial = round((cr + offset) % 360) % 360
        delta = diff(radial, cr)
        for length in (8, 14):
            end = shift(start, radial, length)
            if abs(delta) <= 15:
                res = straight_missed(grid, start, radial, length, 1.45, 600)
                if res is None:
                    continue
                req, top = res
                credit = length - 1.3
                points = [start, end]
                heading = radial
            else:
                sign = 1 if delta > 0 else -1
                heading = (radial + sign * 25) % 360
                turn = diff(heading, cr)
                center = start + sign * unit(cr + 90) * 1.30 * NM
                pts = [
                    center - sign * unit(cr + k + 90) * 1.30 * NM
                    for k in np.linspace(0, turn, 25)
                ]
                across = unit(radial + 90)
                closing = unit(heading) @ across
                intercept_len = (start - pts[-1]) @ across / closing
                if not 0 < intercept_len < 5 * NM:
                    continue
                join = pts[-1] + intercept_len * unit(heading)
                if np.linalg.norm(join - start) > (length - 2) * NM:
                    continue
                # The CAT A maneuver and early intercept are fully enclosed, with
                # no climb credit through them. Secondary clearance is not reduced.
                turnpoly = LineString([*pts, join]).buffer((2.6 + 1.45 + 0.5) * NM)
                legpoly = trap(join, end, 4.65, 6, radial).buffer(0.65 * NM)
                vals = grid.samples(turnpoly.union(legpoly))
                if vals is None:
                    continue
                x, z, topa = vals
                d = np.maximum(
                    0,
                    (
                        (x - start[0]) * unit(radial)[0]
                        + (z - start[1]) * unit(radial)[1]
                        - grid.margin
                    )
                    / NM
                    - np.linalg.norm(join - start) / NM
                    - 4.65,
                )
                req = float(np.max(topa + 600 - d * FNM / 40))
                top = float(topa.max())
                credit = max(0, length - np.linalg.norm(join - start) / NM - 4.65)
                points = [*pts, join, end]
            for hin in (radial, (radial + 180) % 360):
                hk = (
                    "offshore hold",
                    st["name"],
                    radial,
                    length,
                    hin,
                    up(top + HOLD_ROC),
                )
                if hk not in cache:
                    cache[hk] = level_hold(
                        grid, end, hin, length, up(top + HOLD_ROC), st
                    )
                held = cache[hk]
                if not held:
                    continue
                alt, side, cap = held
                floor = up(
                    max(
                        req,
                        alt - credit * 200,
                        alt - HOLD_ROC + 600 - credit * FNM / 40,
                    ),
                    20,
                )
                floor = (
                    max(floor, up(st["elevation_ft"] + 400, 20))
                    if abs(delta) > 15
                    else floor
                )
                if max(alt, up(floor)) > cap:
                    continue
                mfix = {
                    **st,
                    "x": end[0],
                    "z": end[1],
                    "transmitter": st,
                    "escape_radial": radial,
                    "escape_heading": round(heading) % 360,
                    "direction": ("right" if delta > 0 else "left")
                    if abs(delta) > 15
                    else None,
                    "points": [
                        [round(float(x), 2), round(float(z), 2)] for x, z in points
                    ],
                }
                choices.append(
                    (floor, max(alt, up(floor)), length, mfix, radial, hin, side, cap)
                )
    return choices
