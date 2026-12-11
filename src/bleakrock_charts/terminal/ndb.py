"""Station-passage FAF approaches with two successive NDBs, read by a single ADF."""

import math
from collections import Counter

import numpy as np
from shapely.geometry import LineString, Point

from bleakrock_charts.terminal import approach as ta
from bleakrock_charts.terminal.approach import excess_length_roc
from bleakrock_charts.terminal.visual import _terrain_under


def _distance(a, b):
    return float(np.linalg.norm(ta.pos(a) - ta.pos(b)) / ta.NM)


def _approach_alignment(faf, amap, end, on_airport=True):
    """Straight-in alignment of the FAF-to-MAP course with the landing runway.

    8260.3G ¶7-1-5.a applies ¶5-2-4.a. With an on-airport guiding facility
    (¶4-1-1.a) the course meets the extended centerline between the LTP and
    5,200 ft out, or passes within 500 ft of it 3,000 ft out
    (¶5-2-4.a(2)(a)). Off-airport it meets the centerline between the LTP and
    3,000 ft out (¶5-2-4.a(1)(a)). Convergence is limited to 30 degrees.
    """
    cr = ta.bearing(ta.pos(amap) - ta.pos(faf))
    if abs(ta.diff(cr, end["course"])) > 30:
        return False
    v = ta.unit(cr)
    w = ta.unit(end["course"])
    delta = ta.pos(faf) - ta.pos(end)

    def cross(a, b):
        return float(a[0] * b[1] - a[1] * b[0])

    if abs(cross(v, w)) > 1e-6:
        t = cross(delta, v) / cross(w, v)
        if -(5200 if on_airport else 3000) / ta.FT <= t <= 0:
            return True
    if not on_airport:
        # Only a course along the centerline itself, parallel to it, remains.
        return abs(cross(ta.pos(end) - ta.pos(faf), v)) < 1.0
    offset = np.abs(
        cross(ta.shift(ta.pos(end), end["course"], -3000 / ta.FNM) - ta.pos(faf), v)
    )
    return offset <= 500 / ta.FT


def _inbound_legs(airspace, radios):
    """Recover a specific inbound airway leg, including GeoJSON/older exports."""
    result = {}
    if not isinstance(airspace, dict):
        return result
    stations = {s["name"]: s["ident"] for s in radios}
    records = (
        airspace.get("features") or airspace.get("routes") or airspace.get("legs") or []
    )
    for record in records:
        p = record.get("properties", record)
        airway = p.get("id") or p.get("name") or p.get("route") or p.get("airway")
        mea = p.get("mea_ft")
        if not airway or mea is None:
            continue
        endpoints = []
        for key, legacy in (("from", "a"), ("to", "b")):
            node = p.get(key) or p.get(legacy)
            name = node.get("name") if isinstance(node, dict) else node
            ident = (
                p.get(key + "_ident")
                or (node.get("ident") if isinstance(node, dict) else None)
                or stations.get(name)
            )
            if name and not ident and str(name).isupper():
                ident = name  # An enroute intersection is published by its own name.
            endpoints.append((name, ident))
        if not all(name and ident for name, ident in endpoints):
            continue
        first, second = endpoints
        for origin, target in ((first, second), (second, first)):
            result.setdefault(target[0], []).append(
                {
                    "airway": airway,
                    "from": origin[0],
                    "from_ident": origin[1],
                    "to": target[0],
                    "to_ident": target[1],
                    "mea_ft": mea,
                }
            )
    return result


def _arrival_side(origin, routes, inbound):
    """Prefer a documented inbound segment; unqualified older routes need both sides."""
    allowed = {(airway, mea) for airway, mea in routes}
    choices = [
        leg
        for leg in inbound.get(origin["name"], [])
        if (leg["airway"], leg["mea_ft"]) in allowed
    ]
    if choices:
        return min(
            choices, key=lambda leg: (leg["mea_ft"], leg["airway"], leg["from_ident"])
        )
    floors = {}
    for airway, mea in routes:
        if airway and mea is not None:
            floors[airway] = max(mea, floors.get(airway, mea))
    if not floors:
        return None
    airway = min(floors, key=lambda route: (floors[route], route))
    return {
        "airway": airway,
        "to": origin["name"],
        "to_ident": origin["ident"],
        "mea_ft": floors[airway],
    }


def _join(st, radios, access, grid, cache):
    key = ("NDB remote join", st["name"])
    if key in cache:
        return cache[key]
    if "inbound NDB airway legs" not in cache:
        cache["inbound NDB airway legs"] = _inbound_legs(cache.get("airspace"), radios)
    inbound = cache["inbound NDB airway legs"]
    options = []
    for origin in radios:
        routes = access.get(origin["name"], [])
        if not routes:
            continue
        d = _distance(origin, st)
        if d >= (st["range_nm"] or 0) - 0.5:
            continue
        leg = _arrival_side(origin, routes, inbound)
        if leg is None:
            continue
        mea = leg["mea_ft"]
        if d < 0.1:
            floor = mea
        else:
            # 2,000 ft mountainous enroute clearance and the additional LF allowance.
            floor = ta.peak(
                grid,
                LineString([ta.pos(origin), ta.pos(st)]).buffer(8.68 * ta.NM),
                3500,
            )
        if floor is None:
            continue
        entry = max(mea, floor)
        if entry >= 18000 or not ta.can_receive(
            st, [ta.pos(origin), ta.pos(st)], floor, entry, cache["sea_ft"]
        ):
            continue
        arrival = ta.up(max(floor, entry - 500 * max(0, d - 2)))
        options.append((arrival, entry, d, leg, origin))
    cache[key] = min(options, key=lambda h: h[:3]) if options else None
    return cache[key]


def _entries(faf, dest, radios, access, grid, cache):
    cr = ta.bearing(ta.pos(dest) - ta.pos(faf))
    d = _distance(faf, dest)
    # The overhead FAF doubles as IAF. Hold on the remote beacon, on the
    # inbound course, before switching the ADF to the field beacon at passage.
    options = []
    for ifst in radios:
        if ifst["name"] == dest["name"]:
            continue
        over = ifst["name"] == faf["name"]
        if over:
            ic = cr
            length = 0
            intermediate = 0
        else:
            length = _distance(ifst, faf)
            if not 5 <= length <= 15:
                continue
            ic = ta.bearing(ta.pos(faf) - ta.pos(ifst))
            angle = abs(ta.diff(cr, ic))
            if angle > 30 or d < 1 + angle / 30:
                continue
            # Enclose the IF turn corners and both PFAF fix-displacement extents.
            inner = 1.25 + 0.15 * (d + 1)
            area = ta.trap(
                ta.shift(ta.pos(ifst), ic, -1),
                ta.shift(ta.pos(faf), ic, 1),
                6.2,
                inner,
                ic,
            )
            area = area.union(Point(ta.pos(faf)).buffer(inner * ta.NM))
            intermediate = ta.peak(grid, area, ta.INTER_ROC)
            if intermediate is None:
                continue
        join = _join(ifst, radios, access, grid, cache)
        if join is None:
            continue
        arrival, entry, dist, inbound_leg, origin = join
        held = ta.level_hold(grid, ta.pos(ifst), ic, 0, max(arrival, intermediate))
        if held is None:
            continue
        _, side, cap = held
        hmin = ta.peak(
            grid, ta.hold_bounds(ta.pos(ifst), ic, side, 0, cap), ta.HOLD_ROC
        )
        if hmin is None:
            continue
        run = max(intermediate, hmin)
        min_faf = (
            run if over else ta.up(max(intermediate, run - 318 * max(0, length - 2)))
        )
        pts = [
            ta.pos(ifst),
            ta.shift(ta.pos(ifst), ic, -12),
            ta.shift(ta.pos(ifst), ic, 6),
        ]
        if not ta.can_receive(ifst, pts, min(run, cap), cap, cache["sea_ft"]):
            continue
        if not over and not ta.can_receive(
            faf,
            [ta.pos(ifst), ta.pos(faf)],
            min_faf,
            max(run, arrival),
            cache["sea_ft"],
        ):
            continue
        options.append(
            {
                "origin": origin,
                "airway": inbound_leg["airway"],
                "inbound_leg": inbound_leg,
                "entry": entry,
                "arrival": arrival,
                "ifst": ifst,
                "if_course": ic,
                "floor": run,
                "faf_floor": min_faf,
                "side": side,
                "cap": cap,
                "over": over,
                "if_nm": length,
                "join_nm": dist,
            }
        )
    return options


def _misses(dest, cr, radios, vors, grid, cache):
    key = ("remote NDB missed", dest["name"], round(cr, 3))
    if key in cache:
        return cache[key]
    choices = []
    if dest["name"] in vors:
        for floor, mha, length, fix, track, hin, side, cap in ta.radial_escape(
            grid, vors[dest["name"]], cr, cache
        ):
            choices.append((floor, mha, length, fix, track, hin, side, cap))
    for other in radios:
        if other["name"] == dest["name"]:
            continue
        length = _distance(dest, other)
        heading = ta.bearing(ta.pos(other) - ta.pos(dest))
        if (
            not 2 <= length < min(24, other["range_nm"])
            or abs(ta.diff(heading, cr)) > 15
        ):
            continue
        result = ta.straight_missed(grid, ta.pos(dest), heading, length, 1.5, 550)
        if not result:
            continue
        minimum, top = result
        for hin in (heading, (heading + 180) % 360):
            hold = ta.level_hold(grid, ta.pos(other), hin, 0, ta.up(top + ta.HOLD_ROC))
            if hold is None:
                continue
            mha, side, cap = hold
            if not ta.can_receive(
                other,
                [ta.pos(dest), ta.pos(other)],
                max(minimum, 0),
                cap,
                cache["sea_ft"],
            ):
                continue
            floor = ta.up(
                max(
                    minimum,
                    mha - 200 * (length - 1.3),
                    mha - ta.HOLD_ROC + 550 - (length - 1.3) * ta.FNM / 40,
                ),
                20,
            )
            if max(mha, ta.up(floor)) <= cap:
                choices.append((floor, mha, length, other, heading, hin, side, cap))
    cache[key] = choices
    return choices


def _visual_straight(grid, end, course, mda, tch, angle):
    """A normal daylight path from MDA to the threshold, including weather range."""
    runway = ta.pos(end)
    distance = max(
        0, (mda - end["elevation_ft"] - tch) / ta.FT / math.tan(angle * ta.DEG)
    )
    if not 0 < distance <= 10000:
        return None
    points = np.linspace(
        ta.shift(runway, end["course"], -distance / ta.NM),
        runway,
        max(2, math.ceil(distance / 16)),
    )
    top = _terrain_under(grid.fine, points)
    if top is None or not np.isfinite(top).all():
        return None
    h = np.linspace(mda, end["elevation_ft"] + tch, len(points))
    if np.any(top > h):
        return None
    return np.hypot(distance, (mda - end["elevation_ft"]) / ta.FT) / ta.SM


def _make(
    site,
    ends,
    end,
    faf,
    dest,
    entry,
    miss,
    final,
    grid,
    timed=None,
    *,
    sea_ft,
    excess=0.0,
):
    cr = ta.bearing(ta.pos(dest) - ta.pos(faf))
    mdaf, mha, _, hfix, hcourse, hin, hside, hcap = miss
    # ¶2-8-5: the missed surface starts at MDA less final ROC and adjustments.
    mda = ta.up(max(final, mdaf + excess), 20)
    fep = np.linalg.norm(ta.pos(faf) - ta.pos(end)) / ta.NM
    if max(fep, _distance(faf, dest)) > 10:
        return None, "final exceeds 10 NM"
    if fep < 0.5:
        return None, "insufficient usable final distance"
    field = site["elevation_m"] * ta.FT
    papi = end.get("papi") or {}
    angle = papi.get("nominal_angle_deg", 3.0)
    tch = papi.get("pavement_tch_ft") or papi.get("nominal_tch_ft", 40)
    gt = end["elevation_ft"]
    # ¶5-2-4.a via ¶7-1-5.a: alignment tolerance follows the guiding facility.
    guide = faf if timed else dest
    aligned = _approach_alignment(faf, dest, end, ta.on_airport(guide, [end]))
    if aligned:
        # ¶3-2-1.c: minimum straight-in HAT is the 300 ft primary ROC of ¶7-1-5.c.
        mda = ta.up(max(mda, round(end.get("tdze_ft", gt)) + 300), 20)
    ff = ta.up(
        max(entry["faf_floor"], mda, gt + tch + math.tan(angle * ta.DEG) * fep * ta.FNM)
    )
    vda = math.degrees(math.atan2(ff - gt - tch, fep * ta.FNM))
    straight = (
        aligned
        and angle <= vda <= min(5.70, angle + 0.2 if papi else 5.70)
        and mda < ff
    )
    visual = _visual_straight(grid, end, cr, mda, tch, vda) if straight else None
    if timed and visual is not None:
        map_ltp = np.linalg.norm(timed["xy"] - ta.pos(end)) / ta.SM
        if map_ltp > visual:
            visual = None
    elif visual is not None:
        # Station-passage MAP: as for the other straight-in finals it must lie
        # at or before the threshold and within the visual descent distance.
        path_nm = (mda - gt - tch) / (ta.FNM * math.tan(vda * ta.DEG))
        if not ta.straight_in_map_ok(ta.pos(dest), end, path_nm):
            visual = None
    circ = visual is None
    if circ:
        c = ta.circle_min(grid, ends, field, mda)
        if not c:
            return None, "circling footprint lacks usable terrain"
        mda, car = c
        ff = ta.up(max(entry["faf_floor"], mda))
        map_xy = timed["xy"] if timed else ta.pos(dest)
        cvda = ta.circling_vda(ff, mda, ta.pos(faf), map_xy, ends)
        if cvda > ta.MAX_VDA_CAT_A:
            return None, "station FAF to CMDA exceeds full Category A angle"
        # ¶2-8-3: a MAP at a specified distance (timed) may be no farther from
        # the PFAF than the usable landing surface.
        if timed and timed["nm"] > ta.surface_distance_nm(ta.pos(faf), ends) + 0.01:
            return None, "timed MAP beyond first usable landing surface"
        vis = max(1.25, ta.quarter_sm(car * ta.NM / ta.SM))
        height = mda - round(field)
    else:
        vis = max(1 if mda - end["tdze_ft"] <= 880 else 1.25, ta.quarter_sm(visual))
        height = mda - round(end["tdze_ft"])
    if timed:
        mapdist = np.linalg.norm(timed["xy"] - ta.pos(end)) / ta.SM
        vis = max(vis, ta.quarter_sm(mapdist))
    if vis > 3:
        vis = math.ceil(vis)
    if vis * ta.SM > 10000:
        return None, "visibility exceeds simulated weather"
    if_alt = ta.up(max(entry["floor"], ff))
    if if_alt > entry["cap"] or max(mha, ta.up(mda)) > hcap:
        return None, "published altitude outside evaluated holding block"
    # 8260.19K ¶8-6-11.o(1): keep the formula 2-6-1 angle and TCH for a
    # straight-in aligned course, also when only circling minimums are published.
    straight_vda = (
        math.degrees(math.atan2(ff - gt - tch, fep * ta.FNM)) if aligned else None
    )
    if not ta.can_receive(guide, [ta.pos(faf), ta.pos(dest)], mda, ff, sea_ft):
        return None, "field NDB unavailable across final"
    mha = max(mha, ta.up(mda))
    ifst = entry["ifst"]
    origin = entry["origin"]

    def radiofix(role, st, alt):
        return ta.fix(
            role,
            st["ident"],
            ta.pos(st),
            alt,
            f"{st['name']} NDB {st['ident']} {st['frequency']} kHz",
        )

    entry_ft = max(entry["arrival"], if_alt)
    if entry_ft > entry["cap"]:
        return None, "IAF entry exceeds the holding ceiling"
    ia = radiofix(
        "IAF" if entry["over"] else "IAF/IF",
        ifst,
        entry_ft if entry["over"] else if_alt,
    )
    ia["entry_altitude_ft"] = entry_ft
    pf = radiofix("FAF", faf, ff)
    if timed:
        mp = ta.fix(
            "MAP",
            "TIME",
            timed["xy"],
            mda,
            f"Elapsed time for {timed['nm']:.1f} NM from {faf['ident']} station passage",
        )
    else:
        mp = radiofix("MAP", dest, mda)
    h = ta.fix(
        "MAHF",
        hfix["ident"],
        ta.pos(hfix),
        mha,
        f"{hfix['name']} NDB {hfix['ident']} {hfix['frequency']} kHz",
    )
    level_missed = mha == mda
    if hfix.get("transmitter"):
        dis = ta.published_dme(ta.pos(hfix), hfix["transmitter"], mha)
        h["label"] = f"D{dis:.1f}"
        h["description"] = (
            f"{hfix['ident']} R-{hfix['escape_radial']:03d} / {dis:.1f} DME"
        )
        if hfix.get("direction"):
            turn = (
                f"Make a {hfix['direction']} turn"
                if level_missed
                else f"Climbing {hfix['direction']} turn"
            )
            cmd = f"{turn} heading {hfix['escape_heading']:03d}° to intercept"
        else:
            cmd = "Fly" if level_missed else "Climb on"
        cmd += f" {hfix['ident']} VOR/DME R-{hfix['escape_radial']:03d} outbound"
        crossing = f"{h['label']} {hfix['ident']}"
    else:
        verb = "Proceed" if level_missed else "Climb"
        cmd = f"{verb} direct {h['description']} on {hcourse:03.0f}°"
        crossing = h["label"]
    mx = (
        f"{cmd}. Cross {crossing} at or above {mha:,} ft."
        if level_missed
        else f"{cmd} to {mha:,} ft at {crossing}."
    )
    mx += f" Hold {hin:03.0f}° inbound, {hside} turns, one minute."
    fixes = []
    legs = []
    if origin["name"] != ifst["name"]:
        src = radiofix("FEEDER", origin, max(entry["entry"], entry_ft))
        fixes.append(src)
        legs.append(ta.course_leg("feeder", src, ia, entry_ft))
    fixes.append(ia)
    if not entry["over"]:
        legs.append(ta.course_leg("intermediate", ia, pf, if_alt))
    fixes.extend([pf, mp, h])
    legs.extend(
        [ta.course_leg("final", pf, mp, ff), ta.course_leg("missed", mp, h, mha)]
    )
    if hfix.get("points"):
        legs[-1].update(
            points=hfix["points"],
            distance_nm=round(LineString(hfix["points"]).length / ta.NM, 2),
        )
    inbound = entry.get("inbound_leg", {})
    join_text = (
        f"From {inbound['from_ident']} via {entry['airway']} to {origin['ident']}."
        if inbound.get("from_ident")
        else f"From {entry['airway']} at {origin['ident']}."
    )
    return {
        "airport": site["name"],
        "title": "NDB-A" if circ else f"NDB RWY {end['ident']}",
        "category": "A",
        "runway": None if circ else end["ident"],
        "screened_runway": end["ident"],
        "circling": circ,
        "facility": guide,
        "final_guidance": "FROM remote NDB, timed MAP"
        if timed
        else "TO field NDB, station-passage MAP",
        "timed_map": None
        if not timed
        else {
            "distance_nm": timed["nm"],
            "timing_uncertainty_nm": round(timed["margin"], 3),
            "time_seconds": {
                str(gs): round(3600 * timed["nm"] / gs) for gs in (60, 75, 90)
            },
        },
        "remote_faf": {
            "name": faf["name"],
            "ident": faf["ident"],
            "frequency": faf["frequency"],
        },
        "course_deg": round(cr, 2),
        "feeder_airway": entry["airway"],
        "feeder_arrival": inbound,
        "fixes": fixes,
        "legs": legs,
        "straight_in_aligned": aligned,
        "vda_deg": None if straight_vda is None else round(straight_vda, 2),
        "tch_ft": tch if aligned else None,
        "circling_vda_deg": round(cvda, 2) if circ else None,
        "if_hold": {
            "fix": ia["label"],
            "inbound_deg": round(entry["if_course"], 1),
            "turns": entry["side"],
            "minutes": 1,
            "altitude_ft": if_alt,
            "maximum_altitude_ft": entry["cap"],
            "maximum_ias_kt": 175,
            "entry_altitude_ft": entry_ft,
        },
        "missed": {
            "text": mx,
            "altitude_ft": mha,
            "altitude_action": "level" if level_missed else "climb",
            "gradient_ft_nm": 200,
            "hold": {
                "fix": h["label"],
                "facility": hfix["ident"],
                "name": hfix["name"],
                "family": hfix["family"],
                "frequency": hfix["frequency"],
                "inbound_deg": round(hin, 1),
                "turns": hside,
                "minutes": 1,
                "altitude_ft": mha,
                "maximum_altitude_ft": hcap,
            },
        },
        "minima": {
            "mda_ft": mda,
            "hat_ft": height,
            "visibility_sm": vis,
            "night": False,
            "reference": "HAA" if circ else "HAT",
            **ta.alternate_minima(height, vis),
        },
        "notes": [
            f"{join_text} Cross {ifst['ident']} for entry at or above {entry_ft:,} ft. Hold {entry['if_course']:03.0f}° inbound, {entry['side']} turns.",
            (
                f"Hold over the {faf['ident']} FAF. No separate intermediate segment."
                if entry["over"]
                else f"Fly from {ifst['ident']} to {faf['ident']} on {entry['if_course']:03.0f}°."
            ),
            (
                f"Start the clock over {faf['ident']} and retain {faf['frequency']} kHz for the {cr:03.0f}° outbound final. Timed MAP {timed['nm']:.1f} NM from station."
                if timed
                else f"On the final inbound crossing of {faf['ident']}, retune ADF from {faf['frequency']} to {dest['frequency']} kHz, identify {dest['ident']} and track {cr:03.0f}° inbound. {dest['ident']} station passage is the MAP."
            ),
            "Day only. Current local altimeter and positive identification of each beacon required. Maximum holding speed 175 KIAS.",
        ],
    }, "supported"


def remote_options(site, end, ends, radios, vors, access, grid, cache):
    counts = Counter()
    options = []
    tried = []
    local = ta.station(site, "NDB")
    nearby = [
        st
        for st in radios
        if st["name"] != site["name"] and 0.5 <= _distance(st, local) <= 10
    ]
    if not nearby:
        return [], Counter({"no remote beacon within 10 NM of field MAP": 1}), []
    if end.get("elevation_ft") is None:
        return [], Counter({"unmeasured threshold": len(nearby)}), []
    for remote in nearby:
        tried.append(remote["ident"])
        cr = ta.bearing(ta.pos(local) - ta.pos(remote))
        d = _distance(remote, local)

        # Treat both FROM-remote and TO-local dispersions as protected. One ADF can
        # identify the remote station, then provide uninterrupted TO-field guidance.
        # Extend to both localizer-independent FEP and MAP, whichever is later.
        def spread(n):
            return 1.25 + 0.15 * max(0, n)

        extra = max(
            0.65, float((ta.pos(end) - ta.pos(local)) @ ta.unit(cr)) / ta.NM + 0.15
        )
        begin = ta.shift(ta.pos(remote), cr, -1)
        stop = ta.shift(ta.pos(local), cr, extra)
        area = ta.trap(begin, stop, spread(d + 1), spread(d + extra), cr)
        top = grid.peak(area)
        if top is None:
            counts["remote final footprint incomplete"] += 1
            continue
        entries = _entries(remote, local, radios, access, grid, cache)
        if not entries:
            counts["no assessed airway feeder and reversal or intermediate"] += 1
            continue
        selected = [(None, _misses(local, cr, radios, vors, grid, cache))]
        timed = _timed_fix(remote, local, ends, end)
        if timed:
            selected.append(
                (
                    timed,
                    _timed_misses(
                        remote,
                        local,
                        timed["xy"],
                        timed["margin"],
                        cr,
                        radios,
                        vors,
                        grid,
                        cache,
                    ),
                )
            )
        for timing, misses in selected:
            label = "FROM remote" if timing else "TO field"
            # ¶3-2-2.d: PFAF-to-MAP is the station distance or the timed length.
            excess = excess_length_roc(timing["nm"] if timing else d)
            floor = ta.up(top + 550 + excess)
            if not misses:
                counts[f"{label} / no assessed missed and receiving hold"] += 1
                continue
            for entry in entries:
                used = set()
                for miss in sorted(misses, key=lambda m: (m[0], m[1], m[2])):
                    k = (max(ta.up(floor, 20), ta.up(miss[0] + excess, 20)), miss[7])
                    if k in used:
                        continue
                    used.add(k)
                    p, reason = _make(
                        site,
                        ends,
                        end,
                        remote,
                        local,
                        entry,
                        miss,
                        floor,
                        grid,
                        timing,
                        sea_ft=cache["sea_ft"],
                        excess=excess,
                    )
                    counts["supported" if p else label + " / " + reason] += 1
                    if p:
                        options.append(p)
    return options, counts, tried


def _timed_misses(faf, local, map_pos, error_nm, cr, radios, vors, grid, cache):
    """Straight corridor and level hold from an early, timed radio-MAP."""
    key = ("timed NDB escape", faf["name"], local["name"], tuple(map_pos))
    if key in cache:
        return cache[key]
    targets = []
    for st in radios:
        if st["name"] == faf["name"]:
            continue
        d = np.linalg.norm(ta.pos(st) - map_pos) / ta.NM
        h = ta.bearing(ta.pos(st) - map_pos)
        if not 2 < d < min(24, st["range_nm"]) or abs(ta.diff(cr, h)) > 15:
            continue
        targets.append((st, h, 0, st))
    vor = vors.get(local["name"])
    if vor:
        for rad in (8, 14, 20):
            hp = ta.shift(ta.pos(vor), cr, rad)
            target = {
                **vor,
                "x": float(hp[0]),
                "z": float(hp[1]),
                "transmitter": vor,
                "escape_radial": round(cr) % 360,
                "escape_heading": round(cr) % 360,
                "direction": None,
                "points": [map_pos.tolist(), hp.tolist()],
            }
            targets.append((target, cr, rad, vor))
    options = []
    width = 1.25 + 0.15 * np.linalg.norm(map_pos - ta.pos(faf)) / ta.NM
    for st, hd, rad, guide in targets:
        end = ta.pos(st)
        length = np.linalg.norm(end - map_pos) / ta.NM
        pre = ta.shift(map_pos, cr, -error_nm)
        late = ta.shift(map_pos, cr, error_nm)
        w1 = width + 0.4
        # Protect the full early/late MAP line and its transition to the new
        # course. The sloping surface earns no climb until beyond the late fix.
        outer = min(6, w1 + (6 - w1) * min(1, (length + error_nm + 1) / 15))
        shape = (
            ta.trap(pre, ta.shift(end, hd, 0.8), w1, outer, hd)
            .union(ta.trap(pre, late, w1, w1, cr))
            .convex_hull.buffer(0.25 * ta.NM)
        )
        samples = grid.samples(shape)
        if samples is None:
            continue
        x, z, top = samples
        v = ta.unit(hd)
        credit = np.maximum(
            0,
            ((x - map_pos[0]) * v[0] + (z - map_pos[1]) * v[1] - grid.margin) / ta.NM
            - error_nm,
        )
        mda = float(np.max(top + 550 - credit * ta.FNM / 40))
        peak = ta.up(float(top.max()) + ta.HOLD_ROC)
        for hin in (hd, (hd + 180) % 360):
            hold = ta.level_hold(grid, end, hin, rad, peak, guide if rad else None)
            if not hold:
                continue
            mha, side, cap = hold
            if not ta.can_receive(
                guide, [map_pos, end], max(0, mda), cap, cache["sea_ft"]
            ):
                continue
            travel = max(0, length - error_nm - 0.8)
            need = ta.up(
                max(
                    mda,
                    mha - 200 * travel,
                    mha - ta.HOLD_ROC + 550 - travel * ta.FNM / 40,
                ),
                20,
            )
            if max(ta.up(need), mha) <= cap:
                options.append((need, mha, length, st, hd, hin, side, cap))
    cache[key] = options
    return options


def _timed_fix(remote, local, ends, end):
    cr = ta.bearing(ta.pos(local) - ta.pos(remote))
    d = _distance(remote, local)
    first = min(
        LineString([ta.pos(e), [e["der_x"], e["der_z"]]]).distance(
            Point(ta.pos(remote))
        )
        / ta.NM
        for e in ends
    )
    # Place the nominal MAP, and its late timing allowance, before the first
    # usable landing surface. Use integer-tenth miles for repeatable time tables.
    length = math.floor((min(first, d) - 1.125) / 1.10 * 10) / 10
    if length < 1 or max(d, np.linalg.norm(ta.pos(end) - ta.pos(remote)) / ta.NM) > 10:
        return None
    error = 1 + 0.10 * length + 0.125
    return {"xy": ta.shift(ta.pos(remote), cr, length), "nm": length, "margin": error}
