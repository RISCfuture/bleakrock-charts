"""FAA sectional-style terrain, hydrography and cultural lettering for World2."""

import math

import numpy as np
from PIL import ImageColor
from reportlab.pdfbase.pdfmetrics import stringWidth

from bleakrock_charts.cartography.drawing import (
    INK,
    Label,
    fill,
    intersects,
    line,
    stroke,
    text,
)
from bleakrock_charts.cartography.names import cultural_sites, settlement_sites
from bleakrock_charts.cartography.terrain import (
    CONTOUR_FT,
    METRES_PER_FOOT,
    TINTS,
    highest_measured,
    peaks,
)

RELIEF_INK = INK
WATER_INK = "#337ca4"
CONTOUR_INK = "#55524a"


def _bounds(cx, cy, width, height, angle=0):
    radians = math.radians(angle)
    co, si = abs(math.cos(radians)), abs(math.sin(radians))
    half_x = (width * co + height * si) / 2
    half_y = (width * si + height * co) / 2
    return cx - half_x, cy - half_y, cx + half_x, cy + half_y


def _within(box, frame):
    return (
        box[0] >= frame[0]
        and box[1] >= frame[1]
        and box[2] <= frame[2]
        and box[3] <= frame[3]
    )


def _range_name(c, mp, record, labels):
    # Extended features are labeled across their area. Character spacing is a
    # PDF text property so that the searchable name retains its actual spelling.
    cx, cy = mp.point(record["x"], record["z"])
    s = record["name"].upper()
    size, tracking = 8.0, 1.0
    w = stringWidth(s, "Helvetica", size) + (len(s) - 1) * tracking
    angle = record.get("angle", 0)
    placements = []
    for distance in (0, 8, 16, 24, 32):
        for direction in range(0, 360, 45):
            theta = math.radians(direction)
            px, py = cx + distance * math.cos(theta), cy + distance * math.sin(theta)
            bounds = _bounds(px, py, w + 2, size + 1, angle)
            if _within(bounds, mp.frame):
                overlap = sum(
                    (min(bounds[2], r[2]) - max(bounds[0], r[0]))
                    * (min(bounds[3], r[3]) - max(bounds[1], r[1]))
                    for r in labels.used
                    if intersects(bounds, r)
                )
                placements.append((overlap, distance, direction, px, py, bounds))
        if any(place[0] == 0 for place in placements):
            break
    if not placements:
        return False
    _, _, _, cx, cy, box = min(placements)
    c.saveState()
    c.translate(cx, cy)
    c.rotate(angle)
    fill(c, "#000000")
    c.setFillAlpha(0.36)
    t = c.beginText(-w / 2, -size * 0.33)
    t.setFont("Helvetica", size)
    t.setCharSpace(tracking)
    t.setTextRenderMode(0)
    t.textOut(s)
    c.drawText(t)
    c.restoreState()
    labels.used.append(box)
    return True


def _geographical_names(c, mp, features, labels):
    for f in features:
        name = f["name"]
        x, y = mp.point(f["x"], f["z"])
        angle = f.get("angle", 0)
        if name in ("Whitecrest Peaks", "Skylark Plains"):
            _range_name(c, mp, f, labels)
            continue
        if f["kind"] == "water" or name in ("Flint Marsh", "Foolscap Glacier"):
            # The hydrographic plate includes marshes and glaciers.
            color, font, size = WATER_INK, "Helvetica-Oblique", 7
            if name.endswith(("Bay", "Inlet", "Lake")):
                size = 7.5
        else:
            color, font, size = RELIEF_INK, "Helvetica", 6.5
            name = name.upper()
            if f["kind"] == "island":
                size = 7.2
            angle = 0
        if f.get("source") == "fictional":
            name += "*"
        labels.items.append(
            Label(
                x,
                y,
                [(name, size, color, font)],
                priority=49,
                nearby_offsets=(0, 3, 7, 12, 18),
                gap=1.2,
                pad=0.5,
                angle=angle,
                centered=True,
            )
        )


def _cultural_marks(c, mp, data, labels):
    for village, sites in (
        (True, settlement_sites(data)),
        (False, cultural_sites(data)),
    ):
        for site in sites:
            x, y = mp.point(site["x"], site["z"])
            if not _within(_bounds(x, y, 5, 5), mp.frame):
                continue
            fill(c, INK)
            stroke(c, INK, 0.43)
            if village:
                c.circle(x, y, 1.8, stroke=1, fill=0)
            elif site["property"] == "Mine":
                # Crossed tools denote a mining site. No excavation outline
                # or shaft footprint is implied by this point symbol.
                for sign in (-1, 1):
                    line(
                        c,
                        x - sign * 1.2,
                        y - 1.45,
                        x + sign * 1.12,
                        y + 1.08,
                        INK,
                        0.45,
                    )
                    line(
                        c, x + sign * 0.38, y + 1.65, x + sign * 1.7, y + 0.5, INK, 0.55
                    )
            else:
                c.rect(x - 1.44, y - 1.44, 2.88, 2.88, fill=1, stroke=0)
            labels.protect(x, y, 2)
            labels.items.append(
                Label(
                    x,
                    y,
                    [(site["name"], 6.5 if village else 5.5, INK, "Helvetica")],
                    priority=55 if village else 30,
                    gap=2.6,
                    pad=0.4,
                )
            )


def _high_point(c, mp, high, labels):
    xx, yy = mp.point(high["x"], high["z"])
    s = str(high["elevation_ft"])
    width = stringWidth(s, "Helvetica-Oblique", 8)
    positions = [
        (xx + 2.2, yy + 1.8),
        (xx - width - 2.2, yy + 1.8),
        (xx + 2.2, yy - 7.8),
        (xx - width - 2.2, yy - 7.8),
    ]
    for x, y in positions:
        box = (x - 0.6, y - 0.9, x + width + 1, y + 6.9)
        if _within(box, mp.frame) and not any(intersects(box, b) for b in labels.used):
            break
    fill(c, "#ffffff")
    c.rect(box[0], box[1], box[2] - box[0], box[3] - box[1], stroke=0, fill=1)
    text(c, x, y, s, 8, INK, "Helvetica-Oblique")
    fill(c, INK)
    c.circle(xx, yy, 1.44, stroke=0, fill=1)
    labels.protect(xx, yy, 1.44)
    labels.used.append(box)


def add_vfr_topography(c, mp, data, elevation, features, labels):
    """Draw measured spot/cultural marks and register their names for placement."""
    terrain = data["terrain"]
    high = highest_measured(elevation, terrain, mp.bounds)
    if high and high["elevation_m"] > 0:
        _high_point(c, mp, high, labels)
    _geographical_names(c, mp, features, labels)
    _cultural_marks(c, mp, data, labels)
    for x, z, ft in peaks(elevation, terrain, mp.bounds):
        # A coarser display grid can have a slightly different summit location.
        if high and math.hypot(x - high["x"], z - high["z"]) <= max(
            700, 3 * terrain["spacing"]
        ):
            continue
        xx, yy = mp.point(x, z)
        fill(c, INK)
        c.circle(xx, yy, 0.90, stroke=0, fill=1)
        labels.protect(xx, yy, 0.9)
        labels.items.append(
            Label(
                xx,
                yy,
                [(str(ft), 6, INK, "Helvetica-Oblique")],
                priority=17,
                gap=1.5,
                pad=0.35,
            )
        )


def _sample(source, terrain, x, z):
    """Bilinear height at (x,z). A nonfinite corner invalidates the cell."""
    s = terrain["spacing"]
    u = (np.asarray(x) - terrain["x0"]) / s
    v = (np.asarray(z) - terrain["z0"]) / s
    rows, cols = source.shape
    if rows < 2 or cols < 2:
        return np.full(np.broadcast_shapes(u.shape, v.shape), np.nan)
    valid = (u >= 0) & (u < cols - 1) & (v >= 0) & (v < rows - 1)
    i = np.floor(np.nan_to_num(u, nan=0).clip(0, cols - 2)).astype(int)
    j = np.floor(np.nan_to_num(v, nan=0).clip(0, rows - 2)).astype(int)
    a, b = u - i, v - j
    h = (1 - b) * ((1 - a) * source[j, i] + a * source[j, i + 1]) + b * (
        (1 - a) * source[j + 1, i] + a * source[j + 1, i + 1]
    )
    return np.where(valid, h, np.nan)


def _profile_values(source, terrain, summit, direction, extent):
    """Find true contour intersections down one side of a measured summit."""
    x, z, _ = summit
    dx, dz = direction
    step = min(48.0, terrain["spacing"] * 2)
    offsets = np.arange(0, extent, step)
    values = _sample(source, terrain, x + dx * offsets, z + dz * offsets)
    interval = METRES_PER_FOOT * CONTOUR_FT
    u, v = values[:-1], values[1:]
    crossings = np.flatnonzero(
        np.isfinite(u)
        & np.isfinite(v)
        & (u >= interval)
        & (np.floor(u / interval) > np.floor(v / interval))
    )
    if not len(crossings):
        return []
    # A series of finer bisections keeps each anchor on the same bilinear
    # surface used by the plate, even when the diagonal crosses cell edges.
    lo, hi = offsets[crossings], offsets[crossings + 1]
    levels = np.floor(u[crossings] / interval) * CONTOUR_FT
    for _ in range(12):
        mid = (lo + hi) / 2
        above = (
            _sample(source, terrain, x + dx * mid, z + dz * mid)
            >= levels * METRES_PER_FOOT
        )
        lo, hi = np.where(above, mid, lo), np.where(above, hi, mid)
    pos = (lo + hi) / 2
    return list(zip(x + dx * pos, z + dz * pos, levels.astype(int)))


def contour_candidates(elevation, terrain, bounds, scale):
    """Return measured, locally straight contour label sites in map metres."""
    source = np.asarray(elevation)
    spacing = terrain["spacing"]
    summits = peaks(source, terrain, bounds)
    if not summits:
        return []
    extent = min(
        16000, max(2500, min(bounds[2] - bounds[0], bounds[3] - bounds[1]) / 13)
    )
    # NW flank first, then adjacent flanks when a name or chart symbol occupies it.
    bearings = [
        (-0.7071, 0.7071),
        (-0.9397, 0.3420),
        (-0.3420, 0.9397),
        (0.9397, -0.3420),
    ]
    sites = []
    for flank, direction in enumerate(bearings):
        for peakno, summit in enumerate(summits):
            sites.extend(
                (x, z, level, flank, peakno)
                for x, z, level in _profile_values(
                    source, terrain, summit, direction, extent
                )
            )
    if not sites:
        return []
    x, z, levels, flanks, peaknums = np.asarray(sites).T
    # A moderate baseline captures the contour direction at the printed type size.
    hstep = max(spacing, 1.5 / scale)
    east = (
        _sample(source, terrain, x + hstep, z) - _sample(source, terrain, x - hstep, z)
    ) / (2 * hstep)
    north = (
        _sample(source, terrain, x, z + hstep) - _sample(source, terrain, x, z - hstep)
    ) / (2 * hstep)
    slope = np.hypot(east, north)
    tx = -north / np.maximum(slope, 0.0001)
    tz = east / np.maximum(slope, 0.0001)
    half = np.where(levels < 1000, 4.5, np.where(levels < 10000, 5.8, 7.0)) / scale
    d1 = _sample(source, terrain, x + tx * half, z + tz * half)
    d2 = _sample(source, terrain, x - tx * half, z - tz * half)
    bend = np.maximum(
        np.abs(d1 - levels * METRES_PER_FOOT), np.abs(d2 - levels * METRES_PER_FOOT)
    )
    bend = bend * scale / np.maximum(slope, 0.0001)
    # Keep the label away from partial-source joins where measured contours are
    # feathered into the game's coarser graphic relief.
    minx, minz = terrain["x0"], terrain["z0"]
    maxx = minx + (source.shape[1] - 1) * spacing
    maxz = minz + (source.shape[0] - 1) * spacing
    edge = np.minimum.reduce([x - minx, z - minz, maxx - x, maxz - z])
    guard = 4300 if terrain.get("basemap_bounds") else 2 * spacing
    valid = np.isfinite(bend) & (slope > 0.015) & (bend < 1.25) & (edge > guard)
    # Avoid softened contour artwork next to interior gaps in other tile layouts.
    if np.isnan(source).any() and guard > 2 * spacing:
        radius = math.ceil(guard / spacing)
        for i in np.flatnonzero(valid):
            r, c = round((z[i] - minz) / spacing), round((x[i] - minx) / spacing)
            if not np.isfinite(
                source[r - radius : r + radius + 1, c - radius : c + radius + 1]
            ).all():
                valid[i] = False
    output = []
    for i in np.flatnonzero(valid):
        angle = (math.degrees(math.atan2(tz[i], tx[i])) + 90) % 180 - 90
        priority = (
            int(flanks[i]),
            int(levels[i]) % 1000 != 0,
            int(peaknums[i]),
            float(bend[i]),
        )
        output.append((priority, float(x[i]), float(z[i]), int(levels[i]), angle))
    return sorted(output)


def draw_contour_values(c, mp, elevation, terrain, labels):
    """Draw in-contour numerals after aviation labels have occupied their boxes."""
    candidates = contour_candidates(elevation, terrain, mp.bounds, mp.scale)
    marks = []
    for _, x, z, level, angle in candidates:
        cx, cy = mp.point(x, z)
        s = str(level)
        w = stringWidth(s, "Helvetica-Oblique", 4.5)
        box = _bounds(cx, cy, w + 3, 6, angle)
        if not _within(box, mp.frame) or any(intersects(box, b) for b in labels.used):
            continue
        if any(
            math.hypot(cx - a, cy - b) < (82 if level == h else 27) for a, b, h in marks
        ):
            continue
        # Knock out the line under its value with a small mask in the local
        # hypsometric tint. No contour numbers are inferred from the island PNG.
        tint = next(color for start, color in reversed(TINTS) if level >= start)
        s0 = terrain["spacing"]
        ex, wx, nz, sz = _sample(
            elevation, terrain, [x + s0, x - s0, x, x], [z, z, z + s0, z - s0]
        )
        east, south = 1.55 * (ex - wx) / (2 * s0), 1.55 * (sz - nz) / (2 * s0)
        light = (0.7071 + 0.5 * (east + south)) / math.sqrt(
            1 + east * east + south * south
        )
        tint_rgb = np.clip(
            np.array(ImageColor.getrgb(tint)) + 54 * (light - 0.7071), 0, 255
        ).astype(int)
        tint = "#{:02x}{:02x}{:02x}".format(*tuple(tint_rgb))
        c.saveState()
        c.translate(cx, cy)
        c.rotate(angle)
        fill(c, tint)
        c.roundRect(-w / 2 - 0.6, -2.1, w + 1.2, 4.2, 0.6, stroke=0, fill=1)
        text(c, 0, -1.5, s, 4.5, CONTOUR_INK, "Helvetica-Oblique", "center")
        c.restoreState()
        labels.used.append(box)
        marks.append((cx, cy, level))
    return len(marks)
