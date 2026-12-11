"""Low-enroute print symbols. All measurements are in PostScript points."""

import math

from reportlab.pdfbase.pdfmetrics import stringWidth

from bleakrock_charts.cartography.drawing import (
    BROWN,
    WHITE,
    Label,
    line,
    morse,
    morse_rows,
    morse_width,
    polygon,
    stroke,
    text,
)
from bleakrock_charts.fonts import register_faces
from bleakrock_charts.frequencies import mhz

MEDIUM = "BleakrockEnroute-Medium"
ALTITUDE_FONT = "BleakrockEnroute-Semibold"
BOLD = "Jost-Bold"
register_faces(MEDIUM, ALTITUDE_FONT, BOLD)

BLACK = "#231f20"
LF_BAND = "#cfc0b0"
VICTOR_WIDTH = 1.44
LF_WIDTH = 4.32
ROSE_RADIUS = 36  # One-inch medium rose.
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


class EnroutePlate(Label):
    """IAC 1 §3.7.4.6 common box for stations sharing their name and ID."""

    def __init__(self, x, y, site):
        self.vhf = bool(site.get("vor"))
        self.ink = BLACK if self.vhf else BROWN
        self.name = site["name"].upper()
        self.ident_text = site["ident"]
        self.code = morse_rows(self.ident_text)
        self.frequency = mhz(site["vor"]) if self.vhf else str(int(site["ndb"]))
        self.lf = str(int(site["ndb"])) if self.vhf and site.get("ndb") else ""
        self.data_width = (
            stringWidth(self.frequency + "  " + self.ident_text, MEDIUM, COURSE_SIZE)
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
        )

    def dimensions(self):
        return (
            max(self.data_width, stringWidth(self.name, MEDIUM, COURSE_SIZE)) + 7,
            18.2 + (7.6 if self.lf else 0),
        )

    def paint(self, c, x, y, w, h):
        stroke(c, self.ink, 0.504)
        c.roundRect(x, y, w, h, 2.7, stroke=1, fill=0)
        mid = x + w / 2
        centered(c, mid, y + h - 5.1, self.name, COURSE_SIZE, self.ink)
        cy = y + h - 12.8
        left = mid - self.data_width / 2
        freq_width = stringWidth(self.frequency, MEDIUM, COURSE_SIZE)
        baseline = cy - COURSE_SIZE * CAP / 2
        radio_text = self.frequency + "  " + self.ident_text
        text(c, left, baseline, radio_text, COURSE_SIZE, self.ink, MEDIUM)
        line(
            c, left, baseline - 0.7, left + freq_width, baseline - 0.7, self.ink, 0.504
        )
        morse(
            c,
            left + stringWidth(radio_text, MEDIUM, COURSE_SIZE) + 2.4,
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

    def pointer(self, c, x, y, w, h):
        # Leader starts at the box with a wedge for VHF. An LF head is at the station.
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
