"""Reduce a local Deadstick survey to a browser-sized terrain profile grid."""

import argparse
import gzip
import json
from pathlib import Path

import numpy as np
from PIL import Image
from scipy.ndimage import gaussian_filter, median_filter

from bleakrock_charts.cartography.terrain import METRES_PER_FOOT, TINTS, _bitmap_wet

STEP = 64  # metres
ESTIMATED = 0x8000
OUTPUT = Path(__file__).resolve().parents[1] / "site/map/profile-terrain.bin"


def cell_peaks(source, factor):
    """Aggregate closed native cell maxima, retaining even narrow summits."""
    h, w = (n - 1 for n in source.shape)
    if h % factor or w % factor:
        raise ValueError("Survey does not align with profile cells")
    return (
        source[:-1, :-1].reshape(h // factor, factor, w // factor, factor).max((1, 3))
    )


def relief_estimate(rgb, peaks):
    """Learn the blurred, shaded map's elevation bands from its surveyed overlap.

    The demo omits the northern and eastern terrain tiles. A regional maximum
    alone cannot tell us where a ridge crosses a route. Use local map colours
    to estimate relief there, retaining a distinct quality bit on every cell.
    """
    h, w = rgb.shape[:2]
    mean = rgb.reshape(h // 2, 2, w // 2, 2, 3).mean((1, 3), dtype=np.float32)
    index = (mean.astype(np.int32) // 4) @ [4096, 64, 1]
    overlap = index[: peaks.shape[0], : peaks.shape[1]].ravel()

    def histogram(weights):
        counts = np.bincount(overlap, weights, minlength=64**3)
        return gaussian_filter(counts.astype(float).reshape(64, 64, 64), 0.7).ravel()

    lookup = histogram(peaks.ravel()) / np.maximum(histogram(None), 1e-8)
    # Reject individual contour ink, shadows and map grain before smoothing.
    relief = gaussian_filter(median_filter(lookup[index], size=5), 1.6)
    relief[_bitmap_wet(mean)] = 0
    return relief


def build(cache):
    data = json.loads((cache / "data.json").read_bytes())
    t = data["terrain"]
    west, south, east, north = t["basemap_bounds"]
    with Image.open(cache / "island.png") as image:
        rgb = np.asarray(image.convert("RGB"))[::-1]  # south first
    if (
        (t["x0"], t["z0"]) != (west, south)
        or STEP % t["spacing"]
        or rgb.shape[:2] != ((north - south) * 2 / STEP, (east - west) * 2 / STEP)
    ):
        raise ValueError("Unrecognized survey registration")
    with np.load(cache / "terrain.npz") as archive:
        peaks = cell_peaks(archive["max_elevation"], int(STEP / t["spacing"]))
    peaks = np.maximum(peaks / METRES_PER_FOOT, 0)
    estimated = relief_estimate(rgb, peaks)
    # Cap extrapolation with the game's registered regional ground maxima.
    xs = west + (np.arange(estimated.shape[1]) + 0.5) * STEP
    zs = south + (np.arange(estimated.shape[0]) + 0.5) * STEP
    for x0, z0, x1, z1, top in t["map_maxima"]["cells"]:
        a, b = np.searchsorted(xs, [x0, x1])
        c, d = np.searchsorted(zs, [z0, z1])
        region = estimated[c:d, a:b]
        np.minimum(region, max(0, top), out=region)
    # Anchor the otherwise broad colour bands at known field elevations.
    for airport in data["airports"]:
        dx, dz = xs - airport["x"], zs - airport["z"]
        cols, rows = np.abs(dx) < 500, np.abs(dz) < 500
        radius = np.hypot(dz[rows, None], dx[cols])
        region = np.ix_(rows, cols)
        weight = np.clip(1 - radius / 500, 0, 1)
        estimated[region] += weight * (
            airport["elevation_m"] / METRES_PER_FOOT - estimated[region]
        )
    if (
        not np.isfinite(peaks).all()
        or max(peaks.max(), estimated.max()) >= ESTIMATED - 1
    ):
        raise ValueError("Elevation out of range")
    cells = np.rint(estimated).astype("<u2") | ESTIMATED
    cells[: peaks.shape[0], : peaks.shape[1]] = np.rint(peaks)
    meta = dict(
        v=1,
        build=str(data["build"]),
        west=west,
        south=south,
        step=STEP,
        width=cells.shape[1],
        height=cells.shape[0],
        tints=TINTS,
    )
    # Horizontal differences compress well and decode with one cumulative sum.
    cells[:, 1:] -= cells[:, :-1]
    payload = (
        json.dumps(meta, separators=(",", ":")).encode()
        + b"\n"
        + cells.astype("<u2").tobytes()
    )
    return gzip.compress(payload, compresslevel=6, mtime=0)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("cache", type=Path, help="Reviewed Deadstick survey directory")
    parser.add_argument("--out", type=Path, default=OUTPUT)
    args = parser.parse_args()
    args.out.write_bytes(build(args.cache))
