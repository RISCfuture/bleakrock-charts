"""TERPS compliance checks for the approach designer on synthetic terrain.

Each test names the FAA Order 8260.3G / 8260.19K paragraph it exercises.
"""

import math
from collections import Counter

import numpy as np
import pytest

from bleakrock_charts.terminal import approach as ta
from bleakrock_charts.terminal import ndb
from bleakrock_charts.terminal.msa import (
    LOCAL_BUFFER_NM,
    LOCAL_RADIUS_NM,
    REFERENCE_BUFFER_NM,
)
from bleakrock_charts.terminal.plates.airport_page import _minima
from bleakrock_charts.terminal.plates.approach_page import descent_notes
from bleakrock_charts.terminal.terrain import FT, NM, TerminalTerrain

NAME = "Test"


def make_terrain(tmp_path, *, cells=256, spacing=512.0, obstacles=()):
    """A flat sea-level TerminalTerrain about 35 NM each side of (0, 0)."""
    half = cells * spacing / 2
    lattice = np.zeros((cells + 1, cells + 1), dtype=np.float32)
    np.savez(tmp_path / "terrain.npz", max_elevation=lattice, elevation=lattice)
    meta = {
        "x0": -half,
        "z0": -half,
        "spacing": spacing,
        "basemap_bounds": [-half, -half, half, half],
        "ocean_world_y_m": 405.0,
    }
    ground = {"obstacles": [dict(o) for o in obstacles], "terrain_envelope": None}
    return TerminalTerrain(tmp_path, {"terrain": meta, "towers": []}, ground)


def vor(x=0.0, z=0.0):
    return {
        "name": NAME,
        "ident": "TST",
        "family": "VOR",
        "frequency": 114.0,
        "x": x,
        "z": z,
        "elevation_ft": 0.0,
        "range_nm": None,
    }


def runway(ident="36", x=0.0, z=2 * NM, course=0.0, tdze=0.0, length=1500.0):
    far = ta.shift(np.array([x, z]), course, length / NM)
    return {
        "ident": ident,
        "x": x,
        "z": z,
        "der_x": float(far[0]),
        "der_z": float(far[1]),
        "course": course,
        "elevation_ft": 0.0,
        "tdze_ft": tdze,
        "width_m": 30.0,
        "length_m": length,
        "papi": {"nominal_angle_deg": 3.0, "nominal_tch_ft": 40},
    }


def design(grid, ends, *, flen=7, ilen=7, advance=1.15, force_circle=False):
    """One VOR/DME candidate: station at the origin, course 360 to RWY 36."""
    st = vor()
    end = ends[0]
    geom = ta.proc_altitudes(grid, st, end, 0.0, flen, ilen, advance)
    geom["force_circle"] = force_circle
    cache = {"ndbs": [], "airspace": {}, "sea_ft": 405 * FT}
    field = ta.circle_min(grid, ends, 0.0)
    return ta.make_vor(
        grid,
        st,
        {"name": NAME, "elevation_m": 0.0},
        end,
        ends,
        geom,
        {NAME: [("V1", 3000)]},
        cache,
        field,
    )


# --- ¶3-2-2.d excessive length of final -------------------------------------


def test_excess_length_matches_formula_3_2_5_example():
    assert ta.excess_length_roc(6.47) == pytest.approx(23.5)
    assert ta.excess_length_roc(6.0) == 0
    assert ta.excess_length_roc(5.2) == 0


def test_excess_length_exception_after_a_close_stepdown_fix():
    # Basic ROC between the stepdown fix and the MAP when under 6 NM remains.
    assert ta.excess_length_roc(8.0, stepdown_to_map_nm=4.0) == 0
    assert ta.excess_length_roc(8.0, stepdown_to_map_nm=6.5) == pytest.approx(100)


def test_long_final_adds_excess_length_roc_before_rounding(tmp_path):
    grid = make_terrain(tmp_path)
    end = runway()
    short = ta.proc_altitudes(grid, vor(), end, 0.0, 5, 5, 1.15)
    long = ta.proc_altitudes(grid, vor(), end, 0.0, 9.8, 5, 1.15)
    assert short["finals"] == 500
    assert long["final_nm"] == pytest.approx(8.65)
    # 500 + 50 x 2.65 = 632.5 ft, rounded once to 700 ft.
    assert long["excess_roc"] == pytest.approx(132.5)
    assert long["finals"] == 700


# --- ¶2-3-2.c local MSA buffer (documented game allowance) -------------------


def test_local_msa_keeps_the_documented_two_mile_buffer_allowance():
    # A deliberate deviation for the reduced world; the 25 NM reference keeps 4 NM.
    assert (LOCAL_RADIUS_NM, LOCAL_BUFFER_NM, REFERENCE_BUFFER_NM) == (12.5, 2, 4)


# --- ¶2-6-4.d/e(2) circling VDA from stepdown fixes --------------------------


def test_circling_vda_checks_each_stepdown_fix():
    faf = np.array([0.0, 0.0])
    map_pt = np.array([0.0, 6 * NM])
    ends = [{"x": 0.0, "z": 7 * NM}]
    from_faf = ta.circling_vda(3000, 1000, faf, map_pt, ends)
    assert from_faf == pytest.approx(math.degrees(math.atan2(2000, 6 * ta.FNM)))
    # A stepdown fix 1 NM before the MAP, 800 ft above the CMDA: 7.5 degrees.
    step = (1800, np.array([0.0, 5 * NM]))
    worst = ta.circling_vda(3000, 1000, faf, map_pt, ends, [step])
    assert worst == pytest.approx(math.degrees(math.atan2(800, ta.FNM)))
    assert worst > ta.MAX_VDA_CAT_A


def test_circling_fep_is_the_nearest_landing_surface_edge():
    # A runway crossing the course 3 NM ahead is nearer than any threshold.
    ends = [
        {"x": -0.5 * NM, "z": 3 * NM, "der_x": 0.5 * NM, "der_z": 3 * NM, "width_m": 0}
    ]
    assert ta.surface_distance_nm(np.array([0.0, 0.0]), ends) == pytest.approx(3)
    vda = ta.circling_vda(2000, 1000, np.array([0.0, 0.0]), [0.0, 5 * NM], ends)
    assert vda == pytest.approx(math.degrees(math.atan2(1000, 3 * ta.FNM)))


# --- ¶4-2-4.d via ¶6-2-4.d procedure-turn altitude difference ---------------


@pytest.mark.parametrize(
    ("distance", "allowed"),
    [(1.5, 1000), (2.0, 1000), (2.05, 975), (2.4, 900), (3.0, 750), (8, 0)],
)
def test_pt_completion_to_mda_allowance(distance, allowed):
    assert ta.pt_mda_allowance(distance) == allowed


def test_ten_mile_pt_allows_fifteen_hundred_feet():
    assert ta.pt_mda_allowance(2.5, pt_nm=10) == 1375


def test_pt_distance_straight_in_uses_centerline_intersection():
    end = runway(z=0.0)
    # Facility 3 NM before the threshold on the centerline: the course meets
    # the centerline everywhere, so the 3,000 ft point applies.
    st = vor(z=-3 * NM)
    assert ta.pt_distance_straight_nm(st, end, 0.0) == pytest.approx(3 - 3000 / ta.FNM)


def test_pt_distance_circling_to_first_landing_surface():
    st = vor()
    # The course crosses a 30 m wide runway 2.5 NM beyond the facility.
    ends = [runway(ident="09", x=-0.5 * NM, z=2.5 * NM, course=90.0, length=NM)]
    assert ta.pt_distance_circling_nm(st, ends, 0.0) == pytest.approx(
        2.5 - 15 / NM, abs=1e-3
    )
    assert ta.pt_mda_allowance(ta.pt_distance_circling_nm(st, ends, 0.0)) == 875
    # A surface off the course nearer than the PT distance from its start.
    side = [runway(ident="36", x=3 * NM, z=-1 * NM, length=100)]
    nearest = ta.surface_distance_nm(ta.shift(ta.pos(st), 0.0, -5), side)
    assert ta.pt_distance_circling_nm(st, side, 0.0) == pytest.approx(5 - nearest)


# --- ¶2-9-9.c stepdown placement and benefit ---------------------------------


def test_stepdown_must_be_one_mile_and_fix_error_before_the_map(tmp_path):
    # FAF 7.8 NM and MAP 2 NM before the station; obstacle only before 4.9 NM.
    grid = make_terrain(
        tmp_path, obstacles=[{"x": 0.0, "z": -6.5 * NM, "top_ft": 1000.0}]
    )
    geom = ta.proc_altitudes(grid, vor(), runway(), 0.0, 9.8, 5, 4.0)
    assert geom["finals"] == 1500
    counts = Counter()
    variants = ta.stepdown_variants(grid, vor(), geom, 9.8, counts)
    # 3 NM before the threshold lies beyond the MAP (and inside 1.5 DME);
    # 4.5 NM leaves only 0.5 NM to the MAP. Only 6 NM is acceptable.
    assert [v["step"][0] for v in variants] == [6.0]
    assert counts["stepdown fix within 1 NM or fix error of MAP"] == 1
    assert variants[0]["step"][2] == 500
    assert variants[0]["map_excess"] == 0


def test_stepdown_needs_sixty_feet_or_lower_visibility():
    def proc(mda, vis):
        return {"minima": {"mda_ft": mda, "visibility_sm": vis}}

    assert ta.stepdown_pays(proc(1440, 2), proc(1500, 2), {})
    assert not ta.stepdown_pays(proc(1460, 2), proc(1500, 2), {})
    assert ta.stepdown_pays(proc(1500, 1.75), proc(1500, 2), {})
    assert ta.stepdown_pays(proc(1440, 2), None, {"finals": 1500})
    assert not ta.stepdown_pays(proc(1460, 2), None, {"finals": 1500})


# --- ¶2-6-4.c(2), 8260.19K ¶8-6-11.o(1) straight-in angle for circling-only ---


def test_aligned_circling_only_keeps_straight_in_angle_and_tch(tmp_path):
    # High intermediate terrain makes the straight-in angle exceed the PAPI
    # limit, so only circling minimums are published.
    grid = make_terrain(
        tmp_path, obstacles=[{"x": 0.0, "z": -9 * NM, "top_ft": 2000.0}]
    )
    p, reason = design(grid, [runway()])
    assert reason == "supported"
    assert p["circling"] and p["straight_in_aligned"]
    assert p["vda_deg"] == pytest.approx(3.85)
    assert p["tch_ft"] == 40
    assert p["circling_vda_deg"] == pytest.approx(3.86, abs=0.01)
    assert descent_notes(p) == ["Descent angle 3.85°", "TCH 40′"]


def test_non_aligned_circling_charts_no_descent_angle(tmp_path):
    grid = make_terrain(tmp_path)
    p, reason = design(grid, [runway()], force_circle=True)
    assert reason == "supported"
    assert p["circling"] and not p["straight_in_aligned"]
    assert p["vda_deg"] is None and p["tch_ft"] is None
    assert p["circling_vda_deg"] is not None
    assert descent_notes(p) == []


def test_descent_notes_ignore_legacy_circling_angle():
    legacy = {"circling": True, "vda_deg": 4.1, "tch_ft": None}
    assert descent_notes(legacy) == []


# --- ¶3-2-1.c straight-in minimum HAT above TDZE -----------------------------


def test_straight_in_minimum_hat_uses_tdze(tmp_path):
    grid = make_terrain(tmp_path)
    p, reason = design(grid, [runway(tdze=400.0)])
    assert reason == "supported" and not p["circling"]
    # Threshold at 0 ft would allow 250 ft; TDZE 400 + 250 rounds to 660 ft.
    assert p["minima"]["mda_ft"] == 660
    assert p["minima"]["hat_ft"] == 260


# --- ¶5-2-5 / ¶2-8-3 circling MAP and the first usable landing surface ------


def test_circling_map_beyond_first_landing_surface_is_rejected(tmp_path):
    grid = make_terrain(tmp_path)
    # A second runway crosses the course 3.5 NM after the FAF; the MAP is 5.85.
    cross = runway(ident="09", x=-0.3 * NM, z=-1.5 * NM, course=90.0, length=1100)
    p, reason = design(grid, [runway(), cross], force_circle=True)
    assert p is None
    assert reason == "circling MAP beyond first usable landing surface"


def test_on_airport_uses_one_mile_from_landing_surface():
    ends = [runway(z=0.0)]
    assert ta.on_airport(vor(x=0.9 * NM, z=0.2 * NM), ends)
    assert not ta.on_airport(vor(x=1.2 * NM, z=0.2 * NM), ends)
    # Beyond the far end of a 1,500 m runway by less than 1 NM.
    assert ta.on_airport(vor(z=1500 + 0.8 * NM), ends)


# --- ¶5-2-4.a / ¶7-1-5.a NDB alignment by facility location -----------------


def test_remote_ndb_alignment_tolerance_depends_on_facility_location():
    end = runway(z=0.0)
    # 20 degree course meeting the centerline 4,000 ft before the threshold.
    meet = ta.shift(ta.pos(end), 0.0, -4000 / ta.FNM)
    faf = {
        "x": float(ta.shift(meet, 20.0, -5)[0]),
        "z": float(ta.shift(meet, 20.0, -5)[1]),
    }
    amap = {"x": float(meet[0]), "z": float(meet[1])}
    assert ndb._approach_alignment(faf, amap, end, on_airport=True)
    assert not ndb._approach_alignment(faf, amap, end, on_airport=False)
    # 2,000 ft out satisfies both.
    meet = ta.shift(ta.pos(end), 0.0, -2000 / ta.FNM)
    faf = {
        "x": float(ta.shift(meet, 20.0, -5)[0]),
        "z": float(ta.shift(meet, 20.0, -5)[1]),
    }
    amap = {"x": float(meet[0]), "z": float(meet[1])}
    assert ndb._approach_alignment(faf, amap, end, on_airport=False)


# --- ¶3-4-1.d, 8260.19K ¶8-6-12.b(4) alternate minimums ---------------------


def test_alternate_minimums_standard_when_neither_exceeds_800_2():
    assert ta.alternate_minima(800, 1.75) == {
        "alternate_standard": True,
        "alternate_ceiling_ft": None,
        "alternate_visibility_sm": None,
    }
    # Either value exceeding the table publishes both (1000-2 example).
    assert ta.alternate_minima(923, 1.75) == {
        "alternate_standard": False,
        "alternate_ceiling_ft": 1000,
        "alternate_visibility_sm": 2,
    }
    assert ta.alternate_minima(500, 2.25)["alternate_ceiling_ft"] == 800


def test_airport_page_enters_standard_for_standard_alternate():
    apps = [
        {"title": "VOR/DME-A", "minima": ta.alternate_minima(800, 1.75)},
        {"title": "NDB-B", "minima": ta.alternate_minima(3123, 1.75)},
    ]
    _, alternate = _minima({"ends": []}, apps, [])
    assert alternate.rows[0] == ("VOR/DME-A", "Standard")
    assert alternate.rows[1][1] == "3200-2"  # Jeppesen ceiling-visibility


def test_no_faf_ndb_pt_completion_within_allowance_of_mda(tmp_path):
    # Terrain under the procedure-turn area but outside the final area makes
    # the PT altitude control the MDA.
    grid = make_terrain(
        tmp_path, obstacles=[{"x": 4.5 * NM, "z": 4.5 * NM, "top_ft": 2000.0}]
    )

    def beacon(name, ident, z):
        return {
            "name": name,
            "ident": ident,
            "family": "NDB",
            "frequency": 400,
            "x": 0.0,
            "z": z,
            "elevation_ft": 0.0,
            "range_nm": 40,
        }

    st, other = beacon(NAME, "TT", 0.0), beacon("Other", "OT", 10 * NM)
    end = runway(z=-0.3 * NM)
    accepted, counts = ta._ndb_attempts(
        {"name": NAME, "elevation_m": 0.0},
        end,
        [end],
        st,
        [st, other],
        grid,
        {"Other": [("V1", 3000)]},
        None,
        {"sea_ft": 405 * FT},
    )
    assert accepted
    controlled = 0
    for p in accepted:
        cr = p["course_deg"]
        allow = ta.pt_mda_allowance(
            ta.pt_distance_straight_nm(st, end, cr)
            if not p["circling"]
            else ta.pt_distance_circling_nm(st, [end], cr)
        )
        gap = p["procedure_turn"]["altitude_ft"] - p["minima"]["mda_ft"]
        assert gap <= allow
        controlled += gap > allow - 100
        assert p["vda_deg"] is None  # no-FAF, no stepdown: ¶2-6-4
    assert controlled
