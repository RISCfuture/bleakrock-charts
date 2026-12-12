"""Sectional VFR checkpoints and collocated VFR waypoints (CUG p. 33)."""

from reportlab.pdfbase.pdfmetrics import stringWidth

from bleakrock_charts.cartography.drawing import (
    INK,
    Label,
    fill,
    intersects,
    line,
    text,
)

PURPLE = "#9d629c"
SIZE = 6.5
FACE = "Helvetica-Bold"
SQUEEZE = 0.73
CODE_FACE = "Helvetica-BoldOblique"


def flag(c, x, y, dx=4, dy=16):
    """Thin staff with a two-lobed waving pennant, in printed points."""
    a, b = x + dx, y + dy
    line(c, x, y, a, b, PURPLE, 0.32)
    path = c.beginPath()
    path.moveTo(a, b)
    path.curveTo(a + 3, b + 1.1, a + 5, b - 4.4, a + 9.5, b - 3.4)
    path.curveTo(a + 5.6, b - 7.3, a + 2, b - 2.2, a - 3.5 * dx / dy, b - 3.5)
    path.close()
    fill(c, PURPLE)
    c.drawPath(path, fill=1, stroke=0)


def caption(c, x, y, name, ident):
    """Centre the name, underline and parenthesised identifier as one group."""
    for i, word in enumerate(reversed(name.split("\n"))):
        w = stringWidth(word, FACE, SIZE) * SQUEEZE
        c.saveState()
        c.translate(x, y + 7 * i)
        c.scale(SQUEEZE, 1)
        text(c, 0, 8, word, SIZE, INK, FACE, "center", 0.85)
        c.restoreState()
        line(c, x - w / 2, y + 6.7 + 7 * i, x + w / 2, y + 6.7 + 7 * i, INK, 0.72)
    text(c, x, y, f"({ident})", SIZE, INK, CODE_FACE, "center", 0.85)


def hit(point, mp, x0, y0, x1, y1):
    point.setdefault("hits", []).append(
        [
            round(v, 9)
            for v in (
                (x0 - mp.left) / mp.width,
                (mp.top - y1) / mp.height,
                (x1 - mp.left) / mp.width,
                (mp.top - y0) / mp.height,
            )
        ]
    )


class CheckpointLabel(Label):
    def __init__(self, mp, point, x, y):
        self.point = point
        self.mp = mp
        self.name = point["name"].upper()
        if point["ident"] in {"VPGMF", "VPTCR", "VPFLK"}:
            self.name = self.name.replace(" ", "\n")
        # Extra positions inside or alongside crowded compass roses. Offsets
        # are from the landmark to the lower left of its text in print points.
        self.preferred = {
            "VPTCR": [(-30.5, -43.5), (-30.5, -44), (3, -44)],
            "VPJLT": [(-33, 18), (-31, 19), (-29, 20), (-32, 22)],
            "VPFLK": [(19.5, 11), (19.5, 12)],
            "VPVGL": [(10, -10)],
            "VPGMF": [(-14.5, -39.5), (-14, -40)],
        }.get(point["ident"], [])
        super().__init__(
            x,
            y,
            [(self.name, SIZE, INK, FACE)],
            priority=70,
            required=True,
            nearby_offsets=(0, 2, 4, 7, 10, 13, 17, 21),
            gap=4,
            pad=0,
        )

    def dimensions(self):
        names = self.name.split("\n")
        return 1 + max(
            *(stringWidth(word, FACE, SIZE) * SQUEEZE for word in names),
            stringWidth(f"({self.point['ident']})", CODE_FACE, SIZE),
        ), 15.5 + 7 * (len(names) - 1)

    def paint(self, c, x, y, w, h):
        caption(c, x + w / 2, y + 1.3, self.name, self.point["ident"])
        hit(
            self.point,
            self.mp,
            *c.absolutePosition(x, y),
            *c.absolutePosition(x + w, y + h),
        )


def checkpoints(c, mp, points, labels):
    """Reserve the actual staff and pennant before placing facility text."""
    for point in points:
        x, y = mp.point(point["x"], point["z"])
        is_field = point["kind"] == "Airport"
        # Draw through the airport clip so the staff ends at the symbol outline.
        offset = {
            "Settlement": 1.8,
            "Mine": 1.2,
            "Fire tower": 2,
            "Lighthouse": 1.5,
            "River bend": 0,
            "Summit": 0.85,
            "Airport": 0,
        }.get(point["kind"], 1.4)
        y0 = y + offset
        rise = 22 if is_field else 16

        def position(dx):
            a, b = x + dx, y0 + rise
            head = (a - 1.5, b - 6, a + 10, b + 1.3)
            blocks = [head]
            for step in range(8 if is_field else 2, rise, 2):
                u = x + dx * step / rise
                blocks.append((u - 1, y0 + step - 1, u + 1, y0 + step + 1))
            cost = sum(
                10 if box == head else 1
                for box in blocks
                for other in labels.used
                if intersects(box, other)
            )
            return cost, blocks

        dx = min((5, -4, 8, -8, 2, -12, 12), key=lambda v: position(v)[0])
        _, blocks = position(dx)
        flag(c, x, y0, dx, rise)
        labels.used.extend(blocks)
        hit(point, mp, *blocks[0])
        hit(point, mp, min(x, x + dx) - 1.5, y0 - 1, max(x, x + dx) + 1.5, y0 + rise)
        if not is_field:
            labels.items.append(CheckpointLabel(mp, point, x, y))
