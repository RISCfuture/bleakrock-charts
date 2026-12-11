"""Terminal terrain and obstruction survey in game metres horizontally, feet MSL vertically."""

import math
from pathlib import Path

import numpy as np
from shapely import intersects_xy
from shapely.geometry import Point, Polygon, box
from shapely.strtree import STRtree

FT = 1 / 0.3048
NM = 1852.0


class TerminalTerrain:
    """Pool closed native cell maxima. Retain the native elevation lattice for depiction."""

    def __init__(self, cache, data, ground=None, block=4):
        self.meta = data["terrain"]
        with np.load(Path(cache) / "terrain.npz", allow_pickle=False) as src:
            if "max_elevation" not in src:
                raise ValueError(
                    "Terminal design requires the closed-cell native terrain maxima."
                )
            self.native = src["max_elevation"][:-1, :-1]
            self.elev = src["elevation"]
        self.x0, self.z0 = self.meta["x0"], self.meta["z0"]
        self.step = self.meta["spacing"]
        self.bounds = self.meta["basemap_bounds"]
        self.envelope = (ground or {}).get("terrain_envelope")
        self.ocean_perimeter = False
        if self.envelope:
            self.envelope_grid = np.asarray(
                self.envelope["maximum_m"], dtype=np.float32
            )
            perimeter = np.concatenate(
                (
                    self.envelope_grid[[0, -1], :].ravel(),
                    self.envelope_grid[:, [0, -1]].ravel(),
                )
            )
            self.ocean_perimeter = bool(
                np.isfinite(perimeter).all() and perimeter.max() < 0
            )
        self.obstacles = []
        for t in data.get("towers", []):
            if t.get("built_stock") and t.get("top_elevation_m") is not None:
                self.obstacles.append(
                    {
                        "x": t["x"],
                        "z": t["z"],
                        "top_ft": t["top_elevation_m"] * FT,
                        "name": t["name"],
                        "kind": t["kind"],
                    }
                )
        self.obstacles.extend(
            ob
            for ob in (ground or {}).get("obstacles", [])
            if ob.get("top_ft") is not None and ob.get("built_stock", True)
        )
        geoms = []
        for ob in self.obstacles:
            coords = ob.get("polygon", [])
            geoms.append(
                Polygon(coords).buffer(0)
                if len(coords) >= 3
                else Point(ob["x"], ob["z"])
            )
        self.tree = STRtree(geoms)
        self.block = 1
        self.spacing = self.step
        self.margin = self.spacing / math.sqrt(2)
        self.values = self.native
        self.fine = self
        if block > 1:
            fine = object.__new__(TerminalTerrain)
            fine.__dict__ = dict(self.__dict__)
            fine.fine = fine
            self.fine = fine
            h, w = self.native.shape
            if h % block or w % block:
                raise ValueError(
                    "Choose a pooling factor that divides the native grid."
                )
            self.values = self.native.reshape(h // block, block, w // block, block).max(
                (1, 3)
            )
            self.block = block
            self.spacing = block * self.step
            self.margin = self.spacing / math.sqrt(2)

    def elevation(self, x, z):
        # Threshold datum is never derived from a coarse maximum or the appearance of the bitmap.
        fx, fz = (x - self.x0) / self.step, (z - self.z0) / self.step
        ix, iz = math.floor(fx), math.floor(fz)
        if not (0 <= ix < self.elev.shape[1] - 1 and 0 <= iz < self.elev.shape[0] - 1):
            return None
        dx, dz = fx - ix, fz - iz
        a, b = self.elev[iz, ix : ix + 2]
        c, d = self.elev[iz + 1, ix : ix + 2]
        v = ((1 - dz) * ((1 - dx) * a + dx * b) + dz * ((1 - dx) * c + dx * d)) * FT
        return float(v) if np.isfinite(v) else None

    def window(self, bounds):
        """Cell-center coordinates, terrain, obstruction tops and coarse-data mask."""
        west, south, east, north = bounds
        s = self.spacing
        if east < west or north < south:
            return None
        # Include the adjoining cell on exact grid boundaries.
        a, b = (
            math.floor((west - self.x0) / s) - 1,
            math.floor((south - self.z0) / s) - 1,
        )
        c, d = (
            math.floor((east - self.x0) / s) + 2,
            math.floor((north - self.z0) / s) + 2,
        )
        x = self.x0 + (np.arange(a, c) + 0.5) * s
        z = self.z0 + (np.arange(b, d) + 0.5) * s
        rows, cols = self.values.shape
        terrain = np.full((d - b, c - a), np.nan, dtype=np.float32)
        aa, bb, cc, dd = max(0, a), max(0, b), min(c, cols), min(d, rows)
        if aa < cc and bb < dd:
            terrain[bb - b : dd - b, aa - a : cc - a] = self.values[bb:dd, aa:cc] * FT
        coarse = np.zeros(terrain.shape, dtype=bool)
        envelope_cells = np.zeros(terrain.shape, dtype=bool)
        if self.envelope and not np.isfinite(terrain).all():
            env = self.envelope
            cell = env["spacing_m"]
            # The two grids share a southwest origin. At a misaligned edge use
            # the largest of all intersected envelope cells, never interpolate.
            a0 = np.floor((x - s * 0.5 - env["x0"]) / cell).astype(int)
            a1 = np.floor((x + s * 0.5 - env["x0"] - 1e-5) / cell).astype(int)
            b0 = np.floor((z - s * 0.5 - env["z0"]) / cell).astype(int)
            b1 = np.floor((z + s * 0.5 - env["z0"] - 1e-5) / cell).astype(int)
            h, w = self.envelope_grid.shape
            valid = (b0[:, None] >= 0) & (b1[:, None] < h) & (a0 >= 0) & (a1 < w)
            if self.ocean_perimeter:
                outside = (b1[:, None] < 0) | (b0[:, None] >= h) | (a1 < 0) | (a0 >= w)
                terrain[outside & ~np.isfinite(terrain)] = 0
            envelope_cells = valid & ~np.isfinite(terrain)
            if envelope_cells.any():
                cells = [
                    self.envelope_grid[
                        np.ix_(np.clip(bz, 0, h - 1), np.clip(ax, 0, w - 1))
                    ]
                    for bz in (b0, b1)
                    for ax in (a0, a1)
                ]
                height = np.maximum.reduce(cells) * FT
                envelope_cells &= np.isfinite(height)
                terrain[envelope_cells] = height[envelope_cells]
        if not np.isfinite(terrain).all():
            m = self.meta.get("map_maxima", {})
            native_missing = ~np.isfinite(terrain)
            if m:
                area = np.zeros_like(terrain)
                for x1, z1, x2, z2, peak in m["cells"]:
                    x1, z1 = max(self.bounds[0], x1), max(self.bounds[1], z1)
                    x2, z2 = min(self.bounds[2], x2), min(self.bounds[3], z2)
                    if (
                        x1 >= x2
                        or z1 >= z2
                        or x2 < west - s
                        or x1 > east + s
                        or z2 < south - s
                        or z1 > north + s
                    ):
                        continue
                    i, j = np.searchsorted(x, [x1 - s / 2, x2 + s / 2])
                    k, row_end = np.searchsorted(z, [z1 - s / 2, z2 + s / 2])
                    if i == j or k == row_end:
                        continue
                    cut = np.s_[k:row_end, i:j]
                    overlap = np.maximum(
                        0,
                        np.minimum(x[i:j] + s / 2, x2) - np.maximum(x[i:j] - s / 2, x1),
                    )
                    depth = np.maximum(
                        0,
                        np.minimum(z[k:row_end] + s / 2, z2)
                        - np.maximum(z[k:row_end] - s / 2, z1),
                    )
                    area[cut] += depth[:, None] * overlap
                    np.fmax(
                        terrain[cut], peak, out=terrain[cut], where=native_missing[cut]
                    )
                coarse = native_missing & (area >= s * s * (1 - 1e-5))
                terrain[native_missing & ~coarse] = np.nan
            # Extend verified submerged native west/south edge cells into the surrounding ocean.
            # Unknown interior cells and unverified exterior edges stay unassessed.
            if self.bounds[0] == self.x0 and a < 0:
                validz = np.flatnonzero(
                    (np.arange(b, d) >= 0) & (np.arange(b, d) < rows)
                )
                waterz = validz[self.values[(np.arange(b, d)[validz]), 0] < 0]
                terrain[np.ix_(waterz, np.flatnonzero(x < self.x0))] = 0
            if self.bounds[1] == self.z0 and b < 0:
                validx = np.flatnonzero(
                    (np.arange(a, c) >= 0) & (np.arange(a, c) < cols)
                )
                waterx = validx[self.values[0, np.arange(a, c)[validx]] < 0]
                terrain[np.ix_(np.flatnonzero(z < self.z0), waterx)] = 0
            if self.bounds[:2] == [self.x0, self.z0] and self.values[0, 0] < 0:
                terrain[
                    np.ix_(np.flatnonzero(z < self.z0), np.flatnonzero(x < self.x0))
                ] = 0
        top = np.maximum(terrain, 0)
        top[coarse] += self.meta.get("map_maxima", {}).get("allowance_ft", 0)
        if envelope_cells.any():
            top[envelope_cells] += self.envelope["allowance_m"] * FT
            coarse |= envelope_cells
        for idx in self.tree.query(box(west - s, south - s, east + s, north + s)):
            shape = self.tree.geometries[idx]
            wx, sz, ex, nz = shape.bounds
            i, j = np.searchsorted(x, [wx - s / 2 - 0.01, ex + s / 2 + 0.01])
            k, row_end = np.searchsorted(z, [sz - s / 2 - 0.01, nz + s / 2 + 0.01])
            if i == j or k == row_end:
                continue
            vals = top[k:row_end, i:j]
            np.maximum(vals, self.obstacles[idx]["top_ft"], out=vals)
        return x, z[:, None], terrain, top, coarse

    def samples(self, polygon, with_coarse=False):
        """Cell centres and tops intersecting ``polygon`` plus its cell margin.

        With ``with_coarse`` also return the window's coarse-data mask for the
        selected cells (regional map maxima or game envelope, not native relief).
        """
        if polygon.is_empty:
            return None
        padded = polygon.buffer(self.margin)
        window = self.window(padded.bounds)
        if window is None:
            return None
        x, z, _, tops, coarse = window
        mask = intersects_xy(padded, x, z)
        iz, ix = np.nonzero(mask)
        selected = tops[iz, ix]
        if not len(selected) or not np.isfinite(selected).all():
            return None
        if with_coarse:
            return x[ix], z[iz, 0], selected, coarse[iz, ix]
        return x[ix], z[iz, 0], selected

    def peak(self, polygon):
        values = self.samples(polygon)
        return None if values is None else float(np.max(values[2]))
