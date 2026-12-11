"""Register the installed MapGenerator maximum-elevation tables to World2."""

import math

import numpy as np


def registered_cells(generator, terrain, peaks):
    """Undo the game's display rounding, then check registration against native peaks."""
    xmin, zmin, xmax, _ = terrain["basemap_bounds"]
    pixel = (xmax - xmin) / generator["TerrainDimension"]
    # GameTime.normalTimeScale used by MapGenerator.RegisterHeight.
    dx = generator["MetresPerLongitude"] / 6
    dy = generator["MetresPerLatitude"] / 6
    lon0, lat0 = generator["LongitudeCorner"], generator["LatitudeCorner"]
    cells = {}
    for p in generator["MEF"]:
        lon = p["x"] / math.floor(dx / pixel) + lon0 - 0.5
        half_lat = 2 * (p["y"] / math.floor(dy / pixel) + lat0 - 0.25)
        if abs(lon - round(lon)) > 0.002 or abs(half_lat - round(half_lat)) > 0.002:
            continue
        key = round(lon), round(half_lat)
        x = xmin + (key[0] - lon0) * dx
        z = zmin + (key[1] / 2 - lat0) * dy
        # MapGenerator adds 300 feet to ground when writing the displayed MEF.
        h = p["z"] - 300
        if math.isfinite(h):
            bounds = (x, z, x + dx, z + dy / 2)
            cells[bounds] = max(cells.get(bounds, -math.inf), h)
    comparisons = []
    s = terrain["spacing"]
    for (x, z, ex, ez), ground in cells.items():
        a, b = math.floor((x - terrain["x0"]) / s), math.floor((z - terrain["z0"]) / s)
        c, d = math.ceil((ex - terrain["x0"]) / s), math.ceil((ez - terrain["z0"]) / s)
        if a < 0 or b < 0 or c >= peaks.shape[1] or d >= peaks.shape[0]:
            continue
        native = float(np.max(peaks[b:d, a:c])) / 0.3048
        if math.isfinite(native):
            comparisons.append((native, ground))
    if len(comparisons) < 25:
        return {}, {}
    native, estimated = np.transpose(comparisons)
    if np.ptp(estimated) == 0:
        return {}, {}
    correlation = float(np.corrcoef(native, estimated)[0, 1])
    if correlation < 0.99:
        return {}, {}
    return cells, dict(
        overlap_cells=len(native),
        correlation=correlation,
        max_underestimate_ft=round(float(max(native - estimated)), 1),
    )


def combine_maps(generators, terrain, peaks):
    cells, sources = {}, []
    for name, generator in generators:
        local, stats = registered_cells(generator, terrain, peaks)
        if not stats:
            continue
        sources.append({"scene": name, **stats})
        for bounds, value in local.items():
            cells[bounds] = max(value, cells.get(bounds, -math.inf))
    if not sources:
        return {}
    # Cushion exceeds the largest observed shortfall by at least 500 feet.
    margin = max(
        1000,
        100 * math.ceil((max(s["max_underestimate_ft"] for s in sources) + 500) / 100),
    )
    return dict(
        sources=sources,
        allowance_ft=margin,
        cells=[[*b, v] for b, v in sorted(cells.items())],
    )
