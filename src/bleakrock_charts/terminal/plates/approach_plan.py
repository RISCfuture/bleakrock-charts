"""Conventional approach plan. Page units are points; all fixes use simulator metres."""

import itertools
import math
import re

import numpy as np
from reportlab.pdfbase.pdfmetrics import stringWidth
from shapely.geometry import LineString, Point, Polygon, box

from bleakrock_charts.terminal.fix_names import radio_text
from bleakrock_charts.terminal.plates.approach_page import tenths
from bleakrock_charts.terminal.plates.map import (
    NM,
    Plan,
    degree,
    direction,
    holding_points,
    xy,
)
from bleakrock_charts.terminal.plates.plan_symbols import (
    close_plan,
    contour_key,
    fix_symbol,
    label,
    mark,
    path,
    plan_grid,
    pointer,
    station,
    station_plate,
)
from bleakrock_charts.terminal.plates.type import (
    BOLD,
    BOLD_ITALIC,
    ITALIC,
    REGULAR,
    feet,
)

BLACK = "#181818"
SECONDARY = "#737777"
SUB_SIZE = 7


def transition_text(leg):
    """Distance and altitude after the course: '16.9  7100′'."""
    return f"{tenths(leg['distance_nm'])}  {feet(leg['altitude_ft'])}"


def runway_layout(plan, a, g):
    # One common magnification preserves the alignment of crossing or parallel runways.
    c = plan.c
    origin = np.asarray(xy(a))
    cen = np.asarray(plan.page(origin))
    runways = g["runways"]
    scale = max(plan.scale, 15 / max(r["length_m"] for r in runways))
    for rw in runways:
        e = rw["ends"][0]
        first = cen + (np.asarray(xy(e)) - origin) * scale
        second = cen + (np.array([e["der_x"], e["der_z"]]) - origin) * scale
        path(c, [first, second], 2.6)
        path(
            c,
            [
                first + 0.6 * (second - first) / np.linalg.norm(second - first),
                second - 0.6 * (second - first) / np.linalg.norm(second - first),
            ],
            1.2,
            color="#ffffff",
        )
        plan.used.append(LineString([first, second]).buffer(2))
    return cen


def track_label(plan, start, end, value, sub="", size=10, side=1, along=0.5):
    delta = end - start
    length = np.linalg.norm(delta)
    if length < 5:
        return
    u = delta / length
    # Read the lettering from the near edge of a north-up chart.
    if u[0] < 0:
        u = -u
    v = np.array([-u[1], u[0]])
    angle = math.degrees(math.atan2(u[1], u[0]))
    # Jeppesen legend p. 78 item 3: course, then distance and altitude, read
    # in that order along the transition track.
    sub = f"  {sub}" if sub else ""
    w = stringWidth(value, BOLD, size) + stringWidth(sub, REGULAR, SUB_SIZE)
    h = size + 1
    candidates = []
    for fraction in (along, along - 0.12, along + 0.12):
        for which in (side, -side):
            loc = start + fraction * delta + which * (h / 2 + 3.7) * v
            corners = [
                loc + sx * (w / 2 + 1) * u + sy * (h / 2 + 1) * v
                for sx, sy in ((-1, -1), (-1, 1), (1, 1), (1, -1))
            ]
            bounds = Polygon(corners)
            score = sum(
                old.intersection(bounds).area
                for old in plan.used
                if old.intersects(bounds)
            )
            left_edge, b, pw, ph = plan.rect
            score += (
                5
                * bounds.difference(
                    box(left_edge + 7, b + 2, left_edge + pw - 3, b + ph - 2)
                ).area
            )
            candidates.append((score, loc, bounds))
    _, loc, bounds = min(candidates, key=lambda z: z[0])
    plan.used.append(bounds)
    c = plan.c
    c.saveState()
    c.translate(*loc)
    c.rotate(angle)
    mark(c, -w / 2, -size * 0.32, value, size, BOLD)
    if sub:
        x = -w / 2 + stringWidth(value, BOLD, size)
        mark(c, x, -size * 0.32, sub, SUB_SIZE, REGULAR)
    c.restoreState()
    return bounds


def procedure_turn_headings(pt):
    """The 45 degree outbound heading of a procedure turn and its reciprocal.

    16-1 at Oakden, outbound 195 deg with a right turn: 240 deg, then 060 deg.
    """
    side = 1 if pt["side"] == "right" else -1
    heading = pt["outbound_deg"] + side * 45
    return degree(heading), degree(heading + 180)


def fix_annotation(plan, anchor, rows):
    """Place the fix identification and its leader clear of existing chart markings."""
    width = max(stringWidth(s, font, size) for s, font, size in rows)
    height = sum(size + 1 for _, _, size in rows)
    line_bounds = []
    yline = height
    for text, font, size in rows:
        yline -= size
        half = stringWidth(text, font, size) / 2
        line_bounds.append(
            (width / 2 - half, yline - 0.6, width / 2 + half, yline + 0.78 * size)
        )
        yline -= 1
    left, bottom, w, h = plan.rect
    origin = Point(anchor)
    if not hasattr(plan, "leaders"):
        plan.leaders = []
    leaders = plan.leaders
    best = None
    for gap in (5, 12, 23, 38, 57):
        for dx, dy in (
            (gap, -height / 2),
            (-gap - width, -height / 2),
            (gap, gap / 2),
            (-gap - width, gap / 2),
            (gap, -gap / 2 - height),
            (-gap - width, -gap / 2 - height),
            (-width / 2, gap),
            (-width / 2, -gap - height),
        ):
            x = min(max(left + 10, anchor[0] + dx), left + w - width - 3)
            y = min(max(bottom + 3, anchor[1] + dy), bottom + h - height - 3)
            frame = box(x - 1, y - 1, x + width + 1, y + height + 1)
            ends = (
                np.clip(anchor, [x + left_edge, y + b], [x + r, y + t])
                for left_edge, b, r, t in line_bounds
            )
            end = min(ends, key=lambda point: math.dist(anchor, point))
            length = math.dist(anchor, end)
            leader = None
            if length > 5.8:
                begin = anchor + (end - anchor) * 3.7 / length
                leader = LineString([begin, end - (end - anchor) / length])
            overlap = sum(
                frame.intersection(s).area for s in plan.used if s.intersects(frame)
            )
            crossing = 0
            if leader is not None:
                crossing = sum(
                    s.intersection(leader).length
                    for s in plan.used
                    if not s.covers(origin) and s.intersects(leader)
                )
            # Leaders of neighbouring fixes must not cross: the labels then
            # read in the same order as the fixes along the track.
            tangled = 0
            if leader is not None:
                tangled = sum(leader.crosses(old) for old in leaders)
            center = np.array(frame.centroid.coords[0])
            for other, other_frame in getattr(plan, "annotations", ()):
                d = np.subtract(anchor, other)
                if not 0 < np.linalg.norm(d) < 70:
                    continue
                order = np.dot(center - np.array(other_frame.centroid.coords[0]), d)
                tangled += order < 0
            cost = 14 * overlap + 6 * crossing + length + 400 * tangled
            if best is None or cost < best[0]:
                best = cost, x, y, frame, leader
    _, x, y, frame, leader = best
    plan.used.append(frame)
    if leader is not None:
        path(plan.c, list(leader.coords), 0.45)
        plan.used.append(leader.buffer(0.7))
        leaders.append(LineString([anchor, *leader.coords]))
    plan.annotations = getattr(plan, "annotations", []) + [(tuple(anchor), frame)]
    line_y = y + height
    for text, font, size in rows:
        line_y -= size
        mark(plan.c, x + width / 2, line_y, text, size, font, "center")
        line_y -= 1


SPOT_SIZE = 5.8


def spot_label_box(spot, text, placement, size=SPOT_SIZE):
    """Text box of a spot elevation beside its dot: (box, baseline origin)."""
    w = stringWidth(text, ITALIC, size)
    sx, sy = placement
    x = spot[0] + 2.5 if sx > 0 else spot[0] - 2.5 - w
    y = spot[1] + 2 if sy > 0 else spot[1] - 2 - 0.75 * size
    return box(x, y - 0.22 * size, x + w, y + 0.78 * size), (x, y)


def arrow_polygon(tip, unit, length=6, spread=1.5):
    norm = np.array([-unit[1], unit[0]])
    return Polygon(
        [tip, tip - length * unit + spread * norm, tip - length * unit - spread * norm]
    )


def terrain_arrow(spot, label_box, used=(), clearance=1.2):
    """Highest-terrain arrow pointing at the dot from the side away from its label.

    Jeppesen legend p. 79 item 18 (El Monte VOR-A 5558′): the arrow marks the
    dot and leaves the elevation figures clear. Returns (tip, unit, polygon).
    """
    spot = np.asarray(spot, dtype=float)
    away = spot - np.array(label_box.centroid.coords[0])
    away /= max(np.linalg.norm(away), 1e-6)
    best = None
    for angle in range(0, 360, 15):
        # unit points from the arrow's base toward the dot.
        unit = -np.array([math.cos(math.radians(angle)), math.sin(math.radians(angle))])
        tip = spot - 2 * unit
        shape = arrow_polygon(tip, unit)
        gap = shape.distance(label_box)
        if gap < clearance:
            continue
        overlap = sum(shape.intersection(o).area for o in used if shape.intersects(o))
        # Prefer the direction opposite the label, then the upper side.
        cost = 10 * overlap - float(np.dot(-unit, away)) - 0.6 * (-unit[1])
        if best is None or cost < best[0]:
            best = cost, tip, unit, shape
    _, tip, unit, shape = best
    return tip, unit, shape


def spot_heights(plan, terrain_points, limit=6):
    """Spot elevations; an arrow marks the highest only if it is the frame's highest."""
    c = plan.c
    left_edge, b, w, h = plan.rect
    inner = box(left_edge + 3, b + 3, left_edge + w - 3, b + h - 3)
    seen = []
    for pt, val in terrain_points:
        spot = np.asarray(plan.page(pt))
        if not inner.contains(Point(spot)) or any(
            np.linalg.norm(spot - s) < 40 for s, _, _ in seen
        ):
            continue
        text = feet(val)
        for placement in ((1, 1), (-1, 1), (1, -1), (-1, -1)):
            bounds, origin = spot_label_box(spot, text, placement)
            area = bounds.union(Point(spot).buffer(1.6))
            if inner.contains(area) and not any(
                area.intersects(old) for old in plan.used
            ):
                break
        else:
            continue
        c.setFillGray(0.12)
        c.circle(*spot, 1.05, fill=1, stroke=0)
        mark(c, *origin, text, SPOT_SIZE, ITALIC)
        plan.used.append(area)
        seen.append((spot, val, bounds))
        if len(seen) >= limit:
            break
    highest = getattr(plan, "highest", None)
    if not seen:
        return seen
    spot, val, bounds = seen[0]
    # Item 18 marks the highest portrayed point. Omit it when higher terrain
    # in the frame (including coarse envelope cells) has no spot elevation.
    if highest and highest[1] is not None and highest[1] > val:
        return seen
    tip, unit, shape = terrain_arrow(spot, bounds, plan.used)
    pointer(c, tip, unit, 6, 1.5)
    plan.used.append(shape)
    plan.terrain_arrow = (shape, bounds)
    return seen


def draw_plan(c, rect, p, a, g, terrain, msa):
    fixes = p["fixes"]
    f = p["facility"]
    mahf = next(i for i in fixes if i["role"] == "MAHF")
    mahold = p["missed"]["hold"]
    racetracks = [(mahf, mahold, True)]
    if p.get("if_hold"):
        racetracks.append(
            (
                next(
                    i
                    for i in fixes
                    if i["role"] in ("IAF/IF", "IAF", "IF")
                    and i["label"] == p["if_hold"]["fix"]
                ),
                p["if_hold"],
                False,
            )
        )
    tracks = [
        (fix, hold, miss, holding_points(fix, hold)) for fix, hold, miss in racetracks
    ]
    nodes = [xy(a), xy(f), *[xy(i) for i in fixes]]
    nodes += [pt for leg in p["legs"] for pt in leg["points"]]
    nodes += [pt for _, _, _, pts in tracks for pt in pts]
    plan = Plan(c, rect, nodes, terrain)

    def page(pt):
        return np.asarray(plan.page(pt))

    left_edge, b, w, h = rect
    plan_grid(plan)
    for water in getattr(terrain, "rivers", ()):
        if len(water) > 2 and LineString(water).length > 3 * NM:
            path(c, [page(pt) for pt in water], 0.65, color="#adbdc2")
    final_points = [
        pt
        for leg in p["legs"]
        if leg["kind"].startswith("final")
        for pt in leg["points"]
    ]
    final_axis = LineString(final_points) if len(final_points) >= 2 else None
    for other, charted in getattr(terrain, "chart_airports", ()):
        if other["name"] == a["name"]:
            continue
        if not charted and (
            final_axis is None or final_axis.distance(Point(xy(other))) > NM
        ):
            continue
        pt = page(xy(other))
        if not (
            left_edge + 14 < pt[0] < left_edge + w - 12 and b + 10 < pt[1] < b + h - 10
        ):
            continue
        if math.dist(xy(other), xy(f)) < 500:
            continue
        if any(
            " NDB " in fix["description"] and math.dist(xy(fix), xy(other)) < 50
            for fix in fixes
        ):
            continue  # The labeled station symbol already identifies this location.
        c.setStrokeGray(0.48)
        c.setLineWidth(0.9)
        c.circle(*pt, 2.8)
        for ang in range(0, 360, 45):
            v = direction(ang)
            path(c, [pt + 2.8 * v, pt + 4.2 * v], 0.8, color=SECONDARY)
        plan.used.append(Point(pt).buffer(4))
        plan.label(pt, [other["name"]], size=5.8, faint=True)

    def reciprocal(leg):
        difference = abs((leg["course_deg"] - p["course_deg"]) % 360 - 180)
        return (
            leg["kind"] == "feeder"
            and difference < 2
            and final_axis is not None
            and LineString(leg["points"])
            .intersection(final_axis.buffer(0.12 * NM))
            .length
            > NM
        )

    for leg in p["legs"]:
        pts = [page(pt) for pt in leg["points"]]
        kind = leg["kind"]
        if reciprocal(leg):
            # These transitions fly the final radial in the opposite direction. The
            # offset course arrow avoids printing a second track through the final.
            continue
        width = (
            1.95
            if kind.startswith(("final", "intermediate")) or "missed" in kind
            else 1.1
        )
        path(c, pts, width, [5.6, 2.4] if "missed" in kind else ())
        plan.used.append(LineString(pts).buffer(width / 2 + 0.35))
    for fix, hold, miss, world in tracks:
        pts = [page(i) for i in world]
        path(c, pts, 1.1 if miss else 1.85)
        plan.used.append(LineString(pts).buffer(1.4))
        for i, j, bearing in (
            (22, 23, hold["inbound_deg"] + 180),
            (-2, -1, hold["inbound_deg"]),
        ):
            delta = pts[j] - pts[i]
            if np.linalg.norm(delta) > 4:
                pointer(
                    c, pts[i] + 0.57 * delta, delta / np.linalg.norm(delta), 4.5, 1.25
                )
                track_label(plan, pts[i], pts[j], degree(bearing), size=6.3)
    identified = set()
    for fix in fixes:
        point = page(xy(fix))
        key = tuple(xy(fix))
        if math.dist(key, xy(f)) < 50 or fix["role"] == "PT LIMIT" or key in identified:
            continue
        identified.add(key)
        radio_fix = re.search(r"(.+) NDB (\S+) ([0-9.]+) kHz", fix["description"])
        if radio_fix:
            station(c, point, False)
            plan.used.append(Point(point).buffer(8.7))
            station_plate(
                plan,
                point,
                {
                    "name": radio_fix[1],
                    "ident": radio_fix[2],
                    "frequency": float(radio_fix[3]),
                    "family": "NDB",
                },
                shadow=False,
            )
        else:
            fix_symbol(c, point)
            plan.used.append(Point(point).buffer(3.9))
    radio = page(xy(f))
    station(c, radio, f["family"] == "VOR")
    plan.used.append(Point(radio).buffer(8.7))
    apt = runway_layout(plan, a, g)
    if math.dist(xy(a), xy(f)) > 1600:
        label(plan, apt, [(a["name"].upper(), REGULAR, 6.6)])
    station_plate(plan, radio, f)
    if (
        f["family"] == "NDB"
        and mahold["family"] == "VOR"
        and mahold["facility"] == a["ident"]
        and a.get("vor_x") is not None
        and a.get("vor_z") is not None
    ):
        vor = {
            "name": a["name"],
            "ident": mahold["facility"],
            "family": "VOR",
            "frequency": mahold["frequency"],
        }
        vor_point = page((a["vor_x"], a["vor_z"]))
        if np.linalg.norm(vor_point - radio) > 8:
            station(c, vor_point, True)
        station_plate(plan, vor_point, vor, shadow=False)
    for leg in p["legs"]:
        start, end = page(leg["points"][0]), page(leg["points"][-1])
        kind = leg["kind"]
        if reciprocal(leg):
            delta = end - start
            if np.linalg.norm(delta) < 4:
                continue
            u = delta / np.linalg.norm(delta)
            v = np.array([-u[1], u[0]])
            center = start + 0.54 * delta + 5 * v
            reach = min(17, 0.23 * np.linalg.norm(delta))
            tail, tip = center - u * reach, center + u * reach
            path(c, [tail, tip], 0.6)
            pointer(c, tip, u, 6, 1.55)
            plan.used.append(LineString([tail, tip]).buffer(1.3))
            track_label(
                plan,
                tail,
                tip,
                degree(leg["course_deg"]),
                transition_text(leg),
                7.7,
            )
        elif kind == "feeder":
            track_label(
                plan,
                start,
                end,
                degree(leg["course_deg"]),
                transition_text(leg),
                7.7,
            )
        elif kind == "procedure turn outbound":
            pt = p["procedure_turn"]
            out = direction(pt["outbound_deg"])
            limit = np.linalg.norm(end - start)
            side = 1 if pt["side"] == "right" else -1
            away = direction(pt["outbound_deg"] + side * 45)
            back = direction(pt["outbound_deg"] - side * 45)
            # This barb identifies the maneuvering side. Its position along the
            # course is illustrative and the complete symbol is inside the limit.
            corner = start + 0.69 * limit * out
            bend = corner + min(14, 0.14 * limit) * away
            radius = min(2.8, 0.025 * limit)
            turn = [
                bend + radius * (math.sin(t) * away + (1 - math.cos(t)) * back)
                for t in np.linspace(0, math.pi, 11)
            ]
            tip = turn[-1] - 2.1 * radius * away
            barb = [corner, *turn, tip]
            path(c, barb, 1.05)
            pointer(c, tip, -away, 3.5, 1.05)
            plan.used.append(LineString(barb).buffer(1.7))
            # The 45 degree heading beside the barb and its reciprocal in line
            # beyond the turn, clear of the final course (legend p. 78).
            outbound_heading, inbound_heading = procedure_turn_headings(pt)
            track_label(plan, corner, bend, outbound_heading, size=6.3, side=-1)
            reading = away if away[0] >= 0 else -away
            size = 6.3
            w = stringWidth(inbound_heading, BOLD, size)
            loc = bend + (radius + 2.2 + w / 2) * away + radius * back
            angle = math.degrees(math.atan2(reading[1], reading[0]))
            c.saveState()
            c.translate(*loc)
            c.rotate(angle)
            mark(c, 0, -size * 0.32, inbound_heading, size, BOLD, "center")
            c.restoreState()
            plan.used.append(
                LineString([loc - (w / 2) * away, loc + (w / 2) * away]).buffer(
                    size / 2 + 0.5
                )
            )
            normal = direction(pt["outbound_deg"] - side * 90)
            center = start + 0.40 * limit * out + 4.2 * normal
            reach = min(8, 0.11 * limit)
            tail, arrow_tip = center - reach * out, center + reach * out
            path(c, [tail, arrow_tip], 0.65)
            pointer(c, arrow_tip, out, 4.8, 1.45)
            plan.used.append(LineString([tail, arrow_tip]).buffer(1.2))
            track_label(plan, tail, arrow_tip, degree(leg["course_deg"]), size=8.2)
            label(
                plan,
                end,
                [
                    (f"Remain within {pt['limit_nm']:g} NM", REGULAR, 6.7),
                    (feet(pt["altitude_ft"]), BOLD, 7.3),
                ],
            )
        elif kind == "intermediate" or (
            kind == "final" and not any(v["kind"] == "intermediate" for v in p["legs"])
        ):
            track_label(plan, start, end, degree(leg["course_deg"]), size=12)
            delta = end - start
            if np.linalg.norm(delta) > 8:
                pointer(c, start + 0.64 * delta, delta / np.linalg.norm(delta), 7, 1.8)
        elif "arc" in kind:
            j = len(leg["points"]) // 2
            point = page(leg["points"][j])
            radial = p["initial_arc"]["lead_radial"]
            lead = (
                np.asarray(xy(f))
                + direction(radial) * p["initial_arc"]["radius_nm"] * NM
            )
            v = direction(radial)
            path(c, [page(lead) - v * 7, page(lead) + v * 7], 0.6, color=SECONDARY)
            label(plan, page(lead), [(f"Lead R-{radial:03d}", ITALIC, 6.6)])
            label(
                plan,
                point,
                [
                    (
                        f"D{p['initial_arc']['radius_nm']:.1f} {f['ident']} Arc",
                        BOLD_ITALIC,
                        7.8,
                    ),
                    (feet(leg["altitude_ft"]) + "  NoPT", REGULAR, 7.1),
                ],
            )
        elif "missed" in kind:
            points = [page(pt) for pt in leg["points"]]
            start, end = max(
                itertools.pairwise(points), key=lambda pair: math.dist(*pair)
            )
            delta = end - start
            if np.linalg.norm(delta) > 12:
                pointer(
                    c, start + 0.64 * delta, delta / np.linalg.norm(delta), 6.5, 1.8
                )
                if f["family"] == "NDB" and len(points) == 2:
                    track_label(
                        plan, start, end, degree(leg["course_deg"]), size=8, along=0.43
                    )
    labeled_locations = set()
    for fix in fixes:
        if fix["role"] in ("FEEDER", "PT LIMIT"):
            continue
        role = fix["role"]
        name = fix["label"]
        location = (fix["x"], fix["z"])
        if location in labeled_locations:
            continue
        labeled_locations.add(location)
        same = {f["role"] for f in fixes if (f["x"], f["z"]) == location}
        if (
            role == "MAP"
            and same == {"MAP"}
            and f["family"] == "NDB"
            and location == xy(f)
        ):
            # Station passage is the MAP. The primary radio box labels it in place.
            continue
        role_text = "IF/IAF" if role == "IAF/IF" else role
        if role == "IAF" and "FAF" in same:
            role_text = "IAF/FAF"
        elif role == "IAF" and "MAP" in same:
            role_text = "IAF/MAP"
        rows = []
        if role in ("IAF/IF", "IAF", "IF"):
            rows.append((f"({role_text})", REGULAR, 6.3))
        rows.append(
            (
                name + " " + (mahold["facility"] if role == "MAHF" else f["ident"])
                if re.fullmatch(r"D[0-9.]+", name)
                else name,
                BOLD if fix.get("name") else BOLD_ITALIC,
                8.3,
            )
        )
        radial = re.search(r"R-\d{3}", fix.get("description", ""))
        if fix.get("name"):
            makeup = radio_text(fix) + ("  " + radial.group() if radial else "")
            rows.append((makeup, REGULAR, 6.8))
        elif radial and role in ("IAF", "IF", "MAHF"):
            rows.append((radial.group(), ITALIC, 6.4))
        if role == "IAF" and p.get("feeder_airway"):
            entry_label = ("From " if f["family"] == "NDB" else "") + p["feeder_airway"]
            arrival = p.get("feeder_arrival")
            if arrival and arrival.get("from_ident"):
                entry_label = f"{arrival['airway']} from {arrival['from_ident']}"
            rows.append((entry_label, REGULAR, 6.5))
        if role in ("IAF/IF", "IF", "IAF", "MAHF"):
            altitude = feet(fix["altitude_ft"])
            if role_text == "IAF/FAF":
                faf = next(
                    pt for pt in fixes if pt["role"] == "FAF" and xy(pt) == location
                )
                if faf["altitude_ft"] != fix["altitude_ft"]:
                    rows.append((altitude + " entry", BOLD, 7))
                    altitude = feet(faf["altitude_ft"]) + " FAF"
            rows.append((altitude, BOLD, 7))
        if role == "MAHF" or (role in ("IAF", "IAF/IF") and p.get("if_hold")):
            hold = mahold if role == "MAHF" else p["if_hold"]
            if hold.get("maximum_altitude_ft"):
                rows.append(("MAX " + feet(hold["maximum_altitude_ft"]), REGULAR, 5.9))
            if hold.get("maximum_ias_kt") or hold is mahold:
                rows.append(
                    (f"MAX {hold.get('maximum_ias_kt') or 175:g} KT", REGULAR, 5.9)
                )
        fix_annotation(plan, page(xy(fix)), rows)
    entry = next((i for i in fixes if i["role"] == "FEEDER"), None)
    if entry:
        label(
            plan,
            page(xy(entry)),
            [(f"From {p['feeder_airway']}  {feet(entry['altitude_ft'])}", ITALIC, 6.6)],
        )
    # The legend generally selects isolated elevations 400 ft or more above the field.
    threshold = a["elevation_m"] / 0.3048 + 400
    spot_heights(plan, [(pt, val) for pt, val in plan.peaks if val >= threshold])
    corridor = LineString([pt for leg in p["legs"] for pt in leg["points"]])
    count = 0
    for ob in sorted(terrain.obstacles, key=lambda o: -o["top_ft"]):
        if ob["top_ft"] < threshold:
            continue
        elevation = terrain.elevation(*xy(ob))
        prominence = ob["top_ft"] - ob.get(
            "base_ft", elevation if elevation is not None else ob["top_ft"]
        )
        if corridor.distance(Point(xy(ob))) > 3 * NM or (
            ob["kind"].lower() not in ("mast", "tower", "cell tower")
            and prominence < 200
        ):
            continue
        spot = page(xy(ob))
        if not (
            left_edge + 16 < spot[0] < left_edge + w - 32
            and b + 9 < spot[1] < b + h - 14
        ):
            continue
        bounds = box(spot[0] - 3, spot[1] - 2, spot[0] + 27, spot[1] + 10)
        if any(bounds.intersects(old) for old in plan.used):
            continue
        if ob.get("kind", "").lower() in ("rock", "tree", "windsock", "runway light"):
            continue
        path(c, [spot + [-2.3, 0], spot + [0, 6], spot + [2.3, 0]], 0.65)
        mark(c, spot[0] + 3.3, spot[1] + 4, feet(math.ceil(ob["top_ft"])), 6, ITALIC)
        plan.used.append(bounds)
        count += 1
        if count == 3:
            break
    contour_key(plan)
    close_plan(plan)
