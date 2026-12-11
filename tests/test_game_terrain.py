import math
import struct
import weakref
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

from bleakrock_charts.game import extract
from bleakrock_charts.game.map_maxima import combine_maps


def node(name, size=-1, typ="", flag=0, children=()):
    return SimpleNamespace(
        m_Name=name, m_ByteSize=size, m_Type=typ, m_MetaFlag=flag, m_Children=children
    )


TERRAIN_NODE = node(
    "Base",
    children=[
        node("m_Name", 4, "int"),
        node(
            "m_Heightmap",
            children=[
                node(
                    "m_Heights",
                    typ="vector",
                    children=[
                        node(
                            "Array",
                            typ="Array",
                            flag=0x4000,
                            children=[
                                node("size", 4, "int"),
                                node("data", 2, "SInt16"),
                            ],
                        )
                    ],
                ),
                node("m_Resolution", 4, "int"),
                node("m_Scale", 12, "Vector3f"),
            ],
        ),
    ],
)


def terrain_bytes(samples, spacing=4.0, height=8000.0):
    n = samples.shape[0]
    raw = struct.pack("<I", 7) + struct.pack("<I", n * n)
    raw += samples.astype("<i2").tobytes()
    raw += b"\0" * (-len(raw) % 4)
    return raw + struct.pack("<I3f", n, spacing, height, spacing)


def brute_cell_max(samples, step):
    n = samples.shape[0]
    m = (n - 1) // step + 1
    out = np.empty((m, m))
    for r in range(m):
        for c in range(m):
            rs = slice(r * step, min(r * step + step, n - 1) + 1)
            cs = slice(c * step, min(c * step + step, n - 1) + 1)
            out[r, c] = samples[rs, cs].max()
    return out


@pytest.mark.parametrize("n,step", [(9, 1), (9, 2), (9, 4), (17, 8), (33, 4)])
def test_tile_cell_maxima_match_brute_force(n, step):
    rng = np.random.default_rng(n * step)
    samples = rng.integers(0, 32767, size=(n, n)).astype(np.int16)
    heights, cell_max, sx, sz, peak = extract._tile_heights(
        terrain_bytes(samples), TERRAIN_NODE, step
    )
    scale = 8000.0 / 32767
    assert (sx, sz) == (4.0, 4.0)
    np.testing.assert_allclose(heights, samples[::step, ::step] * scale, rtol=1e-6)
    # At step 1 the CLI-unreachable fast path returns the vertices themselves.
    expected = samples if step == 1 else brute_cell_max(samples, step)
    np.testing.assert_allclose(cell_max, expected * scale, rtol=1e-6)
    row, col = np.unravel_index(samples.argmax(), samples.shape)
    assert peak[:2] == (col, row)
    assert math.isclose(peak[2], samples.max() * scale)


def test_tile_rejects_step_that_does_not_divide_grid():
    with pytest.raises(ValueError, match="does not divide"):
        extract._tile_heights(terrain_bytes(np.zeros((9, 9))), TERRAIN_NODE, 3)


class FakeScene:
    """Two terrain tiles registered with a terrain mover."""

    def __init__(self, tiles):
        self.refs = {}
        self.matrices = {}
        objects = {}
        self.raw = {}
        mover = {"terrains": []}
        for i, (position, samples) in enumerate(tiles):
            ref = {"m_FileID": 0, "m_PathID": 10 + i}
            data = 100 + i
            self.refs[10 + i] = {"m_TerrainData": {"m_FileID": 0, "m_PathID": data}}
            m = np.eye(4)
            m[:3, 3] = position
            self.matrices[10 + i] = m
            raw = terrain_bytes(samples)
            objects[data] = SimpleNamespace(
                byte_start=1000 * i,
                byte_size=len(raw),
                serialized_type=SimpleNamespace(node=TERRAIN_NODE),
            )
            self.raw[1000 * i] = raw
            mover["terrains"].append(ref)
        self.refs[1] = mover
        self.asset = SimpleNamespace(name="scene", objects=objects, externals=[])
        self.bundle = SimpleNamespace(read=lambda member, start, size: self.raw[start])
        self.world = {"terrainMover": {"m_FileID": 0, "m_PathID": 1}}

    def get(self, ref):
        return self.refs[ref["m_PathID"]]

    def object(self, comp):
        key = next(k for k, v in self.refs.items() if v is comp)
        return "Terrain", self.matrices[key]


def test_terrain_mosaic_and_closed_cell_maxima(tmp_path):
    rng = np.random.default_rng(1)
    a, b = (rng.integers(0, 30000, size=(9, 9)).astype(np.int16) for _ in range(2))
    scene = FakeScene([((0, 10, 0), a), ((32, 10, 0), b)])
    meta = extract._terrain(scene, scene.world, scene.bundle, 0.0, 4, tmp_path)
    assert meta["spacing"] == 16 and meta["tile_count"] == 2
    with np.load(tmp_path / "terrain.npz") as npz:
        maxima = npz["max_elevation"]
    scale = 8000.0 / 32767
    expected = np.full((3, 5), -np.inf)
    expected[:, :3] = brute_cell_max(a, 4) * scale + 10
    expected[:, 2:] = np.maximum(expected[:, 2:], brute_cell_max(b, 4) * scale + 10)
    np.testing.assert_allclose(maxima, expected, rtol=1e-6)


def test_terrain_failure_releases_memory_maps(tmp_path, monkeypatch):
    maps = []
    original = np.lib.format.open_memmap

    def tracked(*args, **kwargs):
        array = original(*args, **kwargs)
        maps.append(weakref.ref(array))
        return array

    monkeypatch.setattr(np.lib.format, "open_memmap", tracked)
    scene = FakeScene([((0, 0, 0), np.zeros((9, 9))), ((32, 0, 0), np.zeros((5, 5)))])
    with pytest.raises(ValueError, match="Inconsistent tile") as failure:
        extract._terrain(scene, scene.world, scene.bundle, 0.0, 4, tmp_path)
    # The traceback (kept alive by `failure`) must not pin the maps, or Windows
    # could not delete them while TemporaryDirectory unwinds.
    assert failure.traceback and len(maps) == 2
    assert all(ref() is None for ref in maps)
    for name in ("mosaic.npy", "maxima.npy"):
        (tmp_path / name).unlink()


def test_combine_maps_keeps_highest_registered_cell():
    # 10 m map cells on a 1 m native grid; MEF values are 300 ft above ground.
    rng = np.random.default_rng(3)
    peaks = rng.uniform(0, 2000, size=(101, 101))
    terrain = {"basemap_bounds": [0, 0, 100, 100], "spacing": 1, "x0": 0, "z0": 0}

    def generator(shortfall_ft):
        points = []
        for lon in range(9):
            for half_lat in range(9):
                native = peaks[
                    10 * half_lat : 10 * half_lat + 10, 10 * lon : 10 * lon + 10
                ]
                ft = native.max() / 0.3048
                points.append(
                    {
                        "x": 10 * lon + 5,
                        "y": 10 * half_lat + 5,
                        "z": ft + 300 - shortfall_ft,
                    }
                )
        return {
            "TerrainDimension": 100,
            "MetresPerLongitude": 60,
            "MetresPerLatitude": 120,
            "LongitudeCorner": 0,
            "LatitudeCorner": 0,
            "MEF": points,
        }

    result = combine_maps([("A", generator(40)), ("B", generator(5))], terrain, peaks)
    assert [s["scene"] for s in result["sources"]] == ["A", "B"]
    assert result["sources"][0]["max_underestimate_ft"] == pytest.approx(40, abs=0.1)
    assert result["allowance_ft"] == 1000
    assert len(result["cells"]) == 81
    for x, z, ex, ez, value in result["cells"]:
        a, b = int(x), int(z)
        brute = peaks[b : b + 10, a : a + 10].max() / 0.3048 - 5
        assert (ex - x, ez - z) == (10, 10)
        assert value == pytest.approx(brute)


def test_external_reference_guard():
    asset = SimpleNamespace(externals=[SimpleNamespace(path="archive:/CAB-a/CAB-b")])
    bundle = SimpleNamespace(members={"CAB-b": (0, 1)}, path=Path("s.bundle"))
    assert extract._external(asset, 1, bundle, "Mesh") == "CAB-b"
    with pytest.raises(ValueError, match="missing external file #2"):
        extract._external(asset, 2, bundle, "Mesh")
    with pytest.raises(ValueError, match="absent from s.bundle"):
        extract._external(
            asset, 1, SimpleNamespace(members={}, path=Path("s.bundle")), "Mesh"
        )
    with pytest.raises(ValueError, match="nothing here"):
        extract._first(iter(()), "nothing here")
