"""Render a scale-true island chart. Map geometry is in metres and PDF layout in points."""

import base64
import math

import numpy as np
from reportlab.lib.utils import ImageReader
from reportlab.pdfbase.pdfmetrics import stringWidth
from reportlab.pdfgen.canvas import Canvas
from shapely.geometry import LineString, Point, Polygon, box
from shapely.ops import unary_union

from bleakrock_charts.cartography.aviation_symbols import (
    FLOOR_700_TINT,
    FLOOR_1200_TINT,
    SECTIONAL_ROSE_RADIUS,
    SURFACE_DASH,
    SURFACE_LINE,
    SURFACE_WIDTH,
    VIGNETTE_STEPS,
    VIGNETTE_WIDTH,
    draw_class_g_notes,
    draw_obstructions,
    draw_vfr_facilities,
    vignette_alpha,
)
from bleakrock_charts.cartography.drawing import (
    BROWN,
    GRAY,
    INK,
    WATER,
    WHITE,
    Label,
    LabelPlacementError,
    Labels,
    airport_symbol,
    fill,
    ifr_airport_ink,
    intersects,
    landmark_symbol,
    line,
    ndb_symbol,
    rose,
    stroke,
    text,
    vor_symbol,
)
from bleakrock_charts.cartography.ifr_symbols import (
    ALTITUDE_FONT,
    BLACK,
    BOLD,
    CAP,
    CLASS_G_SCREEN,
    COURSE_SIZE,
    FIX_SIZE,
    LF_BAND,
    LF_WIDTH,
    MEDIUM,
    NDB_NORTH_ARROW,
    NDB_RADIUS,
    OROCA_INK,
    ROSE_RADIUS,
    TBAR_WIDTH,
    VICTOR_WIDTH,
    EnroutePlate,
    airport_rows,
    arrowhead,
    centered,
    course_text,
    fix_triangle,
    flag_outline,
    grid_cardinal,
    makeup_arrow,
    mca_flag,
    mca_lines,
    mta_line,
    readable_angle,
    restriction_rows,
    route_ink,
)
from bleakrock_charts.cartography.names import names_for_chart
from bleakrock_charts.cartography.sectional_airways import draw_victor_airways
from bleakrock_charts.cartography.terrain import (
    highest_measured,
    make_base,
    maximum_elevation_figures,
)
from bleakrock_charts.cartography.topographic_labels import (
    _sample,
    add_vfr_topography,
    draw_contour_values,
    draw_maximum_elevation_figures,
)
from bleakrock_charts.enroute.network import FT, NM


class Map:
    def __init__(self, bounds, denom):
        self.bounds = bounds
        self.scale = 72 / (0.0254 * denom)
        self.left = 286
        self.bottom = 32
        self.width = (bounds[2] - bounds[0]) * self.scale
        self.height = (bounds[3] - bounds[1]) * self.scale
        self.right = self.left + self.width
        self.top = self.bottom + self.height

    def point(self, x, z):
        return self.left + (x - self.bounds[0]) * self.scale, self.bottom + (
            z - self.bounds[1]
        ) * self.scale

    @property
    def frame(self):
        return self.left, self.bottom, self.right, self.top


def chart_bounds(data, design):
    b = data["terrain"].get("basemap_bounds")
    if not b:
        raise ValueError("The terrain cache lacks full-island chart registration")
    # Include the offshore parts of the authored shelves. Keep identical frames
    # across editions so printed VFR and IFR sheets can be compared directly.
    left, bottom, right, top = b
    for layer in design[2:]:
        if layer.is_empty:
            continue
        x0, z0, x1, z1 = layer.bounds
        left = min(left, x0 - NM)
        bottom = min(bottom, z0 - NM)
        right = max(right, x1 + NM)
        top = max(top, z1 + NM)
    return left, bottom, right, top


def poly_path(c, mp, shape):
    p = c.beginPath()
    parts = shape.geoms if shape.geom_type == "MultiPolygon" else [shape]
    for part in parts:
        if part.is_empty or part.geom_type != "Polygon":
            continue
        for ring in [part.exterior, *part.interiors]:
            for i, (x, z) in enumerate(ring.coords):
                (p.lineTo if i else p.moveTo)(*mp.point(x, z))
            p.close()
    return p


def floor_band(c, mp, shape, color, mask=None):
    if shape.is_empty:
        return
    # FAA-style vignette: crisp high-floor edge, color fading inward to the
    # lower floor across the .1875" tint width of IAC 2 Appendix 7.
    step = VIGNETTE_WIDTH / VIGNETTE_STEPS / mp.scale
    for i in range(VIGNETTE_STEPS):
        outer = shape if i == 0 else shape.buffer(-i * step)
        inner = shape.buffer(-(i + 1) * step)
        ring = outer.difference(inner)
        if mask is not None:
            ring = ring.difference(mask)
        if ring.is_empty:
            continue
        c.saveState()
        fill(c, color)
        c.setFillAlpha(vignette_alpha(i))
        c.drawPath(poly_path(c, mp, ring), fill=1, stroke=0, fillMode=0)
        c.restoreState()


def reserve_line(labels, mp, coords, radius=1.2):
    """Keep facility text and station boxes off nearby lines without hiding the ground."""
    points = iter(coords)
    x, y = mp.point(*next(points))
    for point in points:
        xx, yy = mp.point(*point)
        n = max(1, math.ceil(math.hypot(xx - x, yy - y) / 5))
        for i in range(1, n + 1):
            labels.protect(x + (xx - x) * i / n, y + (yy - y) * i / n, radius)
        x, y = xx, yy


def axis_lines(low, high, step):
    return [v * step for v in range(math.ceil(low / step), math.floor(high / step) + 1)]


def locator(mp, x, z):
    gx = math.floor(x / (10 * NM)) - math.floor(mp.bounds[0] / (10 * NM))
    gz = math.ceil(mp.bounds[3] / (10 * NM)) - math.floor(z / (10 * NM))
    return f"{chr(65 + gx)}{gz}"


def grid(c, mp, mode):
    x0, z0, x1, z1 = mp.bounds
    col = "#4e6064" if mode == "vfr" else "#687eab"
    c.saveState()
    for axis, lo, hi in (("x", x0, x1), ("z", z0, z1)):
        for val in axis_lines(lo, hi, NM):
            coord = mp.point(val, val)[0 if axis == "x" else 1]
            n = round(val / NM)
            st = 5 if n % 5 == 0 else 2.6
            if axis == "x":
                ends = (coord, mp.bottom, coord, mp.top)
                line(c, coord, mp.bottom, coord, mp.bottom + st, col, 0.43)
                line(c, coord, mp.top, coord, mp.top - st, col, 0.43)
            else:
                ends = (mp.left, coord, mp.right, coord)
                line(c, mp.left, coord, mp.left + st, coord, col, 0.43)
                line(c, mp.right, coord, mp.right - st, coord, col, 0.43)
            if n % 10:
                continue
            c.saveState()
            c.setStrokeAlpha(0.52)
            line(c, *ends, col, 0.42)
            c.restoreState()
            s = (
                f"{abs(n)} {('E' if n > 0 else 'W') if axis == 'x' else ('N' if n > 0 else 'S')}"
                if n
                else "0"
            )
            if axis == "x":
                text(c, coord, mp.bottom - 11, s, 7, col, align="center")
            else:
                c.saveState()
                c.translate(mp.left - 5, coord)
                c.rotate(90)
                text(c, 0, 0, s, 7, col, align="center")
                c.restoreState()
    # Marginal letters and numbers are lookup references for the facility index.
    for i in range(math.floor(x0 / (10 * NM)), math.ceil(x1 / (10 * NM))):
        mid = (max(x0, i * 10 * NM) + min(x1, (i + 1) * 10 * NM)) / 2
        x, _ = mp.point(mid, 0)
        text(
            c, x, mp.top + 3, locator(mp, mid, 0)[0], 8, col, "Helvetica-Bold", "center"
        )
    for i in range(math.floor(z0 / (10 * NM)), math.ceil(z1 / (10 * NM))):
        mid = (max(z0, i * 10 * NM) + min(z1, (i + 1) * 10 * NM)) / 2
        _, y = mp.point(0, mid)
        text(c, mp.right + 6, y - 2, locator(mp, 0, mid)[1:], 8, col, "Helvetica-Bold")
    c.restoreState()


def river_paths(c, mp, data):
    # True water meshes are projected polygons; draw once to avoid tile seams.
    for mesh in data.get("water_meshes", []):
        pts = [mp.point(x, z) for x, z in mesh["vertices"]]
        path = c.beginPath()
        for a, b, d in mesh["triangles"]:
            path.moveTo(*pts[a])
            path.lineTo(*pts[b])
            path.lineTo(*pts[d])
            path.close()
        fill(c, "#8cbfd4")
        c.drawPath(path, stroke=0, fill=1, fillMode=1)
    stroke(c, WATER, 0.52)
    for river in data.get("rivers", []):
        if len(river) < 2:
            continue
        p = c.beginPath()
        p.moveTo(*mp.point(*river[0]))
        for pt in river[1:]:
            p.lineTo(*mp.point(*pt))
        c.drawPath(p)


def _bearing_label(c, x, y, angle, sign, value, victor):
    """The station-facing end of an LF value carries a solid arrowhead."""
    c.saveState()
    c.translate(x, y)
    c.rotate(angle)
    color = BLACK if victor else BROWN
    text(
        c,
        0,
        -COURSE_SIZE * CAP / 2,
        value,
        COURSE_SIZE,
        color,
        MEDIUM,
        "center",
        halo=0.8,
    )
    if not victor:
        arrowhead(
            c,
            sign * (stringWidth(value, MEDIUM, COURSE_SIZE) / 2 + 5.6),
            0,
            sign,
            color,
        )
    c.restoreState()


def _label_bounds(cx, cy, u, v, width, bottom, top):
    corners = [
        (cx + u * x - v * y, cy + v * x + u * y)
        for x in (-width / 2, width / 2)
        for y in (bottom, top)
    ]
    xs, ys = zip(*corners)
    return min(xs) - 0.7, min(ys) - 0.7, max(xs) + 0.7, max(ys) + 0.7


def _outside_frame(rect, frame):
    """Area of a label rectangle beyond the clipped map frame (square points)."""
    left, bottom, right, top = frame
    width, height = rect[2] - rect[0], rect[3] - rect[1]
    inside_w = max(0, min(rect[2], right) - max(rect[0], left))
    inside_h = max(0, min(rect[3], top) - max(rect[1], bottom))
    return width * height - inside_w * inside_h


def _overlap(rect, occupied):
    return sum(
        (min(rect[2], b[2]) - max(rect[0], b[0]))
        * (min(rect[3], b[3]) - max(rect[1], b[1]))
        for b in occupied
        if intersects(rect, b)
    )


def _other_tracks(mp, legs):
    # Score actual intersections with other tracks without penalizing a label
    # merely because its own baseline lies on the route it describes.
    tracks = []
    for leg in legs:
        a, b = (
            mp.point(*xy) for xy in (leg["shape"].coords[0], leg["shape"].coords[-1])
        )
        axis = LineString([a, b])
        start, stop = [
            4
            if leg[end].get("intersection")
            else ROSE_RADIUS
            if leg["family"] == "VOR"
            else 7.8
            for end in ("a", "b")
        ]
        if axis.length > start + stop:
            tracks.append(
                (
                    id(leg),
                    LineString(
                        [axis.interpolate(start), axis.interpolate(axis.length - stop)]
                    ),
                )
            )
    return tracks


def _track_overlap(rect, tracks, current=None):
    frame = box(*rect)
    return sum(
        frame.intersection(track).length for key, track in tracks if key != current
    )


def route_bearing(course, end, victor):
    """Charted course at one station end of a leg defined from ``a`` to ``b``.

    Victor values are outbound radials from that station. LF values are
    inbound bearings to it, the reciprocal of the outbound course.
    """
    degree = math.floor(course + 0.5) + (180 if end == "b" else 0)
    return course_text((degree + (0 if victor else 180)) % 360 or 360)


def _route_centerlines(c, mp, legs, labels, tracks):
    fixes = {
        s["name"]: s
        for leg in legs
        for s in (leg["a"], leg["b"])
        if s.get("intersection")
    }
    incident = {
        name: [leg for leg in legs if name in (leg["a"]["name"], leg["b"]["name"])]
        for name in fixes
    }
    breaks = {
        name
        for name, group in incident.items()
        if len({charted_minima(leg) for leg in group}) > 1
    }
    route_fixes = {
        name: [
            fixes[k]
            for k, group in incident.items()
            if any(leg["name"] == name for leg in group)
        ]
        for name in {leg["name"] for leg in legs}
    }
    bearings = []
    for name, fix in fixes.items():
        x, y = mp.point(fix["x"], fix["z"])
        labels.protect(x, y, 6)
        for ref in fix["makeups"]:
            if ref["on_route"]:
                continue
            tx, ty = mp.point(ref["x"], ref["z"])
            length = math.hypot(x - tx, y - ty)
            ux, uy = (x - tx) / length, (y - ty) / length
            # The off-route radial breaks around its value on the fix half.
            value = f"{ref['radial']:03d}°"
            half = stringWidth(value, MEDIUM, COURSE_SIZE) / 2 + 1.2
            at = length * 0.65
            fx, fy = x - 6 * ux, y - 6 * uy
            for start, stop in ((ROSE_RADIUS, at - half), (at + half, length - 9)):
                line(
                    c,
                    tx + start * ux,
                    ty + start * uy,
                    tx + stop * ux,
                    ty + stop * uy,
                    BLACK,
                    0.504,
                )
            c.saveState()
            c.translate(fx, fy)
            c.rotate(math.degrees(math.atan2(uy, ux)))
            arrowhead(c, 0, 0, 1, BLACK)
            c.restoreState()
            cx, cy = tx + at * ux, ty + at * uy
            bearings.append((cx, cy, readable_angle(ux, uy), 1, value, True))
            labels.used.append(_label_bounds(cx, cy, ux, uy, 2 * half, -3, 3))
    # Break the centerline at the two short T bars that bound an altitude change.
    for leg in legs:
        ax, ay = mp.point(leg["a"]["x"], leg["a"]["z"])
        bx, by = mp.point(leg["b"]["x"], leg["b"]["z"])
        length = math.hypot(bx - ax, by - ay)
        ux, uy = (bx - ax) / length, (by - ay) / length
        angle = readable_angle(ux, uy)
        victor = leg["family"] == "VOR"
        for end in ("a", "b"):
            site = leg[end]
            x, y = mp.point(site["x"], site["z"])
            vx, vy = (ux, uy) if end == "a" else (-ux, -uy)
            if not site.get("intersection"):
                value = route_bearing(leg["course"], end, victor)
                half = stringWidth(value, MEDIUM, COURSE_SIZE) / 2
                gap = ROSE_RADIUS + 1.8 if victor else 7.8
                tail = 0 if victor else 5.6
                nominal = gap + tail + half
                sign = (
                    -1
                    if vx * math.cos(math.radians(angle))
                    + vy * math.sin(math.radians(angle))
                    > 0
                    else 1
                )
                options = []
                for extra in (0, 4, 8, 12, 16, 25, 38, 52):
                    d = nominal + extra
                    if extra and d + half > length * 0.43:
                        continue
                    cx, cy = x + d * vx, y + d * vy
                    box = _label_bounds(
                        cx - vx * tail / 2,
                        cy - vy * tail / 2,
                        vx,
                        vy,
                        2 * half + tail,
                        -3.05,
                        3.05,
                    )
                    penalty = _overlap(box, labels.used) + 3 * _track_overlap(
                        box, tracks, id(leg)
                    )
                    options.append((penalty, extra, d, cx, cy, box))
                _, extra, d, cx, cy, box = min(options)
                if extra:
                    line(
                        c,
                        x + vx * gap,
                        y + vy * gap,
                        x + vx * (gap + extra - 0.8),
                        y + vy * (gap + extra - 0.8),
                        BLACK if victor else LF_BAND,
                        VICTOR_WIDTH if victor else LF_WIDTH,
                    )
                bearings.append((cx, cy, angle, sign, value, victor))
                labels.used.append(box)
                stop = d + half + 1.2
                if end == "a":
                    ax, ay = x + vx * stop, y + vy * stop
                else:
                    bx, by = x + vx * stop, y + vy * stop
                continue
            stop = 6 if site["name"] in breaks else 4
            xx, yy = x + stop * vx, y + stop * vy
            if end == "a":
                ax, ay = xx, yy
            else:
                bx, by = xx, yy
            if site["name"] in breaks:
                line(
                    c,
                    xx - 2.7 * vy,
                    yy + 2.7 * vx,
                    xx + 2.7 * vy,
                    yy - 2.7 * vx,
                    BLACK if victor else BROWN,
                    TBAR_WIDTH,
                )
            for ref in site["makeups"]:
                if not ref["on_route"]:
                    continue
                sx, sy = mp.point(ref["x"], ref["z"])
                if (sx - x) * vx + (sy - y) * vy <= 0 or abs(
                    (sx - x) * vy - (sy - y) * vx
                ) > 1:
                    continue
                # Place makeup arrows beside the route, pointing away from the VOR.
                side = 1 if vx > 0 or (vx == 0 and vy > 0) else -1
                repeat = any(
                    r["station"] == ref["station"] and r["dme"] and r["nm"] < ref["nm"]
                    for other in route_fixes[leg["name"]]
                    for r in other["makeups"]
                )
                boat = repeat and ref["dme"]
                reach = (
                    6.4
                    + stringWidth(str(math.floor(ref["nm"] + 0.5)), MEDIUM, COURSE_SIZE)
                    + 5.3
                    if boat
                    else 8.2
                )
                options = []
                # Move a mileage boat above the route if a grid rule crosses
                # its numerals below it (IAC 1 §3.7.9.1.3.2.3).
                for offset in (-3.9, 13.2) if boat else (-3.9,):
                    tx = x + 8 * vx - side * offset * vy
                    ty = y + 8 * vy + side * offset * vx
                    rect = _label_bounds(
                        tx + reach * vx / 2,
                        ty + reach * vy / 2,
                        side * vx,
                        side * vy,
                        reach,
                        -9 if boat else -2,
                        2,
                    )
                    crossings = 0
                    if boat:
                        x0, z0, x1, z1 = mp.bounds
                        crossings = sum(
                            rect[0] < mp.point(g, 0)[0] < rect[2]
                            for g in axis_lines(x0, x1, 10 * NM)
                        )
                        crossings += sum(
                            rect[1] < mp.point(0, g)[1] < rect[3]
                            for g in axis_lines(z0, z1, 10 * NM)
                        )
                    options.append((crossings, offset > 0, tx, ty, rect))
                _, _, tx, ty, rect = min(options)
                makeup_arrow(c, tx, ty, -vx, -vy, ref, repeat)
                labels.used.append(rect)
        line(
            c,
            ax,
            ay,
            bx,
            by,
            BLACK if victor else LF_BAND,
            VICTOR_WIDTH if victor else LF_WIDTH,
        )

    for bearing in bearings:
        _bearing_label(c, *bearing)
    return fixes


def charted_minima(leg):
    """The MEA and the MOCA as printed: an unpublished MOCA is no change."""
    return leg["mea_ft"], leg["moca_ft"] if moca_published(leg) else None


def _near_facility(leg, limit_nm=25):
    """Whether part of the segment lies within ``limit_nm`` of a navaid."""
    for end in (leg["a"], leg["b"]):
        if not end.get("intersection"):
            return True
        if any(ref["nm"] <= limit_nm for ref in end.get("makeups", ())):
            return True
    return False


def moca_published(leg):
    """FAA Order 8260.19K 8-8-1.e: chart a MOCA under the MEA only where useful.

    A MOCA less than 500 ft below the MEA is omitted unless it allows a
    cardinal (thousand-foot) altitude below the MEA within 25 NM of a facility.
    """
    mea, moca = leg.get("mea_ft"), leg.get("moca_ft")
    if moca is None:
        return False
    if mea is None:
        return True
    if moca >= mea:
        return False
    if mea - moca >= 500:
        return True
    cardinal = math.ceil(moca / 1000) * 1000
    return cardinal < mea and _near_facility(leg)


def planning_routes(c, mp, legs, labels):
    """FAA low-enroute data groups, grid bearings and station-to-station totals."""
    tracks = _other_tracks(mp, legs)
    fixes = _route_centerlines(c, mp, legs, labels, tracks)
    restrictions = {}
    unassessed_turns = set()
    point_names = {
        (s["x"], s["z"]): s["name"] for leg in legs for s in (leg["a"], leg["b"])
    }
    # Grid courses of each leg in both directions, for MCA/MTA direction
    # letters. Leaders must not run along a radial leaving a station.
    courses = {}
    for leg in legs:
        ends = (leg["name"], leg["a"]["name"], leg["b"]["name"])
        courses[ends] = leg["course"]
        courses[(ends[0], ends[2], ends[1])] = (leg["course"] + 180) % 360
        for end, bearing in (("a", leg["course"]), ("b", leg["course"] + 180)):
            if not leg[end].get("intersection"):
                labels.protect_spoke(*mp.point(leg[end]["x"], leg[end]["z"]), bearing)
    for leg in legs:
        a, b = leg["shape"].coords[0], leg["shape"].coords[-1]
        x, y = mp.point(*a)
        xx, yy = mp.point(*b)
        dx, dy = xx - x, yy - y
        dist = math.hypot(dx, dy)
        if dist < 1:
            continue
        u, v = dx / dist, dy / dist
        forward = (u > 0) or (abs(u) < 1e-8 and v >= 0)
        if not forward:
            u, v = -u, -v
        angle = math.degrees(math.atan2(v, u))
        victor = leg["family"] == "VOR"
        ink = BLACK if victor else BROWN
        name = leg["name"]
        mea = leg.get("mea_ft")
        moca = leg.get("moca_ft")
        lines = [str(mea) if mea is not None else "MEA N/E"]
        if moca_published(leg):
            lines.append("*" + str(moca))
        width = max(
            23,
            stringWidth(name, BOLD if victor else MEDIUM, 8 if victor else COURSE_SIZE)
            + 7,
            max(stringWidth(s, ALTITUDE_FONT, FIX_SIZE) for s in lines) + 4,
        )
        # Try the line first, then a flush or leadered data group in congestion.
        plaque_font = BOLD if victor else MEDIUM
        plaque_size = 8 if victor else COURSE_SIZE
        plaque_w = stringWidth(name, plaque_font, plaque_size) + (
            4.6 if victor else 3.4
        )
        # Mate each row to its own footprint. One enclosing rectangle is too
        # coarse for the short colored legs departing a busy junction.
        heights = [
            (-4, 4, plaque_w),
            (5.3, 6 + FIX_SIZE * CAP + (len(lines) - 1) * 6.6, width - 3),
            (-14.5, -6.2, 15),
        ]
        if "station_total_nm" in leg and leg["sequence"] == 1:
            heights[-1] = (-14.5, -6.2, 40)
        pos = []
        for offset in (0, -20, 20, -30, 30):
            for t in (0.5, 0.47, 0.53, 0.41, 0.59, 0.32, 0.68, 0.24, 0.76, 0.18, 0.82):
                cx, cy = x + dx * t - offset * v, y + dy * t + offset * u
                rows = [_label_bounds(cx, cy, u, v, w, lo, hi) for lo, hi, w in heights]
                # The sheet clips at the neat line. Never trade the MEA for
                # a clean position that the frame would cut away.
                outside = sum(_outside_frame(r, mp.frame) for r in rows)
                conflicts = sum(
                    _overlap(r, labels.used) + 3 * _track_overlap(r, tracks, id(leg))
                    for r in rows
                )
                pos.append(
                    (
                        outside,
                        conflicts,
                        abs(offset),
                        abs(t - 0.5),
                        offset,
                        t,
                        cx,
                        cy,
                        rows,
                    )
                )
            if any(p[0] == 0 and p[1] == 0 for p in pos):
                break
        outside, _, _, _, offset, t, cx, cy, rows = min(pos)
        if outside:
            raise LabelPlacementError(
                f"{name} {leg['a']['name']}-{leg['b']['name']}: the MEA data group "
                "cannot be placed inside the chart frame"
            )
        if offset:
            # A short elbow runs outside the type column before entering the plate.
            ax, ay = x + dx * t, y + dy * t
            run = width / 2 + 3
            choices = []
            for side in (-1, 1):
                for shift in (0, 5, -5, 10, -10):
                    reach = side * run + shift
                    start = (ax + reach * u, ay + reach * v)
                    elbow = (cx + side * run * u, cy + side * run * v)
                    shaft = LineString([start, elbow])
                    loss = sum(
                        shaft.intersection(box(*r)).length
                        for r in labels.used
                        if intersects(shaft.bounds, r)
                    )
                    choices.append((loss, abs(shift), side, start, elbow))
            _, _, side, start, elbow = min(choices)
            line(c, *start, *elbow, ink, 0.504)
            line(
                c,
                *elbow,
                cx + side * u * plaque_w / 2,
                cy + side * v * plaque_w / 2,
                ink,
                0.504,
            )
        labels.used.extend(rows)
        c.saveState()
        c.translate(cx, cy)
        c.rotate(angle)
        plaque_h = 7.2 if victor else 7.9
        stroke(c, ink, 0.72)
        fill(c, ink if victor else WHITE)
        c.rect(
            -plaque_w / 2,
            -plaque_h / 2,
            plaque_w,
            plaque_h,
            fill=1,
            stroke=int(not victor),
        )
        centered(c, 0, 0, name, plaque_size, WHITE if victor else ink, plaque_font)
        for i, s in enumerate(reversed(lines)):
            text(c, 0, 5.9 + i * 6.6, s, FIX_SIZE, ink, ALTITUDE_FONT, "center", 0.6)
        mileage = str(math.floor(leg.get("station_total_nm", leg["nm"]) + 0.5))
        box_w = stringWidth(mileage, MEDIUM, COURSE_SIZE) + 3.6
        box_total = "station_total_nm" not in leg or leg["sequence"] == 1
        distance = str(math.floor(leg["nm"] + 0.5))
        if "station_total_nm" in leg:
            centered(c, 0, -10.35, distance, COURSE_SIZE, ink)
        if box_total:
            bx = (
                (box_w + stringWidth(distance, MEDIUM, COURSE_SIZE)) / 2 + 2.0
                if "station_total_nm" in leg
                else 0
            )
            stroke(c, ink, 0.72)
            c.rect(bx - box_w / 2, -14.4, box_w, 8.1, fill=0, stroke=1)
            centered(c, bx, -10.35, mileage, COURSE_SIZE, ink)
        c.restoreState()

        for kind, moves in (("mca", leg["mca_evaluations"]), ("mta", leg["turns"])):
            for move in moves:
                anchor = tuple(a if move["at"] == leg["a"]["name"] else b)
                if move["status"].startswith("NE"):
                    unassessed_turns.add(anchor)
                altitude = move[kind + "_ft"]
                if altitude is None:
                    continue
                entry = restrictions.setdefault(anchor, {"mca": [], "mta": []})
                out = grid_cardinal(courses[(name, move["at"], move["to"])])
                if kind == "mca":
                    entry["mca"].append((move["to_route"], altitude, out))
                    continue
                inbound = courses[(move["from_route"], move["from"], move["at"])]
                entry["mta"].append(
                    mta_line(
                        move["from_route"],
                        grid_cardinal(inbound),
                        move["to_route"],
                        out,
                        altitude,
                    )
                )
    for fix in fixes.values():
        fix_triangle(c, *mp.point(fix["x"], fix["z"]))
    strokes = _enroute_strokes(mp, legs, fixes)
    named_points = {(f["x"], f["z"]): f["name"] for f in fixes.values()}
    station_notes = {}
    for point in sorted(set(restrictions) | unassessed_turns | set(named_points)):
        entry = restrictions.get(point, {"mca": [], "mta": []})
        x, y = mp.point(*point)
        inks = {route_ink(route) for route, _, _ in entry["mca"]}
        inks |= {ink for _, ink in entry["mta"]}
        for ink in sorted(inks):
            _place_flag(c, x, y, ink, labels, tracks, strokes)
        at_fix = point in named_points
        rows = restriction_rows(mca_lines(entry["mca"]), entry["mta"], at_fix=at_fix)
        if point in unassessed_turns:
            rows.append(("RESTRICTED TRANSFERS", BLACK))
        if not at_fix:
            # IAC 1 §3.7.8.3.7: beside the NAVAID facility box.
            if rows:
                name = point_names[point]
                held = station_notes.setdefault(name, {"point": (x, y), "rows": []})
                held["rows"].extend(r for r in rows if r not in held["rows"])
            continue
        # MCA/MTA notes and transfer restrictions must reach the sheet. At a
        # fix they are centred below the fix name.
        labels.items.append(
            Label(
                x,
                y,
                [(named_points[point], FIX_SIZE, BLACK, MEDIUM)]
                + [(s, FIX_SIZE, ink, MEDIUM) for s, ink in rows],
                priority=100,
                pad=1,
                gap=6,
                align_rows="center",
                leader=False,
                required=bool(rows),
            )
        )
    return station_notes


def _enroute_strokes(mp, legs, fixes):
    """Drawn lines a flag must not cover: whole airways including the part
    inside a rose, off-route radials and the north arrows of the stations."""
    lines = []
    for leg in legs:
        lines.append(LineString([mp.point(*xy) for xy in leg["shape"].coords]))
        for end in (leg["a"], leg["b"]):
            if end.get("intersection"):
                continue
            x, y = mp.point(end["x"], end["z"])
            reach = ROSE_RADIUS if leg["family"] == "VOR" else NDB_NORTH_ARROW
            lines.append(LineString([(x, y + 2), (x, y + reach)]))
    for fix in fixes.values():
        for ref in fix["makeups"]:
            if not ref["on_route"]:
                lines.append(
                    LineString(
                        [mp.point(ref["x"], ref["z"]), mp.point(fix["x"], fix["z"])]
                    )
                )
    return unary_union(lines)


FLAG_ANGLES = (0, -30, 30, 60, -60, 90, -90, 120, -120, 150, -150, 180)


def _place_flag(c, x, y, ink, labels, tracks, strokes):
    """MCA/MTA flag on top of the symbol, turned off north arrows and radials."""
    options = []
    for rank, deg in enumerate(FLAG_ANGLES):
        outline = Polygon(flag_outline(x, y, deg))
        bounds = outline.bounds
        cover = outline.buffer(0.8).intersection(strokes).length
        options.append(
            (
                30 * cover
                + _overlap(bounds, labels.used)
                + 3 * _track_overlap(bounds, tracks),
                rank,
                deg,
                bounds,
            )
        )
    _, _, deg, bounds = min(options)
    labels.used.append(bounds)
    mca_flag(c, x, y, deg, ink)


def longest_runway(site):
    return max(site["runways"], key=lambda rw: rw["length_m"], default=None)


def component_position(site, family):
    """World position of a site's VOR or NDB component, else the airport."""
    x, z = site.get(family + "_x"), site.get(family + "_z")
    if x is None or z is None:
        return site["x"], site["z"]
    return x, z


def ifr_facilities(c, mp, airports, labels, notes=None):
    """Airports, radio symbols and their boxes. ``notes`` maps a station name
    to the MCA/MTA rows that planning_routes holds for its facility box."""
    notes = dict(notes or {})
    roses = [
        mp.point(*component_position(site, "vor"))
        for site in airports
        if site.get("vor")
    ]
    for site in airports:
        if not site.get("runways") and not (site.get("vor") or site.get("ndb")):
            continue
        x, y = mp.point(site["x"], site["z"])
        vor, ndb = site.get("vor"), site.get("ndb")
        # Routes, the rose reservation and the sectional all use the radio
        # components. Only the airport symbol and its data stay at the field.
        vx, vy = mp.point(*component_position(site, "vor"))
        nx, ny = mp.point(*component_position(site, "ndb"))
        if vor:
            rose(c, vx, vy, ROSE_RADIUS, BLACK)
            labels.protect_spoke(vx, vy, 0)
            # Keep leaders and text off the rose's north arrow.
            for t in range(4, ROSE_RADIUS + 1, 4):
                labels.protect(vx, vy + t, 1.2)
        airport_symbol(c, x, y, site, "ifr")
        if ndb:
            ring = 5.7 if vor or ndb else 4.5
            shared = math.dist((x, y), (nx, ny)) < NDB_RADIUS + ring + 2.5
            # Inside a VOR rose the rose's north arrow serves both stations.
            in_rose = any(math.dist((nx, ny), r) < ROSE_RADIUS for r in roses)
            ndb_symbol(
                c,
                nx,
                ny,
                BROWN,
                NDB_RADIUS,
                north_arrow=0 if in_rose else NDB_NORTH_ARROW,
                clear=(x, y, ring - 1.1, ring + 2.4) if shared else None,
            )
            labels.protect(nx, ny, NDB_RADIUS)
            if not in_rose:
                labels.protect_spoke(nx, ny, 0)
                for t in range(8, round(NDB_NORTH_ARROW) + 1, 3):
                    labels.protect(nx, ny + t, 1.3)
        if vor:
            vor_symbol(
                c, vx, vy, BLACK, 3.3, dme=site.get("dme_available", False), dot=False
            )
            labels.protect(vx, vy, 4.2)
        labels.protect(x, y, 6)
        if vor or ndb:
            # The plate's leader and rose gap are measured from its station.
            held = notes.pop(site["name"], {"rows": []})["rows"]
            labels.items.append(
                EnroutePlate(vx, vy, site, held)
                if vor
                else EnroutePlate(nx, ny, site, held)
            )
        # CUG pp. 63-64, IAC 1 Appendix 41: name over elevation, lighting
        # and longest runway.
        labels.items.append(
            Label(
                x,
                y,
                airport_rows(site, ifr_airport_ink(site)),
                priority=55,
                pad=0.8,
                gap=8,
                align_rows="center",
                leader_start=9,
            )
        )
    for held in notes.values():
        labels.items.append(
            Label(
                *held["point"],
                [(s, FIX_SIZE, ink, MEDIUM) for s, ink in held["rows"]],
                priority=87,
                pad=1,
                gap=7,
                required=True,
            )
        )


def class_g_area(bounds, low, high):
    """Uncontrolled airspace: the sheet outside every Class E area."""
    controlled = unary_union([shape for shape in (low, high) if not shape.is_empty])
    return box(*bounds).difference(controlled)


def class_g_screen(c, mp, shape):
    """CUG p. 67: Class G is screened brown, Class E is open (white). The
    screen multiplies with the terrain below it, as a printed tint would."""
    if shape.is_empty:
        return
    c.saveState()
    c.setBlendMode("Multiply")
    fill(c, CLASS_G_SCREEN)
    c.drawPath(poly_path(c, mp, shape), fill=1, stroke=0, fillMode=0)
    c.restoreState()


OROCA_MARGIN_NM = 4
OROCA_CLEARANCE_FT = 2000  # Mountainous area (CUG p. 71).
OROCA_ALLOWANCE_FT = 300  # The airway design's vegetation and structure allowance.
OROCA_SIZE = 18


def oroca_value(terrain_ft, obstruction_ft):
    """Highest terrain (plus the design allowance) or obstruction, plus the
    mountainous clearance, rounded up to 100 ft. None over open water."""
    tops = []
    if terrain_ft is not None and terrain_ft > 0:
        tops.append(terrain_ft + OROCA_ALLOWANCE_FT)
    if obstruction_ft is not None:
        tops.append(obstruction_ft)
    if not tops:
        return None
    return math.ceil((max(tops) + OROCA_CLEARANCE_FT) / 100) * 100


def oroca_figures(elevation, data, bounds, maxima=None, basemap=None):
    """One OROCA per lettered 10 NM cell, assessed 4 NM beyond the cell.

    A cell whose surroundings are not fully measured gets no figure.
    """
    m = OROCA_MARGIN_NM * NM
    cells = chart_quadrangles(bounds)
    found = maximum_elevation_figures(
        elevation,
        data["terrain"],
        [(a - m, b - m, cc + m, d + m) for a, b, cc, d in cells],
        obstruction_tops(data),
        maxima=maxima,
        basemap=basemap,
    )
    return [
        (cell, oroca_value(f["terrain_ft"], f["obstruction_ft"]))
        for cell, f in zip(cells, found, strict=True)
        if f["reliable"] and oroca_value(f["terrain_ft"], f["obstruction_ft"])
    ]


OBSTACLE_GRID_NM = 0.5
OBSTACLE_UNMEASURED = 255


def obstacle_code(figure):
    """One byte per grid cell: the highest terrain (plus the design allowance)
    or built obstruction, in hundreds of feet rounded up. 0 is open water and
    255 marks land that could not be measured."""
    if not figure["reliable"]:
        return OBSTACLE_UNMEASURED
    tops = []
    if figure["terrain_ft"] is not None and figure["terrain_ft"] > 0:
        tops.append(figure["terrain_ft"] + OROCA_ALLOWANCE_FT)
    if figure["obstruction_ft"] is not None:
        tops.append(figure["obstruction_ft"])
    if not tops:
        return 0
    return min(OBSTACLE_UNMEASURED - 1, math.ceil(max(tops) / 100))


def obstacle_grid(elevation, data, bounds, maxima=None, basemap=None):
    """A fine grid of obstacle tops over the chart for route and terrain planning.

    Cells are OBSTACLE_GRID_NM squares from the south-west chart corner, listed
    row by row from the south. The atlas takes the highest cell within 4 NM of
    a direct leg and adds the 14 CFR 91.177(a)(2) mountainous clearance.
    """
    west, south, east, north = bounds
    step = OBSTACLE_GRID_NM * NM
    cols = math.ceil((east - west) / step - 1e-9)
    rows = math.ceil((north - south) / step - 1e-9)
    cells = [
        (
            west + c * step,
            south + r * step,
            min(east, west + (c + 1) * step),
            min(north, south + (r + 1) * step),
        )
        for r in range(rows)
        for c in range(cols)
    ]
    found = maximum_elevation_figures(
        elevation,
        data["terrain"],
        cells,
        obstruction_tops(data),
        maxima=maxima,
        basemap=basemap,
    )
    codes = bytes(obstacle_code(f) for f in found)
    return {
        "origin_m": [round(west, 2), round(south, 2)],
        "cell_m": round(step, 3),
        "cols": cols,
        "rows": rows,
        "unit_ft": 100,
        "unmeasured": OBSTACLE_UNMEASURED,
        "source": "terrain",
        "data": base64.b64encode(codes).decode("ascii"),
    }


def oroca_text(value):
    """Thousands large and hundreds as a superior figure: (12, 5) for 12,500."""
    return str(value // 1000), str(value % 1000 // 100)


def draw_orocas(c, mp, figures, legs, airports):
    """Large screened figures under everything else, kept off the routes and
    station symbols where the cell allows it."""
    avoid = [LineString([mp.point(*xy) for xy in leg["shape"].coords]) for leg in legs]
    for site in airports:
        for family in ("vor", "ndb"):
            if site.get(family):
                avoid.append(
                    Point(mp.point(*component_position(site, family))).buffer(
                        ROSE_RADIUS if family == "vor" else 9
                    )
                )
        avoid.append(Point(mp.point(site["x"], site["z"])).buffer(9))
    avoid = unary_union(avoid)
    small = OROCA_SIZE * 0.6
    for (a, b, cc, d), value in figures:
        big, sup = oroca_text(value)
        w = stringWidth(big, MEDIUM, OROCA_SIZE) + stringWidth(sup, MEDIUM, small) + 1
        h = OROCA_SIZE * CAP
        x0, y0 = mp.point(a, b)
        x1, y1 = mp.point(cc, d)
        best = None
        for fx in (0.5, 0.3, 0.7, 0.18, 0.82):
            for fy in (0.5, 0.3, 0.7, 0.18, 0.82):
                cx, cy = x0 + (x1 - x0) * fx, y0 + (y1 - y0) * fy
                rect = box(cx - w / 2, cy - h / 2, cx + w / 2, cy + h / 2 + 3)
                if not box(x0 + 2, y0 + 2, x1 - 2, y1 - 2).contains(rect):
                    continue
                score = rect.intersection(avoid).area
                if best is None or score < best[0]:
                    best = (score, cx, cy)
        if best is None:
            continue
        _, cx, cy = best
        left = cx - w / 2
        text(c, left, cy - h / 2, big, OROCA_SIZE, OROCA_INK, MEDIUM)
        text(
            c,
            left + stringWidth(big, MEDIUM, OROCA_SIZE) + 1,
            cy + h / 2 - small * CAP,
            sup,
            small,
            OROCA_INK,
            MEDIUM,
        )


LOOKOUT_BASE_TYPE = (6, INK, "Helvetica-Oblique")


def vfr_points(c, mp, data, elev, labels, features, maxima=None):
    """Landmarks and topography. Obstructions follow the airport artwork
    (draw_obstructions) so an airport symbol never hides one."""
    for item in data.get("landmarks", []):
        if item["kind"] in ("Fire tower", "Lighthouse"):
            x, y = mp.point(item["x"], item["z"])
            landmark_symbol(c, x, y, item["kind"])
            labels.protect(x, y, 2.4)
            if item["kind"] == "Fire tower":
                # CUG p. 36: a lookout tower carries the elevation of its base.
                base = float(
                    _sample(np.asarray(elev), data["terrain"], item["x"], item["z"])
                )
                if math.isfinite(base) and base > 0:
                    size, ink, font = LOOKOUT_BASE_TYPE
                    labels.items.append(
                        Label(
                            x,
                            y,
                            [(str(round(base * FT)), size, ink, font)],
                            priority=40,
                            gap=2.6,
                            pad=0.4,
                        )
                    )
    add_vfr_topography(c, mp, data, elev, features, labels, maxima)


def chart_quadrangles(bounds, step=10 * NM):
    """The sheet's lettered grid cells (10 NM squares), clipped to the frame.

    The sectional prints one Maximum Elevation Figure in each of them, as the
    FAA does in each 30-minute quadrangle (IAC 2 §3.9.8.7.1).
    """
    x0, z0, x1, z1 = bounds
    xs = sorted({x0, x1, *axis_lines(x0, x1, step)})
    zs = sorted({z0, z1, *axis_lines(z0, z1, step)})
    return [
        (a, b, c, d)
        for a, c in zip(xs, xs[1:])
        for b, d in zip(zs, zs[1:])
        if c - a > 1 and d - b > 1
    ]


def obstruction_tops(data):
    """(x, z, top ft MSL) for every built structure, charted or not."""
    return [
        (t["x"], t["z"], t["top_elevation_m"] * FT)
        for t in data.get("towers", [])
        if t.get("built_stock") and t.get("top_elevation_m") is not None
    ]


def render_chart(
    kind,
    data,
    elev,
    basemap,
    outfile,
    design,
    fiction,
    dpi,
    maxima=None,
    published=None,
):
    """``maxima`` is terrain.npz ``max_elevation`` (closed-cell native maxima).
    When given, sectional spot heights and MEFs use native summit values.
    ``published`` (a dict) receives the IFR sheet's OROCA figures for the atlas."""
    from bleakrock_charts.cartography.margins import margin

    bounds = chart_bounds(data, design)
    scale = 250000
    mp = Map(bounds, scale)
    width, height = mp.right + 23, mp.top + 32
    c = Canvas(str(outfile), pagesize=(width, height), pageCompression=1)
    title = "Bleakrock " + (
        "Sectional Aeronautical Chart"
        if kind == "vfr"
        else "Low Altitude Enroute Chart"
    )
    c.setTitle(title)
    c.setAuthor("Deadstick community chart generator")
    px = (round(mp.width * dpi / 72), round(mp.height * dpi / 72))
    base = make_base(
        elev,
        data["terrain"],
        bounds,
        px,
        kind,
        basemap=basemap,
        pixels_per_point=dpi / 72,
    )
    c.drawImage(ImageReader(base), mp.left, mp.bottom, mp.width, mp.height)
    legs, terminals, low, high = design
    if fiction and kind == "ifr":
        class_g_screen(c, mp, class_g_area(mp.bounds, low, high))
    grid(c, mp, kind)
    c.saveState()
    p = c.beginPath()
    p.rect(mp.left, mp.bottom, mp.width, mp.height)
    c.clipPath(p, stroke=0)
    labels = Labels(mp.frame, sectional=kind == "vfr")
    if kind == "vfr":
        river_paths(c, mp, data)
        if fiction:
            floor_band(c, mp, high, FLOOR_1200_TINT, low)
            floor_band(c, mp, low, FLOOR_700_TINT)
            surface = unary_union([t["surface_shape"] for t in terminals])
            c.saveState()
            stroke(c, SURFACE_LINE, SURFACE_WIDTH)
            c.setDash(*SURFACE_DASH)
            c.drawPath(poly_path(c, mp, surface), fill=0, stroke=1)
            c.restoreState()
            for t in terminals:
                reserve_line(labels, mp, t["surface_shape"].exterior.coords, 1.15)
    for site in data["airports"]:
        if site.get("vor"):
            x, y = mp.point(*component_position(site, "vor"))
            labels.protect_rose(
                x,
                y,
                SECTIONAL_ROSE_RADIUS if kind == "vfr" else ROSE_RADIUS,
                interior=kind == "ifr",
            )
    if fiction and kind == "vfr":
        for site in data["airports"]:
            if site.get("runways"):
                labels.protect(*mp.point(site["x"], site["z"]), 7)
        draw_victor_airways(c, mp, legs, labels)
    station_notes = {}
    if kind == "ifr" and maxima is not None:
        # Display-grid terrain can miss a summit: chart OROCAs only from the
        # native closed-cell maxima.
        figures = oroca_figures(elev, data, mp.bounds, maxima, basemap)
        if published is not None:
            published["oroca"] = [
                {"bounds_m": [round(v, 2) for v in cell], "ft": value}
                for cell, value in figures
            ]
            published["obstacle_grid"] = obstacle_grid(
                elev, data, mp.bounds, maxima, basemap
            )
        c.saveState()
        draw_orocas(
            c,
            mp,
            figures,
            legs if fiction else [],
            data["airports"],
        )
        c.restoreState()
    if fiction and kind == "ifr":
        for site in data["airports"]:
            if site["kind"] != "Isolated":
                labels.protect(*mp.point(site["x"], site["z"]), 6)
        station_notes = planning_routes(c, mp, legs, labels)
        for leg in legs:
            reserve_line(labels, mp, leg["shape"].coords)
    features = names_for_chart(data, elev, basemap) if kind == "vfr" else []
    if not fiction:
        features = [x for x in features if x["source"] != "fictional"]
    if kind == "vfr":
        vfr_points(c, mp, data, elev, labels, features, maxima)
        points = data.get("checkpoints", [])
        flagged = {p["ident"]: p for p in points if p["kind"] == "Airport"}
        footprint_clip = draw_vfr_facilities(
            c, mp, data["airports"], labels, base, flagged
        )
        # After the airports and their tint restoration: IAC 2 §3.9.1.
        draw_obstructions(c, mp, data.get("towers", []), labels)
        if fiction:
            draw_class_g_notes(c, mp, low, high, labels)
        c.saveState()
        c.clipPath(footprint_clip, stroke=0, fillMode=0)
        if points:
            from bleakrock_charts.cartography.checkpoints import checkpoints

            checkpoints(c, mp, points, labels)
    else:
        ifr_facilities(c, mp, data["airports"], labels, station_notes)
    labels.place(c)
    if kind == "vfr":
        mefs = maximum_elevation_figures(
            elev,
            data["terrain"],
            chart_quadrangles(mp.bounds),
            obstruction_tops(data),
            maxima=maxima,
            basemap=basemap,
        )
        draw_maximum_elevation_figures(c, mp, mefs, labels)
        draw_contour_values(c, mp, elev, data["terrain"], labels)
        c.restoreState()
    c.restoreState()
    stroke(c, "#5c6770", 0.9)
    c.rect(mp.left, mp.bottom, mp.width, mp.height, stroke=1, fill=0)
    high_spot = (
        highest_measured(elev, data["terrain"], mp.bounds) if kind == "vfr" else None
    )
    margin(c, mp, data, kind, fiction, features, scale, high_spot)
    text(c, mp.left, mp.top + 17, title.upper(), 8, INK, "Helvetica-Bold")
    text(
        c,
        mp.right,
        mp.top + 17,
        "BLEAKROCK ISLAND     /     " + ("VFR" if kind == "vfr" else "IFR LOW"),
        8,
        INK,
        "Helvetica-Bold",
        "right",
    )
    text(
        c,
        mp.left,
        8,
        "Grid distances in nautical miles",
        7.5,
        GRAY,
    )
    text(
        c,
        mp.right,
        8,
        "DEADSTICK   /   SIMULATION ONLY",
        7.5,
        GRAY,
        "Helvetica-Bold",
        "right",
    )
    c.showPage()
    c.save()
    return features
