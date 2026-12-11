"""Sectional airport and radio-aid symbols and data blocks, in printed points."""

import math

from PIL import ImageFilter
from reportlab.lib.utils import ImageReader
from reportlab.pdfbase.pdfmetrics import stringWidth
from shapely import affinity
from shapely.geometry import LineString, Point
from shapely.ops import unary_union

from bleakrock_charts.cartography.drawing import (
    BLUE,
    MAGENTA,
    Label,
    fill,
    line,
    morse,
    morse_rows,
    morse_width,
    stroke,
    text,
)
from bleakrock_charts.frequencies import mhz

FT_PER_M = 1 / 0.3048
APT_RADIUS = 4.5
FREQ_SIZE = 6.5


def _runway_shape(site):
    paved = [
        r
        for r in site["runways"]
        if r["surface"].casefold() in ("paved", "asphalt", "concrete")
    ]
    if not any(r["length_m"] * FT_PER_M >= 1500 for r in paved):
        return [], False
    ends = []
    for r in paved:
        theta = math.radians(r["heading"])
        dx = r["length_m"] * 0.5 * math.sin(theta)
        dz = r["length_m"] * 0.5 * math.cos(theta)
        x = r.get("x", site.get("x", 0)) - site.get("x", 0)
        z = r.get("z", site.get("z", 0)) - site.get("z", 0)
        ends.append(((x - dx, z - dz), (x + dx, z + dz)))
    # Recenter the small cartographic pattern to preserve offsets and parallel
    # runways even if the scene's airport reference point lies at a terminal.
    pts = [p for pair in ends for p in pair]
    cx = (min(x for x, _ in pts) + max(x for x, _ in pts)) / 2
    cz = (min(z for _, z in pts) + max(z for _, z in pts)) / 2
    return [
        ((ax - cx, az - cz), (bx - cx, bz - cz)) for (ax, az), (bx, bz) in ends
    ], max(r["length_m"] * FT_PER_M for r in paved) >= 8070


# Approximate printed clearance, measured visually against the airport ring on
# the Anchorage sectional. Apply to the outline of each inked component.
EDGE_CLEARANCE = 0.48


def _path(c, shape, x=0, y=0):
    path = c.beginPath()
    for poly in shape.geoms if shape.geom_type == "MultiPolygon" else [shape]:
        for ring in [poly.exterior, *poly.interiors]:
            for i, (a, b) in enumerate(ring.coords):
                (path.moveTo if i == 0 else path.lineTo)(x + a, y + b)
            path.close()
    return path


def _airport_geometry(site, point_scale):
    pattern, long = _runway_shape(site)
    r = APT_RADIUS
    silhouette = Point(0, 0).buffer(r, quad_segs=48)
    if not pattern:
        ink = silhouette.difference(Point(0, 0).buffer(r - 1.25, quad_segs=48))
    else:
        extent = max(math.hypot(a, b) for pair in pattern for a, b in pair)
        scale = (
            (point_scale or 10 / max(extent, 1))
            if long
            else (r - 0.65) / max(extent, 1)
        )
        axes = [
            LineString([(a * scale, b * scale) for a, b in pair]) for pair in pattern
        ]
        if long:
            silhouette = unary_union([axis.buffer(1.25, cap_style=2) for axis in axes])
            r = extent * scale + 1.25
        slots = unary_union(
            [axis.buffer(0.4 if long else 0.49, cap_style=2) for axis in axes]
        )
        ink = silhouette.difference(slots)
        if site.get("vor"):
            scale = point_scale or 0
            vx = (site.get("vor_x", site.get("x", 0)) - site.get("x", 0)) * scale
            vy = (site.get("vor_z", site.get("z", 0)) - site.get("z", 0)) * scale
            ink = ink.difference(Point(vx, vy).buffer(0.8, quad_segs=20))
    if site.get("fuel_stock") and not long:
        ticks = unary_union(
            [
                LineString(
                    [(u * (r - 0.15), v * (r - 0.15)), (u * (r + 1.9), v * (r + 1.9))]
                ).buffer(0.825, cap_style=2)
                for u, v in ((0, 1), (1, 0), (0, -1), (-1, 0))
            ]
        )
        ink = ink.union(ticks)
        silhouette = silhouette.union(ticks)
        r += 1.9
    # Open airfields retain the underlying geography within the annulus.
    underprint = (silhouette if pattern else ink).buffer(EDGE_CLEARANCE)
    return ink, silhouette.buffer(EDGE_CLEARANCE), underprint, r


def draw_vfr_airport(c, x, y, site, point_scale=None):
    ink, _, _, r = _airport_geometry(site, point_scale)
    fill(c, MAGENTA)
    c.drawPath(_path(c, ink, x, y), stroke=0, fill=1, fillMode=0)
    return r


def _restore_tint(c, mp, base, x, y, shape):
    # Restore a locally filtered terrain sample in a contour-following clip.
    # Both sides of an open ring get a narrow break in crossing strokes.
    px, py = base.width / mp.width, base.height / mp.height
    a, b, d, e = shape.bounds
    left = math.floor((x + a - mp.left) * px) - 5
    right = math.ceil((x + d - mp.left) * px) + 5
    top = math.floor((mp.top - y - e) * py) - 5
    bottom = math.ceil((mp.top - y - b) * py) + 5
    patch = base.crop((left, top, right, bottom)).filter(ImageFilter.MedianFilter(5))
    c.saveState()
    c.clipPath(_path(c, shape, x, y), stroke=0, fillMode=0)
    c.drawImage(
        ImageReader(patch),
        mp.left + left / px,
        mp.top - bottom / py,
        (right - left) / px,
        (bottom - top) / py,
    )
    c.restoreState()


SECTIONAL_ROSE_RADIUS = 57


def _rose(c, x, y, r):
    c.saveState()
    stroke(c, BLUE, 0.75)
    c.circle(x, y, r, stroke=1, fill=0)
    for i in range(0, 360, 5):
        a = math.radians(i)
        u, v = math.sin(a), math.cos(a)
        tick = 3.9 if i % 30 == 0 else 2.7 if i % 10 == 0 else 1.5
        line(
            c,
            x + (r - tick) * u,
            y + (r - tick) * v,
            x + r * u,
            y + r * v,
            BLUE,
            0.75 if i % 30 == 0 else 0.48,
        )
        if i % 30 == 0:
            # A filled wedge lies inside the rim, with a short tail at 30° ticks.
            head = 3.8 if i == 0 else 2.8
            tx, ty = x + r * u, y + r * v
            bx, by = tx - head * u, ty - head * v
            tip = c.beginPath()
            tip.moveTo(tx, ty)
            tip.lineTo(bx + v * 1.05, by - u * 1.05)
            tip.lineTo(bx - v * 1.05, by + u * 1.05)
            tip.close()
            fill(c, BLUE)
            c.drawPath(tip, stroke=0, fill=1)
            c.saveState()
            c.translate(x + (r + 2.8) * u, y + (r + 2.8) * v)
            c.rotate(180 - i if 90 < i < 270 else -i)
            text(c, 0, -2.0, str(i // 10), 5.2, BLUE, "Helvetica-Bold", "center", 0.32)
            c.restoreState()
    # The zero radial identifies the north of the station's rose.
    line(c, x, y + 2, x, y + r, BLUE, 0.65)
    c.restoreState()


def _ndb_screen(c, x, y):
    """Stipple the LF footprint and knock it out over the airport; omit the central LF dot."""
    path = c.beginPath()
    for ring in range(1, 11):
        r = 1.0 + ring * 0.9
        n = round(2 * math.pi * r / 1.15)
        for i in range(n):
            a = 2 * math.pi * (i + 0.47 * (ring % 2)) / n
            xx, yy = x + math.sin(a) * r, y + math.cos(a) * r
            path.circle(xx, yy, 0.18)
    fill(c, MAGENTA)
    c.drawPath(path, stroke=0, fill=1)


def _formatted_frequency(value):
    return mhz(value)


class _NavLabel(Label):
    facility = True

    def __init__(self, x, y, site):
        self.site = site
        self.name = site["name"].upper()
        self.code = morse_rows(site["ident"])
        self.ink = BLUE if site.get("vor") else MAGENTA
        self.type_title = (
            site.get("charted_vor_kind", site.get("vor_kind", "VOR"))
            if site.get("vor")
            else ""
        )
        self.fragments = []
        if site.get("ndb"):
            self.fragments.append(
                (str(int(site["ndb"])), MAGENTA, "Helvetica-Bold", True)
            )
        if site.get("vor"):
            self.fragments.append(
                (_formatted_frequency(site["vor"]), BLUE, "Helvetica-Bold", True)
            )
        self.fragments.append((site["ident"], self.ink, "Helvetica", False))
        self.row_width = sum(
            stringWidth(s, f, FREQ_SIZE) * (0.84 if under else 1) + 2.6
            for s, _, f, under in self.fragments
        ) + morse_width(self.code, 0.8)
        super().__init__(
            x,
            y,
            [(self.name, 6.5, self.ink, "Helvetica")],
            border=self.ink,
            priority=96,
            pad=2.2,
            gap=13,
        )

    def dimensions(self):
        return max(self.row_width, stringWidth(self.name, "Helvetica", 6.5)) + 5.5, 21.6

    def paint(self, c, x, y, w, h):
        # Reserve actual coordinate space for the broken top border. No white mask.
        top = y + h - 2.2
        center = x + w / 2
        stroke(c, self.ink, 1.08)
        path = c.beginPath()
        if self.type_title:
            half = stringWidth(self.type_title, "Helvetica", 6.5) / 2 + 1
            path.moveTo(center + half, top)
        else:
            path.moveTo(x, top)
        path.lineTo(x + w, top)
        path.lineTo(x + w, y)
        path.lineTo(x, y)
        path.lineTo(x, top)
        if self.type_title:
            path.lineTo(center - half, top)
            text(
                c,
                center,
                top - 2.33,
                self.type_title,
                6.5,
                self.ink,
                "Helvetica",
                "center",
                0.45,
                weight_stroke=0.11,
            )
        else:
            path.close()
        # A fine pale edge separates plate rules from crossing detail. The
        # full interior remains transparent, including the broken top border.
        c.saveState()
        stroke(c, "#fffdf2", 1.55)
        c.setStrokeAlpha(0.68)
        c.drawPath(path, stroke=1, fill=0)
        c.restoreState()
        c.drawPath(path, stroke=1, fill=0)
        text(
            c,
            center,
            top - 8.1,
            self.name,
            6.5,
            self.ink,
            "Helvetica",
            "center",
            0.45,
            weight_stroke=0.11,
        )
        xx = center - self.row_width / 2
        for s, ink, font, underline in self.fragments:
            scale = 0.84 if underline else 1.0
            wid = stringWidth(s, font, FREQ_SIZE) * scale
            c.saveState()
            c.translate(xx, y + 2.0)
            c.scale(scale, 1)
            text(
                c,
                0,
                0,
                s,
                FREQ_SIZE,
                ink,
                font,
                halo=0.45,
                weight_stroke=0 if underline else 0.11,
            )
            c.restoreState()
            if underline:
                line(c, xx, y + 1.25, xx + wid, y + 1.25, ink, 0.72)
            xx += wid + 2.6
        morse(c, xx, y + 4.33, self.code, self.ink)


class _AirportLabel(Label):
    facility = True

    def __init__(self, x, y, site):
        self.title = site["name"].upper()
        if site.get("ident"):
            self.title += f" ({site['ident']})"
        elev = round(site["elevation_m"] * FT_PER_M)
        alt = f"minus {abs(elev)}" if elev < 0 else str(elev) if elev else "00"
        longest = max((r["length_m"] for r in site["runways"]), default=0)
        length = str(math.floor((longest * FT_PER_M + 30) / 100)) if longest else "–"
        lights = "*L" if site.get("runway_lighting") else "–"
        self.parts = [
            (alt, 5.5, "Helvetica-Oblique"),
            (lights, 6.5, "Helvetica"),
            (length, 6.5, "Helvetica"),
        ]
        if site.get("unicom_mhz"):
            self.parts.append(
                (_formatted_frequency(site["unicom_mhz"]), 5.5, "Helvetica-Oblique")
            )
        self.row_width = sum(
            stringWidth(s, f, n) * (1.24 if f == "Helvetica-Oblique" else 1)
            for s, n, f in self.parts
        ) + 2.5 * (len(self.parts) - 1)
        super().__init__(
            x,
            y,
            [(self.title, 6.5, MAGENTA, "Helvetica")],
            priority=98 if site.get("vor") else 85,
            pad=0.8,
            gap=8,
        )

    def dimensions(self):
        return max(
            stringWidth(self.title, "Helvetica", 6.5), self.row_width
        ) + 1.6, 16.8

    def paint(self, c, x, y, w, h):
        text(
            c,
            x + w / 2,
            y + h - 7.4,
            self.title,
            6.5,
            MAGENTA,
            "Helvetica",
            "center",
            0.65,
            weight_stroke=0.11,
        )
        xx = x + (w - self.row_width) / 2
        for s, n, f in self.parts:
            # The sectional's elevation and UNICOM figures are wide, sloped numerals.
            scale = 1.24 if f == "Helvetica-Oblique" else 1.0
            c.saveState()
            c.translate(xx, y + 0.85)
            c.scale(scale, 1)
            text(c, 0, 0, s, n, MAGENTA, f, halo=0.65, weight_stroke=0.11)
            c.restoreState()
            xx += stringWidth(s, f, n) * scale + 2.5


def draw_vfr_field_and_radios(c, x, y, site, scale):
    ink, footprint, _, radius = _airport_geometry(site, scale)
    if site.get("ndb"):
        nx = x + (site.get("ndb_x", site["x"]) - site["x"]) * scale
        ny = y + (site.get("ndb_z", site["z"]) - site["z"]) * scale
        c.saveState()
        clip = _path(c, footprint, x, y)
        clip.rect(nx - 12, ny - 12, 24, 24)
        c.clipPath(clip, stroke=0, fillMode=0)
        _ndb_screen(c, nx, ny)
        c.restoreState()
    fill(c, MAGENTA)
    c.drawPath(_path(c, ink, x, y), stroke=0, fill=1, fillMode=0)
    if site.get("vor"):
        dx = (site.get("vor_x", site["x"]) - site["x"]) * scale
        dy = (site.get("vor_z", site["z"]) - site["z"]) * scale
        if not _runway_shape(site)[0] or not footprint.covers(Point(dx, dy)):
            stroke(c, BLUE, 0.65)
            c.circle(x + dx, y + dy, 1.05, stroke=1, fill=0)
    return radius


def draw_vfr_facilities(c, mp, airports, labels, base):
    fields = [site for site in airports if site.get("kind") != "Isolated"]
    footprints = []
    for site in fields:
        x, y = mp.point(site["x"], site["z"])
        _, footprint, underprint, _ = _airport_geometry(site, mp.scale)
        _restore_tint(c, mp, base, x, y, underprint)
        footprints.append(affinity.translate(footprint, x, y))
    clip = _path(c, unary_union(footprints)) if footprints else c.beginPath()
    clip.rect(mp.left, mp.bottom, mp.width, mp.height)
    c.saveState()
    c.clipPath(clip, stroke=0, fillMode=0)
    for site in fields:
        if site.get("vor"):
            x, y = mp.point(site.get("vor_x", site["x"]), site.get("vor_z", site["z"]))
            _rose(c, x, y, SECTIONAL_ROSE_RADIUS)
            # The common map label engine already reserves the rose perimeter.
            for dist in range(8, SECTIONAL_ROSE_RADIUS, 5):
                labels.protect(x, y + dist, 1.5)
    c.restoreState()
    for site in fields:
        x, y = mp.point(site["x"], site["z"])
        radius = draw_vfr_field_and_radios(c, x, y, site, mp.scale)
        labels.facilities.append((x, y, radius))
        labels.protect(x, y, radius + 0.5)
        labels.items.append(_AirportLabel(x, y, site))
        if site.get("vor") or site.get("ndb"):
            labels.items.append(_NavLabel(x, y, site))
    return clip
