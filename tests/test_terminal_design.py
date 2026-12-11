"""Terminal procedure design checks on synthetic terrain (no game install needed)."""

import math

import numpy as np
import pytest
from shapely.geometry import Point

from bleakrock_charts.terminal import approach as ta
from bleakrock_charts.terminal.departure import MAX_CG, _initial, published_gradient
from bleakrock_charts.terminal.msa import ROC_FT, evaluate_msa, merge_similar
from bleakrock_charts.terminal.terrain import FT, NM, TerminalTerrain


def make_terrain(
    tmp_path,
    *,
    cells=1024,
    spacing=16.0,
    height_m=0.0,
    obstacles=(),
    missing=None,
    map_maxima=None,
    block=4,
):
    """A real TerminalTerrain over a flat synthetic lattice centred on (0, 0).

    ``missing`` is a (row slice, column slice) of native cells set to NaN, as
    for an interior tile without detailed relief.
    """
    half = cells * spacing / 2
    lattice = np.full((cells + 1, cells + 1), height_m, dtype=np.float32)
    maxima = lattice.copy()
    if missing is not None:
        maxima[missing] = np.nan
    np.savez(tmp_path / "terrain.npz", max_elevation=maxima, elevation=lattice)
    meta = {
        "x0": -half,
        "z0": -half,
        "spacing": spacing,
        "basemap_bounds": [-half, -half, half, half],
        "ocean_world_y_m": 405.0,
    }
    if map_maxima is not None:
        meta["map_maxima"] = map_maxima
    data = {"terrain": meta, "towers": []}
    ground = {"obstacles": [dict(o) for o in obstacles], "terrain_envelope": None}
    return TerminalTerrain(tmp_path, data, ground, block=block)


def cell_center(grid, x, z):
    s = grid.spacing
    return (
        grid.x0 + (math.floor((x - grid.x0) / s) + 0.5) * s,
        grid.z0 + (math.floor((z - grid.z0) / s) + 0.5) * s,
    )


# --- circling area -------------------------------------------------------


def test_circle_min_uses_category_a_minimum_radius_at_low_altitude(tmp_path):
    grid = make_terrain(tmp_path)
    ends = [{"x": -500.0, "z": 0.0}, {"x": 500.0, "z": 0.0}]
    mda, radius = ta.circle_min(grid, ends, 0.0)
    # 350 ft HAA minimum, rounded up to 20 ft. The 90 KIAS formula gives
    # 1.28 NM at 1,000 ft, so the 1.3 NM Category A floor applies.
    assert mda == 360
    assert radius == 1.3


def test_circle_min_radius_grows_to_one_point_four_at_high_field(tmp_path):
    field_m = 4700 / FT
    grid = make_terrain(tmp_path, height_m=field_m)
    ends = [{"x": -500.0, "z": 0.0}, {"x": 500.0, "z": 0.0}]
    mda, radius = ta.circle_min(grid, ends, 4700)
    assert mda == 5060
    assert round(radius, 1) == 1.4
    assert 1.35 < radius < 1.45


def test_circle_min_screens_obstacles_inside_but_not_outside_the_radius(tmp_path):
    ends = [{"x": 0.0, "z": 0.0}, {"x": 10.0, "z": 0.0}]
    inside = make_terrain(
        tmp_path, obstacles=[{"x": 0.0, "z": 1.0 * NM, "top_ft": 1000.0}]
    )
    mda, _ = ta.circle_min(inside, ends, 0.0)
    # 300 ft of clearance over the 1,000 ft obstacle, rounded to 20 ft.
    assert mda == 1300
    outside = make_terrain(
        tmp_path, obstacles=[{"x": 0.0, "z": 3.0 * NM, "top_ft": 1000.0}]
    )
    assert ta.circle_min(outside, ends, 0.0)[0] == 360


# --- straight missed approach ---------------------------------------------


def test_straight_missed_on_flat_terrain_requires_full_clearance(tmp_path):
    grid = make_terrain(tmp_path, height_m=100 / FT)
    result = ta.straight_missed(grid, np.array([0.0, -2 * NM]), 0.0, 2.0, 1.0, 500)
    required, highest = result
    assert highest == pytest.approx(100, abs=0.01)
    assert required == pytest.approx(600, abs=0.01)


def test_straight_missed_credits_forty_to_one_climb_beyond_the_map(tmp_path):
    map_pt = np.array([0.0, -3 * NM])
    obstacle = (0.0, map_pt[1] + 5 * NM)
    grid = make_terrain(
        tmp_path,
        obstacles=[{"x": obstacle[0], "z": obstacle[1], "top_ft": 2000.0}],
    )
    required, highest = ta.straight_missed(grid, map_pt, 0.0, 6.0, 1.0, 500)
    assert highest == pytest.approx(2000)
    _, cz = cell_center(grid, *obstacle)
    credit = max(0, (cz - map_pt[1] - grid.margin) / NM - 0.65)
    assert required == pytest.approx(2000 + 500 - credit * ta.FNM / 40)
    # Credit is less than the full 5 NM but the 40:1 slope clearly applies.
    assert 2500 - 5 * ta.FNM / 40 < required < 2500 - 4 * ta.FNM / 40


def test_straight_missed_rejects_unsurveyed_area(tmp_path):
    grid = make_terrain(tmp_path)
    # The area extends far outside the 16 km synthetic survey.
    assert ta.straight_missed(grid, np.array([0.0, 0.0]), 0.0, 10, 1.0, 500) is None


# --- MSA ------------------------------------------------------------------


def sector(start, end, altitude):
    return {
        "start_deg": start,
        "end_deg": end,
        "altitude_ft": altitude,
        "controlling_top_ft": altitude - ROC_FT,
        "controlling_cell": {"x": 0.0, "z": 0.0},
    }


def test_merge_similar_is_not_transitive():
    merged = merge_similar(
        [sector(0, 120, 5000), sector(120, 240, 5300), sector(240, 360, 5600)]
    )
    # 5,000 and 5,300 merge at 5,300. Adding 5,600 would be 600 ft above the
    # 5,000 ft member, so the third sector stays separate.
    assert [(s["start_deg"], s["end_deg"], s["altitude_ft"]) for s in merged] in (
        [(0, 240, 5300), (240, 360, 5600)],
        [(0, 120, 5000), (120, 360, 5600)],
    )
    assert all("_low" not in s and "_high" not in s for s in merged)


def test_merge_similar_merges_within_300_ft_at_the_higher_altitude():
    merged = merge_similar(
        [sector(0, 120, 5000), sector(120, 240, 5300), sector(240, 360, 5200)]
    )
    assert len(merged) == 1
    assert merged[0]["start_deg"] == 0 and merged[0]["end_deg"] == 360
    assert merged[0]["altitude_ft"] == 5300
    assert merged[0]["controlling_top_ft"] == 4300


def test_merge_similar_keeps_sectors_more_than_300_ft_apart():
    sectors = [sector(40, 130, 7100), sector(130, 310, 3400), sector(310, 40, 5000)]
    merged = merge_similar(sectors)
    assert sorted(s["altitude_ft"] for s in merged) == [3400, 5000, 7100]


def test_merge_similar_merges_across_grid_north():
    merged = merge_similar(
        [sector(10, 130, 2500), sector(130, 250, 9000), sector(250, 10, 2700)]
    )
    assert len(merged) == 2
    wrap = next(s for s in merged if s["altitude_ft"] == 2700)
    assert (wrap["start_deg"], wrap["end_deg"]) == (250, 130)


def test_msa_rounds_up_to_hundred_with_thousand_foot_clearance(tmp_path):
    grid = make_terrain(
        tmp_path,
        cells=128,
        spacing=512.0,
        obstacles=[{"x": 5 * NM, "z": 0.0, "top_ft": 2345.0}],
    )
    msa = evaluate_msa(grid, (0.0, 0.0), "ZZZ", "NDB")
    assert msa["clearance_ft"] == 1000
    (only,) = msa["sectors"]
    assert (only["start_deg"], only["end_deg"]) == (0, 360)
    assert only["altitude_ft"] == 3400
    assert only["controlling_top_ft"] == 2345.0


def test_msa_exact_hundred_is_not_bumped(tmp_path):
    grid = make_terrain(
        tmp_path,
        cells=128,
        spacing=512.0,
        obstacles=[{"x": 0.0, "z": 3 * NM, "top_ft": 2400.0}],
    )
    assert (
        evaluate_msa(grid, (0.0, 0.0), "ZZZ", "NDB")["sectors"][0]["altitude_ft"]
        == 3400
    )


# --- departures -----------------------------------------------------------


def runway_end(**extra):
    return {
        "der_x": 0.0,
        "der_z": -3000.0,
        "course": 0.0,
        "der_elevation_ft": 0.0,
        "width_m": 30.0,
        **extra,
    }


def test_initial_climb_area_clear_terrain_uses_standard_gradient(tmp_path):
    grid = make_terrain(tmp_path, cells=1024, spacing=8.0)
    result = _initial(runway_end(), grid)
    assert result["status"] == "checked"
    assert result["coverage"] == "native"
    assert result["gradient_ft_nm"] == 200


def test_initial_climb_gradient_from_forty_to_one_ocs(tmp_path):
    end = runway_end()
    obstacle = (0.0, end["der_z"] + 1.5 * NM)
    grid = make_terrain(
        tmp_path,
        cells=1024,
        spacing=8.0,
        obstacles=[{"x": obstacle[0], "z": obstacle[1], "top_ft": 600.0}],
    )
    result = _initial(end, grid)
    assert result["status"] == "checked"
    fine = grid.fine
    _, cz = cell_center(fine, *obstacle)
    d = (cz - end["der_z"] - fine.margin) / NM
    # CG = (O - E) / (0.76 d) on the centerline, where no secondary relief applies.
    assert result["gradient_ft_nm"] == math.ceil(600 / (0.76 * d))
    assert result["controlling"]["top_ft"] == 600
    assert 500 < result["gradient_ft_nm"] < 560


def test_initial_climb_low_obstacle_keeps_standard_gradient(tmp_path):
    end = runway_end()
    grid = make_terrain(
        tmp_path,
        cells=1024,
        spacing=8.0,
        obstacles=[{"x": 0.0, "z": end["der_z"] + 0.2 * NM, "top_ft": 60.0}],
    )
    result = _initial(end, grid)
    assert result["status"] == "checked"
    assert result["gradient_ft_nm"] == 200
    assert result["low_close_in"]


def test_published_gradient_floor_rounding_and_cap():
    assert published_gradient(150) == 200
    # Order 8260.3G Formula 3-5-4 example: 355.8 rounds up to 356 ft/NM.
    assert published_gradient(200.2) == 201
    assert published_gradient(355.8) == 356
    assert published_gradient(150, 333, 290) == 333
    assert published_gradient(MAX_CG) == 500
    assert published_gradient(MAX_CG + 1) is None


def test_initial_climb_uses_terrain_coarse_mask_for_interior_cells(tmp_path):
    end = runway_end()
    spacing = 8.0
    cells = 1024
    half = cells * spacing / 2
    # Native relief is missing 0.5-0.7 NM beyond the DER (interior hole).
    z1, z2 = end["der_z"] + 0.5 * NM, end["der_z"] + 0.7 * NM
    rows = slice(int((z1 + half) // spacing), int((z2 + half) // spacing) + 1)
    columns = slice(int((-200 + half) // spacing), int((200 + half) // spacing) + 1)
    # Regional map maxima cover the hole completely.
    map_cells = [
        [
            columns.start * spacing - half,
            rows.start * spacing - half,
            columns.stop * spacing - half,
            rows.stop * spacing - half,
            1500.0,
        ]
    ]
    grid = make_terrain(
        tmp_path,
        cells=cells,
        spacing=spacing,
        missing=(rows, columns),
        map_maxima={"cells": map_cells, "allowance_ft": 0},
    )
    *_, coarse = grid.fine.samples(Point(0, (z1 + z2) / 2).buffer(50), True)
    assert coarse.any()
    result = _initial(end, grid)
    # The regional upper bound lies inside the native survey extent; it is
    # still coarse and cannot be resolved as a specific obstacle.
    assert result["coverage"] == "coarse"
    assert result["status"] == "unresolved-close-in"
    assert result["gradient_ft_nm"] is None


# --- visibility, descent angle and MAP placement ---------------------------


@pytest.mark.parametrize(
    ("miles", "published"),
    [(1.3003807, 1.5), (1.25, 1.25), (1.0, 1.0), (1.2500000000001, 1.25), (2.01, 2.25)],
)
def test_visibility_rounds_up_to_quarter_mile(miles, published):
    assert ta.quarter_sm(miles) == published


def test_circling_vda_descends_from_faf_to_cmda_by_the_map():
    faf = np.array([0.0, 0.0])
    map_pt = np.array([0.0, 4 * NM])
    ends = [{"x": 0.0, "z": 5 * NM}]
    vda = ta.circling_vda(3000, 1000, faf, map_pt, ends)
    assert vda == pytest.approx(math.degrees(math.atan2(2000, 4 * ta.FNM)))


def test_circling_vda_uses_threshold_when_map_lies_beyond_it():
    faf = np.array([0.0, 0.0])
    map_pt = np.array([0.0, 6 * NM])
    ends = [{"x": 0.0, "z": 5 * NM}, {"x": 0.0, "z": 7 * NM}]
    vda = ta.circling_vda(3000, 1000, faf, map_pt, ends)
    assert vda == pytest.approx(math.degrees(math.atan2(2000, 5 * ta.FNM)))


def test_straight_in_map_must_precede_threshold_and_visual_descent_point():
    end = {"x": 0.0, "z": 0.0, "course": 90.0}
    # MAP 0.5 NM before the threshold with a 1.2 NM visual descent.
    assert ta.straight_in_map_ok(np.array([-0.5 * NM, 0.0]), end, 1.2)
    # Station-passage MAP 0.2 NM beyond the threshold.
    assert not ta.straight_in_map_ok(np.array([0.2 * NM, 0.0]), end, 1.2)
    # MAP ahead of the modeled visual descent point.
    assert not ta.straight_in_map_ok(np.array([-2.0 * NM, 0.0]), end, 1.2)


def test_vor_horizon_uses_the_supplied_ocean_offset():
    st = {"family": "VOR", "x": 0.0, "z": 0.0, "elevation_ft": 0.0}
    far = [np.array([0.0, 60 * NM])]
    sea = ta.sea_offset_ft({"terrain": {"ocean_world_y_m": 405.0}})
    assert sea == pytest.approx(405 / 0.3048)
    # 1,000 ft MSL: without the offset the horizon is about 80 NM in total.
    assert not ta.can_receive(st, far, 1000, 1000, 0)
    assert ta.can_receive(st, far, 1000, 1000, sea)


def test_relabel_screening_only_renames_the_kept_candidate_rows():
    kept = {"title": "VOR/DME-A"}
    other = {"title": "VOR/DME-A"}
    screening = [
        {"best": {"title": "VOR/DME-A"}},
        {"best": {"title": "VOR/DME-A"}},
        {"best": None},
    ]
    kept["title"] = "VOR/DME-B"
    ta.relabel_screening(screening, [(kept, 0), (other, 1)], [kept])
    assert screening[0]["best"]["title"] == "VOR/DME-B"
    assert screening[1]["best"]["title"] == "VOR/DME-A"
    assert screening[2]["best"] is None
