"""Conventional terminal radio, fix, terrain and track symbology in PDF points."""

import math

import numpy as np
from reportlab.lib.colors import HexColor
from reportlab.pdfbase.pdfmetrics import stringWidth
from shapely.geometry import Point, box

from bleakrock_charts.cartography.drawing import morse_rows
from bleakrock_charts.terminal.plates.map import LEVELS, NM, PALETTE, direction
from bleakrock_charts.terminal.plates.type import BOLD, REGULAR, ink, radio_frequency

BLACK = "#181818"


def path(c, points, width, dash=(), color=BLACK):
    c.saveState()
    c.setStrokeColor(HexColor(color))
    c.setLineWidth(width)
    c.setLineJoin(1)
    c.setDash(list(dash))
    line = c.beginPath()
    line.moveTo(*points[0])
    for pt in points[1:]:
        line.lineTo(*pt)
    c.drawPath(line)
    c.restoreState()


def triangle(c, points, fill="white", stroke=BLACK, width=0.65):
    shape = c.beginPath()
    shape.moveTo(*points[0])
    for pt in points[1:]:
        shape.lineTo(*pt)
    shape.close()
    c.setStrokeColor(HexColor(stroke))
    c.setFillColor(HexColor(fill) if fill.startswith("#") else fill)
    c.setLineWidth(width)
    c.drawPath(shape, stroke=1, fill=1)


def pointer(c, tip, unit, length=7, spread=2):
    norm = np.array([-unit[1], unit[0]])
    triangle(
        c,
        [tip, tip - length * unit + spread * norm, tip - length * unit - spread * norm],
        BLACK,
        width=0.15,
    )


def fix_symbol(c, pt):
    x, y = pt
    triangle(c, [(x, y + 3.1), (x - 3, y - 2.1), (x + 3, y - 2.1)])


def station(c, pt, vor, *, geographic=False):
    x, y = pt
    c.saveState()
    c.setLineWidth(0.65)
    c.setFillGray(1)
    c.setStrokeGray(0.08)
    c.circle(x, y, 8, fill=1)
    if vor:
        if geographic:
            # The to-scale departure rose encloses a VOR hexagon inside the
            # DME square (as at ANN on the supplied SKOWL 2 departure).
            c.setLineWidth(0.55)
            c.rect(x - 2.9, y - 2.5, 5.8, 5)
            hexagon = c.beginPath()
            for i in range(7):
                az = math.radians(60 * i)
                vertex = (x + 2.7 * math.cos(az), y + 2.7 * math.sin(az))
                (hexagon.moveTo if i == 0 else hexagon.lineTo)(*vertex)
            c.drawPath(hexagon)
        else:
            c.circle(x, y, 5.2)
        for angle in range(0, 360, 30):
            u = direction(angle)
            inner = (6.1 if angle % 90 == 0 else 6.9) if geographic else 5.3
            path(c, [pt + inner * u, pt + 7.9 * u], 0.9 if angle % 90 == 0 else 0.45)
    else:
        c.setDash([0.6, 1.4])
        c.circle(x, y, 6.1)
        c.setDash([])
    c.circle(x, y, 0.85)
    c.restoreState()


def box_position(plan, anchor, w, h, gap=5):
    """Use the closest free quadrant, with room for a leader when local fixes crowd."""
    left_edge, b, pw, ph = plan.rect
    best = None
    for dist in (gap, gap + 11, gap + 26, gap + 48):
        for dx, dy in (
            (dist, dist * 0.36),
            (-w - dist, dist * 0.36),
            (dist, -h - dist * 0.36),
            (-w - dist, -h - dist * 0.36),
            (-w / 2, dist),
            (-w / 2, -h - dist),
            (dist, -h / 2),
            (-w - dist, -h / 2),
        ):
            x = np.clip(anchor[0] + dx, left_edge + 10, left_edge + pw - w - 3)
            y = np.clip(anchor[1] + dy, b + 3, b + ph - h - 3)
            bounds = box(x - 1, y - 1, x + w + 1, y + h + 1)
            closest = bounds.exterior.interpolate(
                bounds.exterior.project(Point(anchor))
            )
            dist_to = closest.distance(Point(anchor))
            overlap = sum(
                bounds.intersection(old).area
                for old in plan.used
                if old.intersects(bounds)
            )
            cost = (
                4 * overlap
                + dist_to
                + 0.015 * math.dist((x + w / 2, y + h / 2), anchor)
            )
            if best is None or cost < best[0]:
                best = cost, x, y, bounds
    _, x, y, bounds = best
    plan.used.append(bounds)
    return x, y


def leader(c, anchor, x, y, w, h, threshold=13):
    end = np.array([np.clip(anchor[0], x, x + w), np.clip(anchor[1], y, y + h)])
    delta = end - anchor
    length = np.linalg.norm(delta)
    if length > threshold:
        path(c, [anchor + 3.6 * delta / length, end], 0.45)


def mark(c, x, y, s, size, font, align="left", color=BLACK):
    """Fine lettering over brown terrain contours, on a pale knockout.

    The keyline is a drawn shape rather than a second, stroked copy of the
    text, so the label is extracted (searched, copied) only once.
    """
    width = stringWidth(s, font, size)
    xx = x - (width / 2 if align == "center" else width if align == "right" else 0)
    c.saveState()
    c.setFillColorRGB(1, 0.995, 0.975)
    c.setFillAlpha(0.82)
    c.roundRect(
        xx - 0.6, y - 0.24 * size, width + 1.2, 1.0 * size, 0.3 * size, fill=1, stroke=0
    )
    c.restoreState()
    ink(c, x, y, s, size, font, align, color)


def label(plan, anchor, lines):
    """Lines are top down as (text, font, point size[, colour])."""
    lines = [(*line, BLACK)[:4] for line in lines]
    h = sum(s + 1 for _, _, s, _ in lines)
    w = max(stringWidth(t, f, s) for t, f, s, _ in lines)
    x, y = box_position(plan, anchor, w, h)
    leader(plan.c, anchor, x, y, w, h)
    yy = y + h
    for t, f, s, color in lines:
        yy -= s
        mark(plan.c, x, yy, t, s, f, color=color)
        yy -= 1


def station_plate(plan, anchor, f, shadow=True):
    c = plan.c
    frequency = radio_frequency(f["frequency"], f["family"]) + "  "
    ident = f["ident"]
    name = f["name"].upper()
    dme = f["family"] == "VOR"
    value = frequency + ident
    w = max(
        stringWidth(value, BOLD, 9.2) + (14 if dme else 8),
        stringWidth(name, REGULAR, 7) + 14,
    )
    h = 18
    x, y = box_position(plan, anchor, w + 2, h + 3, 12)
    end = np.array([np.clip(anchor[0], x, x + w), np.clip(anchor[1], y + 2, y + h - 2)])
    dist = np.linalg.norm(end - anchor)
    if dist > 8:
        path(c, [anchor + 8 * (end - anchor) / dist, end], 0.7)
    c.setFillGray(0.1)
    if shadow:
        c.roundRect(x + 1.4, y - 1.7, w, h, 2.8, fill=1, stroke=0)
    c.setFillGray(1)
    c.setStrokeGray(0.08)
    c.setLineWidth(0.85)
    c.roundRect(x, y, w, h, 2.8, fill=1)
    # The name breaks the upper rule; Morse is a horizontal line below the tuning data.
    tw = stringWidth(name, REGULAR, 7.1)
    c.rect(x + (w - tw) / 2 - 2, y + h - 1.1, tw + 4, 3.4, stroke=0, fill=1)
    ink(c, x + w / 2, y + h - 1.8, name, 7.1, REGULAR, "center")
    if dme:
        ink(c, x + 3.5, y + 7.2, "D", 5.6, BOLD)
    xx = x + w / 2 + (2 if dme else 0) - stringWidth(value, BOLD, 9.2) / 2
    ink(c, xx, y + 6.5, frequency, 9.2, BOLD)
    ink(c, xx + stringWidth(frequency, BOLD, 9.2), y + 6.5, ident, 9.2, BOLD)
    groups = morse_rows(ident)
    unit = 0.71
    widths = [sum(1 if m == "." else 3 for m in g) + len(g) - 1 for g in groups]
    xx = x + (w - unit * (sum(widths) + 3 * (len(groups) - 1))) / 2
    for g in groups:
        for m in g:
            length = unit * (1 if m == "." else 3)
            if m == ".":
                c.circle(xx + unit / 2, y + 3, unit / 1.8, fill=1, stroke=0)
            else:
                c.rect(xx, y + 3 - unit / 2, length, unit, fill=1, stroke=0)
            xx += length + unit
        xx += 2 * unit
    return x, y, w, h


def contour_key(plan):
    """Stack the actual map contour intervals in the clearest corner of the plan."""
    bands = [band for band in reversed(plan.displayed_bands) if band > 0]
    if not bands:
        return
    c = plan.c
    left_edge, b, w, h = plan.rect
    width = 35
    height = 10 * len(bands) + 13
    candidates = [
        (x, y)
        for x in (left_edge + w - width - 4, left_edge + 11)
        for y in (b + 4, b + h - height - 4)
    ]

    def penalty(pos):
        x, y = pos
        bounds = box(x - 2, y - 2, x + width + 2, y + height + 2)
        return sum(
            s.intersection(bounds).area for s in plan.used if s.intersects(bounds)
        )

    x, y = min(candidates, key=penalty)
    c.setFillGray(1)
    c.setStrokeGray(0.55)
    c.setLineWidth(0.4)
    c.rect(x, y, width, height, fill=1)
    yy = y + height - 10
    for band in bands:
        c.setFillColorRGB(*(PALETTE[band] / 255))
        c.setStrokeColorRGB(0.72, 0.4, 0.29)
        c.rect(x + 3, yy, width - 6, 9, fill=1)
        ink(c, x + width / 2, yy + 2.3, str(LEVELS[band - 1]), 5.7, REGULAR, "center")
        yy -= 10
    ink(c, x + width / 2, y + 7.3, "CONTOUR", 4.7, BOLD, "center")
    ink(c, x + width / 2, y + 2.1, "INTERVALS", 4.7, BOLD, "center")


def plan_grid(plan):
    """Local eastings/northings at the frame and a measured nautical-mile ruler."""
    c = plan.c
    left_edge, b, w, h = plan.rect
    zero = b + min(h * 0.18, 5 * NM * plan.scale)
    interval = NM * plan.scale
    c.saveState()
    for step in range(
        math.ceil((b - zero) / interval), math.ceil((b + h - zero) / interval)
    ):
        y = zero + step * interval
        label_tick = step % 5 == 0
        c.setLineWidth(0.5 if label_tick else 0.3)
        c.setStrokeGray(0.22)
        c.line(left_edge, y, left_edge + (3.5 if label_tick else 1.7), y)
        if label_tick and b + 4 < y < b + h - 7:
            ink(c, left_edge + 4.2, y - 1.9, str(abs(step)), 5.6, REGULAR)
    # The scale statement (legend p. 69, item 13) reads up the NM ruler, in
    # its own column right of the tick numbers (which end near left + 10.5).
    per_inch = 72 / interval
    scale = f"NM   1 in = {per_inch:.1f} NM"
    length = stringWidth(scale, REGULAR, 5.6)
    column = left_edge + 16
    c.saveState()
    c.translate(column, zero + 4.5)
    c.rotate(90)
    ink(c, 0, 0, scale, 5.6, REGULAR)
    c.restoreState()
    plan.used.append(box(column - 5, zero + 3, column + 1.6, zero + 6 + length))
    center_x, center_z = plan.center
    step = next(
        i
        for i in (500, 1000, 2000, 5000, 10000, 20000, 40000, 80000, 160000)
        if i * plan.scale >= w / 5
    )
    for axis, center, span, letters in ((0, center_x, w, "EW"), (1, center_z, h, "NS")):
        for i in range(
            math.ceil((center - span / (2 * plan.scale)) / step),
            math.ceil((center + span / (2 * plan.scale)) / step),
        ):
            value = i * step
            pos = (
                (left_edge if axis == 0 else b)
                + span / 2
                + (value - center) * plan.scale
            )
            if (
                min(
                    pos - (left_edge if axis == 0 else b),
                    (left_edge + w if axis == 0 else b + h) - pos,
                )
                < 15
            ):
                continue
            prefix = letters[0] if value > 0 else letters[1] if value < 0 else ""
            title = f"{prefix}{abs(value) / 1000:g} km"
            c.setLineWidth(0.24)
            c.setStrokeGray(0.8)
            if axis == 0:
                c.line(pos, b, pos, b + h)
                ink(c, pos + 1.5, b + 2.4, title, 4.8, REGULAR, color="#666b6d")
                plan.used.append(box(pos, b, pos + 20, b + 7))
            else:
                c.line(left_edge, pos, left_edge + w, pos)
                ink(
                    c,
                    left_edge + w - 2,
                    pos + 1.5,
                    title,
                    4.8,
                    REGULAR,
                    "right",
                    "#666b6d",
                )
                plan.used.append(box(left_edge + w - 22, pos, left_edge + w, pos + 7))
    c.restoreState()


def close_plan(plan):
    c = plan.c
    c.restoreState()
    c.setLineWidth(0.85)
    c.setStrokeGray(0.08)
    c.rect(*plan.rect)
