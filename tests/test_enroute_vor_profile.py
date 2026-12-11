"""Synthetic checks of two-radial fixes and dogleg segment minima."""

import math

import numpy as np
import pytest

from bleakrock_charts.enroute import assessment
from bleakrock_charts.enroute.assessment import (
    FT,
    LOW_CEILING,
    NM,
    AssessmentGrid,
    _turn_check,
    radial_intersection,
)
from bleakrock_charts.enroute.vor_profile import dogleg_segments, radio_fix


def station(name, x_nm, z_nm, *, dme=False, elevation_m=0.0):
    return {
        "name": name,
        "ident": name[:3].upper(),
        "x": x_nm * NM,
        "z": z_nm * NM,
        "radio_elevation_m": elevation_m,
        "radio_position_verified": True,
        "dme_available": dme,
    }


def flat_grid(west_nm, south_nm, east_nm, north_nm, spacing=256, peaks=()):
    x0, z0 = west_nm * NM, south_nm * NM
    cols = math.ceil((east_nm - west_nm) * NM / spacing)
    rows = math.ceil((north_nm - south_nm) * NM / spacing)
    heights = np.zeros((rows + 1, cols + 1))
    for x, z, metres in peaks:
        heights[
            math.floor((z * NM - z0) / spacing), math.floor((x * NM - x0) / spacing)
        ] = metres
    return AssessmentGrid(heights, {"spacing": spacing, "x0": x0, "z0": z0}, [])


A = station("Alpha", 0, 0)
B = station("Bravo", 40, 0)


def test_radial_intersection_uses_forward_rays_only():
    point = radial_intersection(A, 45, B, 315)
    assert point / NM == pytest.approx([20, 20])
    assert radial_intersection(A, 225, B, 135) is None  # Behind both stations.
    assert radial_intersection(A, 90, B, 90) is None  # Parallel.


def test_radio_fix_without_dme_uses_tracking_and_crossing_error_corners():
    fix = radio_fix("BENDS", (A, B), (45, 315))
    assert (fix["x"] / NM, fix["z"] / NM) == pytest.approx((20, 20))
    assert fix["intersection"] and fix["divergence_deg"] == 90
    assert fix["min_divergence_deg"] == 30
    assert len(fix["_corners"]) == 8
    for ref in fix["makeups"]:
        assert ref["nm"] == pytest.approx(math.hypot(20, 20))
        assert ref["on_route"] and not ref["dme"]
    # 4.5 degree tracking and 3.6 degree crossing errors displace the fix.
    spread = np.linalg.norm(fix["_corners"] - [fix["x"], fix["z"]], axis=1) / NM
    assert 1 < spread.max() < 4


def test_radio_fix_dme_adds_slant_and_display_error_arcs():
    fix = radio_fix("BENDS", (station("Alpha", 0, 0, dme=True), B), (45, 315))
    assert len(fix["_corners"]) == 8 + 22
    # Alpha's four tracking corners come first, then its 2 x 11 DME arc points.
    ranges = np.linalg.norm(fix["_corners"][4:26], axis=1) / NM
    displayed = 28  # floor(28.28 + 0.5)
    error = max(0.5, 0.03 * displayed)
    dh = LOW_CEILING / FT / NM
    assert ranges.max() == pytest.approx(displayed + error)
    assert ranges.min() == pytest.approx(math.sqrt((displayed - error) ** 2 - dh**2))


def test_radio_fix_off_route_radial_is_only_a_cross_bearing():
    fix = radio_fix(
        "LEVEL",
        (station("Alpha", 0, 0, dme=True), station("Bravo", 40, 0, dme=True)),
        (45, 315),
        off_route=1,
    )
    first, second = fix["makeups"]
    assert first["dme"] and first["on_route"]
    assert not second["dme"] and not second["on_route"]
    assert len(fix["_corners"]) == 4 + 22


def test_radio_fix_rejects_shallow_or_distant_intersections():
    # 25 degrees of divergence is below the 30 degree minimum.
    assert radio_fix("SHALW", (A, B), (85, 290)) is None
    # A fix 49.5 NM out still qualifies at 90 degrees; 50.9 NM does not.
    assert radio_fix("FAR", (A, station("Far", 70, 0)), (45, 315)) is not None
    assert radio_fix("FAR", (A, station("Far", 72, 0)), (45, 315)) is None
    # Beyond 30 NM the required divergence grows (here to 47.25 degrees).
    wide = radio_fix("FAR", (A, station("Far", 70, 0)), (45, 315))
    assert wide["min_divergence_deg"] == pytest.approx(
        30 + 15 + (math.hypot(35, 35) - 45) / 2
    )


def test_dogleg_segments_on_flat_terrain():
    fix = radio_fix("BENDS", (A, B), (45, 315))
    grid = flat_grid(-12, -12, 52, 34)
    first, second = dogleg_segments((A, B), fix, (45, 315), grid, 405)
    assert (first["start"], first["end"]) == (A, fix)
    assert (second["start"], second["end"]) == (fix, B)
    for seg in (first, second):
        assert seg["nm"] == pytest.approx(math.hypot(20, 20))
        assert seg["moca_ft"] == seg["mea_ft"] == 2300  # 300 ft + 2,000 ft
        assert seg["crossing_a"] <= seg["moca_ft"]
        assert seg["crossing_b"] <= seg["moca_ft"]
    assert first["station"] == "Alpha" and second["station"] == "Bravo"


def test_dogleg_segment_minimum_follows_its_own_radial():
    fix = radio_fix("BENDS", (A, B), (45, 315))
    peak = (10, 10, 1000)  # On the Alpha radial, far from the Bravo leg.
    grid = flat_grid(-12, -12, 52, 34, peaks=[peak])
    first, second = dogleg_segments((A, B), fix, (45, 315), grid, 405)
    assert first["moca_ft"] == assessment._up(1000 * FT + 300 + 2000)
    assert second["moca_ft"] == 2300
    cell = first["controlling_cell"]
    assert (cell["x"] / NM, cell["z"] / NM) == pytest.approx((10, 10), abs=0.2)
    assert cell["roc_ft"] == 2000
    # Climbing away from Alpha, a crossing at the fix needs less than the MOCA.
    assert first["crossing_b"] < first["moca_ft"]


def test_dogleg_segments_need_terrain_coverage():
    fix = radio_fix("BENDS", (A, B), (45, 315))
    assert dogleg_segments((A, B), fix, (45, 315), flat_grid(0, 0, 20, 20), 405) == []


def test_intersection_turn_uses_island_corridor_continuation(monkeypatch):
    seen = []
    original = assessment._turn_polygon

    def spy(*args, **kwargs):
        seen.append((args[6], kwargs.get("corridor_width")))
        return original(*args, **kwargs)

    monkeypatch.setattr(assessment, "_turn_polygon", spy)
    fix = radio_fix("BENDS", (A, B), (45, 315))
    grid = flat_grid(-20, -20, 60, 45)
    angle, mta, floor, status = _turn_check(grid, A, fix, B, 3000, 3000, "VOR")
    assert angle == 90.0 and status == "NO HIGHER MTA" and floor == 2300
    assert set(seen) == {(4, 2), (6, 3)}
