"""Vector airport plan in PDF points from terminal_ground.extract_ground output.

Plan conventions reference Jeppesen's public Introduction to Jeppesen Navigation
Charts, Airport Chart Legend (PDF pp. 71–75) and Lion International (p. 124). Graphics and labeling are drawn here.
"""

import math

from reportlab.lib.utils import simpleSplit
from reportlab.pdfbase.pdfmetrics import stringWidth
from shapely import union_all
from shapely.affinity import translate
from shapely.geometry import LineString, Point, Polygon, box

from bleakrock_charts.data.catalog import airport_remarks
from bleakrock_charts.terminal.plates.type import BOLD, REGULAR, feet


def _path(c, xy, shell, holes=()):
    p = c.beginPath()
    for ring in (shell, *holes):
        if len(ring) < 3:
            continue
        p.moveTo(*xy(*ring[0]))
        for point in ring[1:]:
            p.lineTo(*xy(*point))
        p.close()
    return p


class _LabelLayout:
    """Place annotation footprints and route their leaders in page coordinates."""

    def __init__(self, rect):
        self.frame = box(*rect)
        self.fixed = []
        self.anchors = []
        self.labels = []
        self.leaders = []

    def protect_point(self, xy, radius):
        point = Point(xy)
        self.anchors.append(point)
        self.fixed.append(point.buffer(radius))

    def free(self, geom):
        return (
            self.frame.covers(geom)
            and all(geom.distance(g) > 0.75 for g in self.fixed)
            and all(geom.distance(g) > 1.1 for g in self.labels)
            and all(geom.distance(g) > 0.65 for g in self.leaders)
        )

    def place(self, anchor, width, height, offsets, leader=True):
        ax, ay = anchor
        source = Point(ax, ay)
        # A source can legitimately be located on the runway or inside its
        # own point symbol. A straight segment leaving a convex footprint
        # crosses its boundary once and cannot re-enter.
        avoid = [g for g in self.fixed if g.distance(source) > 0.8]
        # Symbols that overlap at print scale still have distinct centers.
        # Keep every other route clear of their centers, including near the source.
        avoid.extend(p.buffer(0.35) for p in self.anchors if source.distance(p) > 0.1)
        left, bottom, right, top = self.frame.bounds
        seen = set()

        def candidates():
            yield from offsets
            # Extend the search in every direction when nearby objects are dense.
            # The last choice is subject to exactly the same tests as the first.
            for distance in (12, 18, 26, 36, 50, 68, 88, 116):
                for i in range(32):
                    angle = math.tau * i / 32
                    dx, dy = math.cos(angle), math.sin(angle)
                    yield (width * 0.5 + distance) * dx, (height * 0.5 + distance) * dy

        hub = source.buffer(1.5)

        def clear(path):
            # Leaders from one anchor (a threshold's badge and elevation) may
            # meet at that anchor, but must part within 1.5 pt of it.
            tail = path.difference(hub)
            return (
                all(path.distance(g) > 0.45 for g in avoid)
                and all(path.distance(g) > 0.65 for g in self.labels)
                and all(
                    tail.is_empty or other.is_empty or tail.distance(other) > 0.55
                    for other in (g.difference(hub) for g in self.leaders)
                )
            )

        options = []
        for dx, dy in candidates():
            cx = min(right - width / 2, max(left + width / 2, ax + dx))
            cy = min(top - height / 2, max(bottom + height / 2, ay + dy))
            key = round(cx, 2), round(cy, 2)
            if key in seen:
                continue
            seen.add(key)
            x0, y0 = cx - width / 2, cy - height / 2
            x1, y1 = cx + width / 2, cy + height / 2
            q = box(x0, y0, x1, y1)
            if not self.free(q):
                continue
            if not leader:
                self.labels.append(q)
                return cx, cy, q.bounds, None
            ex, ey = min(x1, max(x0, ax)), min(y1, max(y0, ay))
            ports = [(ex, ey)]
            if ax < x0 or ax > x1:
                ports.extend((ex, y0 + height * k) for k in (0.5, 0.15, 0.85))
            if ay < y0 or ay > y1:
                ports.extend((x0 + width * k, ey) for k in (0.5, 0.15, 0.85))
            for port in ports:
                direct = LineString([anchor, port])
                if direct.length >= 1 and clear(direct):
                    self.labels.append(q)
                    self.leaders.append(direct)
                    return cx, cy, q.bounds, direct
            options.append((cx, cy, q, ports))
        # Allow one elbow for anchors enclosed by a close apron cluster. Both
        # segments must clear the same symbols, leaders and type as direct lines.
        exits = []
        for radius in (4, 8, 14, 22):
            for i in range(24):
                angle = i * math.tau / 24
                p = (ax + radius * math.cos(angle), ay + radius * math.sin(angle))
                first = LineString([anchor, p])
                if clear(first):
                    exits.append((p, radius, first))
        for cx, cy, q, ports in options:
            for port in ports:
                ranked = sorted(exits, key=lambda t: math.dist(t[0], port) + t[1])
                for bend, _, first in ranked:
                    second = LineString([bend, port])
                    if (
                        first.distance(q) <= 0.5
                        or second.intersection(q.buffer(-0.05)).length > 0
                    ):
                        continue
                    if not clear(second):
                        continue
                    route = LineString([anchor, bend, port])
                    self.labels.append(q)
                    self.leaders.append(route)
                    return cx, cy, q.bounds, route
        return None

    def place_shape(self, anchor, shapes, gap=1.2):
        """First free footprint polygon, with a direct leader when detached.

        Used for rotated runway-number badges. A footprint within `gap` of
        its anchor needs no leader.
        """
        source = Point(anchor)
        avoid = [g for g in self.fixed if g.distance(source) > 0.8]
        avoid.extend(p.buffer(0.35) for p in self.anchors if source.distance(p) > 0.1)
        for shape in shapes:
            if not self.free(shape):
                continue
            if shape.distance(source) <= gap:
                self.labels.append(shape)
                return shape, None
            port = shape.exterior.interpolate(shape.exterior.project(source))
            route = LineString([anchor, (port.x, port.y)])
            if (
                all(route.distance(g) > 0.45 for g in avoid)
                and all(route.distance(g) > 0.65 for g in self.labels)
                and all(route.distance(g) > 0.55 for g in self.leaders)
            ):
                self.labels.append(shape)
                self.leaders.append(route)
                return shape, route
        return None


def _leader(c, route):
    if route is not None:
        # All annotation lines, including runway-number leaders, use this pen.
        c.setStrokeGray(0.23)
        c.setLineWidth(0.55)
        p = c.beginPath()
        p.moveTo(*route.coords[0])
        for point in list(route.coords)[1:]:
            p.lineTo(*point)
        c.drawPath(p, stroke=1, fill=0)


def _pick_label(
    c, text, anchor, layout, candidates, font=REGULAR, size=6.4, leader=True
):
    w = stringWidth(text, font, size) + 3.8
    h = size + 2.3
    match = layout.place(anchor, w, h, candidates, leader)
    if match is None:
        return False
    cx, cy, r, route = match
    _leader(c, route)
    c.setFillGray(1)
    c.rect(r[0], r[1], w, h, fill=1, stroke=0)
    c.setFont(font, size)
    c.setFillGray(0.03)
    c.drawCentredString(cx, cy - size * 0.31, text)
    return True


def _permanent_labels(field, buildings, existing, min_separation):
    """Physical scene names identify building uses independently of service unlocks."""
    import shapely
    from shapely.ops import polylabel

    points = [(s["x"], s["z"]) for _, s in existing]

    def separation(s):
        return min(
            (math.hypot(s["x"] - x, s["z"] - z) for x, z in points), default=1000
        )

    def area(s):
        return shapely.Polygon(s["polygon"]).area

    chosen = []
    for label, select in (
        ("Terminal", lambda s: "terminal" in s["name"].lower()),
        ("Hangar", lambda s: s["kind"] == "hangar"),
        ("Office", lambda s: "office" in s["name"].lower()),
        ("Briefing hut", lambda s: "briefinghut" in s["name"].lower()),
    ):
        candidates = [s for s in buildings if select(s)]
        if not candidates:
            continue
        # Prefer substantial, spatially distinct examples over multiple labels
        # around the same building or over several small office props.
        candidate = max(
            candidates, key=lambda s: min(separation(s), 220) * math.sqrt(area(s))
        )
        if separation(candidate) < min_separation:
            continue
        x, z = candidate["x"], candidate["z"]
        if (
            label == "Hangar"
            and sum(math.hypot(s["x"] - x, s["z"] - z) < 65 for s in candidates) > 1
        ):
            label = "Hangars"
        chosen.append((label, candidate))
        points.append((x, z))
        if len(chosen) >= 3:
            break
    if not buildings or not field.get("surfaces"):
        return chosen
    # Identify broad movement surfaces near buildings independent of aircraft
    # starting positions. Mask the runways before testing clear width.
    surfaces = [shapely.Polygon(p["polygon"], p["holes"]) for p in field["surfaces"]]
    movement = shapely.union_all(surfaces)
    for runway in field["runways"]:
        coords = [(e["x"], e["z"]) for e in runway["ends"]]
        movement = movement.difference(
            shapely.LineString(coords).buffer(runway["width_m"] / 2 + 6, cap_style=2)
        )
    picks = []
    for poly in shapely.get_parts(movement):
        if poly.geom_type != "Polygon" or poly.area < 1000:
            continue
        p = polylabel(poly, tolerance=2.5)
        pt = {"x": p.x, "z": p.y}
        clearance = poly.boundary.distance(p)
        if (
            clearance >= 13
            and separation(pt) >= min_separation
            and any(math.hypot(b["x"] - p.x, b["z"] - p.y) < 155 for b in buildings)
        ):
            picks.append((clearance, pt))
    if picks:
        chosen.append(("Apron", max(picks, key=lambda item: item[0])[1]))
    return chosen


def badge_angle(course):
    """Rotation of a runway-number badge, following Jeppesen (legend p. 72).

    The number reads along the runway axis, as on the Jeppesen planview, and
    is turned so it is never upside down: an east-west runway (within 10° of
    it) reads from bottom to top, a north-south runway is upright.
    """
    angle = -float(course) % 180  # runway axis measured counterclockwise from up
    return angle - 180 if angle > 100 else angle


def _threshold_box(c, end, anchor, layout):
    rad = math.radians(end["course"])
    ux, uy = math.sin(rad), math.cos(rad)
    w, h = 19.5, 17
    angle = badge_angle(end["course"])
    t = math.radians(angle)
    # Badge axes on the page: along its lettering (bx) and up its lettering (by).
    bx, by = (math.cos(t), math.sin(t)), (-math.sin(t), math.cos(t))
    # Keep the sightline to the approach lights open outside a runway end.
    offsets = (
        ((18, 11), (18, -11), (23, 15), (23, -15), (25, 0))
        if end.get("approach_light_fixtures")
        else ((h / 2 + 1, 0), (h / 2 + 3, 0), (17, 0), (18, 8), (18, -8), (25, 15))
    )
    shapes = []
    for length, side in offsets:
        cx = anchor[0] - ux * length + uy * side
        cy = anchor[1] - uy * length - ux * side
        shapes.append(
            (
                (cx, cy),
                Polygon(
                    [
                        (
                            cx + bx[0] * i * w / 2 + by[0] * j * h / 2,
                            cy + bx[1] * i * w / 2 + by[1] * j * h / 2,
                        )
                        for i, j in ((-1, -1), (1, -1), (1, 1), (-1, 1))
                    ]
                ),
            )
        )
    match = layout.place_shape(anchor, [shape for _, shape in shapes], gap=3.5)
    if match is not None:
        shape, route = match
        cx, cy = next(center for center, s in shapes if s is shape)
    else:
        # Dense ramps: fall back to an upright badge anywhere nearby.
        angle = 0
        positions = [
            (-ux * length + uy * side, -uy * length - ux * side)
            for length, side in offsets
        ]
        found = layout.place(anchor, w, h, positions)
        if found is None:
            raise ValueError(f"Unable to place runway end {end['ident']}")
        cx, cy, _, route = found
    _leader(c, route)
    c.saveState()
    c.translate(cx, cy)
    c.rotate(angle)
    c.setStrokeGray(0.10)
    c.setFillGray(1)
    c.setLineWidth(0.65)
    c.roundRect(-w / 2, -h / 2, w, h, 5, stroke=1, fill=1)
    c.setFillGray(0.01)
    c.setFont(BOLD, 8.3)
    c.drawCentredString(0, 0.2, end["ident"])
    c.setFont(REGULAR, 5.7)
    c.drawCentredString(0, -6.2, f"{round(end['course']) % 360 or 360:03}°")
    c.restoreState()


BARRETTE_PT = 2.6  # smallest printed light bar, as Jeppesen exaggerates barrettes


def _approach_lights(c, xy, end, scale):
    """Draw the approach light configuration to scale (Jeppesen legend item 15).

    A centreline runs from the threshold to the farthest light. Lights at the
    same distance from the threshold form one bar, drawn across its measured
    lateral extent, or at least BARRETTE_PT wide, so a crossbar keeps its
    true width and a single barrette remains visible.
    """
    lamps = end.get("approach_light_fixtures") or []
    if not lamps:
        return None
    rad = math.radians(end["course"])
    ux, uy = math.sin(rad), math.cos(rad)  # landing direction
    px, py = math.cos(rad), -math.sin(rad)  # to the right of it
    tx, ty = xy(end["x"], end["z"])

    def along(lamp):
        return (lamp["x"] - end["x"]) * ux + (lamp["z"] - end["z"]) * uy

    def across(lamp):
        return (lamp["x"] - end["x"]) * px + (lamp["z"] - end["z"]) * py

    stations = []
    for lamp in sorted(lamps, key=along):
        if stations and abs(along(lamp) - along(stations[-1][-1])) < 6:
            stations[-1].append(lamp)
        else:
            stations.append([lamp])
    c.saveState()
    c.setStrokeGray(0.07)
    shapes = []
    far = min(along(lamp) for lamp in lamps)
    if far < 0:
        c.setLineWidth(0.45)
        start = (tx, ty)
        end_pt = (tx + ux * far * scale, ty + uy * far * scale)
        c.line(*start, *end_pt)
        shapes.append(LineString([start, end_pt]))
    c.setLineWidth(0.9)
    for group in stations:
        s = sum(map(along, group)) / len(group) * scale
        lo = min(map(across, group)) * scale
        hi = max(map(across, group)) * scale
        mid = (lo + hi) / 2
        half = max((hi - lo) / 2, BARRETTE_PT / 2)
        cx, cy = tx + ux * s + px * mid, ty + uy * s + py * mid
        bar = (
            (cx - px * half, cy - py * half),
            (cx + px * half, cy + py * half),
        )
        c.line(*bar[0], *bar[1])
        shapes.append(LineString(bar))
    c.restoreState()
    return union_all(shapes).convex_hull.buffer(0.45)


# Jeppesen man-made obstacle (legend item 27): an open Λ over a position dot.
OBSTACLE_SHAPE = ((-2.4, -0.4), (0, 5.6), (2.4, -0.4))
OBSTACLE = Polygon(OBSTACLE_SHAPE).buffer(0.9)


def _obstacle(c, sx, sy):
    c.saveState()
    c.setStrokeGray(0.05)
    c.setFillGray(0.05)
    c.setLineWidth(0.6)
    c.setLineJoin(0)
    p = c.beginPath()
    p.moveTo(sx + OBSTACLE_SHAPE[0][0], sy + OBSTACLE_SHAPE[0][1])
    for dx, dy in OBSTACLE_SHAPE[1:]:
        p.lineTo(sx + dx, sy + dy)
    c.drawPath(p, stroke=1, fill=0)
    c.circle(sx, sy + 0.6, 0.55, stroke=0, fill=1)
    c.restoreState()


def _grid_text(coord, positive, negative):
    """Edge grid value in km. The zero line needs no direction: 0 km."""
    if abs(coord) < 1e-6:
        return "0 km"
    return f"{positive if coord > 0 else negative} {abs(coord) / 1000:g} km"


def _edge_grid(c, rect, xy, center, scale):
    x, y, w, h = rect
    cx, cz = center
    px, pz = xy(cx, cz)
    span = max(w, h) / scale
    spacing = next(
        (k for k in (100, 200, 500, 1000, 2000, 5000, 10000) if k >= span / 5), 10000
    )
    c.setStrokeGray(0.38)
    c.setFillGray(0.25)
    c.setLineWidth(0.37)
    c.setFont(REGULAR, 5.2)
    for axis, minworld, maxworld in (
        ("x", cx + (x - px) / scale, cx + (x + w - px) / scale),
        ("z", cz + (y - pz) / scale, cz + (y + h - pz) / scale),
    ):
        for k in range(
            math.ceil(minworld / spacing), math.floor(maxworld / spacing) + 1
        ):
            coord = k * spacing
            if axis == "x":
                q, _ = xy(coord, cz)
                c.line(q, y + h, q, y + h - 2.8)
                c.line(q, y, q, y + 2.8)
                if x + 27 < q < x + w - 25:
                    c.drawCentredString(
                        q,
                        y + h - 7.5,
                        _grid_text(coord, "E", "W"),
                    )
            else:
                _, q = xy(cx, coord)
                c.line(x, q, x + 2.8, q)
                c.line(x + w, q, x + w - 2.8, q)
                if y + 18 < q < y + h - 17:
                    c.saveState()
                    c.translate(x + w - 4, q)
                    c.rotate(90)
                    c.drawCentredString(0, 0, _grid_text(coord, "N", "S"))
                    c.restoreState()


SCALE_STEPS = (50, 100, 200, 250, 500, 1000, 2000, 2500, 5000)


def scale_bar_values(longest_pt, scale_pt_per_m, metres_per_unit, min_gap_pt=17):
    """Round graduations for one scale bar: (step, count) in its own units.

    Chooses the largest total of 2-6 round steps, each at least `min_gap_pt`
    long so the graduation labels stay apart, that fits in `longest_pt`.
    """
    per_unit = scale_pt_per_m * metres_per_unit
    best = None
    for step in SCALE_STEPS:
        if step * per_unit < min_gap_pt:
            continue  # graduation labels would collide
        for count in (6, 5, 4, 3, 2):
            if step * count * per_unit <= longest_pt:
                total = step * count
                if best is None or total > best[0] * best[1]:
                    best = (step, count)
                break
    return best or (SCALE_STEPS[0], 1)


def _scale_bars(c, x0, y0, longest, scale):
    """Separate graduated Feet and Meters bars sharing a zero (legend item 29)."""
    c.saveState()
    label_w = stringWidth("Meters", REGULAR, 5.4) + 3
    zero = x0 + label_w
    extent = []
    for row, (name, unit) in enumerate((("Meters", 1.0), ("Feet", 0.3048))):
        step, count = scale_bar_values(longest - label_w, scale, unit)
        base = y0 + row * 11
        length = step * count * unit * scale
        c.setFillGray(1)
        c.rect(x0 - 3, base - 2.5, label_w + length + 16, 11, fill=1, stroke=0)
        c.setFillGray(0)
        c.setStrokeGray(0)
        c.setLineWidth(0.55)
        c.line(zero, base, zero + length, base)
        c.setFont(REGULAR, 5.4)
        c.drawString(x0, base - 0.5, name)
        c.setFont(REGULAR, 4.9)
        for i in range(count + 1):
            tick = zero + i * step * unit * scale
            c.line(tick, base, tick, base + 2.4)
            c.drawCentredString(tick, base + 3.4, f"{i * step:g}")
        extent.append(zero + length + 8)
    c.restoreState()
    return box(x0 - 4, y0 - 3, max(extent), y0 + 20)


def _boxed_remarks(c, name, layout):
    """Fit the airport note in free plan space after all symbols and leaders."""
    remarks = airport_remarks(name)
    if not remarks:
        return
    heading = "CAUTION" if name == "Beggs" else "AIRPORT REMARKS"
    left, bottom, right, top = layout.frame.bounds
    for limit in (123, 100, 82):
        lines = [line for r in remarks for line in simpleSplit(r, REGULAR, 7, limit)]
        width = 12 + max(
            stringWidth(heading, BOLD, 7),
            *(stringWidth(line, REGULAR, 7) for line in lines),
        )
        height = 17 + 9 * len(lines)
        for x in (right - width - 5, left + 6):
            for y in (bottom + 6, top - height - 5, (top + bottom - height) / 2):
                rect = box(x, y, x + width, y + height)
                if not layout.free(rect.buffer(2)):
                    continue
                c.saveState()
                c.setLineWidth(0.65)
                c.setStrokeGray(0)
                c.setFillGray(0)
                c.rect(x, y, width, height)
                c.setFont(BOLD, 7)
                c.drawString(x + 6, y + height - 10, heading)
                c.setFont(REGULAR, 7)
                for i, line in enumerate(lines):
                    c.drawString(x + 6, y + height - 20 - i * 9, line)
                c.restoreState()
                return
    raise ValueError(f"No clear space for airport remarks at {name}")


def draw_ground(c, rect, airport, ground):
    """Draw the airport plan north-up and to scale inside a bottom-left (x,y,w,h) rectangle."""
    name = airport["name"] if isinstance(airport, dict) else str(airport)
    field = ground.get("airports", ground).get(name, ground)
    runways = field["runways"]
    ends = field["ends"]
    x, y, w, h = rect
    if not runways or w <= 0 or h <= 0:
        return
    c.saveState()
    frame = c.beginPath()
    frame.rect(x, y, w, h)
    c.clipPath(frame, stroke=0)
    c.setFillGray(1)
    c.rect(x, y, w, h, fill=1, stroke=0)
    allpoints = [(e["x"], e["z"]) for e in ends]
    surfaces = field.get("surfaces", [])
    for s in surfaces:
        allpoints.extend(s["polygon"])
    real_bounds = (
        min(p[0] for p in allpoints),
        min(p[1] for p in allpoints),
        max(p[0] for p in allpoints),
        max(p[1] for p in allpoints),
    )
    buildings = [
        s
        for s in field.get("structures", [])
        if s["built_stock"] and s["kind"] not in ("tree", "rock", "light", "windsock")
    ]
    # Limit the plan to the airfield; an associated remote tower may be many miles away.
    nearby = [
        s
        for s in buildings
        if real_bounds[0] - 240 < s["x"] < real_bounds[2] + 240
        and real_bounds[1] - 240 < s["z"] < real_bounds[3] + 240
    ]
    for s in nearby:
        allpoints.extend(s["polygon"])
    west, south = map(min, zip(*allpoints))
    east, north = map(max, zip(*allpoints))
    pad = min(38, w * 0.11, h * 0.145)
    scale = min(
        (w - 2 * pad) / max(east - west, 1), (h - 2 * pad - 16) / max(north - south, 1)
    )
    cx = (west + east) / 2
    cz = (south + north) / 2

    def xy(wx, wz):
        return (x + w / 2 + (wx - cx) * scale, y + h / 2 + 5 + (wz - cz) * scale)

    _edge_grid(c, rect, xy, (cx, cz), scale)
    plan_shapes = []
    for s in surfaces:
        plan_shapes.append(Polygon([xy(*p) for p in s["polygon"]]))
        c.setFillGray(0.82)
        c.setStrokeGray(0.45)
        c.setLineWidth(0.38)
        c.drawPath(_path(c, xy, s["polygon"], s["holes"]), fill=1, stroke=1, fillMode=0)
    for s in nearby:
        plan_shapes.append(Polygon([xy(*p) for p in s["polygon"]]))
        c.setFillGray(0.19 if s["kind"] == "hangar" else 0.39)
        c.setStrokeGray(0.20)
        c.setLineWidth(0.35)
        c.drawPath(_path(c, xy, s["polygon"]), fill=1, stroke=1)
    for obj in field.get("structures", []):
        if obj["kind"] != "windsock" or not obj["built_stock"]:
            continue
        sx, sy = xy(obj["x"], obj["z"])
        plan_shapes.append(box(sx - 1, sy - 3, sx + 5, sy + 3))
        # The wind-cone symbol marks the installation; its direction is live in the simulator.
        c.setStrokeGray(0.1)
        c.setFillGray(1)
        c.setLineWidth(0.48)
        c.line(sx, sy - 2.5, sx, sy + 2)
        cone = c.beginPath()
        cone.moveTo(sx, sy + 2.7)
        cone.lineTo(sx + 4.5, sy + 1.0)
        cone.lineTo(sx, sy + 0.3)
        cone.close()
        c.drawPath(cone, stroke=1, fill=1)
    layout = _LabelLayout((x + 3, y + 4, x + w - 9, y + h - 10))
    for r in runways:
        e1, e2 = r["ends"]
        ax, ay = xy(e1["x"], e1["z"])
        bx, by = xy(e2["x"], e2["z"])
        dx, dy = (bx - ax), (by - ay)
        d = math.hypot(dx, dy)
        if d < 0.01:
            continue
        ux, uy = dx / d, dy / d
        half = max(0.6, r["width_m"] * scale / 2)
        crossx, crossy = -uy * half, ux * half
        p = c.beginPath()
        p.moveTo(ax + crossx, ay + crossy)
        p.lineTo(bx + crossx, by + crossy)
        p.lineTo(bx - crossx, by - crossy)
        p.lineTo(ax - crossx, ay - crossy)
        p.close()
        c.setFillGray(0.14 if r["surface"] == "Paved" else 0.48)
        c.drawPath(p, fill=1, stroke=0)
        if half > 1.05 and d > 40:
            c.saveState()
            c.setLineWidth(0.45)
            c.setStrokeGray(1)
            c.setDash(3, 3)
            c.line(ax + ux * 2, ay + uy * 2, bx - ux * 2, by - uy * 2)
            c.restoreState()
    layout.fixed.extend(
        g for e in ends if (g := _approach_lights(c, xy, e, scale)) is not None
    )
    # The orientation compass and scale are inside the clipped plan frame.
    c.setFillGray(0)
    c.setStrokeGray(0)
    nx, ny = x + 15, y + h - 31
    c.setLineWidth(0.8)
    c.line(nx, ny - 4, nx, ny + 9)
    p = c.beginPath()
    p.moveTo(nx, ny + 14)
    p.lineTo(nx - 3, ny + 5)
    p.lineTo(nx, ny + 7)
    p.lineTo(nx + 3, ny + 5)
    p.close()
    c.drawPath(p, fill=1, stroke=0)
    c.setFont(BOLD, 7)
    c.drawCentredString(nx, ny + 16, "N")
    layout.fixed.append(box(x + 4, ny - 7, nx + 7, y + h - 3))
    layout.fixed.append(_scale_bars(c, x + 9, y + 6, min(110, w * 0.32), scale))
    if isinstance(airport, dict) and "x" in airport:
        layout.protect_point(xy(airport["x"], airport["z"]), 3.3)
    labels = []
    for f in field.get("facilities", []):
        if f["enabled_stock"] and f.get("points"):
            labels.append((f["kind"], f["points"][0]))
    labels.extend(
        _permanent_labels(field, nearby, labels, min(95, max(18, 5.5 / scale)))
    )
    for _, p in labels:
        layout.protect_point(xy(p["x"], p["z"]), 1.5)
    for e in ends:
        layout.protect_point(xy(e["x"], e["z"]), 0.5)
    for obj in nearby:
        if (
            obj["kind"] in ("tower", "mast")
            and obj["top_ft"] >= min(e["elevation_ft"] for e in ends) + 50
        ):
            ox, oy = xy(obj["x"], obj["z"])
            layout.protect_point((ox, oy), 1.5)
            # Labels and leaders keep clear of the whole symbol, not only its base.
            layout.fixed.append(translate(OBSTACLE, ox, oy))
    for r in runways:
        axis = LineString([xy(e["x"], e["z"]) for e in r["ends"]])
        layout.fixed.append(
            axis.buffer(max(0.60, r["width_m"] * scale / 2), cap_style=2)
        )
    along_labels = []
    for r in runways:
        a, b = r["ends"]
        p, q = xy(a["x"], a["z"]), xy(b["x"], b["z"])
        dx, dy = q[0] - p[0], q[1] - p[1]
        d = math.hypot(dx, dy)
        ux, uy = dx / d, dy / d
        angle = math.degrees(math.atan2(dy, dx))
        if angle > 90:
            angle -= 180
        if angle <= -90:
            angle += 180
        label = f"{feet(r['length_m'] / 0.3048)} × {feet(r['width_m'] / 0.3048)}"
        offsets = (7, -7, 11, -11, 15, -15)
        fractions = (0.4, 0.6, 0.28, 0.72, 0.2, 0.8, 0.5)
        for fraction, offset in ((f, o) for o in offsets for f in fractions):
            lx = p[0] + dx * fraction + uy * offset
            ly = p[1] + dy * fraction - ux * offset
            tw = stringWidth(label, BOLD, 6.5) + 1.5
            footprint = Polygon(
                [
                    (lx + ux * a + uy * b, ly + uy * a - ux * b)
                    for a, b in ((-tw / 2, -4), (tw / 2, -4), (tw / 2, 4), (-tw / 2, 4))
                ]
            )
            if layout.free(footprint):
                break
        else:
            raise ValueError(
                f"Unable to place runway dimensions for {name} {r['pair']}"
            )
        c.saveState()
        c.translate(lx, ly)
        c.rotate(angle)
        c.setFillGray(1)
        c.rect(-tw / 2, -3.8, tw, 8.0, fill=1, stroke=0)
        c.setFont(BOLD, 6.5)
        c.setFillGray(0)
        c.drawCentredString(0, -2.3, label)
        c.restoreState()
        layout.labels.append(footprint)
        for e in r["ends"]:
            qx, qy = xy(e["x"], e["z"])
            _threshold_box(c, e, (qx, qy), layout)
            # Beside its own threshold, a little way in along the runway, so
            # the leader is short and the label cannot be read against the
            # other end of a nearby runway (Jeppesen legend item 6).
            slope = math.radians(e["course"])
            inward = (math.sin(slope), math.cos(slope))
            lateral = (math.cos(slope), -math.sin(slope))
            spots = [
                (
                    lateral[0] * width + inward[0] * depth,
                    lateral[1] * width + inward[1] * depth,
                )
                for depth in (8, 14, 2, 22)
                for width in (14, -14, 20, -20, 28, -28, 38, -38)
            ]
            ee = e.get("pavement_threshold_ft")
            if ee is None:
                ee = e["elevation_ft"]
            along_labels.append(("Elev " + feet(ee), (qx, qy), spots))
    for msg, where, spots in along_labels:
        _pick_label(c, msg, where, layout, spots, size=5.8)
    obstructions = []
    for obj in nearby:
        if (
            obj["kind"] not in ("tower", "mast")
            or obj["top_ft"] < min(e["elevation_ft"] for e in ends) + 50
        ):
            continue
        sx, sy = xy(obj["x"], obj["z"])
        _obstacle(c, sx, sy)
        obstructions.append((feet(obj["top_ft"]), sx, sy))
    # Short leader labels refer to surveyed facilities and physical features.
    # A fresh-game chart omits facilities that require an upgrade.
    if isinstance(airport, dict) and "x" in airport:
        sx, sy = xy(airport["x"], airport["z"])
        c.setFillGray(1)
        c.setStrokeGray(0.12)
        c.setLineWidth(0.48)
        c.circle(sx, sy, 3.0, stroke=1, fill=1)
        for off in (-1.35, 1.35):
            c.line(sx - 2.3, sy + off, sx + 2.3, sy + off)
            c.line(sx + off, sy - 2.3, sx + off, sy + 2.3)
        radio = field.get("radios", [])
        families = [
            r["kind"]
            for r in radio
            if math.hypot(r["x"] - airport["x"], r["z"] - airport["z"]) < 5
        ]
        msg = "ARP" + (" / " + " / ".join(families) if families else "")
        _pick_label(
            c,
            msg,
            (sx, sy),
            layout,
            [
                (dx, dy)
                for dx in (-32, 33, -53, 54, -78, 79, -98, 98)
                for dy in (15, -16, -28, 29, 42, -43)
            ],
            size=6.1,
        )

    # On each side of the field, fan dense apron labels in geographic order.
    # Matching the order of the labels and their source points keeps short,
    # direct sightlines between adjacent hangars, ramps and services.
    groups = {}
    for text, p in labels:
        ax, ay = xy(p["x"], p["z"])
        side = 1 if ax >= x + w / 2 else -1
        groups.setdefault(side, []).append((text, ax, ay))
    for direction, group in groups.items():
        ordered = sorted(group, key=lambda t: (t[2], t[1]))
        centers = []
        for _, _, ay in ordered:
            centers.append(max(ay, centers[-1] + 13) if centers else ay)
        drift = sum(cy - entry[2] for cy, entry in zip(centers, ordered)) / len(centers)
        for (text, ax, ay), cy in zip(ordered, centers):
            c.setStrokeGray(0)
            c.setLineWidth(0.5)
            c.setFillGray(1)
            c.circle(ax, ay, 1.5, stroke=1, fill=1)
            shift = cy - drift - ay
            spots = [
                (direction * d, shift + dy)
                for dy in (0, -4, 4, -9, 9, -15, 15, -23, 23)
                for d in (36, 50, 68, 86)
            ]
            _pick_label(c, text, (ax, ay), layout, spots, size=6.3)
    for text, sx, sy in obstructions:
        _pick_label(
            c,
            text,
            (sx, sy),
            layout,
            [(11, 5), (-11, 5), (15, -5), (-15, -5), (22, 8), (-22, 8)],
            size=5.8,
        )
    layout.fixed.extend(plan_shapes)
    _boxed_remarks(c, name, layout)
    c.restoreState()
