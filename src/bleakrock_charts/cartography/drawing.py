"""PDF primitives, chart symbols and collision-aware label placement (points)."""

import math
import warnings
from dataclasses import dataclass

from reportlab.lib.colors import HexColor
from reportlab.pdfbase.pdfmetrics import stringWidth

INK = "#252421"
BLUE = "#076390"
MAGENTA = "#86395e"
BROWN = "#83603d"
IAP_GREEN = "#236e37"
WATER = "#3986a7"
GRAY = "#595d59"
WHITE = "#ffffff"


def stroke(c, color, width=0.7):
    c.setStrokeColor(HexColor(color))
    c.setLineWidth(width)


def fill(c, color):
    c.setFillColor(HexColor(color))


def line(c, x1, y1, x2, y2, color, width=0.7):
    stroke(c, color, width)
    c.line(x1, y1, x2, y2)


def text(
    c,
    x,
    y,
    s,
    size=9,
    color=INK,
    font="Helvetica",
    align="left",
    halo=0,
    weight_stroke=0,
):
    s = str(s)
    width = stringWidth(s, font, size)
    if align == "center":
        x -= width / 2
    if align == "right":
        x -= width
    c.saveState()
    if halo:
        c.saveState()
        stroke(c, "#fffef5", halo)
        t = c.beginText(x, y)
        t.setFont(font, size)
        t.setTextRenderMode(1)
        t.textOut(s)
        c.drawText(t)
        c.restoreState()
    fill(c, color)
    t = c.beginText(x, y)
    t.setFont(font, size)
    if weight_stroke:
        stroke(c, color, weight_stroke)
    t.setTextRenderMode(2 if weight_stroke else 0)
    t.textOut(s)
    c.drawText(t)
    c.restoreState()


def polygon(c, points, color, outline=None, width=0.5):
    points = list(points)
    p = c.beginPath()
    p.moveTo(*points[0])
    for pt in points[1:]:
        p.lineTo(*pt)
    p.close()
    fill(c, color)
    if outline:
        stroke(c, outline, width)
    c.drawPath(p, fill=1, stroke=int(outline is not None))


def ndb_symbol(c, x, y, ink, r=6, *, north_arrow=0, clear=None):
    """Dotted NDB. ``north_arrow`` is the length of an enroute north arrow from
    the centre (IAC 1 §3.7.4.4). ``clear`` = (x, y, inner, outer) omits the
    dots in that annulus, where an airport ring shares the site."""
    fill(c, ink)
    for fraction, count, offset in ((0.48, 10, 0), (0.73, 16, 0.26), (1, 22, 0)):
        for j in range(count):
            a = 2 * math.pi * j / count + offset
            dx, dy = x + r * fraction * math.sin(a), y + r * fraction * math.cos(a)
            if clear and clear[2] <= math.dist(clear[:2], (dx, dy)) <= clear[3]:
                continue
            c.circle(dx, dy, 0.39, fill=1, stroke=0)
    c.circle(x, y, 1.05, fill=1, stroke=0)
    if north_arrow:
        north_arrowhead(c, x, y, north_arrow, ink, start=r + 0.9)


def north_arrowhead(c, x, y, length, ink, *, start=3.5, width=0.72):
    """Grid-north arrow from ``start`` to ``length`` above the centre: the
    half-barbed head of IAC 1 Appendix 42, .010 in. line."""
    line(c, x, y + start, x, y + length, ink, width)
    top = y + length
    polygon(c, [(x, top), (x + 1.0, top - 5.8), (x - 0.35, top - 5.1)], ink)


def vor_symbol(c, x, y, ink, r=3.8, *, dme=False, dot=True):
    # The enroute VOR and VOR/DME symbols have no centre dot (CUG p. 76).
    if dme:
        stroke(c, ink, 0.8)
        fill(c, WHITE)
        c.rect(x - r - 0.45, y - r - 0.45, 2 * r + 0.9, 2 * r + 0.9, fill=1, stroke=1)
    pts = [
        (x + r * math.cos(i * math.pi / 3), y + r * math.sin(i * math.pi / 3))
        for i in range(6)
    ]
    polygon(c, pts, WHITE, ink, 0.8)
    if dot:
        fill(c, ink)
        c.circle(x, y, 0.9, fill=1, stroke=0)


# Sectional landmarks. Marine light (CUG p. 33; IAC 2 Appendix 9, A-37): a
# blue dot. Lookout tower (CUG p. 36; IAC 2 §3.6.6.7 and Appendix 1, A-7): a
# black circle around a solid triangle, with the base elevation in 6 pt italic.
MARINE_LIGHT_INK = BLUE
MARINE_LIGHT_RADIUS = 0.045 * 72 / 2
LOOKOUT_RADIUS = 2.3
LOOKOUT_STROKE = 0.5


def landmark_symbol(c, x, y, kind):
    if kind == "Lighthouse":
        fill(c, MARINE_LIGHT_INK)
        c.circle(x, y, MARINE_LIGHT_RADIUS, fill=1, stroke=0)
        return
    stroke(c, INK, LOOKOUT_STROKE)
    c.circle(x, y, LOOKOUT_RADIUS, fill=0, stroke=1)
    polygon(c, [(x, y + 1.25), (x + 1.1, y - 0.7), (x - 1.1, y - 0.7)], INK)


def rose(c, x, y, r, color):
    # IAC 1 Appendix 42. Low-enroute roses carry unnumbered divisions.
    tint = "#c1bfc0"
    stroke(c, tint, 0.72)
    c.circle(x, y, r, fill=0)
    for deg in range(0, 360, 10):
        a = math.radians(deg)
        u, v = math.sin(a), math.cos(a)
        tick = 5.0 if deg % 30 == 0 else 2.7
        line(
            c, x + (r - tick) * u, y + (r - tick) * v, x + r * u, y + r * v, tint, 0.72
        )
    north_arrowhead(c, x, y, r, color)


def airport_symbol(c, x, y, site, mode):
    ink = MAGENTA if mode == "vfr" else ifr_airport_ink(site)
    rws = site["runways"]
    if mode == "ifr":
        r = 5.7 if site.get("vor") or site.get("ndb") else 4.5
        stroke(c, ink, 1.05)
        fill(c, WHITE)
        c.circle(x, y, r, fill=1, stroke=1)
        for dx, dy in ((0, 1), (1, 0), (0, -1), (-1, 0)):
            line(
                c,
                x + r * dx,
                y + r * dy,
                x + (r + 1.8) * dx,
                y + (r + 1.8) * dy,
                ink,
                1.05,
            )
        return
    if site["kind"] == "Isolated":
        stroke(c, "#705f60", 0.7)
        c.circle(x, y, 1.8, fill=0)
        return
    hard = any(r["surface"].lower() in ("paved", "asphalt", "concrete") for r in rws)
    stroke(c, ink, 1.0)
    fill(c, ink if hard and mode == "vfr" else WHITE)
    c.circle(x, y, 3.55, fill=1, stroke=1)
    if rws:
        for rw in rws:
            a = math.radians(rw["heading"])
            u, v = math.sin(a) * 2.8, math.cos(a) * 2.8
            line(
                c,
                x - u,
                y - v,
                x + u,
                y + v,
                WHITE if hard and mode == "vfr" else ink,
                1.0,
            )
    else:
        fill(c, ink)
        c.circle(x, y, 0.65, fill=1, stroke=0)


def ifr_airport_ink(site):
    return IAP_GREEN if site.get("published_approach") else BROWN


MORSE = dict(
    zip(
        "ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789",
        ".- -... -.-. -.. . ..-. --. .... .. .--- -.- .-.. -- -. --- .--. --.- .-. ... - ..- ...- .-- -..- -.-- --.. ----- .---- ..--- ...-- ....- ..... -.... --... ---.. ----.".split(),
    )
)


def morse_rows(ident):
    return [MORSE[ch] for ch in ident.upper() if ch in MORSE]


def morse_width(rows, unit):
    # A dot, inter-element space and stroke thickness all measure one unit.
    return (
        max(
            (sum(1 if m == "." else 3 for m in row) + len(row) - 1 for row in rows),
            default=0,
        )
        * unit
    )


def morse(c, x, center_y, rows, color, unit=0.8):
    """One Morse letter per row, first letter at the top, all left aligned."""
    marks = c.beginPath()
    for i, row in enumerate(rows):
        xx = x
        yy = center_y + ((len(rows) - 1) / 2 - i) * (2 * unit)
        for mark in row:
            if mark == ".":
                marks.circle(xx + unit / 2, yy, unit / 2)
                xx += 2 * unit
            else:
                marks.rect(xx, yy - unit / 2, 3 * unit, unit)
                xx += 4 * unit
    fill(c, color)
    c.drawPath(marks, fill=1, stroke=0)


@dataclass
class Label:
    x: float
    y: float
    rows: list
    border: str = ""
    priority: int = 0
    pad: float = 2
    gap: float = 7
    angle: float = 0
    centered: bool = False
    transparent: bool = False
    nearby_offsets: tuple = (0, 3)
    leader: bool = True
    align_rows: str = "left"
    # Restriction data (for example MCA/MTA notes) must never silently vanish.
    required: bool = False
    # Distance from the anchor at which an enroute leader starts (clear of
    # the symbol it points to).
    leader_start: float = 3

    def dimensions(self):
        w = max(stringWidth(s, font, size) for s, size, _, font in self.rows)
        return w + 2 * self.pad, sum(row[1] + 1.1 for row in self.rows) + 2 * self.pad


def intersects(a, b):
    return a[0] < b[2] and a[2] > b[0] and a[1] < b[3] and a[3] > b[1]


# Labels at or above this priority are station, airport and fix data. Report
# them when they cannot be placed or must overlap other chart data.
REPORT_PRIORITY = 85
# A sectional leader stops this far inside and outside a compass rose's rim,
# clearing its graduations (3.9 pt) and outward numerals (to about 8 pt).
ROSE_LEADER_BREAK = (4.6, 8.6)


# Enroute label leaders (IAC 1 §3.2.1: "leader lines with arrows"). They are
# finer than the .007 in. (0.504 pt) radials and pointers and dashed, with a
# small solid arrowhead at the symbol, so a leader never reads as a radial.
LEADER_WIDTH = 0.36
LEADER_DASH = (1.6, 1.1)
LEADER_ARROW = (3.0, 1.15)  # length, half-width
LEADER_CROSSING_COST = 20
SPOKE_NEIGHBOURHOOD = 12
SPOKE_CLEARANCE_DEG = 20


def enroute_leader(c, x0, y0, x1, y1, ink):
    """Leader from the label (x1, y1) to just outside the symbol (x0, y0)."""
    length = math.hypot(x1 - x0, y1 - y0)
    if length <= 0:
        return
    ux, uy = (x0 - x1) / length, (y0 - y1) / length
    head, half = LEADER_ARROW
    c.saveState()
    c.setDash(*LEADER_DASH)
    line(c, x1, y1, x0 - ux * head * 0.8, y0 - uy * head * 0.8, ink, LEADER_WIDTH)
    c.restoreState()
    bx, by = x0 - ux * head, y0 - uy * head
    polygon(
        c,
        [(x0, y0), (bx - uy * half, by + ux * half), (bx + uy * half, by - ux * half)],
        ink,
    )


def _segment_hits_rect(x0, y0, x1, y1, rect):
    """Liang-Barsky test of a segment against an axis-aligned rectangle."""
    t0, t1 = 0.0, 1.0
    dx, dy = x1 - x0, y1 - y0
    for p, q in (
        (-dx, x0 - rect[0]),
        (dx, rect[2] - x0),
        (-dy, y0 - rect[1]),
        (dy, rect[3] - y0),
    ):
        if p == 0:
            if q < 0:
                return False
            continue
        t = q / p
        if p < 0:
            t0 = max(t0, t)
        else:
            t1 = min(t1, t)
        if t0 > t1:
            return False
    return True


def _segment_in_disc(x0, y0, x1, y1, cx, cy, r):
    """Length of a segment inside a disc."""
    dx, dy = x1 - x0, y1 - y0
    a = dx * dx + dy * dy
    if not a:
        return 0
    b = 2 * (dx * (x0 - cx) + dy * (y0 - cy))
    k = (x0 - cx) ** 2 + (y0 - cy) ** 2 - r * r
    disc = b * b - 4 * a * k
    if disc <= 0:
        return 0
    root = math.sqrt(disc)
    t0, t1 = max(0, (-b - root) / (2 * a)), min(1, (-b + root) / (2 * a))
    return max(0, t1 - t0) * math.sqrt(a)


def _rect_disc_area(rect, cx, cy, r):
    """Area of a rectangle inside a disc, by 0.5 pt strips."""
    x0, y0, x1, y1 = (
        max(rect[0], cx - r),
        max(rect[1], cy - r),
        min(rect[2], cx + r),
        min(rect[3], cy + r),
    )
    if x0 >= x1 or y0 >= y1:
        return 0
    area = 0
    step = 0.5
    y = y0
    while y < y1:
        h = min(step, y1 - y)
        dy = abs(y + h / 2 - cy)
        if dy < r:
            half = math.sqrt(r * r - dy * dy)
            area += max(0, min(x1, cx + half) - max(x0, cx - half)) * h
        y += h
    return area


class LabelPlacementError(RuntimeError):
    """A label carrying required restriction data could not be placed."""


def describe_label(lb):
    rows = getattr(lb, "rows", None) or []
    text_rows = " / ".join(str(row[0]) for row in rows) or type(lb).__name__
    return f"{text_rows!r} (priority {lb.priority}) at ({lb.x:.1f}, {lb.y:.1f})"


class Labels:
    def __init__(self, frame, sectional=False):
        self.frame = frame
        self.sectional = sectional
        self.facilities = []
        self.villages = []
        # Enroute roses whose interior is kept free of text (IAC 1 §3.7.4.5).
        self.rose_interiors = []
        # (x, y, bearing) of radials and north arrows leaving a station. A
        # leader from a nearby anchor must not run along one of them.
        self.spokes = []
        self.roses = []  # (x, y, radius) of each compass rose
        self.used = []
        self.items = []
        # Placement outcomes, kept for reporting and tests.
        self.dropped = []  # (label, reason)
        self.overlapped = []  # (label, overlap area in square points)

    def protect(self, x, y, r):
        self.used.append((x - r, y - r, x + r, y + r))

    def protect_spoke(self, x, y, bearing):
        self.spokes.append((x, y, bearing % 360))

    def protect_rose(self, x, y, radius, *, interior=False):
        # Leave the interior free for short labels while preserving the ring,
        # graduation marks and numbers at each 30-degree division.
        self.roses.append((x, y, radius))
        if interior:
            self.rose_interiors.append((x, y, radius))
        for degree in range(0, 360, 5):
            a = math.radians(degree)
            self.protect(x + radius * math.sin(a), y + radius * math.cos(a), 2.7)
            if degree % 30 == 0:
                r = radius + 3.8
                self.protect(x + r * math.sin(a), y + r * math.cos(a), 3.3)

    def _enroute_cost(self, lb, x, y, w, h, rect):
        """Extra placement cost on the enroute sheet, in square points.

        Text inside a compass rose costs its covered area (IAC 1 §3.7.4.5).
        A leader or pointer costs for each symbol, line or label it would
        strike and for its length through another station's rose.
        """
        if self.sectional:
            return 0
        cost = 0
        for rx, ry, rr in self.rose_interiors:
            cost += _rect_disc_area(rect, rx, ry, rr + 1.5)
        endx = max(x, min(x + w, lb.x))
        endy = max(y, min(y + h, lb.y))
        dist = math.hypot(endx - lb.x, endy - lb.y)
        pointer = hasattr(lb, "pointer")
        if not dist or not (pointer or (lb.leader and dist > lb.gap + 4)):
            return cost
        start = lb.leader_start
        if dist <= start:
            return cost
        ux, uy = (endx - lb.x) / dist, (endy - lb.y) / dist
        bearing = math.degrees(math.atan2(ux, uy)) % 360
        for px, py, spoke in self.spokes:
            if math.hypot(px - lb.x, py - lb.y) < SPOKE_NEIGHBOURHOOD:
                if abs((bearing - spoke + 180) % 360 - 180) < SPOKE_CLEARANCE_DEG:
                    cost += 3 * LEADER_CROSSING_COST
        # A pointer to a rose ends at its rim: begin the test past the rim's
        # graduations and numerals.
        if any(
            rr <= start and math.hypot(rx - lb.x, ry - lb.y) < 1
            for rx, ry, rr in self.rose_interiors
        ):
            start += 7.5
            if dist <= start:
                return cost
        sx, sy = lb.x + ux * start, lb.y + uy * start
        lo_x, hi_x = min(sx, endx), max(sx, endx)
        lo_y, hi_y = min(sy, endy), max(sy, endy)
        for b in self.used:
            if b[2] < lo_x or b[0] > hi_x or b[3] < lo_y or b[1] > hi_y:
                continue
            if b[0] <= lb.x <= b[2] and b[1] <= lb.y <= b[3]:
                continue  # The symbol the leader belongs to.
            if _segment_hits_rect(sx, sy, endx, endy, b):
                cost += LEADER_CROSSING_COST
        for rx, ry, rr in self.rose_interiors:
            if math.hypot(lb.x - rx, lb.y - ry) > rr:
                cost += 8 * _segment_in_disc(sx, sy, endx, endy, rx, ry, rr)
        return cost

    def place(self, c):
        left, bottom, right, top = self.frame
        for lb in sorted(self.items, key=lambda i: -i.priority):
            logical_w, logical_h = lb.dimensions()
            cosine = abs(math.cos(math.radians(lb.angle)))
            sine = abs(math.sin(math.radians(lb.angle)))
            w, h = (
                logical_w * cosine + logical_h * sine,
                logical_w * sine + logical_h * cosine,
            )
            candidates = []
            facility = getattr(lb, "facility", False)
            offsets = (
                (0, 7, 16, 28, 44, 64, 90)
                if facility or not self.sectional
                else lb.nearby_offsets
            )
            for offset in offsets:
                gap = lb.gap + offset
                variants = [
                    (gap, -h * 0.45),
                    (-w - gap, -h * 0.45),
                    (-w * 0.5, gap),
                    (-w * 0.5, -h - gap),
                    (gap, gap * 0.6),
                    (-w - gap, gap * 0.6),
                    (gap, -h - gap * 0.6),
                    (-w - gap, -h - gap * 0.6),
                ]
                if self.sectional and (lb.x, lb.y) in self.villages:
                    # A baseline just above the circle can fit between a
                    # compass rose and an airspace boundary at a crowded site.
                    variants.extend(((gap, -1.5), (-w - gap, -1.5)))
                if lb.centered and offset == 0:
                    variants.insert(0, (-w / 2, -h / 2))
                if offset == 0:
                    variants[:0] = getattr(lb, "preferred", ())
                for dx, dy in variants:
                    x, y = lb.x + dx, lb.y + dy
                    rect = (x - 1, y - 1, x + w + 1, y + h + 1)
                    if (
                        rect[0] < left + 1
                        or rect[1] < bottom + 1
                        or rect[2] > right - 1
                        or rect[3] > top - 1
                    ):
                        continue
                    overlaps = [b for b in self.used if intersects(b, rect)]
                    area = sum(
                        (min(rect[2], b[2]) - max(rect[0], b[0]))
                        * (min(rect[3], b[3]) - max(rect[1], b[1]))
                        for b in overlaps
                    )
                    cost = area + self._enroute_cost(lb, x, y, w, h, rect)
                    candidates.append((cost, x, y, rect, area))
                    if not cost:
                        break
                if candidates and candidates[-1][0] == 0:
                    break
            required = getattr(lb, "required", False)
            if not candidates:
                self.dropped.append((lb, "no position inside the chart frame"))
                continue
            _, x, y, rect, area = min(candidates, key=lambda p: p[0])
            if (
                area
                and not required
                and (lb.priority < 25 or (self.sectional and not facility))
            ):
                self.dropped.append((lb, "every position overlaps other labels"))
                continue
            if area:
                self.overlapped.append((lb, area))
            self.used.append(rect)
            endx = max(x, min(x + w, lb.x))
            endy = max(y, min(y + h, lb.y))
            dist = math.hypot(endx - lb.x, endy - lb.y)
            ambiguous = (
                self.sectional
                and facility
                and dist > 28
                and any(
                    (ox, oy) != (lb.x, lb.y) and math.hypot(ox - endx, oy - endy) < dist
                    for ox, oy, _ in self.facilities
                )
            )
            if hasattr(lb, "pointer") and dist:
                lb.pointer(c, x, y, w, h)
            elif not self.sectional and lb.leader and dist > lb.gap + 4:
                ux, uy = (endx - lb.x) / dist, (endy - lb.y) / dist
                if dist > lb.leader_start + 2:
                    enroute_leader(
                        c,
                        lb.x + ux * lb.leader_start,
                        lb.y + uy * lb.leader_start,
                        endx,
                        endy,
                        lb.border or lb.rows[0][2],
                    )
            elif lb.leader and (
                (not self.sectional and dist > lb.gap + 4) or ambiguous
            ):
                ux, uy = (endx - lb.x) / dist, (endy - lb.y) / dist
                start = 3
                c.saveState()
                if ambiguous:
                    c.setDash(0.65, 1.45)
                    start = next(
                        (
                            r + 1
                            for ox, oy, r in self.facilities
                            if (ox, oy) == (lb.x, lb.y)
                        ),
                        8,
                    )
                    cut = c.beginPath()
                    cut.rect(left, bottom, right - left, top - bottom)
                    for ox, oy, r in self.facilities:
                        cut.circle(ox, oy, r + 0.55)
                    # Keep dotted radio leaders clear of open village circles.
                    for vx, vy in self.villages:
                        cut.circle(vx, vy, 4)
                    c.clipPath(cut, stroke=0, fillMode=0)
                    # Break the dotted leader across each rose's ring,
                    # graduations and numerals (one clip per rose: clips
                    # intersect, so overlapping roses stay correct).
                    for rx, ry, rr in self.roses:
                        ring = c.beginPath()
                        ring.rect(left, bottom, right - left, top - bottom)
                        ring.circle(rx, ry, rr + ROSE_LEADER_BREAK[1])
                        ring.circle(rx, ry, rr - ROSE_LEADER_BREAK[0])
                        c.clipPath(ring, stroke=0, fillMode=0)
                line(
                    c,
                    lb.x + ux * start,
                    lb.y + uy * start,
                    endx,
                    endy,
                    lb.border or lb.rows[0][2],
                    0.45,
                )
                c.restoreState()
            c.saveState()
            c.translate(x + w / 2, y + h / 2)
            c.rotate(lb.angle)
            w, h = logical_w, logical_h
            x, y = -w / 2, -h / 2
            if hasattr(lb, "paint"):
                lb.paint(c, x, y, w, h)
                c.restoreState()
                continue
            if lb.border:
                fill(c, WHITE)
                stroke(c, lb.border, 0.8)
                c.rect(x, y, w, h, stroke=1, fill=int(not lb.transparent))
            ty = y + h - lb.pad
            for s, size, ink, font in lb.rows:
                ty -= size
                text(
                    c,
                    x + w / 2 if lb.align_rows == "center" else x + lb.pad,
                    ty + 0.6,
                    s,
                    size,
                    ink,
                    font,
                    align=lb.align_rows,
                    halo=0 if lb.border else 1.3,
                )
                ty -= 1.1
            c.restoreState()
        self._report()

    def _report(self):
        lost = [(lb, why) for lb, why in self.dropped if getattr(lb, "required", False)]
        if lost:
            raise LabelPlacementError(
                "Required chart labels could not be placed: "
                + "; ".join(f"{describe_label(lb)}: {why}" for lb, why in lost)
            )
        dropped = [
            f"{describe_label(lb)}: {why}"
            for lb, why in self.dropped
            if lb.priority >= REPORT_PRIORITY
        ]
        if dropped:
            warnings.warn(
                "Chart labels omitted: " + "; ".join(dropped),
                stacklevel=3,
            )
        crowded = [
            f"{describe_label(lb)}: {area:.0f} sq pt"
            for lb, area in self.overlapped
            if lb.priority >= REPORT_PRIORITY or getattr(lb, "required", False)
        ]
        if crowded:
            warnings.warn(
                "Chart labels placed over other labels: " + "; ".join(crowded),
                stacklevel=3,
            )
