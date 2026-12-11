"""North-up terminal plan views. Coordinates are the simulator's metre grid."""

import itertools
import math

import numpy as np
from PIL import Image
from reportlab.lib.utils import ImageReader
from reportlab.pdfbase.pdfmetrics import stringWidth
from scipy.ndimage import map_coordinates, maximum_filter
from shapely.geometry import Point, box

from bleakrock_charts.terminal.plates.type import BOLD, ITALIC, REGULAR

NM = 1852.0
PALETTE = np.array(
    [
        [255, 255, 255],
        [249, 231, 216],
        [245, 213, 193],
        [239, 193, 167],
        [232, 172, 144],
        [218, 151, 123],
        [202, 132, 108],
    ],
    dtype=float,
)
LEADER_PT = 9  # a label set farther than this from its symbol gets a leader
LEVELS = np.array([2000, 4000, 6000, 8000, 10000, 14000])


def degree(value):
    return f"{round(value) % 360 or 360:03d}°"


def xy(obj):
    return obj["x"], obj["z"]


def direction(course):
    return np.array([math.sin(math.radians(course)), math.cos(math.radians(course))])


def holding_points(fix, hold):
    # At the fix the inbound leg ends and the first 180-degree turn starts.
    u = direction(hold["inbound_deg"])
    v = direction(
        hold["inbound_deg"] + (90 if hold["turns"].lower() == "right" else -90)
    )
    r, leg = 0.8 * NM, 2 * NM
    start = np.asarray(xy(fix))
    t = np.linspace(0, math.pi, 23)
    first = [start + r * (math.sin(a) * u + (1 - math.cos(a)) * v) for a in t]
    other = first[-1] - leg * u
    second = [other - r * (math.sin(a) * u + (1 - math.cos(a)) * v) for a in t]
    return first + second + [start]


class Plan:
    def __init__(self, canvas, rect, points, terrain):
        self.c = canvas
        _x, _y, w, h = self.rect = rect
        points = np.asarray(points)
        low, high = points.min(0), points.max(0)
        self.scale = min(
            (w - 92) / max(4 * NM, high[0] - low[0]),
            (h - 58) / max(4 * NM, high[1] - low[1]),
        )
        self.center = (low + high) / 2
        self.terrain = terrain
        self.used = []
        # Page centres of point symbols, so a label is never set nearer
        # another symbol than its own.
        self.symbols = []
        self.c.saveState()
        clip = self.c.beginPath()
        clip.rect(*rect)
        self.c.clipPath(clip, stroke=0)
        self.shade()

    def page(self, point):
        x, y, w, h = self.rect
        return (
            x + w / 2 + (point[0] - self.center[0]) * self.scale,
            y + h / 2 + (point[1] - self.center[1]) * self.scale,
        )

    def shade(self):
        left_edge, b, w, h = self.rect
        nx, ny = round(w * 2.3), round(h * 2.3)
        xs = self.center[0] + ((np.arange(nx) + 0.5) / nx - 0.5) * w / self.scale
        zs = self.center[1] + (0.5 - (np.arange(ny) + 0.5) / ny) * h / self.scale
        m = self.terrain
        x, z = np.meshgrid((xs - m.x0) / m.step, (zs - m.z0) / m.step)
        ground = (
            map_coordinates(m.elev, [z, x], order=1, mode="constant", cval=np.nan)
            * 3.28084
        )
        # Match only the exterior ocean edges covered by the terrain survey.
        for axis, outside, coords, edge in (
            (0, xs < m.x0, (zs - m.z0) / m.step, m.elev[:, 0]),
            (1, zs < m.z0, (xs - m.x0) / m.step, m.elev[0, :]),
        ):
            good = (coords >= 0) & (coords < len(edge) - 1)
            ocean = good & (edge[np.clip(coords.astype(int), 0, len(edge) - 1)] < 0)
            if axis == 0:
                ground[np.ix_(ocean, outside)] = 0
            else:
                ground[np.ix_(outside, ocean)] = 0
        if m.elev[0, 0] < 0:
            ground[np.ix_(zs < m.z0, xs < m.x0)] = 0
        coarse = np.zeros(ground.shape, dtype=bool)
        if m.envelope:
            env = m.envelope
            col = np.floor((xs - env["x0"]) / env["spacing_m"]).astype(int)
            row = np.floor((zs - env["z0"]) / env["spacing_m"]).astype(int)
            hh, ww = m.envelope_grid.shape
            valid = (row[:, None] >= 0) & (row[:, None] < hh) & (col >= 0) & (col < ww)
            if m.ocean_perimeter:
                ground[~valid] = 0
            cell_height = (
                m.envelope_grid[
                    np.ix_(np.clip(row, 0, hh - 1), np.clip(col, 0, ww - 1))
                ]
                * 3.28084
            )
            coarse = valid & ~np.isfinite(ground) & np.isfinite(cell_height)
            ground[coarse] = cell_height[coarse]
        masked = ~np.isfinite(ground)
        zval = np.nan_to_num(ground)
        band = np.searchsorted(LEVELS, zval)
        rgb = PALETTE[band].copy()
        dy, dx = np.gradient(zval)
        shade = np.clip((dy * 0.5 + dx * 0.7) / max(1, (xs[1] - xs[0])), -1, 1)
        rgb -= ((shade + 1) * 1.8 * (zval > LEVELS[0]))[:, :, None]
        contour = (band != np.roll(band, 1, axis=0)) | (
            band != np.roll(band, 1, axis=1)
        )
        contour[[0, -1], :] = False
        contour[:, [0, -1]] = False
        rgb[contour] = [188, 100, 72]
        rgb[zval <= 2] = [212, 235, 246]
        rows, cols = np.indices(masked.shape)
        rgb[masked] = [242, 242, 240]
        rgb[masked & ((rows + cols) % 20 < 2)] = [226, 226, 223]
        rgb[coarse & ((rows + cols) % 25 < 2)] *= 0.94
        im = Image.fromarray(np.uint8(np.clip(rgb, 0, 255)))
        self.c.drawImage(ImageReader(im), left_edge, b, w, h)
        self.displayed_bands = np.unique(band[(~masked) & (zval > 0)])
        self.has_gap = bool(masked.any() or coarse.any())
        # The highest shaded terrain in the frame, surveyed or coarse, so that
        # the approach plan never marks a lower spot as the highest point.
        shown = np.where(masked, -np.inf, zval)
        top = np.unravel_index(np.argmax(shown), shown.shape)
        self.highest = (
            (xs[top[1]], zs[top[0]]),
            math.ceil(shown[top]) if np.isfinite(shown[top]) else None,
            bool(coarse[top]),
        )
        peaks = (
            (~masked)
            & (~coarse)
            & (zval > 2000)
            & (zval == maximum_filter(zval, size=max(21, nx // 8)))
        )
        iz, ix = np.nonzero(peaks)
        self.peaks = [
            ((xs[ix[i]], zs[iz[i]]), math.ceil(zval[iz[i], ix[i]]))
            for i in np.argsort(zval[iz, ix])[::-1][:100]
        ]

    def line(self, points, width=1.3, dash=None, arrow=False):
        c = self.c
        pts = [self.page(p) for p in points]
        if len(pts) < 2:
            return
        c.saveState()
        c.setLineWidth(width)
        c.setLineJoin(1)
        if dash:
            c.setDash(dash)
        path = c.beginPath()
        path.moveTo(*pts[0])
        for p in pts[1:]:
            path.lineTo(*p)
        c.drawPath(path)
        if arrow:
            a, b = max(itertools.pairwise(pts), key=lambda pair: math.dist(*pair))
            if math.dist(a, b) > 15:
                self.arrow(a, b)
        c.restoreState()

    def arrow(self, a, b):
        delta = np.subtract(b, a)
        u = delta / np.linalg.norm(delta)
        v = np.array([-u[1], u[0]])
        tip = np.array(a) + 0.68 * delta
        path = self.c.beginPath()
        path.moveTo(*tip)
        for p in [tip - 6 * u + 2 * v, tip - 6 * u - 2 * v]:
            path.lineTo(*p)
        path.close()
        self.c.drawPath(path, fill=1, stroke=0)

    def label(self, center, lines, *, size=6, faint=False, offsets=None, owner=None):
        """Place a label clear of other type and symbols.

        With `owner` (the page position of the labelled symbol) the label
        must be unambiguous: clearly nearer its own symbol than any other
        symbol, and joined to it by a leader when set apart from it.
        """
        c = self.c
        xx, yy = center
        left_edge, b, w, h = self.rect
        fonts = [
            ITALIC if faint else (BOLD if i == 0 else REGULAR)
            for i in range(len(lines))
        ]
        tw = max(stringWidth(t, f, size) for t, f in zip(lines, fonts))
        th = len(lines) * (size + 1)
        if owner is not None and offsets is None:
            # Rings of positions around the symbol, nearest first; the
            # farther ones are joined to it by a leader.
            offsets = [
                (
                    math.cos(t) * (reach + tw / 2) - tw / 2,
                    math.sin(t) * (reach + th / 2) - th / 2,
                )
                for reach in (7.5, 11, 16, 23, 32)
                for t in (math.tau * k / 16 for k in range(16))
            ]
        offsets = offsets or [
            (5, 4),
            (-tw - 5, 4),
            (5, -th - 2),
            (-tw - 5, -th - 2),
            (8, 12),
            (-tw - 7, 12),
            (7, -th - 10),
            (-tw - 7, -th - 10),
        ]
        own = Point(owner) if owner is not None else None
        others = [
            Point(p)
            for p in self.symbols
            if own is None or own.distance(Point(p)) > 0.5
        ]
        candidates = []
        for order, (dx, dy) in enumerate(offsets):
            cx = np.clip(
                xx + dx, left_edge + 3, max(left_edge + 3, left_edge + w - tw - 4)
            )
            cy = np.clip(yy + dy, b + 3, max(b + 3, b + h - th - 4))
            bounds = box(cx - 1, cy - 1, cx + tw + 1, cy + th)
            overlap = sum(
                bounds.intersection(old).area
                for old in self.used
                if bounds.intersects(old)
            )
            score = overlap + 0.01 * order
            if own is not None:
                mine = bounds.distance(own)
                nearest = min((bounds.distance(o) for o in others), default=1e9)
                # Ambiguous: at least as near another symbol (with 3 pt grace).
                if nearest < mine + 3:
                    score += 1000
                score += 0.2 * mine
            candidates.append((score, overlap, cx, cy, bounds))
        score, overlap, cx, cy, bounds = min(candidates, key=lambda v: v[0])
        if faint and overlap > 0.5:
            return False
        self.used.append(bounds)
        if own is not None and bounds.distance(own) > LEADER_PT:
            edge = bounds.exterior.interpolate(bounds.exterior.project(own))
            c.saveState()
            c.setStrokeGray(0.1)
            c.setLineWidth(0.5)
            dx, dy = edge.x - own.x, edge.y - own.y
            d = math.hypot(dx, dy)
            start = 6 / d  # leave the symbol and its ticks clear
            c.line(own.x + dx * start, own.y + dy * start, edge.x, edge.y)
            c.restoreState()
        for i, (t, font) in enumerate(zip(lines, fonts)):
            txt = c.beginText(cx, cy + (len(lines) - 1 - i) * (size + 1) + 1)
            txt.setFont(font, size)
            txt.setTextRenderMode(1)
            c.saveState()
            c.setFillGray(0.22 if faint else 0)
            c.setStrokeColorRGB(1, 0.99, 0.94)
            c.setLineJoin(1)
            c.setLineWidth(1.05 if faint else 1.4)
            txt.textOut(t)
            txt.setTextRenderMode(0)
            c.drawText(txt)
            c.setFont(font, size)
            c.drawString(cx, cy + (len(lines) - 1 - i) * (size + 1) + 1, t)
            c.restoreState()
        return True

    def symbol(self, point, style):
        c = self.c
        x, y = self.page(point)
        c.saveState()
        c.setLineWidth(0.85)
        c.setFillGray(1)
        if style in ("VOR", "NDB"):
            if style == "NDB":
                c.setDash([0.6, 1.2])
                c.circle(x, y, 4, stroke=1, fill=1)
                c.setDash([])
                c.circle(x, y, 2.4)
            else:
                c.rect(x - 3.4, y - 3.4, 6.8, 6.8, fill=1)
                p = c.beginPath()
                for i in range(6):
                    a = i * math.pi / 3
                    (p.moveTo if i == 0 else p.lineTo)(
                        x + 3 * math.cos(a), y + 3 * math.sin(a)
                    )
                p.close()
                c.drawPath(p)
            c.setFillGray(0)
            c.circle(x, y, 0.8, fill=1, stroke=0)
        elif style == "airport":
            c.circle(x, y, 3.4, fill=1)
            for dx, dy in ((0, 1), (1, 0), (-1, 0), (0, -1)):
                c.line(x + dx * 3.4, y + dy * 3.4, x + dx * 5.6, y + dy * 5.6)
        else:
            p = c.beginPath()
            p.moveTo(x, y + 3.3)
            p.lineTo(x - 3, y - 2.1)
            p.lineTo(x + 3, y - 2.1)
            p.close()
            if style == "obstacle":
                c.setFillGray(1)
                c.line(x, y + 2, x, y + 5.5)
                c.line(x - 3.8, y - 2.1, x + 3.8, y - 2.1)
            c.drawPath(p, fill=1)
        c.restoreState()
        r = 5.6 if style == "airport" else 2.6
        self.used.append(box(x - r, y - r, x + r, y + r))
        self.symbols.append((x, y))

    def finish(self):
        c = self.c
        left_edge, b, w, h = self.rect
        shown_spots = 0
        for pt, alt in self.peaks:
            if self.label(self.page(pt), [f"• {alt:,}"], size=5.2, faint=True):
                shown_spots += 1
                if shown_spots >= 4:
                    break
        c.setFillGray(1)
        c.rect(left_edge + 2, b + 2, 54, 12, fill=1, stroke=0)
        c.setFillGray(0)
        length = next((n for n in (10, 5, 2, 1, 0.5) if n * NM * self.scale <= 32), 0.5)
        x1 = left_edge + 5
        x2 = x1 + length * NM * self.scale
        c.setLineWidth(0.65)
        c.line(x1, b + 6, x2, b + 6)
        for x in (x1, x2):
            c.line(x, b + 4, x, b + 8)
        c.setFont(REGULAR, 5)
        c.drawString(x2 + 2, b + 4, f"{length:g} NM")
        c.setFont(BOLD, 6)
        c.drawCentredString(left_edge + w - 9, b + h - 9, "N")
        c.line(left_edge + w - 9, b + h - 23, left_edge + w - 9, b + h - 11)
        c.line(left_edge + w - 9, b + h - 11, left_edge + w - 12, b + h - 17)
        c.restoreState()
        c.setLineWidth(0.65)
        c.rect(left_edge, b, w, h)
