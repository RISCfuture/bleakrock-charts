"""Shared artwork, PDF credits and the permanent update address."""

from functools import cache
from importlib.resources import files
from xml.etree import ElementTree

from reportlab.graphics import renderPDF
from reportlab.graphics.shapes import Drawing
from reportlab.graphics.svgpath import SvgPath
from reportlab.lib.colors import HexColor
from reportlab.pdfbase.pdfmetrics import stringWidth

AUTHOR = "Tim Morgan"
AUTHOR_URL = "https://tim.codes/"
ATLAS = "https://riscfuture.github.io/bleakrock-charts/"


def copyright_line(edition):
    year = f"{edition.effective.year} " if edition.effective else ""
    return f"© {year}{AUTHOR}"


def credit_document(c, edition):
    c.setAuthor(AUTHOR)
    c.setSubject(f"{copyright_line(edition)} · Chart updates at {ATLAS}")


@cache
def _artwork():
    # Use the standalone mark's viewBox, with the SVG vertical axis reversed.
    svg = ElementTree.fromstring(
        files("bleakrock_charts.data").joinpath("app-icon.svg").read_bytes()
    )
    x, y, width, height = map(float, svg.attrib["viewBox"].split())
    drawing = Drawing(width, height)
    drawing.translate(-x, height + y)
    drawing.scale(1, -1)
    for path in svg:
        drawing.add(
            SvgPath(
                path.attrib["d"],
                fillColor=HexColor(path.get("fill"))
                if path.get("fill") != "none"
                else None,
                strokeColor=HexColor(path.get("stroke"))
                if path.get("stroke")
                else None,
                strokeWidth=float(path.get("stroke-width", 0)),
                strokeLineJoin=1,
            )
        )
    return drawing


def draw_mark(c, x, y, size):
    """Draw the app mark in points, keeping print linework vector at any zoom."""
    mark = _artwork()
    c.saveState()
    c.translate(x, y)
    c.scale(size / mark.width, size / mark.height)
    renderPDF.draw(mark, c, 0, 0)
    c.restoreState()


def _link(c, x, y, font, size, text, url):
    c.saveState()
    c.setFont(font, size)
    c.setFillColor(HexColor("#164b6c"))
    c.drawString(x, y, text)
    end = x + stringWidth(text, font, size)
    c.linkURL(url, (x, y - size * 0.3, end, y + size), relative=1, thickness=0)
    c.restoreState()


def copyright_link(c, x, y, font, size, edition):
    """Link just the name, leaving the copyright and year in plain ink."""
    prefix = copyright_line(edition).removesuffix(AUTHOR)
    c.saveState()
    c.setFont(font, size)
    c.setFillColor(HexColor("#151515"))
    c.drawString(x, y, prefix)
    c.restoreState()
    _link(c, x + stringWidth(prefix, font, size), y, font, size, AUTHOR, AUTHOR_URL)


def update_link(c, x, y, font, size):
    """Print a complete URL for paper copies and link its text in the PDF."""
    _link(c, x, y, font, size, ATLAS, ATLAS)
