"""Shared lettering and marginal furniture for the kneeboard-size plates.

Every plate keeps its lettering and linework at least MARGIN (0.25 in) inside
the trim. The heading follows the Jeppesen airport and approach chart legends
(Introduction to Jeppesen Navigation Charts, PDF pp. 71 and 76): identifiers
at the top left, the geographic location at the top right, and the chart
index number in an oval at the centre, with the revision to its left and the
effective date to its right. The footer repeats the full edition line with
the game build.

Plate bodies sit between BOTTOM (the footer rule) and TOP (the heading rule),
and between L and R.
"""

from fractions import Fraction

from reportlab.lib.colors import HexColor
from reportlab.pdfbase import pdfmetrics

from bleakrock_charts.branding import copyright_link, draw_mark, update_link
from bleakrock_charts.edition import ChartEdition
from bleakrock_charts.fonts import register_faces
from bleakrock_charts.frequencies import mhz  # noqa: F401  (re-exported for plates)

W, H = 396, 612
MARGIN = 18  # 0.25 in from the trim to any lettering or linework
L, R = MARGIN, W - MARGIN
TOP = 568.5  # heading rule; plate bodies start below it
BOTTOM = 33  # two rows of marginal information above the quarter-inch trim
REGULAR, BOLD, ITALIC, BOLD_ITALIC = (
    "BleakrockTerminal-" + face for face in ("Regular", "Bold", "Italic", "BoldItalic")
)
register_faces(REGULAR, BOLD, ITALIC, BOLD_ITALIC)

PREVIEW = ChartEdition(None, None, "unknown")
FRACTIONS = {(1, 4): "¼", (1, 2): "½", (3, 4): "¾"}


def ink(c, x, y, s, size=8, font=REGULAR, align="left", color="#151515"):
    c.setFillColor(HexColor(color) if isinstance(color, str) else color)
    c.setFont(font, size)
    draw = {
        "left": c.drawString,
        "center": c.drawCentredString,
        "right": c.drawRightString,
    }
    draw[align](x, y, str(s))


def radio_frequency(value, family):
    """The tuning number for a navaid: whole kHz for an NDB, MHz otherwise."""
    return f"{float(value):g}" if family == "NDB" else mhz(value)


def feet(n):
    """Feet with the Jeppesen prime and no thousands comma: 4994′."""
    return f"{round(n)}′"


def vis_text(sm):
    """Statute-mile visibility in Jeppesen notation: 1¾, ½, 2½, 3.

    Quarters use the fraction glyphs. Other sixteenths, which US minima do not
    use, fall back to a spaced slash fraction.
    """
    n = Fraction(float(sm)).limit_denominator(16)
    whole, rest = divmod(n.numerator, n.denominator)
    if not rest:
        return str(whole)
    part = Fraction(rest, n.denominator)
    glyph = FRACTIONS.get((part.numerator, part.denominator))
    if glyph:
        return (str(whole) if whole else "") + glyph
    return (f"{whole} " if whole else "") + f"{part.numerator}/{part.denominator}"


def ceiling_vis(ceiling_ft, vis_sm):
    """Jeppesen ceiling–visibility pair without units: 800-2½.

    Without a ceiling only the visibility is printed, as in a "1" take-off
    minimum.
    """
    if ceiling_ft is None:
        return vis_text(vis_sm)
    return f"{round(ceiling_ft)}-{vis_text(vis_sm)}"


def grid_position(x_m, z_m):
    """The game-grid equivalent of a latitude and longitude: N2.41 W11.07.

    Kilometres north (or south) and east (or west) of the simulator origin,
    to the nearest 10 m, northing first as Jeppesen prints latitude first.
    """
    ns = ("N" if z_m >= 0 else "S") + f"{abs(z_m) / 1000:.2f}"
    ew = ("E" if x_m >= 0 else "W") + f"{abs(x_m) / 1000:.2f}"
    return f"{ns} {ew}"


def edition_of(c, edition=None, a=None):
    """The edition for a plate: explicit, then the book's, then a preview."""
    return (
        edition
        or getattr(c, "chart_edition", None)
        or (a or {}).get("edition")
        or PREVIEW
    )


def effective_text(edition):
    """Jeppesen prints the effective date in mixed case: Eff 15 Dec 26."""
    if not edition.effective:
        return "Not for release"
    day, month, year = edition.date_text().split()
    return f"Eff {int(day)} {month.title()} {year}"


def revision_text(edition):
    return edition.revision_text()


def fit(text, font, size, width):
    """The largest size up to `size` at which `text` fits in `width`."""
    return min(size, width / max(1e-6, pdfmetrics.stringWidth(text, font, 1)))


def header(c, a, index, title, edition=None, layout="approach"):
    """Jeppesen chart heading.

    layout="airport" (10-9 series, legend p. 71): ident, Apt Elev and grid
    position at the left; location with the airport name below at the right.
    layout="approach" (legend p. 76): ident with the airport name below at
    the left; location with the procedure title below at the right.
    """
    edition = edition_of(c, edition, a)
    c.saveState()
    c.setStrokeGray(0.08)
    c.setLineWidth(0.75)
    ident = a["ident"]
    ink(c, L, 584.5, ident, 11, BOLD)
    location = a["name"].upper() + ", BLEAKROCK"
    ink(c, R, 584.5, location, fit(location, BOLD, 10, 150), BOLD, "right")
    if layout == "airport":
        elev = feet(a["elevation_m"] / 0.3048)
        ink(c, L, 576, "Apt Elev", 6, ITALIC)
        x = L + pdfmetrics.stringWidth("Apt Elev ", ITALIC, 6)
        ink(c, x, 576, elev, 8, BOLD)
        ink(c, L, 570.5, grid_position(a["x"], a["z"]), 5.6, REGULAR)
        under = a["name"].upper()
        size = fit(under, BOLD, 8.2, 150)
    else:
        name = a["name"].upper()
        ink(c, L, 573, name, fit(name, BOLD, 8.2, 112), BOLD)
        under = title or ""
        size = fit(under, BOLD, 10.5, 150)
    if under:
        ink(c, R, 572, under, size, BOLD, "right")
    # Oval and dates, centred like the Jeppesen logo group.
    cx = W / 2
    ink(c, cx, 586.5, "BLEAKROCK", 6, BOLD, "center")
    c.setLineWidth(0.8)
    c.roundRect(cx - 17, 571.5, 34, 12, 6)
    ink(c, cx, 574.3, index, fit(index, BOLD, 8.8, 28), BOLD, "center")
    ink(c, cx - 20, 574.5, revision_text(edition), 5.6, BOLD, "right")
    eff = effective_text(edition)
    width = pdfmetrics.stringWidth(eff, BOLD, 5.6)
    c.setFillGray(0.08)
    c.rect(cx + 20, 573, width + 4, 7.4, stroke=0, fill=1)
    ink(c, cx + 22, 574.6, eff, 5.6, BOLD, color="#ffffff")
    c.setLineWidth(1.1)
    c.line(L, TOP, R, TOP)
    c.restoreState()


def footer(c, page, edition=None):
    """Boundary line: disclaimer, the full edition line and the page number.

    The full line (REV, EFF and BUILD together) is what tools/edition.py reads
    back from every page, so it stays in one run of text here even though the
    heading repeats the revision and effective date around the index oval.
    """
    edition = edition_of(c, edition)
    c.saveState()
    c.setStrokeGray(0.12)
    c.setLineWidth(0.45)
    c.line(L, BOTTOM, R, BOTTOM)
    upper, lower = 27.5, 19.5
    draw_mark(c, L, MARGIN, 13)
    ink(c, L + 18, upper, "DEADSTICK  •  SIMULATION ONLY", 5.6, BOLD)
    copyright_link(c, L + 18, lower, REGULAR, 6, edition)
    middle = L + 128
    ink(c, middle, upper, edition.line(), 5.8)
    ink(c, middle, lower, "Updates", 5.8, BOLD)
    update_link(c, middle + 26, lower, REGULAR, 6)
    ink(c, R - 18, upper, "COURSES °GRID", 5.6, REGULAR, "right")
    ink(c, R - 18, lower, "ALT FT MSL", 5.6, REGULAR, "right")
    ink(c, R, 22.5, page, 8, BOLD, "right")
    c.restoreState()
