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


MERGE_FT = 300


def merge_similar(sectors):
    """Combine adjacent sectors whose rounded altitudes differ by at most 300 ft.

    A merged sector takes the highest member altitude. Merging is not
    transitive: a sector joins a neighbour only while the merged altitude stays
    within 300 ft of every member's own value, so 5,000/5,300/5,600 ft leaves
    5,600 ft beside a merged 5,300 ft sector rather than one 5,600 ft circle.
    """
    groups = [
        {**s, "_low": s["altitude_ft"], "_high": s["altitude_ft"]} for s in sectors
    ]
    while len(groups) > 1:
        # (spread of the merged group, start index of the pair). A pair at
        # index i joins groups i-1 and i, including the pair across grid north.
        # With exactly two groups both pairs are the same pair.
        pairs = [
            (
                max(g["_high"], groups[i - 1]["_high"])
                - min(g["_low"], groups[i - 1]["_low"]),
                i,
            )
            for i, g in enumerate(groups[: 1 if len(groups) == 2 else None])
        ]
        spread, i = min(pairs)
        if spread > MERGE_FT:
            break
        # Rotate the pair to the front, including a pair across grid north.
        first = (i - 1) % len(groups)
        rotated = groups[first:] + groups[:first]
        a, b = rotated[:2]
        controlling = max((a, b), key=lambda s: s["controlling_top_ft"])
        groups = [
            {
                **controlling,
                "start_deg": a["start_deg"],
                "end_deg": b["end_deg"],
                "altitude_ft": max(a["altitude_ft"], b["altitude_ft"]),
                "_low": min(a["_low"], b["_low"]),
                "_high": max(a["_high"], b["_high"]),
            },
            *rotated[2:],
        ]
    merged = [
        {k: v for k, v in g.items() if k not in ("_low", "_high")} for g in groups
    ]
    if len(merged) == 1:
        merged[0].update(start_deg=0, end_deg=360)
    return sorted(merged, key=lambda s: s["start_deg"])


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
