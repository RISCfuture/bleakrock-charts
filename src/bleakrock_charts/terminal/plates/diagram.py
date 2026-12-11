"""Vector airport plan in PDF points from terminal_ground.extract_ground output.

Plan conventions reference Jeppesen's public Introduction to Jeppesen Navigation
Charts, Airport Chart Legend (PDF pp. 71–75) and Lion International (p. 124). Graphics and labeling are drawn here.
"""

import math

from reportlab.pdfbase.pdfmetrics import stringWidth
from shapely import union_all
from shapely.geometry import LineString, Point, Polygon, box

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

        def clear(path):
            return (
                all(path.distance(g) > 0.45 for g in avoid)
                and all(path.distance(g) > 0.65 for g in self.labels)
                and all(path.distance(g) > 0.55 for g in self.leaders)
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
    if not field.get("parking") or not field.get("surfaces"):
        return chosen
    # Place "Apron" only in a broad, connected modeled movement surface by
    # buildings/spawn. Mask the runways themselves before testing clear width.
    surfaces = [shapely.Polygon(p["polygon"], p["holes"]) for p in field["surfaces"]]
    spawn = field["parking"][0]
    anchor = shapely.Point(spawn["x"], spawn["z"])
    movement = shapely.union_all(surfaces).intersection(anchor.buffer(190))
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


def _threshold_box(c, end, anchor, layout):
    rad = math.radians(end["course"])
    ux, uy = math.sin(rad), math.cos(rad)
    # Keep the sightline to the approach lights open outside a runway end.
    offsets = (
        ((18, 11), (18, -11), (23, 15), (23, -15), (25, 0))
        if end.get("approach_light_fixtures")
        else ((17, 0), (18, 8), (18, -8), (25, 15), (25, -15))
    )
    positions = [
        (-ux * length + uy * side, -uy * length - ux * side) for length, side in offsets
    ]
    w, h = 19.5, 17
    match = layout.place(anchor, w, h, positions)
    if match is None:
        raise ValueError(f"Unable to place runway end {end['ident']}")
    cx, cy, r, route = match
    _leader(c, route)
    c.setStrokeGray(0.10)
    c.setFillGray(1)
    c.setLineWidth(0.65)
    c.roundRect(r[0], r[1], w, h, 5, stroke=1, fill=1)
    c.setFillGray(0.01)
    c.setFont(BOLD, 8.3)
    c.drawCentredString(cx, cy + 0.2, end["ident"])
    c.setFont(REGULAR, 5.7)
    c.drawCentredString(cx, cy - 6.2, f"{round(end['course']) % 360 or 360:03}°")


def _approach_lights(c, xy, end):
    """Plot each verified approach-light bar at its measured plan position."""
    rad = math.radians(end["course"])
    dx, dy = math.cos(rad) * 0.46, -math.sin(rad) * 0.46
    bars = []
    c.setStrokeGray(0.07)
    c.setLineWidth(0.43)
    for lamp in end.get("approach_light_fixtures", []):
        x, y = xy(lamp["x"], lamp["z"])
        c.line(x - dx, y - dy, x + dx, y + dy)
        bars.append(LineString([(x - dx, y - dy), (x + dx, y + dy)]))
    return union_all(bars).convex_hull.buffer(0.30) if bars else None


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
                        f"{'E' if coord >= 0 else 'W'} {abs(coord) / 1000:g} km",
                    )
            else:
                _, q = xy(cx, coord)
                c.line(x, q, x + 2.8, q)
                c.line(x + w, q, x + w - 2.8, q)
                if y + 18 < q < y + h - 17:
                    c.saveState()
                    c.translate(x + w - 4, q)
                    c.rotate(90)
                    c.drawCentredString(
                        0, 0, f"{'N' if coord >= 0 else 'S'} {abs(coord) / 1000:g} km"
                    )
                    c.restoreState()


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
    for p in field.get("parking", []):
        allpoints.append((p["x"], p["z"]))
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
    for s in surfaces:
        c.setFillGray(0.82)
        c.setStrokeGray(0.45)
        c.setLineWidth(0.38)
        c.drawPath(_path(c, xy, s["polygon"], s["holes"]), fill=1, stroke=1, fillMode=0)
    for s in nearby:
        c.setFillGray(0.19 if s["kind"] == "hangar" else 0.39)
        c.setStrokeGray(0.20)
        c.setLineWidth(0.35)
        c.drawPath(_path(c, xy, s["polygon"]), fill=1, stroke=1)
    for obj in field.get("structures", []):
        if obj["kind"] != "windsock" or not obj["built_stock"]:
            continue
        sx, sy = xy(obj["x"], obj["z"])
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
        g for e in ends if (g := _approach_lights(c, xy, e)) is not None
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
    desired = min(75, w * 0.27) / scale
    magnitude = 10 ** math.floor(math.log10(max(desired, 1)))
    metres = max(
        (magnitude * i for i in (1, 2, 5, 10) if magnitude * i <= desired),
        default=magnitude,
    )
    bar = metres * scale
    lx = x + 9
    ly = y + 8
    c.setFillGray(1)
    c.rect(lx - 3, ly - 4, bar + 9, 14, fill=1, stroke=0)
    c.setStrokeGray(0)
    c.setFillGray(0)
    c.setLineWidth(0.55)
    c.rect(lx, ly, bar / 2, 2, fill=1)
    c.rect(lx + bar / 2, ly, bar / 2, 2, fill=0)
    c.setFont(REGULAR, 6.1)
    c.drawString(lx, ly + 4.2, "0")
    c.drawString(
        lx + bar + 3, ly - 0.7, f"{metres:g} m / {round(metres / 0.3048):,} ft"
    )
    layout.fixed.append(box(lx - 4, ly - 4, lx + bar + 54, ly + 12))
    if isinstance(airport, dict) and "x" in airport:
        layout.protect_point(xy(airport["x"], airport["z"]), 3.3)
    labels = []
    for f in field.get("facilities", []):
        if f["enabled_stock"] and f.get("points"):
            labels.append(
                (
                    {
                        "Fuel": "Fuel",
                        "Hangar": "Player hangar",
                        "Maintenance": "Maintenance",
                        "Medical": "Medical",
                    }.get(f["kind"], f["kind"]),
                    f["points"][0],
                )
            )
    labels.extend(("Aircraft spawn", p) for p in field.get("parking", []))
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
            layout.protect_point(xy(obj["x"], obj["z"]), 2.5)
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
            slope = math.radians(e["course"])
            lateral = (math.cos(slope), -math.sin(slope))
            spots = [
                (lateral[0] * width + ux * 3, lateral[1] * width + uy * 3)
                for width in (25, -25, 36, -36, 48, -48)
            ]
            spots += [
                (dx, dy)
                for dx in (24, -24, 38, -38, 53, -53)
                for dy in (8, -8, 18, -18, 28, -28)
            ]
            ee = e.get("pavement_threshold_ft")
            if ee is None:
                ee = e["elevation_ft"]
            along_labels.append(("Elev " + feet(ee), (qx, qy), spots))
    for msg, where, spots in along_labels:
        _pick_label(c, msg, where, layout, spots, size=5.8, leader=False)
    obstructions = []
    for obj in nearby:
        if (
            obj["kind"] not in ("tower", "mast")
            or obj["top_ft"] < min(e["elevation_ft"] for e in ends) + 50
        ):
            continue
        sx, sy = xy(obj["x"], obj["z"])
        # The numbered triangle gives the installed structure's top elevation MSL.
        c.setStrokeGray(0.05)
        c.setFillGray(1)
        c.setLineWidth(0.50)
        symbol = c.beginPath()
        symbol.moveTo(sx, sy + 3)
        symbol.lineTo(sx - 2.6, sy - 1.8)
        symbol.lineTo(sx + 2.6, sy - 1.8)
        symbol.close()
        c.drawPath(symbol, stroke=1, fill=1)
        obstructions.append((feet(obj["top_ft"]), sx, sy))
    # Short leader labels refer to actual facility-component and spawn positions.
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
    c.restoreState()
