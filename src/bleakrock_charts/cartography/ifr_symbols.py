"""Low-enroute print symbols. All measurements are in PostScript points."""

import math
from collections import defaultdict

from reportlab.pdfbase.pdfmetrics import stringWidth

from bleakrock_charts.cartography.drawing import (
    BROWN,
    WHITE,
    Label,
    enroute_leader,
    fill,
    line,
    morse,
    morse_rows,
    morse_width,
    polygon,
    stroke,
    text,
)
from bleakrock_charts.fonts import register_faces
from bleakrock_charts.frequencies import dme_channel, mhz

MEDIUM = "BleakrockEnroute-Medium"
ALTITUDE_FONT = "BleakrockEnroute-Semibold"
BOLD = "Jost-Bold"
register_faces(MEDIUM, ALTITUDE_FONT, BOLD)

BLACK = "#231f20"
LF_BAND = "#cfc0b0"
VICTOR_WIDTH = 1.44
LF_WIDTH = 4.32
ROSE_RADIUS = 36  # One-inch medium rose.
# Uncontrolled airspace screen sampled from the Alaska L-1/L-2 PDFs (#E4DCD2;
# L-2 legend: "Shaded area (brown) indicates uncontrolled airspace").
CLASS_G_SCREEN = "#e4dcd2"
# OROCA numerals: the L-1 PDF prints them in the 25% brown screen.
OROCA_INK = LF_BAND
NDB_RADIUS = 6.3
NDB_NORTH_ARROW = 17.5  # About 2.8 symbol radii, as on the issued L-1.
TBAR_WIDTH = 1.08  # IAC 1 Appendix 49: .015 in.
# IAC type dimensions are printed cap heights. Jost's capitals are 700/1000 em.
CAP = 0.70
COURSE_SIZE = 0.07 * 72 / CAP
FIX_SIZE = 0.06 * 72 / CAP


def readable_angle(ux, uy):
    angle = math.degrees(math.atan2(uy, ux))
    return (angle + 90) % 180 - 90 if abs(ux) > 1e-9 else 90


def centered(c, x, y, value, size, ink, font=MEDIUM):
    """Center the visible capitals and numerals on the supplied point."""
    text(c, x, y - CAP * size / 2, value, size, ink, font, "center")


def arrowhead(c, x, y, sign, ink, *, hollow=False):
    """Notched point. Its tip lies at x, and sign is +1 for right."""
    points = [
        (x, y),
        (x - sign * 4.6, y + 1.6),
        (x - sign * 3.2, y),
        (x - sign * 4.6, y - 1.6),
    ]
    polygon(c, points, WHITE if hollow else ink, ink if hollow else None, 0.5)


def course_text(value):
    # IAC 1 §3.1.2 marks numbers which can read as another bearing upside down.
    s = f"{value:03d}"
    if all(ch in "01689" for ch in s):
        inverted = s[::-1].translate(str.maketrans("69", "96"))
        if inverted != s and 1 <= int(inverted) <= 360:
            return s + "°"
    return s


def makeup_arrow(c, x, y, ux, uy, ref, repeat):
    """The boat hangs below the shaft, with its round end toward the fix."""
    c.saveState()
    c.translate(x, y)
    angle = readable_angle(ux, uy)
    c.rotate(angle)
    sign = (
        1
        if ux * math.cos(math.radians(angle)) + uy * math.sin(math.radians(angle)) > 0
        else -1
    )
    length = 8.2
    if ref["dme"] and repeat:
        miles = str(math.floor(ref["nm"] + 0.5))
        height = 8.5
        width = stringWidth(miles, MEDIUM, COURSE_SIZE) + 5.3
        front = -sign * 6.4
        back = front - sign * width
        line(c, back, 0, -3.3 * sign, 0, BLACK, 0.5)
        # A true semicircular bow, tangent to the upper and lower rules.
        c.saveState()
        c.translate(front, 0)
        c.scale(sign, 1)
        r = height / 2
        k = 0.55228475 * r
        p = c.beginPath()
        p.moveTo(-width, 0)
        p.lineTo(-r, 0)
        p.curveTo(-r + k, 0, 0, -r + k, 0, -r)
        p.curveTo(0, -r - k, -r + k, -height, -r, -height)
        p.lineTo(-width, -height)
        p.close()
        stroke(c, BLACK, 0.55)
        c.drawPath(p, stroke=1, fill=0)
        c.restoreState()
        text(
            c,
            (front + back) / 2 - sign * 0.45,
            -r - COURSE_SIZE * CAP / 2,
            miles,
            COURSE_SIZE,
            BLACK,
            MEDIUM,
            "center",
            halo=0.8,
        )
    else:
        line(c, -length * sign, 0, -3.2 * sign, 0, BLACK, 0.5)
    arrowhead(c, 0, 0, sign, BLACK, hollow=ref["dme"])
    c.restoreState()


def channel_text(site):
    """DME channel for a VOR/DME box: "92", or "74(Y)" in Y mode (IAC 1 §3.7.4.6.2)."""
    if not (site.get("vor") and site.get("dme_available")):
        return ""
    channel = dme_channel(site["vor"])
    return channel[:-1] + "(Y)" if channel.endswith("Y") else channel


class EnroutePlate(Label):
    """IAC 1 §3.7.4.6 common box for stations sharing their name and ID.

    ``notes`` are (text, ink) rows of MCA/MTA restrictions printed next to
    the box (IAC 1 §3.7.8.3.7, figure 3.171), on the side away from the
    station so that the pointer still leaves the box itself.
    """

    def __init__(self, x, y, site, notes=()):
        self.vhf = bool(site.get("vor"))
        self.ink = BLACK if self.vhf else BROWN
        self.name = site["name"].upper()
        self.ident_text = site["ident"]
        self.code = morse_rows(self.ident_text)
        self.frequency = mhz(site["vor"]) if self.vhf else str(int(site["ndb"]))
        self.channel = channel_text(site)
        self.lf = str(int(site["ndb"])) if self.vhf and site.get("ndb") else ""
        self.notes = list(notes)
        self.notes_on_top = False
        self.data_width = (
            stringWidth(self.radio_text, MEDIUM, COURSE_SIZE)
            + 2.4
            + morse_width(self.code, 0.88)
        )
        super().__init__(
            x,
            y,
            [(self.name, COURSE_SIZE, self.ink, MEDIUM)],
            border=self.ink,
            priority=95 if self.vhf else 80,
            gap=ROSE_RADIUS + 4 if self.vhf else 9,
            required=bool(self.notes),
            leader_start=ROSE_RADIUS if self.vhf else 6.8,
        )

    @property
    def radio_text(self):
        parts = [self.frequency, self.ident_text]
        if self.channel:
            parts.append(self.channel)
        return "  ".join(parts)

    def box_size(self):
        return (
            max(self.data_width, stringWidth(self.name, MEDIUM, COURSE_SIZE)) + 7,
            18.2 + (7.6 if self.lf else 0),
        )

    def notes_size(self):
        if not self.notes:
            return 0, 0
        width = max(stringWidth(s, MEDIUM, FIX_SIZE) for s, _ in self.notes)
        return width + 2, len(self.notes) * NOTE_STEP + NOTE_GAP

    def dimensions(self):
        bw, bh = self.box_size()
        nw, nh = self.notes_size()
        return max(bw, nw), bh + nh

    def _box_rect(self, x, y, w, h):
        bw, bh = self.box_size()
        by = y + h - bh if not self.notes_on_top else y
        return x + (w - bw) / 2, by, bw, bh

    def paint(self, c, x, y, w, h):
        bx, by, bw, bh = self._box_rect(x, y, w, h)
        stroke(c, self.ink, 0.504)
        c.roundRect(bx, by, bw, bh, 2.7, stroke=1, fill=0)
        mid = bx + bw / 2
        centered(c, mid, by + bh - 5.1, self.name, COURSE_SIZE, self.ink)
        cy = by + bh - 12.8
        left = mid - self.data_width / 2
        freq_width = stringWidth(self.frequency, MEDIUM, COURSE_SIZE)
        baseline = cy - COURSE_SIZE * CAP / 2
        text(c, left, baseline, self.radio_text, COURSE_SIZE, self.ink, MEDIUM)
        # Underlined: no voice. A DME channel is never underlined.
        line(
            c, left, baseline - 0.7, left + freq_width, baseline - 0.7, self.ink, 0.504
        )
        morse(
            c,
            left + stringWidth(self.radio_text, MEDIUM, COURSE_SIZE) + 2.4,
            cy,
            self.code,
            self.ink,
            0.88,
        )
        if self.lf:
            centered(c, mid, cy - 7.6, self.lf, COURSE_SIZE, BROWN)
            half = stringWidth(self.lf, MEDIUM, COURSE_SIZE) / 2
            line(
                c, mid - half, baseline - 8.3, mid + half, baseline - 8.3, BROWN, 0.504
            )
        if self.notes:
            top = by - NOTE_GAP if not self.notes_on_top else y + h
            for i, (s, ink) in enumerate(self.notes):
                ty = top - FIX_SIZE * CAP - i * NOTE_STEP
                text(c, mid, ty, s, FIX_SIZE, ink, MEDIUM, "center", halo=0.6)

    def pointer(self, c, x, y, w, h):
        # Leader starts at the box with a wedge for VHF. An LF head is at the station.
        self.notes_on_top = self.y < y + h / 2
        x, y, w, h = self._box_rect(x, y, w, h)
        cx, cy = x + w / 2, y + h / 2
        dx, dy = self.x - cx, self.y - cy
        extent = max(abs(dx) / (w / 2), abs(dy) / (h / 2))
        if extent <= 1:
            return
        bx, by = cx + dx / extent, cy + dy / extent
        length = math.hypot(self.x - bx, self.y - by)
        ux, uy = (self.x - bx) / length, (self.y - by) / length
        gap = ROSE_RADIUS if self.vhf else 6.8
        if length <= gap + 1:
            return
        ex, ey = self.x - gap * ux, self.y - gap * uy
        line(c, bx, by, ex, ey, self.ink, 0.504)
        reach = min(length - gap, 8 if self.vhf else 4.6)
        if self.vhf:
            pts = [
                (bx - uy, by + ux),
                (bx + uy, by - ux),
                (bx + reach * ux, by + reach * uy),
            ]
        else:
            pts = [
                (ex, ey),
                (ex - reach * ux - uy, ey - reach * uy + ux),
                (ex - reach * ux + uy, ey - reach * uy - ux),
            ]
        polygon(c, pts, self.ink)


NOTE_STEP = FIX_SIZE + 1.5
NOTE_GAP = 3.2  # Between the facility box and its MCA/MTA notes.

# --- MCA and MTA notes (IAC 1 §3.7.8.3.7, Appendix 49) ----------------------

POINTS = ("N", "NE", "E", "SE", "S", "SW", "W", "NW")


def grid_cardinal(course):
    """Direction of flight for a grid course: N, NE, E ... NW."""
    return POINTS[round((course % 360) / 45) % 8]


def route_ink(route):
    return BLACK if route.upper().startswith("V") else BROWN


def _route_parts(route):
    head = route.rstrip("0123456789")
    return head, route[len(head) :]


def mca_lines(entries):
    """MCA rows from (route, altitude, direction) entries.

    One altitude per route and direction is charted: the highest, which also
    satisfies each lower transition-specific value in the airway register.
    Routes of one family with the same altitude and direction share a line,
    as IAC 1 §3.7.8.3.7 allows ("V11-181-238 6800W").
    """
    highest = {}
    for route, altitude, direction in entries:
        key = (route, direction)
        highest[key] = max(highest.get(key, altitude), altitude)
    groups = defaultdict(list)
    for (route, direction), altitude in highest.items():
        head, number = _route_parts(route)
        groups[(head, altitude, direction)].append(number)
    rows = []
    for (head, altitude, direction), numbers in sorted(
        groups.items(), key=lambda g: (g[0][0], sorted(g[1], key=_num)[0], g[0][1])
    ):
        idents = head + "-".join(sorted(numbers, key=_num))
        rows.append((f"{idents} {altitude}{direction}", route_ink(head)))
    return rows


def _num(value):
    return int(value) if value.isdigit() else 0


def mta_line(from_route, in_direction, to_route, out_direction, altitude):
    """IAC 1 Appendix 49 form: "V32 W to V257 N 11000"."""
    return (
        f"{from_route} {in_direction} to {to_route} {out_direction} {altitude}",
        route_ink(to_route),
    )


def restriction_rows(mcas, mtas, *, at_fix):
    """Rows of (text, ink) for one point. At a fix a lone MCA list needs no
    "MCA" heading. At a NAVAID, and wherever an MTA is present, each list is
    headed "MCA" or "MTA" (IAC 1 §3.7.8.3.7)."""
    rows = []
    mta_rows = sorted(set(mtas), key=lambda r: r[0])
    headed = mta_rows or not at_fix
    for title, items in (("MCA", mcas), ("MTA", mta_rows)):
        if not items:
            continue
        if headed:
            inks = {ink for _, ink in items}
            rows.append((title, inks.pop() if len(inks) == 1 else BLACK))
        rows.extend(items)
    return rows


def mca_flag(c, x, y, deg, ink):
    """Flag containing an X, attached at the symbol top and draping down."""
    c.saveState()
    c.translate(x, y)
    c.rotate(deg)
    line(c, 0, 3, 0, 16, ink, 0.7)
    fill(c, WHITE)
    stroke(c, ink, 0.7)
    c.rect(0, 10, 8, 6, fill=1, stroke=1)
    line(c, 1.7, 11, 6.3, 15, ink, 0.65)
    line(c, 1.7, 15, 6.3, 11, ink, 0.65)
    c.restoreState()


def flag_outline(x, y, deg):
    """Mast and flag of ``mca_flag`` as map-space corner points."""
    a = math.radians(deg)
    ca, sa = math.cos(a), math.sin(a)

    def at(px, py):
        return x + px * ca - py * sa, y + px * sa + py * ca

    return [at(0, 3), at(0, 16), at(8, 16), at(8, 10), at(0, 10)]


# --- Airport data (CUG pp. 63-64, IAC 1 Appendix 41) -------------------------

HARD_SURFACES = ("paved", "asphalt", "concrete", "bitumen", "chip seal", "tar")


def airport_data(site):
    """Elevation, lighting and longest runway: "1937 L 35", "155 - 20s".

    The runway length is in hundreds of feet with 70 ft as the division
    point. A soft (not hard-surfaced) longest runway takes a small "s".
    "L" means runway lights operate sunset to sunrise (in Deadstick they
    come on automatically at night and in fog); "-" means no lighting.
    """
    elevation = str(round(site["elevation_m"] * FT_PER_M))
    runways = site.get("runways") or []
    if not runways:
        return elevation
    rw = max(runways, key=lambda r: r["length_m"])
    length = str(int((rw["length_m"] * FT_PER_M + 30) // 100))
    if rw.get("surface", "").lower() not in HARD_SURFACES:
        length += "s"
    lights = "L" if site.get("runway_lighting") else "-"
    return f"{elevation} {lights} {length}"


def airport_rows(site, ink):
    """Airport name (mixed case) above its data line, both .06 in."""
    return [
        (site["name"], FIX_SIZE, ink, MEDIUM),
        (airport_data(site), FIX_SIZE, ink, MEDIUM),
    ]


FT_PER_M = 3.280839895013123


# --- Shared enroute marks and legend samples --------------------------------


def fix_triangle(c, x, y):
    """Open triangle: non-compulsory reporting point."""
    p = c.beginPath()
    p.moveTo(x, y + 3.4)
    p.lineTo(x + 3.6, y - 2.8)
    p.lineTo(x - 3.6, y - 2.8)
    p.close()
    stroke(c, BLACK, 0.85)
    fill(c, WHITE)
    c.drawPath(p, stroke=1, fill=1)


def airway_sample(c, x, y, victor, ident):
    """A short airway with its identifier plaque, as charted."""
    if victor:
        line(c, x - 13, y, x + 13, y, BLACK, VICTOR_WIDTH)
    else:
        line(c, x - 13, y, x + 13, y, LF_BAND, LF_WIDTH)
    font, size = (BOLD, 8) if victor else (MEDIUM, COURSE_SIZE)
    w = stringWidth(ident, font, size) + (4.6 if victor else 3.4)
    h = 7.2 if victor else 7.9
    stroke(c, BLACK if victor else BROWN, 0.72)
    fill(c, BLACK if victor else WHITE)
    c.rect(x - w / 2, y - h / 2, w, h, fill=1, stroke=int(not victor))
    centered(c, x, y, ident, size, WHITE if victor else BROWN, font)


def mileage_sample(c, x, y, value="25"):
    w = stringWidth(value, MEDIUM, COURSE_SIZE) + 3.6
    stroke(c, BLACK, 0.72)
    c.rect(x - w / 2, y - 4.05, w, 8.1, fill=0, stroke=1)
    centered(c, x, y, value, COURSE_SIZE, BLACK)


def tbar_sample(c, x, y):
    line(c, x - 13, y, x - 3, y, BLACK, VICTOR_WIDTH)
    line(c, x + 3, y, x + 13, y, BLACK, VICTOR_WIDTH)
    for sx in (-3, 3):
        line(c, x + sx, y - 2.7, x + sx, y + 2.7, BLACK, TBAR_WIDTH)


def flag_sample(c, x, y):
    fix_triangle(c, x, y - 6)
    mca_flag(c, x, y - 6, -30, BLACK)


def leader_sample(c, x, y):
    c.saveState()
    stroke(c, BROWN, 1.05)
    fill(c, WHITE)
    c.circle(x - 9, y - 3, 3.2, fill=1, stroke=1)
    c.restoreState()
    enroute_leader(c, x - 5.2, y - 1.2, x + 10, y + 5, BROWN)


def screen_sample(c, x, y, uncontrolled):
    stroke(c, "#98a5a6", 0.5)
    fill(c, CLASS_G_SCREEN if uncontrolled else WHITE)
    c.rect(x - 12, y - 5, 24, 10, fill=1, stroke=1)


def oroca_sample(c, x, y, value=12500, size=16):
    big, sup = str(value // 1000), str(value % 1000 // 100)
    small = size * 0.6
    w = stringWidth(big, MEDIUM, size)
    text(c, x - w / 2 - 2, y - size * CAP / 2, big, size, OROCA_INK, MEDIUM)
    text(
        c,
        x + w / 2 - 1,
        y + size * CAP / 2 - small * CAP,
        sup,
        small,
        OROCA_INK,
        MEDIUM,
    )
