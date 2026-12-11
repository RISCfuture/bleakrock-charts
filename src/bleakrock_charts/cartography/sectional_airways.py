"""Victor airway overprint for a sectional, following IAC 2 §3.9.4.7 and A-29."""

import math
from itertools import groupby

from reportlab.pdfbase.pdfmetrics import stringWidth

from bleakrock_charts.cartography.aviation_symbols import SECTIONAL_ROSE_RADIUS
from bleakrock_charts.cartography.drawing import (
    BLUE,
    Label,
    intersects,
    line,
    polygon,
    stroke,
    text,
)
from bleakrock_charts.cartography.ifr_symbols import readable_angle

BAND_WIDTH = 0.060 * 72
BAND_COLOR = "#b1d6eb"


def band_style(c):
    stroke(c, BAND_COLOR, BAND_WIDTH)
    c.setBlendMode("Multiply")
    c.setLineCap(0)
    c.setLineJoin(0)


def route_id(c, name):
    # Helvetica Bold condensed horizontally to match the 7 pt sectional face.
    c.saveState()
    c.scale(0.8, 1)
    text(c, 0, -2.5, name, 7, BLUE, "Helvetica-Bold", "center")
    c.restoreState()


def legend_sample(c, x, y):
    c.saveState()
    c.translate(x, y)
    band_style(c)
    c.line(-12, 0, 12, 0)
    route_id(c, "V11")
    c.restoreState()


def _arrow(c, x, y, ux, uy, length):
    """Small filled dart at the far end of a fine shaft."""
    tx, ty = x + length * ux, y + length * uy
    bx, by = tx - 3.4 * ux, ty - 3.4 * uy
    line(c, x, y, bx, by, BLUE, 0.65)
    polygon(c, [(tx, ty), (bx - uy, by + ux), (bx + uy, by - ux)], BLUE)


def _place(labels, origin, unit, offsets, width, low, high):
    """Slide type along its track, measuring the whole rotated imprint."""
    ux, uy = unit
    angle = math.radians(readable_angle(ux, uy))
    co, si = math.cos(angle), math.sin(angle)
    corners = [
        (a * co - b * si, a * si + b * co)
        for a in (-width / 2, width / 2)
        for b in (low, high)
    ]
    best = None
    for distance in offsets:
        x, y = origin[0] + distance * ux, origin[1] + distance * uy
        rect = (
            x + min(p[0] for p in corners) - 1,
            y + min(p[1] for p in corners) - 1,
            x + max(p[0] for p in corners) + 1,
            y + max(p[1] for p in corners) + 1,
        )
        overlap = sum(
            (min(rect[2], b[2]) - max(rect[0], b[0]))
            * (min(rect[3], b[3]) - max(rect[1], b[1]))
            for b in labels.used
            if intersects(rect, b)
        )
        if best is None or overlap < best[0]:
            best = overlap, rect, x, y
        if not overlap:
            break
    _, rect, x, y = best
    labels.used.append(rect)
    return x, y


def _radial(c, labels, point, ux, uy, room):
    angle = readable_angle(ux, uy)
    forward = (
        1
        if ux * math.cos(math.radians(angle)) + uy * math.sin(math.radians(angle)) > 0
        else -1
    )
    bearing = round(math.degrees(math.atan2(ux, uy))) % 360 or 360
    label = f"{bearing:03d}°"
    width = stringWidth(label, "Helvetica-Oblique", 9)
    offsets = [min(room / 3, gap) for gap in (22, 28, 34, 40)]
    x, y = _place(labels, point, (ux, uy), offsets, width + 12, -4, 5)
    c.saveState()
    c.translate(x, y)
    c.rotate(angle)
    text(c, -forward * 5.5, -3.1, label, 9, BLUE, "Helvetica-Oblique", "center")
    _arrow(c, forward * (width / 2 - 3.5), 0, forward, 0, 9)
    c.restoreState()


def _intersection(c, mp, fix, labels):
    x, y = mp.point(fix["x"], fix["z"])
    for ref in fix["makeups"]:
        sx, sy = mp.point(ref["x"], ref["z"])
        dist = math.hypot(sx - x, sy - y)
        ux, uy = (sx - x) / dist, (sy - y) / dist
        _arrow(c, x - 5 * ux, y - 5 * uy, ux, uy, 13)
    labels.protect(x, y, 8)
    labels.items.append(
        Label(
            x,
            y,
            [(fix["name"], 6, BLUE, "Helvetica-BoldOblique")],
            transparent=True,
            pad=0.3,
            gap=6,
            priority=91,
            nearby_offsets=(0, 5, 10, 16),
            leader=False,
        )
    )


def draw_victor_airways(c, mp, legs, labels):
    """Use the published geometry; a collinear MEA-change fix does not split a strip."""
    path = c.beginPath()
    courses, intersections = [], []
    victor = (leg for leg in legs if leg["family"] == "VOR")
    for name, route in groupby(victor, key=lambda leg: leg["name"]):
        route = list(route)
        last = None
        # Each direct station leg gets mileage and two radials. At a bend,
        # coalesce any intermediate altitude-change fixes on the same radial.
        for _, run in groupby(
            route, key=lambda leg: leg.get("radial_station") or leg["sequence"]
        ):
            run = list(run)
            a, b = run[0]["a"], run[-1]["b"]
            ax, ay = mp.point(a["x"], a["z"])
            bx, by = mp.point(b["x"], b["z"])
            length = math.hypot(bx - ax, by - ay)
            ux, uy = (bx - ax) / length, (by - ay) / length
            trim = min(SECTIONAL_ROSE_RADIUS, length / 4)
            from_vor, to_vor = not a.get("intersection"), not b.get("intersection")
            start = (ax + trim * ux, ay + trim * uy) if from_vor else (ax, ay)
            end = (bx - trim * ux, by - trim * uy) if to_vor else (bx, by)
            if start != last:
                path.moveTo(*start)
            path.lineTo(*end)
            last = end
            if b.get("intersection"):
                intersections.append(b)
            mileage = str(run[0]["mileage_nm"]) if from_vor and to_vor else ""
            courses.append((name, start, end, from_vor, to_vor, mileage))

    # One overprint makes a continuous join at a bend and keeps the bands below
    # the identifications, including where unrelated airways cross.
    c.saveState()
    band_style(c)
    c.drawPath(path, stroke=1, fill=0)
    c.restoreState()
    for fix in intersections:
        _intersection(c, mp, fix, labels)
    for name, start, end, from_vor, to_vor, mileage in courses:
        room = math.dist(start, end)
        ux, uy = (end[0] - start[0]) / room, (end[1] - start[1]) / room
        if from_vor:
            _radial(c, labels, start, ux, uy, room)
        if to_vor:
            _radial(c, labels, end, -ux, -uy, room)
        offsets = [room * f for f in (0.5, 0.45, 0.55, 0.4, 0.6, 0.35, 0.65)]
        x, y = _place(
            labels,
            start,
            (ux, uy),
            offsets,
            max(16, stringWidth(name, "Helvetica-Bold", 7)),
            -4,
            15 if mileage else 4,
        )
        c.saveState()
        c.translate(x, y)
        c.rotate(readable_angle(ux, uy))
        route_id(c, name)
        if mileage:
            width = stringWidth(mileage, "Helvetica", 7) + 4
            stroke(c, BLUE, 0.010 * 72)
            c.rect(-width / 2, 4.3, width, 9.5, stroke=1, fill=0)
            text(c, 0, 6.5, mileage, 7, BLUE, align="center")
        c.restoreState()
