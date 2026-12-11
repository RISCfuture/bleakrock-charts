"""Terrain and shoreline plates for the Deadstick VFR and IFR charts.

The raster is a grid of samples, in metres above the in-game ocean plane.
Row zero is the southern edge. Bounds describe the outer edges of the chart
image. Terrain outside the source grid and nonfinite cells are uncharted.
"""

import math
from functools import lru_cache

import numpy as np
from PIL import Image, ImageColor, ImageFilter
from scipy.ndimage import distance_transform_edt, maximum_filter

METRES_PER_FOOT = 0.3048
CONTOUR_FT = 500
# IAC 2 §3.8.2.2.1 and Appendix 3 (A-16): basic, intermediate and auxiliary
# contours are all solid .006" lines. The FAA has no heavier index contour.
CONTOUR_WIDTH_PT = 0.006 * 72
CONTOUR_OPACITY = 0.72
# Lower edge of each band in feet. Colors sampled from the FAA Chart
# Users' Guide elevation scale and Juneau sectional.
TINTS = (
    (0, "#deeac4"),
    (1000, "#cfdfb0"),
    (2000, "#fff6db"),
    (3000, "#f8eab9"),
    (5000, "#f3d58c"),
    (7000, "#e4be9a"),
    (9000, "#f1b57f"),
    (12000, "#b68f40"),
)
WATER = "#d8e8f6"
SHORE = "#78abca"
IFR_WATER = "#fcfdfc"
IFR_LAND = "#ffffff"
# Alaska L-1 uses stepped, green water lining along its coasts.
IFR_SHORE_BANDS = ("#b8d3c3", "#c7dcd0", "#d7e6dd", "#e8f0eb")
NO_DATA = "#f1f1ef"
NO_DATA_LINE = "#d7d8d5"


def _rgb(hex_color):
    return np.array(ImageColor.getrgb(hex_color), dtype=np.float32)


def _axis_sample(coordinates, count):
    within = (coordinates >= 0) & (coordinates <= count - 1)
    bounded = np.clip(coordinates, 0, count - 1)
    low = np.floor(bounded).astype(np.intp)
    high = np.minimum(low + 1, count - 1)
    return low, high, (bounded - low).astype(np.float32), within


def _interpolate(start, end, fraction):
    # An exact source sample remains valid beside a missing tile.
    with np.errstate(invalid="ignore"):
        blend = (1 - fraction) * start + fraction * end
    return np.where(fraction == 0, start, np.where(fraction == 1, end, blend))


def _sample_rows(source, x_lookup, indices_z):
    left, right, fx, inside_x = x_lookup
    low, high, fz, inside_z = _axis_sample(indices_z, source.shape[0])
    bottom = _interpolate(source[np.ix_(low, left)], source[np.ix_(low, right)], fx)
    top = _interpolate(source[np.ix_(high, left)], source[np.ix_(high, right)], fx)
    heights = _interpolate(bottom, top, fz[:, None]).astype(np.float32, copy=False)
    heights[~inside_z] = np.nan
    heights[:, ~inside_x] = np.nan
    heights[~np.isfinite(heights)] = np.nan
    return heights


def _slope(heights, axis):
    if heights.shape[axis] == 1:
        return np.zeros_like(heights)
    # Unknown neighboring cells cannot supply a gradient at the coverage edge.
    return np.nan_to_num(np.gradient(heights, axis=axis), nan=0.0)


def _vfr_plate(heights, metres_x, metres_y, line_scale, pixels_per_point=None):
    grad_x = _slope(heights, 1)
    grad_south = _slope(heights, 0)
    dry = np.nan_to_num(heights, nan=0)
    palette = np.array([_rgb(color) for _, color in TINTS])
    band_edges = np.array([feet * METRES_PER_FOOT for feet, _ in TINTS[1:]])
    rgb = palette[np.searchsorted(band_edges, dry, side="right")]

    # Lambert shading. The light is northwest of the chart, at 45 degrees.
    east = 1.55 * grad_x / metres_x
    south = 1.55 * grad_south / metres_y
    light = (0.7071 + 0.5 * (east + south)) / np.sqrt(1 + east * east + south * south)
    rgb += (54 * (light - 0.7071))[..., None]

    # Estimate distance to an elevation isoline in image pixels. This keeps
    # stroke width independent of terrain slope and antialiases thin contours.
    rise = np.hypot(grad_x, grad_south)
    divisor = np.maximum(rise, 0.0001)
    interval = CONTOUR_FT * METRES_PER_FOOT
    nearest = np.rint(dry / interval)
    distance = np.abs(dry - nearest * interval) / divisor
    # Box-filtered coverage of a line of the specified printed width.
    half_width = CONTOUR_WIDTH_PT * (pixels_per_point or line_scale) / 2
    coverage = np.clip(0.5 + half_width - distance, 0, 1)
    opacity = coverage * CONTOUR_OPACITY * (nearest >= 1) * (rise > 0.0001)
    rgb += (_rgb("#625e52") - rgb) * opacity[..., None]

    wet = dry <= 0
    rgb[wet] = _rgb(WATER)
    distance = np.abs(dry) / divisor
    coast = np.clip(0.55 + 0.64 * line_scale - distance, 0, 1) * (rise > 0.0001)
    coast *= maximum_filter(wet, size=3) & maximum_filter(heights > 0, size=3)
    rgb += (_rgb(SHORE) - rgb) * coast[..., None]
    return rgb


def _ifr_plate(land, wet, line_scale):
    rgb = np.full((*land.shape, 3), 255, dtype=np.uint8)
    rgb[wet] = _rgb(IFR_WATER)
    if land.any() and wet.any():
        # Distance to measured land. Missing coverage does not create coasts.
        distance = distance_transform_edt(~land)
        band_width = 2.35 * line_scale
        for n, color in enumerate(IFR_SHORE_BANDS):
            mask = (
                wet & (distance > n * band_width) & (distance <= (n + 1) * band_width)
            )
            rgb[mask] = _rgb(color)
    return rgb


def _bitmap_wet(rgb):
    r, g, b = np.moveaxis(rgb.astype(np.int16), -1, 0)
    # World2 deliberately adds independent grain to the RGB channels. The
    # ocean's red deficit survives it even where green slightly exceeds blue.
    return (b >= g - 12) & (b > r + 20)


def _ocean_surrounds(bitmap):
    # Extend the ocean only when the actual source is water on all four edges.
    scan = np.asarray(bitmap.resize((256, 256), Image.Resampling.BOX))
    wet = _bitmap_wet(scan)
    return bool(wet[0].all() and wet[-1].all() and wet[:, 0].all() and wet[:, -1].all())


@lru_cache(maxsize=1)
def _terrain_lut():
    # Approximate unshadowed RGB from the original World2 cartographic bitmap.
    # Its baked relief darkens a band while retaining its hue. Fit a ray per
    # band, allowing a reduced brightness; smooth weights retain antialiasing.
    colors = np.array(
        [
            (164, 188, 142),
            (146, 180, 123),
            (255, 255, 205),
            (236, 216, 135),
            (220, 175, 91),
            (218, 163, 85),
            (147, 112, 63),
        ],
        dtype=np.float32,
    )
    target = np.array([_rgb(TINTS[i][1]) for i in (0, 1, 2, 3, 4, 5, 7)])
    size = 33
    blue, green, red = np.meshgrid(*([np.linspace(0, 255, size)] * 3), indexing="ij")
    samples = np.stack((red, green, blue), axis=-1).astype(np.float32).reshape(-1, 3)
    scale = np.clip((samples @ colors.T) / (colors * colors).sum(axis=1), 0.12, 1.035)
    residual = samples[:, None, :] - scale[..., None] * colors
    error = (residual**2).sum(axis=-1) + 22 * (1 - scale) ** 2
    weights = np.exp(-(error - error.min(axis=1, keepdims=True)) / 46)
    weights /= weights.sum(axis=1, keepdims=True)
    corrected = weights @ target + (85 * (weights * (scale - 1)).sum(axis=1))[:, None]
    # Bake a blue shoreline into the VFR plate from the game's coast ink.
    sea = _bitmap_wet(samples)
    shore = np.clip((205 - samples[:, 1]) / 75, 0, 1)
    corrected[sea] = _rgb(WATER) + shore[sea, None] * (_rgb(SHORE) - _rgb(WATER))
    table = np.clip(corrected / 255, 0, 1).ravel()
    return ImageFilter.Color3DLUT(size, table, channels=3)


def _cartographic_strip(bitmap, bitmap_bounds, edges, pixels):
    bx0, bz0, bx1, bz1 = bitmap_bounds
    left, south, right, north = edges
    w, h = bitmap.size
    box = (
        (left - bx0) * w / (bx1 - bx0),
        (bz1 - north) * h / (bz1 - bz0),
        (right - bx0) * w / (bx1 - bx0),
        (bz1 - south) * h / (bz1 - bz0),
    )
    # Rendering a strip keeps memory independent of the physical page size.
    return bitmap.transform(
        pixels,
        Image.Transform.EXTENT,
        box,
        resample=Image.Resampling.BILINEAR,
        fillcolor=(165, 207, 223),
    )


def make_base(
    elevation, terrain, bounds, pixels, kind, basemap=None, pixels_per_point=None
):
    """Return a north-up RGB PIL image for the indicated world-coordinate bounds.

    ``pixels_per_point`` (the raster's dpi / 72) sizes the contour lines to
    their printed width. Without it, a width proportional to the image is used.
    """
    if kind not in ("vfr", "ifr"):
        raise ValueError("kind must be 'vfr' or 'ifr'")
    width, height = map(int, pixels)
    xmin, zmin, xmax, zmax = bounds
    spacing = float(terrain["spacing"])
    source = np.asarray(elevation)
    if (
        width < 1
        or height < 1
        or spacing <= 0
        or xmax <= xmin
        or zmax <= zmin
        or source.ndim != 2
        or min(source.shape) < 1
    ):
        raise ValueError(
            "terrain, spacing, bounds and pixel dimensions must have positive extent"
        )
    metres_x, metres_y = (xmax - xmin) / width, (zmax - zmin) / height
    x = (xmin - terrain["x0"] + (np.arange(width) + 0.5) * metres_x) / spacing
    x_lookup = _axis_sample(x, source.shape[1])
    line_scale = max(0.8, min(3.2, min(width, height) / 1330))
    blend_width = min(100, max(4, round(4200 / math.sqrt(metres_x * metres_y))))
    halo = (
        math.ceil(len(IFR_SHORE_BANDS) * 2.35 * line_scale) + 1 if kind == "ifr" else 1
    )
    bitmap_bounds = terrain.get("basemap_bounds")
    if basemap is not None and bitmap_bounds is None:
        raise ValueError("the full-island basemap requires terrain['basemap_bounds']")
    if basemap is not None:
        basemap = basemap.convert("RGB") if basemap.mode != "RGB" else basemap
        basemap = basemap.filter(ImageFilter.GaussianBlur(0.85))
        ocean_surrounds = _ocean_surrounds(basemap)
        if kind == "vfr":
            halo = max(halo, blend_width + 1)
        bx0, bz0, bx1, bz1 = bitmap_bounds
        world_x = xmin + (np.arange(width) + 0.5) * metres_x
    image = Image.new("RGB", (width, height))
    stripe_height = max(16, min(160, 500000 // width))
    for start in range(0, height, stripe_height):
        end = min(height, start + stripe_height)
        # The halo keeps shoreline bands and hillshade continuous across strips.
        a, b = max(0, start - halo), min(height, end + halo)
        rows = np.arange(a, b)
        z = (zmax - terrain["z0"] - (rows + 0.5) * metres_y) / spacing
        heights = _sample_rows(source, x_lookup, z)
        unknown = ~np.isfinite(heights)
        land, wet = heights > 0, heights <= 0
        fallback = None
        if basemap is not None and unknown.any():
            edges = (xmin, zmax - b * metres_y, xmax, zmax - a * metres_y)
            source_strip = _cartographic_strip(
                basemap, bitmap_bounds, edges, (width, b - a)
            )
            if ocean_surrounds:
                fallback = unknown.copy()
            else:
                world_z = zmax - (rows + 0.5) * metres_y
                in_x = (world_x >= bx0) & (world_x <= bx1)
                in_z = (world_z >= bz0) & (world_z <= bz1)
                fallback = unknown & in_z[:, None] & in_x
            bitmap_wet = _bitmap_wet(np.asarray(source_strip))
            wet |= fallback & bitmap_wet
            land |= fallback & ~bitmap_wet
            unknown = unknown & ~fallback
        if kind == "vfr":
            rgb = _vfr_plate(heights, metres_x, metres_y, line_scale, pixels_per_point)
            if fallback is not None:
                tinted = np.asarray(source_strip.filter(_terrain_lut()))
                # Feather relief detail at the limit of the measured tiles.
                # Keep measured shoreline positions on either side of a join.
                if fallback.any():
                    amount = np.clip(
                        1 - distance_transform_edt(~fallback) / blend_width, 0, 1
                    )
                    same_surface = bitmap_wet == (heights <= 0)
                    amount *= same_surface | fallback
                    tinted = tinted.copy()
                    open_sea = bitmap_wet & ~maximum_filter(~bitmap_wet, size=3)
                    tinted[open_sea] = _rgb(WATER)
                    rgb += (tinted - rgb) * amount[..., None]
        else:
            rgb = _ifr_plate(land, wet, line_scale)
        if unknown.any():
            # Align hatch phase across all stripes and distinguish unmeasured
            # territory from both the sea and low-lying terrain.
            period = max(8, round(12 * line_scale))
            hatch = (rows[:, None] + np.arange(width)) % period < max(
                1, round(line_scale)
            )
            rgb[unknown] = _rgb(NO_DATA)
            rgb[unknown & hatch] = _rgb(NO_DATA_LINE)
        visible = np.clip(rgb[start - a : end - a], 0, 255).astype(np.uint8)
        image.paste(Image.fromarray(visible), (0, start))
    return image


def highest_measured(elevation, terrain, bounds=None):
    """Return the highest supported measurement, limited to the specified bounds."""
    exact = terrain.get("native_highest")
    if exact is not None:
        x, z, h = (float(exact[k]) for k in ("x", "z", "elevation_m"))
        if np.isfinite([x, z, h]).all() and (
            bounds is None
            or (bounds[0] <= x <= bounds[2] and bounds[1] <= z <= bounds[3])
        ):
            return {
                "x": x,
                "z": z,
                "elevation_m": h,
                "elevation_ft": round(h / METRES_PER_FOOT),
                "native": True,
            }
    source = np.asarray(elevation)
    x0, z0, spacing = (float(terrain[key]) for key in ("x0", "z0", "spacing"))
    rows, cols = source.shape
    r0, c0 = 0, 0
    if bounds:
        r0 = max(0, math.ceil((bounds[1] - z0) / spacing))
        c0 = max(0, math.ceil((bounds[0] - x0) / spacing))
        rows = min(rows, math.floor((bounds[3] - z0) / spacing) + 1)
        cols = min(cols, math.floor((bounds[2] - x0) / spacing) + 1)
    best = None
    for row in range(r0, rows, 256):
        block = source[row : min(row + 256, rows), c0:cols]
        if not block.size or not np.isfinite(block).any():
            continue
        valid = np.where(np.isfinite(block), block, -np.inf)
        r, c = np.unravel_index(np.argmax(valid), valid.shape)
        h = float(valid[r, c])
        if best is None or h > best["elevation_m"]:
            best = {
                "x": float(x0 + (c0 + c) * spacing),
                "z": float(z0 + (row + r) * spacing),
                "elevation_m": h,
                "elevation_ft": round(h / METRES_PER_FOOT),
                "native": spacing == terrain.get("native_spacing_m"),
            }
    return best


def _native_summit(maxima, row, col):
    """Highest native sample in the four closed cells around a lattice point."""
    block = maxima[max(0, row - 1) : row + 1, max(0, col - 1) : col + 1]
    if block.size == 0 or not np.isfinite(block).any():
        return None
    return float(np.nanmax(block))


def peaks(elevation, terrain, bounds, maxima=None):
    """Select spatially separated, measured terrain maxima, as (x, z, feet MSL).

    The display lattice locates each summit. When ``maxima`` (the cache's
    closed-cell native maxima, terrain.npz ``max_elevation``) is supplied, the
    charted value is the highest native sample next to that lattice point, so
    a narrow summit is not understated by the coarser display grid.
    """
    source = np.asarray(elevation)
    xmin, zmin, xmax, zmax = bounds
    x0, z0, spacing = (float(terrain[key]) for key in ("x0", "z0", "spacing"))
    distance = max(1800.0, min(xmax - xmin, zmax - zmin) / 12)
    # Pool actual elevations and retain the original source position of each
    # maximum. Even a narrow summit survives thinning to the chart scale.
    step = max(1, round(distance / (3 * spacing)))
    col_start = max(0, math.ceil((xmin - x0) / spacing))
    row_start = max(0, math.ceil((zmin - z0) / spacing))
    col_stop = min(source.shape[1], math.floor((xmax - x0) / spacing) + 1)
    row_stop = min(source.shape[0], math.floor((zmax - z0) / spacing) + 1)
    candidates = []
    for r in range(row_start, row_stop, step):
        for c in range(col_start, col_stop, step):
            patch = source[r : min(r + step, row_stop), c : min(c + step, col_stop)]
            if patch.size == 0 or not np.isfinite(patch).any():
                continue
            rr, cc = np.unravel_index(np.nanargmax(patch), patch.shape)
            row, col = r + rr, c + cc
            h = float(source[row, col])
            if h < 500 * METRES_PER_FOOT or not math.isfinite(h):
                continue
            # Reject a shoulder at a block edge or at a missing tile boundary.
            radius = max(1, step // 2)
            if (
                min(row, col, source.shape[0] - row - 1, source.shape[1] - col - 1)
                < radius
            ):
                continue
            neighborhood = source[
                row - radius : row + radius + 1, col - radius : col + radius + 1
            ]
            if not np.isfinite(neighborhood).all() or np.max(neighborhood) > h:
                continue
            if np.min(neighborhood) == h:
                continue
            x, z = x0 + float(col) * spacing, z0 + float(row) * spacing
            candidates.append((x, z, h))
            if maxima is not None:
                h = max(h, _native_summit(maxima, row, col) or h)
            candidates.append((x, z, h))
    chosen = []
    for x, z, h in sorted(candidates, key=lambda item: -item[2]):
        if all((x - a) ** 2 + (z - b) ** 2 >= distance**2 for a, b, _ in chosen):
            chosen.append((x, z, round(h / METRES_PER_FOOT)))
    return chosen


# Maximum Elevation Figures: IAC 2 §3.9.8.7 (pp. 3-83 to 3-85), CUG p. 12.
MEF_VERTICAL_ERROR_FT = 100
MEF_OBSTACLE_ALLOWANCE_FT = 200


def round_up_hundred(feet):
    """Raise to the next 100 ft level; an exact hundred is already a level."""
    return int(math.ceil(round(feet, 3) / 100) * 100)


def terrain_mef(terrain_ft):
    """Natural terrain controls: + vertical error + uncharted obstacles."""
    return round_up_hundred(
        terrain_ft + MEF_VERTICAL_ERROR_FT + MEF_OBSTACLE_ALLOWANCE_FT
    )


def obstruction_mef(top_ft):
    """A man-made obstruction controls: its top + vertical error."""
    return round_up_hundred(top_ft + MEF_VERTICAL_ERROR_FT)


def mef_value(terrain_ft=None, obstruction_tops_ft=()):
    """The MEF for one quadrangle, or None over open water without obstacles.

    An obstruction governs only when it lies more than 200 ft above the
    highest terrain, which is exactly when its figure exceeds the terrain's.
    """
    figures = [obstruction_mef(top) for top in obstruction_tops_ft]
    if terrain_ft is not None and terrain_ft > 0:
        figures.append(terrain_mef(terrain_ft))
    return max(figures, default=None)


def _unmeasured_land(nan_x, nan_z, bitmap, basemap_bounds):
    """Whether the island bitmap (an RGB array) shows land at any unmeasured
    sample. Without a bitmap, any unmeasured sample counts as possible land."""
    if not len(nan_x):
        return False
    if bitmap is None or basemap_bounds is None:
        return True
    bx0, bz0, bx1, bz1 = basemap_bounds
    h, w = bitmap.shape[:2]
    inside = (nan_x >= bx0) & (nan_x <= bx1) & (nan_z >= bz0) & (nan_z <= bz1)
    if not inside.any():
        return False
    cols = np.clip(((nan_x[inside] - bx0) / (bx1 - bx0) * w).astype(int), 0, w - 1)
    rows = np.clip(((bz1 - nan_z[inside]) / (bz1 - bz0) * h).astype(int), 0, h - 1)
    return bool((~_bitmap_wet(bitmap[rows, cols])).any())


def maximum_elevation_figures(
    elevation, terrain, cells, obstructions=(), maxima=None, basemap=None
):
    """MEF for each quadrangle ``(x0, z0, x1, z1)`` in world metres.

    Terrain comes from ``maxima`` (closed-cell native maxima) where supplied,
    else from the display grid. ``obstructions`` are (x, z, top_ft) of every
    built structure. A quadrangle whose land is partly unmeasured cannot be
    assured, so it is reported with ``reliable`` False and no figure.
    """
    source = np.asarray(maxima if maxima is not None else elevation)
    x0, z0, s = (float(terrain[k]) for k in ("x0", "z0", "spacing"))
    rows, cols = source.shape
    bitmap = None if basemap is None else np.asarray(basemap.convert("RGB"))
    stride = 4
    out = []
    for qx0, qz0, qx1, qz1 in cells:
        if maxima is not None:
            # Closed native cell maxima: index r covers [r, r + 1] grid steps.
            r0, r1 = math.floor((qz0 - z0) / s), math.ceil((qz1 - z0) / s)
            c0, c1 = math.floor((qx0 - x0) / s), math.ceil((qx1 - x0) / s)
        else:
            # Display lattice points inside the quadrangle.
            r0, r1 = math.ceil((qz0 - z0) / s), math.floor((qz1 - z0) / s) + 1
            c0, c1 = math.ceil((qx0 - x0) / s), math.floor((qx1 - x0) / s) + 1
        r0, c0, r1, c1 = max(0, r0), max(0, c0), min(rows, r1), min(cols, c1)
        block = source[r0:r1, c0:c1] if r1 > r0 and c1 > c0 else np.empty((0, 0))
        finite = np.isfinite(block)
        high_m = float(np.max(block[finite])) if finite.any() else None
        terrain_ft = high_m / METRES_PER_FOOT if high_m is not None else None
        covered = block.size and finite.all()
        reliable = True
        if not covered:
            # Missing tiles or the area beyond the source grid.
            grid_r, grid_c = np.mgrid[
                math.ceil((qz0 - z0) / s) : math.floor((qz1 - z0) / s) + 1 : stride,
                math.ceil((qx0 - x0) / s) : math.floor((qx1 - x0) / s) + 1 : stride,
            ]
            lattice_r, lattice_c = grid_r.ravel(), grid_c.ravel()
            inside = (
                (lattice_r >= 0)
                & (lattice_r < rows)
                & (lattice_c >= 0)
                & (lattice_c < cols)
            )
            unknown = ~inside
            unknown[inside] = ~np.isfinite(source[lattice_r[inside], lattice_c[inside]])
            reliable = not _unmeasured_land(
                x0 + lattice_c[unknown] * s,
                z0 + lattice_r[unknown] * s,
                bitmap,
                terrain.get("basemap_bounds"),
            )
        tops = [
            top
            for x, z, top in obstructions
            if qx0 <= x < qx1 and qz0 <= z < qz1 and top is not None
        ]
        value = mef_value(terrain_ft, tops) if reliable else None
        out.append(
            {
                "cell": (qx0, qz0, qx1, qz1),
                "terrain_ft": None if terrain_ft is None else round(terrain_ft),
                "obstruction_ft": max(tops, default=None),
                "mef_ft": value,
                "reliable": reliable,
            }
        )
    return out
