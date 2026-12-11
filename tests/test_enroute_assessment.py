"""Synthetic checks of the enroute obstacle, radio and turn evaluation."""

import math
from types import SimpleNamespace

import numpy as np
import pytest
from shapely.geometry import Point

from bleakrock_charts.enroute import assessment
from bleakrock_charts.enroute.assessment import (
    FT,
    NM,
    AssessmentGrid,
    _backward_climb,
    _profile,
    _radio,
    _turn_check,
    _turn_polygon,
    _up,
    assess_movements,
)

# --- helpers ---------------------------------------------------------------


def flat_grid(west_nm, south_nm, east_nm, north_nm, spacing=256, peaks=()):
    """A sea-level AssessmentGrid with optional (x_nm, z_nm, metres) summits."""
    x0, z0 = west_nm * NM, south_nm * NM
    cols = math.ceil((east_nm - west_nm) * NM / spacing)
    rows = math.ceil((north_nm - south_nm) * NM / spacing)
    heights = np.zeros((rows + 1, cols + 1))
    for x, z, metres in peaks:
        ix = math.floor((x * NM - x0) / spacing)
        iz = math.floor((z * NM - z0) / spacing)
        heights[iz, ix] = metres
    return AssessmentGrid(heights, {"spacing": spacing, "x0": x0, "z0": z0}, [])


def one_cell_grid(x_nm, z_nm, height_ft):
    """Fake grid whose window holds a single obstacle cell (no cell margin)."""
    x = np.array([x_nm]) * NM
    z = np.array([[z_nm]]) * NM
    heights = np.array([[height_ft]], dtype=float)
    window = (x, z, heights, heights, np.zeros_like(heights, dtype=bool))
    return SimpleNamespace(
        margin=0, native_bounds=(-1e9, -1e9), window=lambda bounds: window
    )


def station(name, x_nm, z_nm, elevation_m=0.0, **extra):
    return {
        "name": name,
        "ident": name[:3].upper(),
        "x": x_nm * NM,
        "z": z_nm * NM,
        "radio_elevation_m": elevation_m,
        "radio_position_verified": True,
        **extra,
    }


# --- rounding and climb credit ----------------------------------------------


@pytest.mark.parametrize(
    "value, expected",
    [(0, 0), (1, 100), (99.9, 100), (100, 100), (100.0001, 200), (-50, 0)],
)
def test_up_rounds_to_next_hundred_feet(value, expected):
    assert _up(value) == expected


def test_backward_climb_uses_150_ft_per_nm_below_5000():
    assert _backward_climb(np.array([5000.0]), np.array([10.0])) == 3500


def test_backward_climb_uses_120_ft_per_nm_between_5000_and_10000():
    # All 10 NM earn 120 ft/NM: 8,000 - 1,200 ft.
    assert _backward_climb(np.array([8000.0]), np.array([10.0])) == 6800


def test_backward_climb_uses_100_ft_per_nm_above_10000_then_lower_bands():
    # 6 NM at 100 ft/NM reach 10,000 ft. The last 4 NM earn 120 ft/NM.
    assert _backward_climb(np.array([10600.0]), np.array([10.0])) == 9600


def test_backward_climb_crosses_all_three_bands():
    # 5 NM at 100, 41.67 NM at 120 and the remaining 8.33 NM at 150 ft/NM.
    assert _backward_climb(np.array([10500.0]), np.array([55.0])) == 3800


def test_backward_climb_gives_no_credit_behind_the_fix_and_keeps_inputs():
    required = np.array([4000.0, 6000.0])
    miles = np.array([-3.0, 20.0])
    assert _backward_climb(required, miles) == 4000
    assert required.tolist() == [4000.0, 6000.0]
    assert miles.tolist() == [-3.0, 20.0]


def test_backward_climb_is_controlled_by_the_highest_cell():
    # The far 8,000 ft cell gets 20 NM at 120 ft/NM; the near cell none.
    assert _backward_climb(np.array([3000.0, 8000.0]), np.array([0.0, 20.0])) == 5600
    assert _backward_climb(np.array([6000.0, 8000.0]), np.array([0.0, 20.0])) == 6000


# --- NDB secondary clearance steps --------------------------------------------


STAT_NM = 1609.344 / NM


@pytest.mark.parametrize(
    "statute_miles, clearance",
    [(0.5, 1500), (1.5, 1400), (2.5, 1300), (3.5, 1200), (4.0 - 1e-6, 1200)],
)
def test_ndb_secondary_clearance_steps_by_statute_mile(statute_miles, clearance):
    lateral = 4.34 + statute_miles * STAT_NM
    leg = {"a": {"x": 0, "z": 0}, "b": {"x": 80 * NM, "z": 0}, "nm": 80}
    grid = one_cell_grid(10, lateral, 1000)
    assert _profile({**leg, "family": "NDB"}, grid)["moca"] == 1000 + clearance


def test_ndb_primary_and_outer_secondary_clearances():
    leg = {
        "a": {"x": 0, "z": 0},
        "b": {"x": 80 * NM, "z": 0},
        "nm": 80,
        "family": "NDB",
    }
    assert _profile(leg, one_cell_grid(10, 4.0, 1000))["moca"] == 3000
    # Beyond four statute miles into the secondary, 1,100 ft remains.
    assert _profile(leg, one_cell_grid(10, 8.6, 1000))["moca"] == 2100


@pytest.mark.parametrize("along, clearance", [(24.5, 1400), (25.5, 1500)])
def test_ndb_secondary_switches_to_1500_ft_beyond_25_nm(along, clearance):
    lateral = 4.34 + 1.5 * STAT_NM
    leg = {"a": {"x": 0, "z": 0}, "b": {"x": 80 * NM, "z": 0}, "nm": 80}
    grid = one_cell_grid(along, lateral, 1000)
    assert _profile({**leg, "family": "NDB"}, grid)["moca"] == 1000 + clearance
    # Measured from either facility toward the midpoint.
    mirrored = one_cell_grid(80 - along, lateral, 1000)
    assert _profile({**leg, "family": "NDB"}, mirrored)["moca"] == 1000 + clearance


# --- radio horizon --------------------------------------------------------


def vor_leg(nm, elevation_m=0.0):
    return {
        "family": "VOR",
        "nm": nm,
        "a": station("Alpha", 0, 0, elevation_m),
        "b": station("Bravo", nm, 0, elevation_m),
    }


def test_radio_restores_ocean_offset_for_vor_horizon():
    leg = vor_leg(100)
    assert _radio(leg, 1000, 0) is False
    assert _radio(leg, 1000, 405) is True


def test_radio_tests_vor_signal_at_least_4_nm_off_course():
    # Lateral is hypot(5, 4) = 6.40 NM, not hypot(5, 2) = 5.39 NM. At 25 ft
    # and sea level the horizon is 1.23 * sqrt(25) = 6.15 NM.
    leg = vor_leg(10)
    assert _radio(leg, 25, 0) is False
    assert _radio(leg, 28, 0) is True


def test_radio_clamps_submerged_transmitter_to_world_zero():
    leg = vor_leg(100, elevation_m=-500)
    # Transmitter world height is max(0, -500 + 405 m) = 0.
    expected = 1.23 * math.sqrt(3000 + 405 * FT) > math.hypot(50, 4)
    assert _radio(leg, 3000, 405) is expected


def test_radio_requires_verified_positions_and_ndb_range():
    leg = vor_leg(20)
    leg["b"]["radio_position_verified"] = False
    assert _radio(leg, 5000, 405) is None
    ndb = {
        "family": "NDB",
        "nm": 40,
        "a": station("Alpha", 0, 0, ndb_range_nm=25),
        "b": station("Bravo", 40, 0),
    }
    assert _radio(ndb, 3000, 405) is None
    ndb["b"]["ndb_range_nm"] = 25
    assert _radio(ndb, 3000, 405) is True
    ndb["nm"] = 50  # hypot(25, 4.34) exceeds the 25 NM range.
    assert _radio(ndb, 3000, 405) is False


def test_radio_full_radial_checks_only_the_first_station_over_the_whole_leg():
    leg = vor_leg(100)
    leg["b"]["radio_position_verified"] = False
    assert _radio(leg, 2000, 405, full_radial=True) is True
    assert _radio(leg, 2000, 0, full_radial=True) is False


# --- overhead turn areas ----------------------------------------------------


NORTH, EAST = (0.0, 1.0), (1.0, 0.0)


@pytest.mark.parametrize("degrees", [60, 90, 120])
def test_victor_turn_area_covers_overshoot_band_beyond_full_size_reconnect(degrees):
    delta = math.radians(degrees)
    out = np.array([math.sin(delta), math.cos(delta)])
    left = np.array([-out[1], out[0]])
    fix = {"x": 0.0, "z": 0.0}
    old = _turn_polygon(fix, NORTH, out, delta, 8, 4, 6)
    new = _turn_polygon(fix, NORTH, out, delta, 8, 4, 6, corridor_width=3)
    assert old.difference(new).area < 1  # square metres of buffer rounding
    # A point 3.5 NM outside the turn, beyond the 3 NM straight corridor.
    point = Point(*((10 * out + 3.5 * left) * NM))
    assert new.contains(point)
    if degrees == 90:
        assert not old.contains(point)


@pytest.mark.parametrize("along", [6, 10])
def test_low_altitude_right_turn_covers_formerly_unassessed_point(along):
    delta = math.pi / 2
    fix = {"x": 0.0, "z": 0.0}
    point = Point(along * NM, 3.5 * NM)  # North of the eastbound course.
    old = _turn_polygon(fix, NORTH, EAST, delta, 4, 4, 6)
    new = _turn_polygon(fix, NORTH, EAST, delta, 4, 4, 6, corridor_width=3)
    assert not old.contains(point)
    assert new.contains(point)


def test_turn_extension_stops_at_the_island_corridor_width():
    fix = {"x": 0.0, "z": 0.0}
    shape = _turn_polygon(fix, NORTH, EAST, math.pi / 2, 4, 4, 6, corridor_width=3)
    xs, zs = (np.array(c) / NM for c in shape.exterior.xy)
    # The far end converges at 30 degrees and terminates at the 3 NM edge.
    tip = np.argmax(xs)
    assert zs[tip] == pytest.approx(3, abs=0.02)
    # Without a narrower corridor (NDB) the shape is unchanged.
    plain = _turn_polygon(fix, NORTH, EAST, math.pi / 2, 4, 4, 6)
    same = _turn_polygon(fix, NORTH, EAST, math.pi / 2, 4, 4, 6, corridor_width=6)
    assert plain.symmetric_difference(same).area == pytest.approx(0)


def test_turn_area_includes_both_adverse_index_arcs():
    fix = {"x": 0.0, "z": 0.0}
    shape = _turn_polygon(fix, NORTH, EAST, math.pi / 2, 2, 2, 4)
    # Late index 2 NM past the fix and 2 NM either side of the inbound course.
    for x, z in ((-2, 2), (2, 2)):
        assert shape.buffer(1).contains(Point(x * NM, z * NM))
    # The outer arc of the late, outside index reaches 4 NM north of the course.
    assert max(np.array(shape.exterior.xy[1]) / NM) == pytest.approx(4, abs=0.05)


def test_ridge_in_overshoot_band_raises_victor_turn_minimum():
    previous = station("South", 0, -20)
    fix = station("Turn", 0, 0)
    following = station("East", 20, 0)
    flat = flat_grid(-12, -22, 34, 22)
    ridge = flat_grid(-12, -22, 34, 22, peaks=[(10, 3.5, 1000)])
    args = (previous, fix, following, 3000, 3000, "VOR")
    assert _turn_check(flat, *args) == (90.0, None, 2300, "NO HIGHER MTA")
    expected = _up(1000 * FT + 300 + 1500)
    assert _turn_check(ridge, *args) == (90.0, expected, expected, "MTA")
    # The straight corridor alone never saw that ridge.
    leg = {"a": fix, "b": following, "nm": 20, "family": "VOR"}
    assert _profile(leg, ridge)["moca"] == _profile(leg, flat)["moca"] == 2300


def test_ndb_turns_keep_their_full_width_reconnect(monkeypatch):
    seen = []
    original = assessment._turn_polygon

    def spy(*args, **kwargs):
        seen.append(kwargs.get("corridor_width"))
        return original(*args, **kwargs)

    monkeypatch.setattr(assessment, "_turn_polygon", spy)
    grid = flat_grid(-12, -22, 34, 22)
    previous, fix, following = (
        station("South", 0, -20),
        station("Turn", 0, 0),
        station("East", 20, 0),
    )
    _turn_check(grid, previous, fix, following, 3000, 3000, "NDB")
    assert seen == [None, None]
    seen.clear()
    _turn_check(grid, previous, fix, following, 3000, 3000, "VOR")
    assert seen == [2, 3]


def test_turn_check_short_circuits():
    a, fix, b = station("A", 0, -10), station("F", 0, 0), station("B", 0, 10)
    assert _turn_check(None, a, fix, b, None, 5000, "VOR")[3].startswith("NE")
    assert _turn_check(None, a, fix, b, 5000, 5000, "VOR") == (
        0.0,
        None,
        None,
        "NO HIGHER MTA",
    )


# --- MCA / MTA publication ------------------------------------------------


def two_legs(prior_mea, out_mea, crossing):
    a, fix, b = station("A", 0, -20), station("F", 0, 0), station("B", 20, 0)
    inbound = {
        "name": "V1",
        "family": "VOR",
        "a": a,
        "b": fix,
        "mea_ft": prior_mea,
        "_crossing_a": 0,
        "_crossing_b": 0,
    }
    outbound = {
        "name": "V1",
        "family": "VOR",
        "a": fix,
        "b": b,
        "mea_ft": out_mea,
        "_crossing_a": crossing,
        "_crossing_b": 0,
    }
    return inbound, outbound


def run_movements(monkeypatch, legs, turn):
    def fake_turn(grid, previous, fix, following, prior, nxt, family):
        return turn(prior, nxt) if callable(turn) else turn

    monkeypatch.setattr(assessment, "_turn_check", fake_turn)
    assess_movements(legs, None)
    (outbound_eval,) = [m for m in legs[1]["mca_evaluations"] if m["at"] == "F"]
    (outbound_turn,) = [m for m in legs[1]["turns"] if m["at"] == "F"]
    return outbound_eval, outbound_turn


def test_mta_is_not_duplicated_as_an_mca(monkeypatch):
    legs = two_legs(5000, 8000, crossing=7000)
    move, turn = run_movements(monkeypatch, legs, (90.0, 9000, 9000, "MTA"))
    assert turn["mta_ft"] == 9000
    assert move["mca_ft"] is None and move["status"] == "NO HIGHER MCA"
    assert legs[1]["mta_at_a_ft"] == 9000 and legs[1]["mta_at_a_status"] == "REQUIRED"
    assert legs[1]["mca_at_a_ft"] is None and legs[1]["mca_at_a_status"] == "NONE"


def test_climb_requirement_above_the_mta_is_still_an_mca(monkeypatch):
    legs = two_legs(5000, 8000, crossing=9500)
    move, turn = run_movements(monkeypatch, legs, (90.0, 9000, 9000, "MTA"))
    assert (move["mca_ft"], turn["mta_ft"]) == (9500, 9000)


def test_turn_floor_without_mta_is_carried_by_the_mca(monkeypatch):
    legs = two_legs(5000, 8000, crossing=6000)
    move, turn = run_movements(monkeypatch, legs, (90.0, None, 7500, "NO HIGHER MTA"))
    assert turn["mta_ft"] is None
    assert move["mca_ft"] == 7500 and move["status"] == "MCA"


def test_crossing_requirement_controls_mca(monkeypatch):
    legs = two_legs(5000, 8000, crossing=6500)
    move, _ = run_movements(monkeypatch, legs, (30.0, None, 4000, "NO HIGHER MTA"))
    assert move["mca_ft"] == 6500


def test_no_mca_when_outbound_mea_does_not_rise_or_climb_is_easy(monkeypatch):
    legs = two_legs(8000, 8000, crossing=9000)
    move, _ = run_movements(monkeypatch, legs, (30.0, None, 4000, "NO HIGHER MTA"))
    assert move["mca_ft"] is None
    legs = two_legs(5000, 8000, crossing=4800)
    move, _ = run_movements(monkeypatch, legs, (30.0, None, 4000, "NO HIGHER MTA"))
    assert move["mca_ft"] is None and move["status"] == "NO HIGHER MCA"


def test_unassessed_turn_marks_both_restrictions_ne(monkeypatch):
    legs = two_legs(5000, 8000, crossing=9000)
    reason = "NE: turn extends beyond elevation coverage"
    move, turn = run_movements(monkeypatch, legs, (90.0, None, None, reason))
    assert move["status"] == turn["status"] == reason
    assert move["mca_ft"] is None and not turn["available_below_18000"]
    assert legs[1]["mca_at_a_status"] == legs[1]["mta_at_a_status"] == "NE"


def test_separated_components_are_not_a_through_turn():
    legs = two_legs(5000, 8000, crossing=9000)
    legs[0]["b"] = {**legs[0]["b"], "x": legs[0]["b"]["x"] + 150}
    assess_movements(legs, None)
    (turn,) = legs[1]["turns"]
    assert turn["status"] == "NE: adjacent MEA unavailable"
