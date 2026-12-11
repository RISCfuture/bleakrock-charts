"""To-scale conventional graphic obstacle departures for the Bleakrock terminal book.

The content is the FAA Order 8260.46K graphic ODP; the presentation follows
the Jeppesen SID/DP legend (Introduction to Jeppesen Navigation Charts, PDF
pp. 65-70): to-scale plan with north arrow and scale, procedure altitudes
with line-work, magenta speed limits with their "Until" point, leg tracks and
distances, labelled holds, the highest terrain arrowed, and the route
description, take-off minimums and obstacle notes in Jeppesen mixed case with
the 8260.46K ¶2-1-1.l labels in bold.
"""

import math

import numpy as np
from reportlab.lib.colors import HexColor, white
from reportlab.pdfbase.pdfmetrics import stringWidth
from shapely.geometry import LineString, Point, Polygon, box
from shapely.ops import unary_union

from bleakrock_charts.terminal.msa import evaluate_msa
from bleakrock_charts.terminal.plates.departure_text import (
    climb_text,
    draw_line,
    runs,
    wrap,
)
from bleakrock_charts.terminal.plates.map import (
    NM,
    Plan,
    degree,
    direction,
    holding_points,
    xy,
)
from bleakrock_charts.terminal.plates.msa_symbols import draw_plan_msa
from bleakrock_charts.terminal.plates.plan_symbols import (
    close_plan,
    contour_key,
    fix_symbol,
    mark,
    path,
    plan_grid,
    pointer,
    station,
    station_plate,
)
from bleakrock_charts.terminal.plates.plan_symbols import (
    label as fix_label,
)
from bleakrock_charts.terminal.plates.type import (
    BOLD,
    BOTTOM,
    ITALIC,
    REGULAR,
    TOP,
    L,
    R,
    W,
    feet,
    footer,
    header,
    ink,
    mhz,
)

ALTITUDE = "#274e90"
SPEED = "#a22266"
BLACK = "#151515"
GREY = "#646967"
NOTE_SIZE = 6.1
ROUTE_SIZE = 8.0
MINIMUMS_SIZE = 7.6
# The smallest plan view kept when the obstacle notes move below it.
MIN_PLAN = 200


def _underlined(c, x, y, value, size, color, align="center"):
    """A procedure altitude with Jeppesen line-work below: at or above."""
    ink(c, x, y, value, size, BOLD, align, color)
    width = stringWidth(value, BOLD, size)
    left = x - width / 2 if align == "center" else x
    c.setStrokeColor(HexColor(color))
    c.setLineWidth(0.8)
    c.line(left, y - 1.3, left + width, y - 1.3)


def _min_alt(c, x, y, n, size):
    _underlined(c, x, y, feet(n), size, ALTITUDE)


def _place(plan, anchor, size, offsets, track, margin=1.5, register=True, score=False):
    """Pick the clearest of the offered positions; the first wins a tie."""
    x, y = anchor
    w, h = size
    left_edge, b, pw, ph = plan.rect
    options = []
    for rank, (dx, dy) in enumerate(offsets):
        xx = float(np.clip(x + dx, left_edge + 3, left_edge + pw - w - 3))
        yy = float(np.clip(y + dy, b + 3, b + ph - h - 3))
        bb = box(xx - margin, yy - margin, xx + w + margin, yy + h + margin)
        cost = (
            sum(bb.intersection(old).area for old in plan.used if old.intersects(bb))
            + 4 * track.intersection(bb).length
            + 3 * track.intersection(bb).area
        )
        options.append((cost, rank, xx, yy, bb))
    best, _, xx, yy, bb = min(options, key=lambda v: v[:2])
    if register:
        plan.used.append(bb)
    return (xx, yy, best) if score else (xx, yy)


def _screen(plan, a, g, runway):
    c = plan.c
    center = np.array(plan.page(xy(a)))
    strips = []
    for rw in g["runways"]:
        e = rw["ends"][0]
        p = np.array(plan.page(xy(e)))
        q = np.array(plan.page((e["der_x"], e["der_z"])))
        strips.append((p, q, any(r["ident"] == runway for r in rw["ends"])))
    radius = max(
        9.5, max(np.linalg.norm(t - center) for p, q, _ in strips for t in (p, q)) + 1.6
    )
    c.setFillGray(0.74)
    c.circle(*center, radius, fill=1, stroke=0)
    c.setLineCap(0)
    for p, q, active in strips:
        c.setStrokeGray(0.12)
        c.setLineWidth(2.35 if active else 1.85)
        c.line(*p, *q)
        c.setStrokeGray(1)
        c.setLineWidth(0.9 if active else 0.65)
        c.line(*p, *q)
    plan.used.append(Point(center).buffer(radius + 1))
    return center, radius


def _station(plan, j, track):
    c = plan.c
    center = np.array(plan.page(xy(j)))
    station(c, center, j["family"] == "VOR", geographic=True)
    plan.used.extend([Point(center).buffer(8.5), track.buffer(0.7)])
    station_plate(plan, center, j)
    # A crossing restriction is tied to the station position, outside its tuning box.
    w = stringWidth(feet(j["altitude_ft"]), BOLD, 9) + 3
    offsets = [(10, -14), (-w - 10, -14), (12, 5), (-w - 12, 5)]
    offsets += [(-w / 2, 12), (-w / 2, -24), (16, -4), (-w - 16, -4)]
    x, y = _place(plan, center, (w, 12), offsets, track)
    _min_alt(c, x + w / 2, y + 2.5, j["altitude_ft"], 9)


def _speed(c, x, y, kt, until, align="center"):
    """Magenta speed limit with its end point (legend p. 70, item 6)."""
    head = f"MAX {kt} KT"
    tail = f"  Until {until}" if until else ""
    width = stringWidth(head, BOLD, 8) + stringWidth(tail, REGULAR, 6.4)
    left = x - width / 2 if align == "center" else x
    mark(c, left, y, head, 8, BOLD, "left", SPEED)
    if tail:
        mark(c, left + stringWidth(head, BOLD, 8), y, tail, 6.4, REGULAR, "left")
    return width


def _speed_width(kt, until):
    tail = f"  Until {until}" if until else ""
    return stringWidth(f"MAX {kt} KT", BOLD, 8) + stringWidth(tail, REGULAR, 6.4)


def _turn(plan, p, track):
    """Heading-to-altitude callout: the turn starts at or above the altitude.

    Jeppesen's conventional climb-to-altitude callout (Beirut 10-3C "At 400′")
    is black; the line-work below the value marks the at-or-above meaning
    (legend p. 70, item 5). An unbarred blue value would read "recommended".
    """
    c = plan.c
    at = np.asarray(plan.page(xy(p["waypoints"][1])))
    value = feet(p["initial_turn_altitude_ft"])
    word_width = stringWidth("At ", REGULAR, 7.4)
    box_width = word_width + stringWidth(value, BOLD, 9) + 8
    speed = p.get("speed_limit_kt") and not any("dme_nm" in v for v in p["waypoints"])
    until = p["join"]["ident"]
    w = max(box_width, _speed_width(p["speed_limit_kt"], until) if speed else 0) + 2
    h = 24 if speed else 13
    offsets = [(8, -h - 2), (-w - 8, 2), (9, 5), (-w - 8, -h - 2)]
    offsets += [(-w / 2, 12), (-w / 2, -h - 12), (14, -h / 2), (-w - 14, -h / 2)]
    x, y = _place(plan, at, (w, h), offsets, track, register=False)
    left = x + (w - box_width) / 2
    leader_from_below = at[1] < y + h / 2
    bottom = y if leader_from_below or not speed else y + 11
    cx, cy = left + box_width / 2, bottom + 6.5
    if abs(at[0] - cx) / box_width > abs(at[1] - cy) / 13:
        edge = left if at[0] < cx else left + box_width
        one, two = (edge, cy - 1.7), (edge, cy + 1.7)
    else:
        edge = bottom if at[1] < cy else bottom + 13
        one, two = (cx - 2, edge), (cx + 2, edge)
    # The callout box and its pointed leader are both kept clear of labels.
    plan.used.append(box(x - 1.5, y - 1.5, x + w + 1.5, y + h + 1.5))
    plan.used.append(Polygon([one, tuple(at), two]).buffer(2))
    c.setStrokeGray(0.15)
    c.setFillGray(1)
    c.setLineWidth(0.55)
    c.roundRect(left, bottom, box_width, 13, 2.2, fill=1)
    # Jeppesen's conventional heading-to-altitude callout has a pointed leader
    # from the white box to the start of the curved turn (Beirut 10-3C).
    pin = c.beginPath()
    pin.moveTo(*one)
    pin.lineTo(*at)
    pin.lineTo(*two)
    c.drawPath(pin, fill=1, stroke=0)
    c.drawPath(pin, fill=0, stroke=1)
    ink(c, left + 4, bottom + 3.4, "At ", 7.4, REGULAR)
    _underlined(c, left + 4 + word_width, bottom + 3.4, value, 9, BLACK, "left")
    if speed:
        _speed(
            c,
            x + w / 2,
            y + (16 if leader_from_below else 1.5),
            p["speed_limit_kt"],
            until,
        )


def _onward(plan, join):
    c = plan.c
    a = np.array(plan.page(xy(join)))
    u = direction(join["course_deg"])
    left_edge, b, w, h = plan.rect
    hits = [
        (edge - coordinate) / component
        for edge, coordinate, component in (
            (left_edge + 1, a[0], u[0]),
            (left_edge + w - 1, a[0], u[0]),
            (b + 1, a[1], u[1]),
            (b + h - 1, a[1], u[1]),
        )
        if abs(component) > 1e-8 and (edge - coordinate) / component > 0
    ]
    length = min(hits)
    c.setStrokeColor(HexColor(GREY))
    c.setLineWidth(0.65)
    c.line(*a, *(a + u * length))
    angle = (math.degrees(math.atan2(u[1], u[0])) + 90) % 180 - 90
    left = np.array([-math.sin(math.radians(angle)), math.cos(math.radians(angle))])
    inside = box(left_edge + 3, b + 3, left_edge + w - 3, b + h - 3)
    for fractions, off, label, size, tag in (
        ((0.53, 0.45, 0.62, 0.38, 0.7), 0, join["airway"], 7.8, True),
        ((0.31, 0.24, 0.4, 0.18), 2.5, degree(join["course_deg"]), 6.9, False),
        ((None, 0.82, 0.74, 0.66), 3.8, "to " + join["toward"], 7, False),
    ):
        font = BOLD if tag else ITALIC if label.startswith("to") else REGULAR
        half = stringWidth(label, font, size) / 2 + 2
        options = []
        for rank, frac in enumerate(fractions):
            dist = length - 19 if frac is None else frac * length
            at = a + dist * u + off * left
            area = LineString([at - half * u, at + half * u]).buffer(4.5)
            cost = sum(area.intersection(old).area for old in plan.used)
            # Rotated lettering stays inside the plan frame and page margin.
            cost += 50 * area.difference(inside).area
            options.append((cost, rank, at, area))
        _, _, at, area = min(options, key=lambda v: v[:2])
        c.saveState()
        c.translate(*at)
        c.rotate(angle)
        if tag:
            width = stringWidth(label, BOLD, size) + 5
            c.setFillColor(HexColor(GREY))
            c.rect(-width / 2, -4.2, width, 8.8, fill=1, stroke=0)
            ink(c, 0, -2.5, label, size, BOLD, "center", "#ffffff")
        else:
            ink(c, 0, 0, label, size, font, "center", GREY)
        c.restoreState()
        plan.used.append(area)
    plan.used.append(LineString([a, a + u * length]).buffer(1.5))


def msa_reference(a):
    for kind in ("vor", "ndb"):
        if a.get(kind + "_x") is not None and a.get(kind + "_z") is not None:
            return (a[kind + "_x"], a[kind + "_z"]), a["ident"] + " " + kind.upper()
    return xy(a), a["ident"] + " ARP"


def _msa(plan, a, track, value):
    origin, label = msa_reference(a)
    draw_plan_msa(plan, origin, label, value, track)
    if not isinstance(value, dict) or len(value.get("sectors", [])) < 2:
        return
    # The sector spokes are linework other labels must not sit on.
    center = np.array(plan.page(origin))
    r = value.get("radius_nm", 25) * NM * plan.scale
    for s in value["sectors"]:
        end = center + r * direction(s["start_deg"])
        plan.used.append(LineString([center, end]).buffer(2.2))


class _Frame:
    """The page projection a Plan of this rectangle and extent will use."""

    page = Plan.page

    def __init__(self, rect, points):
        _x, _y, w, h = self.rect = rect
        points = np.asarray(points)
        low, high = points.min(0), points.max(0)
        self.scale = min(
            (w - 92) / max(4 * NM, high[0] - low[0]),
            (h - 58) / max(4 * NM, high[1] - low[1]),
        )
        self.center = (low + high) / 2


def _extent(a, p):
    points = [np.array(xy(w)) for w in p["waypoints"]]
    j = p["join"]
    ray = points[-1] + direction(j["course_deg"]) * 6.4 * NM
    hold = p.get("hold")
    racetrack = holding_points(j, hold) if hold else []
    return points, ray, racetrack, [xy(a), *points, *racetrack, ray]


def protected(frame, a, p):
    """Route, hold, navaid and onward airway linework in page coordinates.

    No note box may cover these (the obstacle-note placement and its test).
    """
    points, ray, racetrack, _ = _extent(a, p)
    left_edge, b, w, h = frame.rect
    track = LineString([frame.page(q) for q in [*points, ray]])
    shapes = {
        "track": track.buffer(4),
        "navaid": Point(frame.page(xy(p["join"]))).buffer(16),
        "airport": Point(frame.page(xy(a))).buffer(16),
    }
    if racetrack:
        shapes["hold"] = LineString([frame.page(q) for q in racetrack]).buffer(5)
    # The onward airway runs from the station to the edge of the plan.
    station_xy = np.array(frame.page(xy(p["join"])))
    u = direction(p["join"]["course_deg"])
    far = station_xy + u * 2 * (w + h)
    edge = box(left_edge, b, left_edge + w, b + h)
    shapes["airway"] = (
        LineString([station_xy, far]).intersection(edge).buffer(9)
        if edge.contains(Point(station_xy))
        else Point(station_xy).buffer(0.1)
    )
    return shapes


def _note_paragraphs(p):
    return [runs(n) for n in p.get("obstacle_notes", [])]


def _note_box(paragraphs, width):
    lines = wrap(paragraphs, NOTE_SIZE, width - 8)
    return lines, 13 + 7 * len(lines)


def _find_note_box(frame, a, p):
    """A note box clear of all route linework, nearest a plan corner, or None."""
    paragraphs = _note_paragraphs(p)
    if not paragraphs:
        return None
    left_edge, b, w, h = frame.rect
    blocked = unary_union(list(protected(frame, a, p).values()))
    corners = [
        (left_edge, b),
        (left_edge + w, b),
        (left_edge, b + h),
        (left_edge + w, b + h),
    ]
    best = None
    for width in (150, 180, 215, 250):
        if width > w - 8:
            break
        lines, height = _note_box(paragraphs, width)
        if height > h - 8:
            continue
        for x in np.arange(left_edge + 3, left_edge + w - width - 2, 6):
            for y in np.arange(b + 3, b + h - height - 2, 6):
                bounds = box(x, y, x + width, y + height)
                if bounds.intersects(blocked):
                    continue
                corner = min(
                    math.dist(c, (x + dx, y + dy))
                    for c in corners
                    for dx in (0, width)
                    for dy in (0, height)
                )
                cost = corner + 0.02 * width * height / 100
                if best is None or cost < best[0]:
                    best = (cost, float(x), float(y), width, height, lines)
    if best is None:
        return None
    _, x, y, width, height, lines = best
    return {"x": x, "y": y, "w": width, "h": height, "lines": lines}


def _draw_note_box(plan, spot):
    c = plan.c
    x, y, w, h = spot["x"], spot["y"], spot["w"], spot["h"]
    plan.used.append(box(x - 1, y - 1, x + w + 1, y + h + 1))
    c.setFillColor(white)
    c.setStrokeColor(HexColor(BLACK))
    c.setLineWidth(0.55)
    c.rect(x, y, w, h, fill=1, stroke=1)
    ink(c, x + 4, y + h - 8, "TAKE-OFF OBSTACLE NOTES:", 6.7, BOLD)
    for i, line in enumerate(spot["lines"]):
        draw_line(c, x + 4, y + h - 16 - i * 7, line, NOTE_SIZE)


def _north_arrow(plan, track):
    """Grid north arrow (legend p. 69, item 16): courses are grid courses."""
    c = plan.c
    left_edge, b, w, h = plan.rect
    size = (14, 34)
    offsets = [
        (left_edge + w - 22 - x, b + h - 40 - y)
        for x in (0, 30, 60)
        for y in (0, 30, 60)
    ] + [(left_edge + 8 + x, b + h - 40) for x in (0, 30)]
    x, y = _place(plan, (0, 0), size, offsets, track)
    cx = x + 7
    c.saveState()
    c.setFillColor(HexColor(BLACK))
    c.setStrokeColor(HexColor(BLACK))
    c.setLineWidth(0.7)
    c.line(cx, y + 9, cx, y + 31)
    head = c.beginPath()
    head.moveTo(cx, y + 34)
    head.lineTo(cx - 2.6, y + 25)
    head.lineTo(cx, y + 27)
    head.close()
    c.drawPath(head, fill=1, stroke=1)
    head = c.beginPath()
    head.moveTo(cx, y + 34)
    head.lineTo(cx + 2.6, y + 25)
    head.lineTo(cx, y + 27)
    head.close()
    c.setFillColor(white)
    c.drawPath(head, fill=1, stroke=1)
    ink(c, cx, y + 3.2, "N", 6.6, BOLD, "center")
    ink(c, cx, y - 2.6, "GRID", 4.6, BOLD, "center")
    c.restoreState()


def _highest_terrain(plan, track, a):
    """Arrow the highest terrain in the plan (legend p. 69, item 10).

    The arrow comes from the upper left so it never covers the elevation,
    which is set to the right of the spot.
    """
    c = plan.c
    left_edge, b, w, h = plan.rect
    for pt, val in getattr(plan, "peaks", [])[:12]:
        spot = np.array(plan.page(pt))
        label = feet(val)
        lw = stringWidth(label, BOLD, 7)
        if not (
            left_edge + 14 < spot[0] < left_edge + w - lw - 8
            and b + 6 < spot[1] < b + h - 16
        ):
            continue
        bounds = box(spot[0] - 11, spot[1] - 3, spot[0] + lw + 4, spot[1] + 12)
        if bounds.intersects(track.buffer(2)) or any(
            bounds.intersects(old) for old in plan.used
        ):
            continue
        c.setFillColor(HexColor(BLACK))
        c.circle(*spot, 1.1, fill=1, stroke=0)
        mark(c, spot[0] + 3, spot[1] - 2.4, label, 7, BOLD)
        u = np.array([0.5, -0.866])
        tip = spot - 2.2 * u
        path(c, [tip - 9.5 * u, tip - 3 * u], 1.1)
        pointer(c, tip, u, 5, 2)
        plan.used.append(bounds)
        return spot
    return None


def _direct_leg(plan, p, track):
    """Track with arrow and segment distance (legend p. 68, items 16-17)."""
    c = plan.c
    a0 = np.array(plan.page(xy(p["waypoints"][-2])))
    a1 = np.array(plan.page(xy(p["waypoints"][-1])))
    ground = np.subtract(xy(p["waypoints"][-1]), xy(p["waypoints"][-2]))
    course = math.degrees(math.atan2(ground[0], ground[1])) % 360
    distance = np.linalg.norm(ground) / NM
    delta = a1 - a0
    u = delta / np.linalg.norm(delta)
    angle = math.degrees(math.atan2(u[1], u[0]))
    flip = not -90 <= angle <= 90
    angle = (angle + 90) % 180 - 90
    side = np.array([-math.sin(math.radians(angle)), math.cos(math.radians(angle))])
    middle = a0 + 0.55 * delta
    text = degree(course)
    size = 8.2
    tw = stringWidth(text, BOLD, size)
    c.saveState()
    c.translate(*(middle + 4.2 * side))
    c.rotate(angle)
    # A small arrow points the direction of flight beside the track.
    sign = -1 if flip else 1
    tail = np.array([sign * (tw / 2 + 2), 2.6])
    tip = np.array([sign * (tw / 2 + 10), 2.6])
    path(c, [tail, tip], 0.7)
    direction_u = (tip - tail) / np.linalg.norm(tip - tail)
    pointer(c, tip, direction_u, 3.2, 1.3)
    ink(c, 0, 0, text, size, BOLD, "center")
    ink(c, 0, -4.2 * 2 - 6, f"{distance:.1f}", 7, REGULAR, "center")
    c.restoreState()
    for off, wd in ((4.2, tw + 22), (-10, 18)):
        at = middle + off * side
        plan.used.append(Point(at).buffer(wd / 2))


def _hold(plan, p, racetrack):
    """Inbound course, leg, speed and climb altitude of a hold (legend item 8)."""
    c = plan.c
    h = p["hold"]
    pts = [np.array(plan.page(q)) for q in racetrack]
    plan.used.append(LineString(pts).buffer(3))
    fix = pts[0]
    # The inbound leg ends at the fix; the last point closes the racetrack.
    inbound = pts[-2], pts[-1]
    u = (inbound[1] - inbound[0]) / np.linalg.norm(inbound[1] - inbound[0])
    angle = (math.degrees(math.atan2(u[1], u[0])) + 90) % 180 - 90
    side = np.array([-math.sin(math.radians(angle)), math.cos(math.radians(angle))])
    center = np.mean(pts, axis=0)
    mid = (inbound[0] + inbound[1]) / 2
    outside = side if np.dot(mid + side - center, side) > 0 else -side
    text = degree(h["inbound_deg"])
    c.saveState()
    c.translate(*(mid + 6 * outside))
    c.rotate(angle)
    ink(c, 0, -2.4, text, 7.4, BOLD, "center")
    c.restoreState()
    plan.used.append(Point(mid + 6 * outside).buffer(stringWidth(text, BOLD, 7.4) / 2))
    lines = [
        ("1 Min", REGULAR, 6.2, BLACK),
        ("MAX 175 KT", BOLD, 7.4, SPEED),
        (f"Climb in hold to {feet(h['climb_to_ft'])}", REGULAR, 6.4, BLACK),
    ]
    w = max(stringWidth(t, f, s) for t, f, s, _ in lines) + 2
    hh = sum(s + 1.6 for _, _, s, _ in lines)
    far = max(pts, key=lambda q: np.linalg.norm(q - fix))
    offsets = [
        (6, -hh / 2),
        (-w - 6, -hh / 2),
        (-w / 2, 8),
        (-w / 2, -hh - 8),
        (10, 6),
        (-w - 10, 6),
        (10, -hh - 6),
        (-w - 10, -hh - 6),
    ]
    x, y = _place(plan, far, (w, hh), offsets, LineString(pts), margin=2)
    yy = y + hh
    for t, f, s, color in lines:
        yy -= s + 1.6
        if t.startswith("Climb"):
            mark(c, x, yy + 1.2, "Climb in hold to ", s, f)
            x2 = x + stringWidth("Climb in hold to ", f, s)
            value = feet(h["climb_to_ft"])
            ink(c, x2, yy + 1.2, value, s + 0.6, BOLD, color=ALTITUDE)
            c.setStrokeColor(HexColor(ALTITUDE))
            c.setLineWidth(0.6)
            c.line(x2, yy, x2 + stringWidth(value, BOLD, s + 0.6), yy)
        else:
            mark(c, x, yy + 1.2, t, s, f, "left", color)


def _airport_label(plan, a, p, center, radius, track):
    """Airport and runway beside the screen, stacked when linework crowds it."""
    c = plan.c
    off = radius + 3
    for lines in (
        [a["name"].upper() + "  RWY " + p["runway"]],
        [a["name"].upper(), "RWY " + p["runway"]],
    ):
        lw = max(stringWidth(t, BOLD, 7.8) for t in lines)
        h = 10 * len(lines) + 1
        offsets = [
            (off, 4),
            (-lw - off - 3, 4),
            (off - 2, -h - 4),
            (-lw - off - 1, -h - 4),
            (-lw / 2, off),
            (-lw / 2, -off - h),
            (off + 8, 14),
            (-lw - off - 11, 14),
            (off + 8, -h - 14),
            (-lw - off - 11, -h - 14),
        ]
        x, y, cost = _place(
            plan,
            center,
            (lw + 3, h),
            offsets,
            track,
            margin=2.5,
            register=False,
            score=True,
        )
        if cost < 1:
            break
    plan.used.append(box(x - 2.5, y - 2.5, x + lw + 5.5, y + h + 2.5))
    for i, t in enumerate(lines):
        ink(c, x + 1.5, y + 2 + 10 * (len(lines) - 1 - i), t, 7.8, BOLD)


def _map(c, a, g, p, terrain, rect, msa, notes=None):
    points, ray, racetrack, extent = _extent(a, p)
    j = p["join"]
    hold = p.get("hold")
    plan = Plan(c, rect, extent, terrain)
    plan_grid(plan)
    track = LineString([plan.page(q) for q in [*points, ray]])
    if racetrack:
        # Labels keep off the racetrack as off the route itself.
        track = track.union(LineString([plan.page(q) for q in racetrack]))
    _msa(plan, a, track, msa)
    _onward(plan, j)
    center, radius = _screen(plan, a, g, p["runway"])
    c.setStrokeColor(HexColor(BLACK))
    c.setFillColor(HexColor(BLACK))
    plan.line(points, 1.65, arrow=True)
    plan.used.append(LineString([plan.page(q) for q in points]).buffer(2))
    if hold:
        plan.line(racetrack, 1.25, arrow=True)
    if notes:
        _draw_note_box(plan, notes)
    for fix in p["waypoints"]:
        if "dme_nm" not in fix:
            continue
        at = np.array(plan.page(xy(fix)))
        fix_symbol(c, at)
        fix_label(
            plan,
            at,
            [
                (f"D{fix['dme_nm']:g} {fix['facility']}", BOLD, 8),
                (f"R-{fix['radial_deg']:03d}", REGULAR, 6.5),
                (f"MAX {p['speed_limit_kt']} KT", BOLD, 7.4, SPEED),
                (f"Until {j['ident']}", REGULAR, 6.4),
            ],
        )
    if hold:
        _hold(plan, p, racetrack)
    _station(
        plan,
        {**j, "altitude_ft": p["waypoints"][-1].get("altitude_ft", j["altitude_ft"])},
        track,
    )
    _turn(plan, p, track)
    _airport_label(plan, a, p, center, radius, track)
    launch = degree(p["course_deg"])
    sz = stringWidth(launch, BOLD, 7.7)
    at = (np.array(plan.page(points[0])) + plan.page(points[1])) / 2
    x, y = _place(
        plan,
        at,
        (sz + 3, 10),
        [
            (7, -5),
            (-sz - 7, 1),
            (3, -14),
            (-sz - 6, -13),
            (-sz / 2, 5),
            (-sz / 2, -15),
            (12, 4),
            (-sz - 12, -14),
        ],
        track,
    )
    ink(c, x + 1.5, y + 2, launch, 7.7, BOLD)
    _direct_leg(plan, p, track)
    loc = p["design"].get("controlling_cell")
    if loc and p["design"]["terrain_gradient_ft_nm"] > 200:
        x0, y0 = plan.page(xy(loc))
        c.setFillColor(HexColor(GREY))
        c.circle(x0, y0, 1, fill=1, stroke=0)
        x, y = _place(plan, (x0, y0), (22, 9), [(3, 2), (3, -10), (-24, 2)], track)
        ink(c, x, y + 1, feet(loc["top_ft"]), 6.8, ITALIC, color=GREY)
    _highest_terrain(plan, track, a)
    _north_arrow(plan, track)
    contour_key(plan)
    close_plan(plan)
    return plan, track


def _brief(c, a, p, top):
    # SKOWL 2 places communications, airport elevation and navigation requirements
    # in one ruled row. The tuned frequency belongs to the station on the plan.
    x = L
    comm = a.get("unicom_mhz")
    columns = ([("UNICOM", mhz(comm), 83)] if comm else []) + [
        ("Apt Elev", feet(a["elevation_m"] / 0.3048), 56)
    ]
    y = top - 26
    for label, value, w in columns:
        c.setStrokeGray(0.12)
        c.setLineWidth(0.6)
        c.rect(x, y, w, 26)
        ink(c, x + w / 2, y + 16, label, 7, REGULAR, "center")
        ink(c, x + w / 2, y + 4.4, value, 9.9, BOLD, "center")
        x += w
    c.rect(x, y, R - x, 26)
    ink(c, x + 6, y + 15, "Trans alt: 18000′", 7.8)
    equipment = {"VOR": "VOR", "NDB": "ADF"}[p["join"]["family"]]
    if p["design"].get("origin_facility"):
        equipment = "VOR/DME" + (" and ADF" if equipment == "ADF" else "")
    # Navigation equipment requirements are bold (legend p. 65, item 8).
    ink(c, x + 6, y + 4.5, equipment + " required.", 7.8, BOLD)
    return y


def minimums_text(p, vcoa=None):
    """Takeoff minimums in the 8260.46K §2-1-3 form, VCOA option included."""
    stored = p.get("takeoff_minimums", {}).get(p["runway"])
    if stored:
        return f"RWY {p['runway']}: {stored}"
    grad = p["gradient_ft_nm"]
    phrase = "STANDARD"
    if grad > 200:
        phrase += f" WITH MINIMUM CLIMB OF {grad} FT/NM TO {p['gradient_until_ft']}"
    if vcoa:
        v = vcoa["vcoa"]
        phrase += f", OR {v['ceiling_agl_ft']}-{v['visibility_sm']} FOR VCOA"
    return f"RWY {p['runway']}: {phrase}."


def minimums_lines(p, vcoa=None):
    return wrap([runs(minimums_text(p, vcoa))], MINIMUMS_SIZE, R - L)


def _gradient_table(c, p, top):
    grad = p["gradient_ft_nm"]
    speeds = (75, 100, 150, 200, 250, 300)
    xs = [L, *np.linspace(L + 93, R, len(speeds) + 1)]
    c.setStrokeGray(0.12)
    c.setLineWidth(0.5)
    for yy in (top, top - 12, top - 24):
        c.line(L, yy, R, yy)
    for x in xs:
        c.line(x, top, x, top - 24)
    ink(c, L + 4, top - 9, "Gnd speed-KT", 7.6)
    ink(c, L + 4, top - 21, climb_text(grad), 7.6)
    for x1, x2, k in zip(xs[1:-1], xs[2:], speeds):
        ink(c, (x1 + x2) / 2, top - 9, k, 7.8, REGULAR, "center")
        ink(
            c,
            (x1 + x2) / 2,
            top - 21,
            math.floor(k * grad / 60 + 0.5),
            7.8,
            REGULAR,
            "center",
        )
    return top - 24


def route_text(p, vcoa=None):
    """Route description paragraphs in the 8260.46K order (Appendix D).

    "TAKEOFF RWY 27:" with the computed route, then the VCOA paragraph
    (¶2-1-3.e(3)(b)) for this runway. The minimum climb appears in the
    take-off minimums only.
    """
    paragraphs = [f"TAKEOFF RWY {p['runway']}: " + " ".join(p["instructions"])]
    if vcoa and p["runway"] in vcoa.get("runways", [p["runway"]]):
        paragraphs.append(" ".join(vcoa["instructions"]))
    return paragraphs


def _route_wrapped(p, vcoa=None):
    return wrap([runs(t) for t in route_text(p, vcoa)], ROUTE_SIZE, R - L - 10)


def route_lines(p, vcoa=None):
    """The printed route description lines as plain text."""
    return [" ".join(w for w, _ in line) for line in _route_wrapped(p, vcoa)]


def _route(c, lines, y):
    h = 15 + 10 * len(lines)
    c.setStrokeGray(0.08)
    c.setLineWidth(0.7)
    c.rect(L, y - h, R - L, h)
    c.line(L, y - 12, R, y - 12)
    ink(c, W / 2, y - 9, "DEPARTURE ROUTE DESCRIPTION", 8.4, BOLD, "center")
    for i, line in enumerate(lines):
        draw_line(c, L + 5, y - 22 - 10 * i, line, ROUTE_SIZE)
    return y - h


def _notes_below(c, lines, y):
    ink(c, L, y - 8, "TAKE-OFF OBSTACLE NOTES:", 7.2, BOLD)
    for i, line in enumerate(lines):
        draw_line(c, L, y - 17 - 7.6 * i, line, 6.6)
    return y - 17 - 7.6 * (len(lines) - 1) - 4


def draw_departure(c, a, g, p, page, terrain, msa=None, vcoa=None, edition=None):
    """Render one accepted runway procedure and its geographic MSA.

    Returns the layout: the plan rectangle, where the take-off obstacle notes
    went ("plan", "below" or "10-9A") and the note box in the plan.
    """
    c.saveState()
    header(c, a, p["index"], "", edition=edition)
    c.setFillColor(HexColor(BLACK))
    c.rect(R - 20, TOP + 2.5, 20, 9.5, fill=1, stroke=0)
    ink(c, R - 10, TOP + 4.8, "DP", 7.5, BOLD, "center", "#ffffff")
    y = _brief(c, a, p, TOP)
    c.setFillColor(HexColor(BLACK))
    c.rect(W / 2 - 25, y - 13, 50, 10, fill=1, stroke=0)
    ink(c, W / 2, y - 11, "OBSTACLE", 7.8, BOLD, "center", "#ffffff")
    # The supplied SKOWL plate uses a condensed display line for the DP name.
    c.saveState()
    c.translate(W / 2, y - 27)
    c.scale(0.83, 1)
    ink(c, 0, 0, p["title"], 13.2, BOLD, "center")
    c.restoreState()
    if p.get("computer_code"):
        ink(c, W / 2, y - 39, "(" + p["computer_code"] + ")", 8.75, BOLD, "center")
    ink(c, W / 2, y - 50, "(RWY " + p["runway"] + ")", 9.5, BOLD, "center")
    plan_top = y - 54
    c.setStrokeGray(0.12)
    c.setLineWidth(0.65)
    c.line(L, y, L, plan_top)
    c.line(R, y, R, plan_top)
    if msa is None and "msa" not in p:
        origin, reference = msa_reference(a)
        ident, family = reference.rsplit(" ", 1)
        msa = evaluate_msa(terrain, origin, ident, family)
    route = _route_wrapped(p, vcoa)
    minimums = minimums_lines(p, vcoa)
    table = 30 if p["gradient_ft_nm"] > 200 else 0
    # Bottom-up: route box, gradient table, take-off minimums, then the plan.
    stack = (15 + 10 * len(route)) + 6 + table + 20 + 9.5 * len(minimums)
    base = BOTTOM + 3 + stack
    _, _, _, extent = _extent(a, p)
    rect = (L, base, R - L, plan_top - base)
    spot = _find_note_box(_Frame(rect, extent), a, p)
    notes_mode = "plan" if spot else None
    below = []
    if not spot and p.get("obstacle_notes"):
        below = wrap(_note_paragraphs(p), 6.6, R - L)
        extra = 21 + 7.6 * len(below)
        if plan_top - base - extra >= MIN_PLAN:
            notes_mode = "below"
            base += extra
            rect = (L, base, R - L, plan_top - base)
        else:
            notes_mode, below = "10-9A", []
            base += 12
            rect = (L, base, R - L, plan_top - base)
    plan, track = _map(c, a, g, p, terrain, rect, msa, spot)
    y = base
    if notes_mode == "below":
        y = _notes_below(c, below, y)
    elif notes_mode == "10-9A":
        index = p["index"].split("-")[0] + "-9A"
        ink(c, L, y - 8.5, "TAKE-OFF OBSTACLE NOTES:", 7.2, BOLD)
        x = L + stringWidth("TAKE-OFF OBSTACLE NOTES: ", BOLD, 7.2)
        ink(c, x, y - 8.5, f"See {index}.", 7.2, REGULAR)
        y -= 12
    ink(c, L, y - 9, "TAKE-OFF MINIMUMS:", 7.7, BOLD)
    for i, line in enumerate(minimums):
        draw_line(c, L, y - 18.5 - 9.5 * i, line, MINIMUMS_SIZE)
    y -= 20 + 9.5 * len(minimums)
    if table:
        y = _gradient_table(c, p, y - 2) - 4
    _route(c, route, y - 2)
    footer(c, page, edition=edition)
    c.restoreState()
    return {
        "plan": rect,
        "notes": notes_mode,
        "note_box": spot and (spot["x"], spot["y"], spot["w"], spot["h"]),
        "track": track,
        "used": plan.used,
    }
