"""Minimum sector altitudes, referenced to a facility in the simulator grid."""

import math

import numpy as np
from reportlab.lib.colors import HexColor, white
from reportlab.pdfbase.pdfmetrics import stringWidth
from shapely.geometry import LineString, Point, Polygon, box
from shapely.ops import polylabel

from bleakrock_charts.terminal.plates.map import NM, direction
from bleakrock_charts.terminal.plates.type import BOLD, ITALIC, REGULAR, feet, ink

RUST = "#a94426"


def _sectors(msa):
    if isinstance(msa, dict):
        return msa.get("radius_nm", 25), msa["sectors"]
    return 25, [{"start_deg": 0, "end_deg": 360, "altitude_ft": msa}]


def _inbound(azimuth):
    return f"{(round(azimuth) + 180) % 360 or 360:03d}°"


def _rotation(vector):
    return (math.degrees(math.atan2(vector[1], vector[0])) + 90) % 180 - 90


def _map_number(c, x, y, label, size):
    """A rust sector altitude on a pale knockout.

    The keyline is a drawn shape, not a stroked second copy of the text, so
    the altitude is extracted (searched, copied) once.
    """
    width = stringWidth(label, REGULAR, size)
    c.saveState()
    c.setFillColor(white)
    c.setFillAlpha(0.85)
    c.roundRect(
        x - width / 2 - 0.6,
        y - 0.22 * size,
        width + 1.2,
        0.95 * size,
        0.3 * size,
        fill=1,
        stroke=0,
    )
    c.restoreState()
    ink(c, x, y, label, size, REGULAR, "center", RUST)


def _rotated(c, at, rot, label, size, font, color):
    c.saveState()
    c.translate(*at)
    c.rotate(rot)
    if color == RUST:
        _map_number(c, 0, -size * 0.32, label, size)
    else:
        ink(c, 0, -size * 0.32, label, size, font, "center", color)
    c.restoreState()


def _sector_area(center, r, sector):
    start = sector["start_deg"]
    spread = (sector["end_deg"] - start) % 360 or 360
    if spread == 360:
        return Point(center).buffer(r, quad_segs=90)
    edge = [
        center + r * direction(v)
        for v in np.linspace(start, start + spread, math.ceil(spread / 2) + 1)
    ]
    return Polygon([center, *edge])


def _arrow(c, center, u, tip_dist, size):
    tip = center + tip_dist * u
    cross = np.array([-u[1], u[0]])
    path = c.beginPath()
    path.moveTo(*tip)
    path.lineTo(*(tip + size * u + size * 0.34 * cross))
    path.lineTo(*(tip + size * 0.68 * u))
    path.lineTo(*(tip + size * u - size * 0.34 * cross))
    path.close()
    c.drawPath(path, fill=1, stroke=0)


def _rose_text(c, center, r, s, obstacles):
    start = s["start_deg"]
    spread = (s["end_deg"] - start) % 360 or 360
    area = _sector_area(center, r - 0.3, s)
    label = feet(s["altitude_ft"]) if s["altitude_ft"] is not None else "N/E"
    for size in (7.2, 6.6, 6.0, 5.5, 5.0):
        width = stringWidth(label, BOLD, size)
        options = []
        for frac in (0.5, 0.43, 0.57, 0.36, 0.64, 0.29, 0.71):
            u = direction(start + spread * frac)
            for radius_frac in (0.54, 0.62, 0.47, 0.70, 0.39, 0.76):
                x, y = center + r * radius_frac * u
                bb = box(
                    x - width / 2 - 0.15,
                    y - size * 0.39,
                    x + width / 2 + 0.15,
                    y + size * 0.39,
                )
                if area.covers(bb) and all(not bb.intersects(o) for o in obstacles):
                    options.append((bb.distance(area.boundary), x, y, bb))
        if options:
            _, x, y, bb = max(options, key=lambda item: item[0])
            ink(c, x, y - size * 0.31, label, size, BOLD, "center")
            obstacles.append(bb)
            return
    # This branch is for an unusually narrow wedge; keep the field legible
    # and the label center inside its own geographic sector.
    pt = polylabel(area, tolerance=0.25)
    ink(c, pt.x, pt.y - 1.6, label, 5.0, BOLD, "center")


def draw_briefing_msa(c, rect, msa, ident):
    """A north-up briefing rose. Bearings at the outside point to the center."""
    left_edge, b, w, h = rect
    nm, sectors = _sectors(msa)
    multi = len(sectors) > 1
    r = min((w - 5) / 2, (h - 14) / 2, 31.5 if multi else 18.2)
    center = np.array([left_edge + w / 2, b + 9.5 + (h - 9.5) / 2])
    c.saveState()
    c.setLineWidth(0.65)
    c.setStrokeGray(0.09)
    c.setFillGray(0.09)
    c.circle(*center, r, fill=0, stroke=1)
    obstacles = []
    if multi:
        for s in sectors:
            az = s["start_deg"]
            u = direction(az)
            label = _inbound(az)
            size = 5.35
            length = stringWidth(label, REGULAR, size)
            at = center + u * (r - 1.4 - length / 2)
            line_end = center + u * (r - 2.3 - length)
            c.setLineWidth(0.52)
            c.line(*(center + u * 1.1), *line_end)
            _arrow(c, center, u, 1.0, 3.8)
            _rotated(c, at, _rotation(u), label, size, REGULAR, "#151515")
            n = np.array([-u[1], u[0]])
            corners = [
                at + i * u * (length / 2 + 0.5) + j * n * size * 0.47
                for i in (-1, 1)
                for j in (-1, 1)
            ]
            obstacles.append(Polygon([corners[0], corners[1], corners[3], corners[2]]))
        for sector in sectors:
            _rose_text(c, center, r, sector, obstacles)
    else:
        alt = sectors[0]["altitude_ft"] if sectors else None
        ink(
            c,
            center[0],
            center[1] - 3,
            feet(alt) if alt is not None else "N/E",
            9,
            BOLD,
            "center",
        )
    caption = briefing_caption(ident, nm)
    size = caption_size(caption, w)
    ink(c, center[0], b + 3.5, caption, size, ITALIC, "center")
    c.restoreState()


def briefing_caption(ident, nm):
    """Jeppesen 'MSA KWN VOR', with the radius only when it is not 25 NM."""
    return f"MSA {ident}" if nm == 25 else f"MSA {ident}  {nm:g} NM"


def caption_size(caption, width, size=6.2, clearance=2.5):
    """Shrink the caption so it clears both side rules of the MSA box."""
    return min(size, (width - 2 * clearance) / stringWidth(caption, ITALIC, 1))


def _label_map_altitude(plan, area, track, label):
    if area.is_empty or area.area < 15:
        return
    width = stringWidth(label, REGULAR, 10)
    # Reserve room for the letters on all sides of the chosen position.
    blocked = track.buffer(11)
    for old in plan.used:
        if area.intersects(old):
            blocked = blocked.union(old.buffer(3))
    holes = area.difference(blocked)
    pieces = list(holes.geoms) if holes.geom_type == "MultiPolygon" else [holes]
    for part in sorted(pieces, key=lambda g: g.area, reverse=True):
        if part.geom_type != "Polygon" or part.area < 25:
            continue
        pt = polylabel(part, tolerance=0.7)
        x, y = pt.x, pt.y
        bb = box(x - width / 2 - 0.5, y - 4.2, x + width / 2 + 0.5, y + 4.5)
        if part.covers(bb):
            plan.used.append(bb)
            _map_number(plan.c, x, y - 3, label, 10)
            return


def _radial(plan, center, r, az, screen, track):
    c = plan.c
    u = direction(az)
    end = center + r * u
    line = LineString([center, end])
    # Leave the airport disk unobstructed when the aid and the runway coincide.
    visible = screen.intersection(line).difference(Point(center).buffer(12))
    c.setStrokeColor(HexColor(RUST))
    c.setLineWidth(1.15)
    if visible.geom_type != "LineString" or visible.length < 12:
        c.line(*center, *end)
        return
    size = min(7.2, (visible.length - 4) / stringWidth(_inbound(az), REGULAR, 1))
    label = _inbound(az)
    width = stringWidth(label, REGULAR, size)
    options = []
    for frac in (0.50, 0.35, 0.65, 0.75, 0.25):
        pt = visible.interpolate(frac, normalized=True)
        # Break the line under the entire rotated bearing as in SID/STAR-5.
        pos = np.array([pt.x, pt.y])
        longitudinal = u * (width / 2 + 0.5)
        transverse = np.array([-u[1], u[0]]) * (size / 2)
        buffered = Polygon(
            [
                pos - longitudinal - transverse,
                pos + longitudinal - transverse,
                pos + longitudinal + transverse,
                pos - longitudinal + transverse,
            ]
        )
        if screen.covers(buffered) and Point(center).distance(buffered) > 11.5:
            clearance = min(
                track.distance(buffered), buffered.distance(screen.boundary)
            )
            options.append((clearance, pos, buffered))
    if not options:
        c.line(*center, *end)
        return
    _, pos, label_area = max(options, key=lambda v: v[0])
    c.line(*center, *(pos - u * (width / 2 + 1.3)))
    c.line(*(pos + u * (width / 2 + 1.3)), *end)
    _rotated(c, pos, _rotation(u), label, size, REGULAR, RUST)
    plan.used.append(label_area)


def draw_plan_msa(plan, origin, reference, msa, track):
    """Project the circle and sectors at their actual radius and azimuths."""
    if msa is None:
        return
    c = plan.c
    nm, sectors = _sectors(msa)
    center = np.array(plan.page(origin))
    r = nm * NM * plan.scale
    left_edge, b, w, h = plan.rect
    screen = box(left_edge + 2, b + 2, left_edge + w - 2, b + h - 2)
    c.saveState()
    c.setStrokeColor(HexColor(RUST))
    c.setLineWidth(1.45)
    c.circle(*center, r)
    if len(sectors) > 1:
        for s in sectors:
            _radial(plan, center, r, s["start_deg"], screen, track)
    options = []
    for ang in range(0, 360, 2):
        u = direction(ang)
        at = center + r * u
        x, y = at
        clear = min(x - left_edge, left_edge + w - x, y - b, b + h - y)
        if clear > 12:
            bounds = Point(at).buffer(10)
            score = min(
                1.65 * clear,
                track.distance(bounds),
                *(bounds.distance(old) for old in plan.used),
            )
            options.append((score, u, at))
    if options:
        reference = f"{reference}  {nm:g} NM"
        _, u, at = max(options, key=lambda v: v[0])
        rot = _rotation(np.array([u[1], -u[0]]))
        c.saveState()
        c.translate(*at)
        c.rotate(rot)
        c.setFont(BOLD, 8.3)
        width = stringWidth(reference, BOLD, 8.3)
        c.setLineWidth(2.1)
        c.setStrokeColor(white)
        c.setLineJoin(1)
        c.drawString(-width / 2, 2, reference, mode=1)
        ink(c, 0, 2, reference, 8.3, BOLD, "center", RUST)
        c.restoreState()
        plan.used.append(Point(at).buffer(13))
    for s in sectors:
        area = _sector_area(center, r, s).intersection(screen)
        _label_map_altitude(
            plan,
            area,
            track,
            str(round(s["altitude_ft"])) if s["altitude_ft"] is not None else "N/E",
        )
    c.restoreState()
