import gzip
import json

import numpy as np

from bleakrock_charts.cartography.terrain import TINTS
from tools import build_site, profile_terrain


def test_reduce_preserves_native_peaks_and_water():
    grid = np.zeros((9, 9), dtype=float)
    grid[1, 2] = 761
    grid[7, 7] = 121
    np.testing.assert_array_equal(
        profile_terrain.cell_peaks(grid, 4), [[761, 0], [0, 121]]
    )


def test_published_grid_registration_and_palette():
    header, content = gzip.decompress(profile_terrain.OUTPUT.read_bytes()).split(
        b"\n", 1
    )
    header = json.loads(header)
    assert header["v"] == 1
    assert header["build"] == str(build_site.read_index()["game_build"])
    assert [tuple(band) for band in header["tints"]] == list(TINTS)
    cells = np.frombuffer(content, dtype="<u2").reshape(
        header["height"], header["width"]
    )
    grid = np.cumsum(cells, dtype=np.uint16, axis=1)

    def sample(x, z):
        return grid[
            int((z - header["south"]) // header["step"]),
            int((x - header["west"]) // header["step"]),
        ]

    assert sample(-50110, -50960) == 1376  # Morton
    assert sample(26528, -4572) == 22706  # highest native summit
    assert sample(44887, 13661) & profile_terrain.ESTIMATED  # Sparks
    assert sample(-65000, -65000) == 0
