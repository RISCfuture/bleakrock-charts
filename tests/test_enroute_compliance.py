"""Synthetic checks of FAA en route and airway-airspace compliance rules."""

import math

import numpy as np
import pytest
from shapely.geometry import LineString, Point
from shapely.ops import unary_union

from bleakrock_charts.cartography.sheets import moca_published
from bleakrock_charts.enroute import assessment
from bleakrock_charts.enroute.assessment import (
    FT,
    NM,
    AssessmentGrid,
    _turn_check,
    airway_alignments,
    airway_area,
    airway_base_clear,
    airway_base_mea,
    airway_floor,
    airway_floors,
    assess_movements,
    evaluate_routes,
    raise_for_airway_floor,
    segment_areas,
)


def flat_grid(west_nm, south_nm, east_nm, north_nm, spacing=256, peaks=()):
    x0, z0 = west_nm * NM, south_nm * NM
    cols = math.ceil((east_nm - west_nm) * NM / spacing)
    rows = math.ceil((north_nm - south_nm) * NM / spacing)
    heights = np.zeros((rows + 1, cols + 1))
    for x, z, metres in peaks:
        ix = math.floor((x * NM - x0) / spacing)
        iz = math.floor((z * NM - z0) / spacing)
        heights[iz, ix] = metres
    meta = {"spacing": spacing, "x0": x0, "z0": z0, "ocean_world_y_m": 0}
    return AssessmentGrid(heights, meta, []), heights, meta


def station(name, x_nm, z_nm, **extra):
    return {
        "name": name,
        "ident": name[:3].upper(),
        "x": x_nm * NM,
        "z": z_nm * NM,
        "radio_elevation_m": 0.0,
        "radio_position_verified": True,
        **extra,
    }


def leg(a, b, name="V1", family="VOR", sequence=1):
    nm = math.dist((a["x"], a["z"]), (b["x"], b["z"])) / NM
    return {
        "name": name,
        "family": family,
        "sequence": sequence,
        "a": a,
        "b": b,
        "nm": nm,
    }


# --- 1. MTA on a descending transition ---------------------------------------

A, F, B = station("A", 0, -20), station("F", 0, 0), station("B", 20, 0)


@pytest.fixture(scope="module")
def sea_level():
    return flat_grid(-15, -25, 25, 15)[0]


def test_turn_floor_between_mea_values_on_descent_is_an_mta(sea_level):
    # Sea level plus 300 ft allowance and 2,000 ft primary ROC.
    angle, mta, floor, status = _turn_check(sea_level, A, F, B, 5000, 2000, "VOR")
    assert floor == 2300
    assert (mta, status) == (2300, "MTA")


def test_turn_covered_by_outbound_mea_publishes_no_mta(sea_level):
    for prior, following in ((5000, 2300), (2000, 5000)):
        _, mta, floor, status = _turn_check(sea_level, A, F, B, prior, following, "VOR")
        assert (mta, floor, status) == (None, 2300, "NO HIGHER MTA")


def test_descending_intersection_turn_compares_with_outbound_mea(monkeypatch):
    fix = {**F, "intersection": True}
    monkeypatch.setattr(assessment, "_intersection_turn", lambda *a, **k: 6000)
    assert _turn_check(None, A, fix, B, 8000, 5000, "VOR")[1:] == (6000, 6000, "MTA")
    assert _turn_check(None, A, fix, B, 8000, 6000, "VOR")[1:] == (
        None,
        6000,
        "NO HIGHER MTA",
    )


def test_descending_mta_is_charted_once_and_never_as_an_mca(sea_level):
    inbound = {**leg(A, F), "mea_ft": 5000, "_crossing_a": 0, "_crossing_b": 0}
    outbound = {**leg(F, B), "mea_ft": 2000, "_crossing_a": 0, "_crossing_b": 0}
    assess_movements([inbound, outbound], sea_level)
    (turn,) = [m for m in outbound["turns"] if m["at"] == "F"]
    (crossing,) = [m for m in outbound["mca_evaluations"] if m["at"] == "F"]
    assert turn["mta_ft"] == 2300 and outbound["mta_at_a_status"] == "REQUIRED"
    assert crossing["mca_ft"] is None and outbound["mca_at_a_status"] == "NONE"


# --- 2. Airway base 1,200 ft AGL and 500 ft below the MEA ----------------------


@pytest.mark.parametrize(
    "mea, floor, ok",
    [
        (6700, 6200, True),
        (6600, 6200, False),
        (7000, 6700, True),  # 300 ft keeps the cardinal 7,000.
        (6900, 6600, False),  # 300 ft only for a cardinal MEA.
        (7000, 6800, False),
    ],
)
def test_airway_base_buffer(mea, floor, ok):
    assert airway_base_clear(mea, floor) is ok


@pytest.mark.parametrize(
    "mea, floor, expected",
    [(5000, 4400, 5000), (6000, 6200, 6700), (6700, 6600, 7000), (6800, 6800, 7300)],
)
def test_airway_base_mea_raises_to_next_hundred_feet(mea, floor, expected):
    assert airway_base_mea(mea, floor) == expected


def _victor_leg_with_peak(lateral_nm, metres):
    grid, heights, meta = flat_grid(-6, -6, 26, 6, peaks=[(10, lateral_nm, metres)])
    a, b = station("A", 0, 0), station("B", 20, 0)
    route = [leg(a, b)]
    evaluate_routes(route, heights, {"terrain": meta}, native_peaks=True, grid=grid)
    return route[0]


def test_terrain_beyond_the_obstacle_corridor_raises_the_mea_for_the_floor():
    # 3.6 NM off course: outside the 3 NM island corridor, inside 4 NM airspace.
    metres = 1500
    result = _victor_leg_with_peak(3.6, metres)
    assert result["moca_ft"] == 2300
    floor = math.ceil(metres * FT / 100) * 100 + 1200
    assert result["airway_floor_ft"] == floor
    assert result["mea_ft"] == floor + 500
    assert result["mea_basis"].startswith("MEA raised from 2,300 to")
    assert result["status"] == "ESTABLISHED (simulator)"


def test_terrain_beyond_four_miles_does_not_affect_the_floor():
    result = _victor_leg_with_peak(4.4, 1500)
    assert result["airway_floor_ft"] == 1200
    assert result["mea_ft"] == 2300 and result["mea_basis"] is None


def test_coarse_cells_carry_their_allowance_into_the_floor():
    grid, _, _ = flat_grid(-6, -6, 26, 6)
    grid.coarse[:] = True
    grid.coarse_allowance = 1000
    area = segment_areas([(0, 0), (20 * NM, 0)])[0]
    assert airway_floor(grid, area) == 2200


def test_unknown_floor_terrain_makes_the_segment_unavailable():
    grid, heights, meta = flat_grid(-3.5, -3.5, 26, 6)
    a, b = station("A", 0, 0), station("B", 20, 0)
    route = [leg(a, b)]
    evaluate_routes(route, heights, {"terrain": meta}, native_peaks=True, grid=grid)
    assert route[0]["airway_floor_ft"] is None
    assert route[0]["mea_ft"] is None
    assert route[0]["status"].startswith("NE: airway floor")


def test_raise_for_airway_floor_records_the_reason():
    item = {"mea_ft": 9000, "airway_floor_ft": 8800}
    assert raise_for_airway_floor(item)
    assert item["mea_ft"] == 9300 and "8,800" in item["mea_basis"]
    unknown = {"mea_ft": 9000, "airway_floor_ft": None}
    assert not raise_for_airway_floor(unknown)
    assert unknown["status"].startswith("NE")


# --- 3. Airway shape: miter at bends, circles at termini -----------------------

BENT = [(0, 0), (20 * NM, 0), (20 * NM, 20 * NM)]


def test_airway_includes_the_mitred_bend_and_terminal_circles():
    area = airway_area(BENT)
    corner = Point(24 * NM - 1, -4 * NM + 1)
    assert area.contains(corner)
    old = unary_union(
        [LineString(BENT[:2]).buffer(4 * NM), LineString(BENT[1:]).buffer(4 * NM)]
    )
    assert not old.contains(corner)
    # The terminus is a circle of the airway's width, not a square end.
    assert area.contains(Point(-3.9 * NM, 0))
    assert not area.contains(Point(-3 * NM, -3 * NM))


def test_segment_areas_split_the_miter_at_the_bisector():
    first, second = segment_areas(BENT)
    area = airway_area(BENT)
    assert math.isclose(first.area + second.area, area.area, rel_tol=1e-6)
    assert first.contains(Point(23 * NM, -3.5 * NM))
    assert second.contains(Point(23.5 * NM, -3 * NM))
    assert not first.intersection(second).area > 1


def test_peak_in_the_bend_extension_raises_only_its_segment():
    grid, _, _ = flat_grid(-6, -6, 26, 26, peaks=[(23.2, -3.6, 1500)])
    a, f, b = station("A", 0, 0), station("F", 20, 0), station("B", 20, 20)
    legs = [leg(a, f), leg(f, b, sequence=2)]
    airway_floors(legs, grid)
    assert legs[0]["airway_floor_ft"] > 6000
    assert legs[1]["airway_floor_ft"] == 1200


def test_alignments_join_consecutive_legs_of_one_airway_only():
    a, f, b, c = (
        station(n, x, 0) for n, x in (("A", 0), ("F", 10), ("B", 20), ("C", 30))
    )
    legs = [leg(a, f), leg(f, b, sequence=2), leg(b, c, name="V2")]
    chains = airway_alignments(legs)
    assert [len(chain) for chain, _ in chains] == [2, 1]
    assert len(chains[0][1]) == 3


# --- 5. MOCA publication ------------------------------------------------------


def _segment(mea, moca, *, far_fixes=False):
    if far_fixes:
        ends = [
            {"intersection": True, "makeups": [{"nm": 30.0}, {"nm": 40.0}]},
            {"intersection": True, "makeups": [{"nm": 28.0}]},
        ]
    else:
        ends = [{"name": "A"}, {"intersection": True, "makeups": [{"nm": 30.0}]}]
    return {"mea_ft": mea, "moca_ft": moca, "a": ends[0], "b": ends[1]}


@pytest.mark.parametrize(
    "mea, moca, shown",
    [
        (5000, 4500, True),  # 500 ft below.
        (5000, 4600, False),  # No cardinal altitude gained.
        (6200, 5800, True),  # Allows 6,000 near the facility.
        (6000, 6000, False),
        (None, 6000, True),
        (6000, None, False),
    ],
)
def test_moca_is_published_only_where_useful(mea, moca, shown):
    assert moca_published(_segment(mea, moca)) is shown


def test_cardinal_moca_needs_a_facility_within_25_nm():
    assert not moca_published(_segment(6200, 5800, far_fixes=True))
    assert moca_published(_segment(6300, 5800, far_fixes=True))
