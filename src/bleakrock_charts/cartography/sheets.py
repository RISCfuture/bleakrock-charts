"""Render a scale-true island chart. Map geometry is in metres and PDF layout in points."""

import math

from reportlab.lib.utils import ImageReader
from reportlab.pdfbase.pdfmetrics import stringWidth
from reportlab.pdfgen.canvas import Canvas
from shapely.geometry import LineString, box
from shapely.ops import unary_union

from bleakrock_charts.cartography.aviation_symbols import (
    SECTIONAL_ROSE_RADIUS,
    draw_vfr_facilities,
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
    COURSE_SIZE,
    FIX_SIZE,
    LF_BAND,
    LF_WIDTH,
    MEDIUM,
    ROSE_RADIUS,
    VICTOR_WIDTH,
    EnroutePlate,
    arrowhead,
    centered,
    course_text,
    makeup_arrow,
    readable_angle,
)
from bleakrock_charts.cartography.names import names_for_chart
from bleakrock_charts.cartography.sectional_airways import draw_victor_airways
from bleakrock_charts.cartography.terrain import highest_measured, make_base
from bleakrock_charts.cartography.topographic_labels import (
    add_vfr_topography,
    draw_contour_values,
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
    # FAA-style vignette: crisp high-floor edge, color fading inward to the lower floor.
    for i in range(9):
        outer = shape if i == 0 else shape.buffer(-i * 0.95 / mp.scale)
        inner = shape.buffer(-(i + 1) * 0.95 / mp.scale)
        ring = outer.difference(inner)
        if mask is not None:
            ring = ring.difference(mask)
        if ring.is_empty:
            continue
        c.saveState()
        fill(c, color)
        c.setFillAlpha(0.51 * (1 - i / 9) ** 1.15)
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
        if len({(leg["mea_ft"], leg["moca_ft"]) for leg in group}) > 1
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
                    INK,
                    1.08,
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
    fix_notes = {}
    unassessed_turns = set()
    facilities = {s["name"]: s for leg in legs for s in (leg["a"], leg["b"])}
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

        for prefix, moves in (("MCA", leg["mca_evaluations"]), ("MTA", leg["turns"])):
            for move in moves:
                anchor = tuple(a if move["at"] == leg["a"]["name"] else b)
                if move["status"].startswith("NE"):
                    unassessed_turns.add(anchor)
                altitude = move[prefix.lower() + "_ft"]
                if altitude is None:
                    continue
                prev = facilities[move["from"]]["ident"]
                dest = facilities[move["to"]]["ident"]
                direction = f"TO {dest}" if move["at"] in fixes else f"{prev} TO {dest}"
                note = f"{prefix} {altitude}  {direction} ({name})"
                row = (note, FIX_SIZE, ink, MEDIUM)
                if row not in fix_notes.setdefault(anchor, []):
                    fix_notes[anchor].append(row)
    for fix in fixes.values():
        x, y = mp.point(fix["x"], fix["z"])
        p = c.beginPath()
        p.moveTo(x, y + 3.4)
        p.lineTo(x + 3.6, y - 2.8)
        p.lineTo(x - 3.6, y - 2.8)
        p.close()
        stroke(c, INK, 0.85)
        fill(c, WHITE)
        c.drawPath(p, stroke=1, fill=1)
    named_points = {(f["x"], f["z"]): f["name"] for f in fixes.values()}
    for point in sorted(set(fix_notes) | unassessed_turns | set(named_points)):
        rows = fix_notes.get(point, []).copy()
        x, y = mp.point(*point)
        if rows:
            # Move the flag around the fix if its usual position covers a bearing.
            options = []
            for rank, deg in enumerate((0, -30, 30, 60, -60, 90, -90, 150)):
                theta = math.radians(deg)
                u, v = math.cos(theta), math.sin(theta)
                bounds = _label_bounds(
                    x + 4 * u - 13 * v, y + 4 * v + 13 * u, u, v, 8.8, -3.8, 3.8
                )
                options.append(
                    (
                        _overlap(bounds, labels.used)
                        + 3 * _track_overlap(bounds, tracks),
                        rank,
                        deg,
                        bounds,
                    )
                )
            _, _, deg, bounds = min(options)
            labels.used.append(bounds)
            c.saveState()
            c.translate(x, y)
            c.rotate(deg)
            ink = rows[0][2]
            line(c, 0, 3, 0, 16, ink, 0.7)
            fill(c, WHITE)
            c.rect(0, 10, 8, 6, fill=1, stroke=1)
            line(c, 1.7, 11, 6.3, 15, ink, 0.65)
            line(c, 1.7, 15, 6.3, 11, ink, 0.65)
            c.restoreState()
        # MCA/MTA notes and transfer restrictions must reach the sheet.
        restricted = bool(rows) or point in unassessed_turns
        if point in unassessed_turns:
            rows.append(("RESTRICTED TRANSFERS", FIX_SIZE, GRAY, MEDIUM))
        if point in named_points:
            rows.insert(0, (named_points[point], FIX_SIZE, BLACK, MEDIUM))
            labels.items.append(
                Label(
                    x,
                    y,
                    rows,
                    priority=100,
                    pad=1,
                    gap=6,
                    align_rows="center",
                    leader=False,
                    required=restricted,
                )
            )
        else:
            labels.items.append(
                Label(x, y, rows, priority=87, pad=1, gap=7, required=restricted)
            )


def longest_runway(site):
    return max(site["runways"], key=lambda rw: rw["length_m"], default=None)


def component_position(site, family):
    """World position of a site's VOR or NDB component, else the airport."""
    x, z = site.get(family + "_x"), site.get(family + "_z")
    if x is None or z is None:
        return site["x"], site["z"]
    return x, z


def ifr_facilities(c, mp, airports, labels):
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
        airport_symbol(c, x, y, site, "ifr")
        if ndb:
            ndb_symbol(c, nx, ny, BROWN, 6.3)
            labels.protect(nx, ny, 6.3)
        if vor:
            vor_symbol(c, vx, vy, BLACK, 3.3, dme=site.get("dme_available", False))
            labels.protect(vx, vy, 4.2)
        labels.protect(x, y, 6)
        if vor or ndb:
            # The plate's leader and rose gap are measured from its station.
            labels.items.append(
                EnroutePlate(vx, vy, site) if vor else EnroutePlate(nx, ny, site)
            )
        elev = round(site["elevation_m"] * FT)
        rw = longest_runway(site)
        detail = str(elev)
        if rw:
            detail += f"   {int((rw['length_m'] * FT + 30) // 100)}"
        ink = ifr_airport_ink(site)
        airport_rows = [(detail, FIX_SIZE, ink, MEDIUM)]
        if not (vor or ndb):
            airport_rows.insert(0, (site["name"], FIX_SIZE, ink, MEDIUM))
        labels.items.append(Label(x, y, airport_rows, priority=55, pad=0.8, gap=8))


def vfr_points(c, mp, data, elev, labels, features):
    for item in data.get("landmarks", []):
        if item["kind"] in ("Fire tower", "Lighthouse"):
            x, y = mp.point(item["x"], item["z"])
            landmark_symbol(c, x, y, item["kind"])
            labels.protect(x, y, 2)
    for ob in data.get("towers", []):
        if not ob.get("built_stock") or ob.get("height_above_base_m", 0) * FT <= 200:
            continue
        x, y = mp.point(ob["x"], ob["z"])
        p = c.beginPath()
        p.moveTo(x - 2, y)
        p.lineTo(x, y + 4.1)
        p.lineTo(x + 2, y)
        stroke(c, "#18618a", 0.7)
        c.drawPath(p)
        c.line(x - 2.5, y, x + 2.5, y)
        labels.protect(x, y, 3)
        labels.items.append(
            Label(
                x,
                y,
                [
                    (
                        str(math.ceil(ob["top_elevation_m"] * FT)),
                        6.7,
                        "#18618a",
                        "Helvetica-Oblique",
                    ),
                    (
                        f"({math.ceil(ob['height_above_base_m'] * FT)})",
                        6.3,
                        "#18618a",
                        "Helvetica-Oblique",
                    ),
                ],
                priority=58,
                gap=3,
                pad=0.4,
            )
        )
    add_vfr_topography(c, mp, data, elev, features, labels)


def render_chart(kind, data, elev, basemap, outfile, design, fiction, dpi):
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
    base = make_base(elev, data["terrain"], bounds, px, kind, basemap=basemap)
    c.drawImage(ImageReader(base), mp.left, mp.bottom, mp.width, mp.height)
    legs, terminals, low, high = design
    grid(c, mp, kind)
    c.saveState()
    p = c.beginPath()
    p.rect(mp.left, mp.bottom, mp.width, mp.height)
    c.clipPath(p, stroke=0)
    labels = Labels(mp.frame, sectional=kind == "vfr")
    if kind == "vfr":
        river_paths(c, mp, data)
        if fiction:
            floor_band(c, mp, high, "#467ca9", low)
            floor_band(c, mp, low, "#bb4c90")
            surface = unary_union([t["surface_shape"] for t in terminals])
            c.saveState()
            stroke(c, "#ac316e", 1.25)
            c.setDash(5.2, 3.2)
            c.drawPath(poly_path(c, mp, surface), fill=0, stroke=1)
            c.restoreState()
            for t in terminals:
                reserve_line(labels, mp, t["surface_shape"].exterior.coords, 1.15)
    for site in data["airports"]:
        if site.get("vor"):
            x, y = mp.point(*component_position(site, "vor"))
            labels.protect_rose(
                x, y, SECTIONAL_ROSE_RADIUS if kind == "vfr" else ROSE_RADIUS
            )
    if fiction and kind == "vfr":
        for site in data["airports"]:
            if site.get("runways"):
                labels.protect(*mp.point(site["x"], site["z"]), 7)
        draw_victor_airways(c, mp, legs, labels)
    if fiction and kind == "ifr":
        for site in data["airports"]:
            if site["kind"] != "Isolated":
                labels.protect(*mp.point(site["x"], site["z"]), 6)
        planning_routes(c, mp, legs, labels)
        for leg in legs:
            reserve_line(labels, mp, leg["shape"].coords)
    features = names_for_chart(data, elev, basemap) if kind == "vfr" else []
    if not fiction:
        features = [x for x in features if x["source"] != "fictional"]
    if kind == "vfr":
        vfr_points(c, mp, data, elev, labels, features)
        footprint_clip = draw_vfr_facilities(c, mp, data["airports"], labels, base)
        c.saveState()
        c.clipPath(footprint_clip, stroke=0, fillMode=0)
    else:
        ifr_facilities(c, mp, data["airports"], labels)
    labels.place(c)
    if kind == "vfr":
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
