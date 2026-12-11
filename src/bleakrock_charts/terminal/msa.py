"""Facility-based minimum safe altitudes for the Deadstick terminal charts."""

import math

import numpy as np

from bleakrock_charts.data.catalog import TERMINAL
from bleakrock_charts.terminal.terrain import NM

LOCAL_RADIUS_NM = 12.5
LOCAL_BUFFER_NM = 2
REFERENCE_RADIUS_NM = 25
REFERENCE_BUFFER_NM = 4
ROC_FT = 1000


def merge_similar(sectors):
    """Combine adjacent sectors whose rounded altitudes differ by at most 300 ft."""
    while len(sectors) > 1:
        pairs = [
            (abs(s["altitude_ft"] - sectors[i - 1]["altitude_ft"]), i)
            for i, s in enumerate(sectors)
        ]
        difference, i = min(pairs)
        if difference > 300:
            break
        # Rotate the pair to the front, including a pair across grid north.
        first = (i - 1) % len(sectors)
        rotated = sectors[first:] + sectors[:first]
        a, b = rotated[:2]
        controlling = max((a, b), key=lambda s: s["controlling_top_ft"])
        sectors = [
            {**controlling, "start_deg": a["start_deg"], "end_deg": b["end_deg"]},
            *rotated[2:],
        ]
    if len(sectors) == 1:
        sectors[0].update(start_deg=0, end_deg=360)
    return sorted(sectors, key=lambda s: s["start_deg"])


def evaluate_msa(
    terrain,
    origin,
    ident,
    family,
    *,
    radius_nm=LOCAL_RADIUS_NM,
    buffer_nm=LOCAL_BUFFER_NM,
):
    """Evaluate full cells in the nominal sector, outer ring and side strips.

    The distance to an outward ray is perpendicular distance ahead of the
    station and distance to the station behind it. Extend each side strip to
    the buffered outer limit. The cell half-diagonal protects cells grazed by a boundary.
    """
    cx, cz = origin
    outer = (radius_nm + buffer_nm) * NM + terrain.margin
    x, z, _, tops, _ = terrain.window((cx - outer, cz - outer, cx + outer, cz + outer))
    dx, dz = x - cx, z - cz
    iz, ix = np.nonzero(dx * dx + dz * dz <= outer * outer)
    dx, dz = dx[ix], dz[iz, 0]
    heights = tops[iz, ix]
    if not heights.size or not np.isfinite(heights).all():
        return None
    bounds = (
        TERMINAL.msa_sector_boundaries_deg.get(ident, ())
        if family in ("VOR", "NDB")
        else ()
    )
    bearings = np.degrees(np.arctan2(dx, dz)) % 360 if bounds else None
    side = buffer_nm * NM + terrain.margin
    center_disk = dx * dx + dz * dz <= side * side
    buffers = {}
    for angle in bounds:
        sine, cosine = math.sin(math.radians(angle)), math.cos(math.radians(angle))
        forward = dx * sine + dz * cosine >= 0
        perpendicular = np.abs(dx * cosine - dz * sine)
        buffers[angle] = center_disk | (forward & (perpendicular <= side))
    sectors = []
    wedges = zip(bounds, bounds[1:] + bounds[:1]) if bounds else [(0, 360)]
    for start, end in wedges:
        if bounds:
            width = (end - start) % 360
            if width < 90:
                raise ValueError(
                    f"{ident}: MSA sector {start}–{end} narrower than 90 degrees"
                )
            inside = (bearings - start) % 360 <= width
            indices = np.flatnonzero(inside | buffers[start] | buffers[end])
            peak = indices[np.argmax(heights[indices])]
        else:
            peak = np.argmax(heights)
        high = float(heights[peak])
        sectors.append(
            {
                "start_deg": start,
                "end_deg": end,
                "altitude_ft": math.ceil((high + ROC_FT) / 100) * 100,
                "controlling_top_ft": round(high, 2),
                "controlling_cell": {
                    "x": float(x[ix[peak]]),
                    "z": float(z[iz[peak], 0]),
                },
            }
        )
    return {
        "facility": ident,
        "family": family,
        "x": cx,
        "z": cz,
        "radius_nm": radius_nm,
        "outer_buffer_nm": buffer_nm,
        "side_buffer_nm": buffer_nm,
        "clearance_ft": ROC_FT,
        "bearings": "Clockwise grid bearings FROM the facility",
        "sectors": merge_similar(sectors),
    }
