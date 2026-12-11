"""Shared lettering and marginal furniture for the kneeboard-size plates."""

from reportlab.lib.colors import HexColor
from reportlab.pdfbase import pdfmetrics

from bleakrock_charts.fonts import register_faces

W, H = 396, 612
L, R = 14, 382
REGULAR, BOLD, ITALIC, BOLD_ITALIC = (
    "BleakrockTerminal-" + face for face in ("Regular", "Bold", "Italic", "BoldItalic")
)
register_faces(REGULAR, BOLD, ITALIC, BOLD_ITALIC)


def ink(c, x, y, s, size=8, font=REGULAR, align="left", color="#151515"):
    c.setFillColor(HexColor(color) if isinstance(color, str) else color)
    c.setFont(font, size)
    draw = {
        "left": c.drawString,
        "center": c.drawCentredString,
        "right": c.drawRightString,
    }
    draw[align](x, y, str(s))


def mhz(value):
    """VHF voice and VOR frequencies, printed to two decimals as on the enroute chart."""
    return f"{float(value):.2f}"


def radio_frequency(value, family):
    """The tuning number for a navaid: whole kHz for an NDB, MHz otherwise."""
    return f"{float(value):g}" if family == "NDB" else mhz(value)


def feet(n):
    return f"{round(n)}′"


def header(c, a, index, title):
    c.saveState()
    c.setStrokeGray(0.08)
    c.setLineWidth(0.75)
    ink(c, L, 594, a["ident"], 12, BOLD)
    ink(c, L, 581, a["name"].upper(), 9, BOLD)
    ink(c, 191, 600, "BLEAKROCK", 6.2, BOLD, "center")
    c.roundRect(173, 582.5, 36, 13, 6.5)
    ink(c, 191, 585.5, index, 9.3, BOLD, "center")
    ink(c, R, 595, a["name"].upper() + ", BLEAKROCK", 10.2, BOLD, "right")
    size = min(12.2, 161 / max(1, pdfmetrics.stringWidth(title, BOLD, 1)))
    ink(c, R, 580.5, title, size, BOLD, "right")
    c.setLineWidth(1.1)
    c.line(L, 577, R, 577)
    c.restoreState()


def footer(c, page):
    c.saveState()
    c.setStrokeGray(0.12)
    c.setLineWidth(0.45)
    c.line(L, 15, R, 15)
    ink(c, L, 6.7, "DEADSTICK  •  SIMULATION ONLY", 5.8, BOLD)
    ink(c, W / 2, 6.7, "COURSES °GRID   •   ALTITUDES FT MSL", 5.3, REGULAR, "center")
    ink(c, R, 6.7, page, 6.2, REGULAR, "right")
    c.restoreState()
