"""FAA departure documentation checks (Orders 8260.3G and 8260.46K) on synthetic data."""

import math
import re

import numpy as np
import pytest
from reportlab.pdfgen.canvas import Canvas
from test_plates import MSA, Terrain, airport, graphic_departure, ground, page_text
from test_terminal_design import cell_center, make_terrain, runway_end

from bleakrock_charts.terminal import departure as dep
from bleakrock_charts.terminal import departure_radial
from bleakrock_charts.terminal.departure import (
    NM,
    OCS_FT_NM,
    _initial,
    _instrument_text,
    _lateral,
    _obstacle_notes,
    _vcoa_text,
    airport_elevation,
    obstacle_distance,
    outside_ica_gradient,
    published_gradient,
    reportable_visibility,
    takeoff_minimums,
    takeoff_options,
)
from bleakrock_charts.terminal.plates.airport_page import (
    _odp_rows,
    airport_pages,
    draw_airport_page,
)
from bleakrock_charts.terminal.plates.odp_page import draw_departure, route_lines
from bleakrock_charts.terminal.plates.type import H, W

FT = 1 / 0.3048


def _clean(text):
    return re.sub(r"\s+", " ", text)


def _single_obstacle(tmp_path, along_nm, top_ft, lateral_m=0.0, width_m=30.0):
    """Runway course 360 from (0, -3000); one stock obstacle at a cell centre."""
    end = runway_end(width_m=width_m)
    grid = make_terrain(tmp_path, cells=1024, spacing=8.0)
    x, z = cell_center(grid.fine, lateral_m, end["der_z"] + along_nm * NM)
    grid = make_terrain(
        tmp_path,
        cells=1024,
        spacing=8.0,
        obstacles=[{"x": x, "z": z, "top_ft": top_ft}],
    )
    near = max(0.0, (z - end["der_z"] - grid.fine.margin) / NM)
    return end, grid, near, (x, z)


# --- 7. exact 40:1 OCS ---------------------------------------------------------


def test_ocs_is_exact_forty_to_one():
    # 1852 m / 40 per NM; the ICAE height 303.8 ft equals two NM of it.
    assert OCS_FT_NM == pytest.approx(1852 / 0.3048 / 40)
    assert OCS_FT_NM == pytest.approx(151.90, abs=0.005)
    assert 2 * OCS_FT_NM == pytest.approx(dep.ICAE_FT, abs=0.05)


# --- 1. DER crossing height for low, close-in obstacles ------------------------


def test_low_close_in_der_crossing_is_actual_penetration_not_35(tmp_path):
    end, grid, near, _ = _single_obstacle(tmp_path, 0.1, 30.0)
    result = _initial(end, grid)
    assert result["gradient_ft_nm"] == 200
    expected = math.ceil(30.0 - OCS_FT_NM * near)
    assert 0 < expected < 35
    assert result["low_obstacle_der_crossing_ft"] == expected
    (note,) = _obstacle_notes("36", result)
    assert note == (
        "RWY 36 LOW, CLOSE-IN OBSTACLES: OBSTACLES 35 FT AND BELOW. "
        f"CROSSING DER {expected} FT ABOVE DER ELEV CLEARS LOW, CLOSE-IN OBSTACLES."
    )


def test_low_close_in_over_35_ft_is_described_with_height_above_der(tmp_path):
    end, grid, near, _ = _single_obstacle(tmp_path, 0.15, 120.0)
    result = _initial(end, grid)
    (group,) = result["low_close_in"]
    # The point obstacle can fill a neighbouring cell nearer the DER as well.
    crossing = result["low_obstacle_der_crossing_ft"]
    assert crossing == group["penetration_ft"]
    assert 0 <= crossing - math.ceil(120.0 - OCS_FT_NM * near) <= 2
    assert 35 < crossing <= 150
    assert group["over_35_ft"] and group["sides"] == ["crossing"]
    (note,) = _obstacle_notes("36", result)
    assert note.startswith("RWY 36 LOW, CLOSE-IN OBSTACLES: TERRAIN/OBSTACLE")
    assert "CROSSING CENTERLINE, 120 FT MSL, 120 FT ABOVE DER." in note
    assert note.endswith(
        f"CROSSING DER {crossing} FT ABOVE DER ELEV CLEARS LOW, CLOSE-IN OBSTACLES."
    )


def test_low_close_in_over_150_ft_publishes_no_crossing_height(tmp_path):
    # Just past the DER: a 151.5-ft top is still low, close-in (CG to 199 ft)
    # but penetrates by more than 150 ft, so §13-2-2.b(2)(a) gives no option.
    end, grid, near, _ = _single_obstacle(tmp_path, 0.0, 151.5)
    assert near == 0
    result = _initial(end, grid)
    assert result["status"] == "checked" and result["gradient_ft_nm"] == 200
    assert result["low_close_in_penetration_ft"] == 152
    assert "low_obstacle_der_crossing_ft" not in result
    notes = " ".join(_obstacle_notes("36", result))
    assert "CROSSING DER" not in notes and "35 FT ABOVE" not in notes


def test_instrument_procedure_has_no_default_der_crossing_note():
    source = open(dep.__file__).read()
    assert "Cross the DER at least" not in source
    assert "low_obstacle_der_crossing_ft', 35" not in source


# --- 2. ICA takeoff minimums obstacles -----------------------------------------


def _proc(gradient, until=5000, outside=200):
    return {
        "gradient_ft_nm": gradient,
        "gradient_until_ft": until,
        "design": {"outside_ica_gradient_ft_nm": outside},
    }


def test_ica_takeoff_obstacle_gets_ceiling_visibility_cg_and_der_options(tmp_path):
    end, grid, near, (x, z) = _single_obstacle(tmp_path, 1.5, 300.0)
    result = _initial(end, grid, airport_ft=0.0)
    cg = result["gradient_ft_nm"]
    assert cg == math.ceil(300 / (0.76 * near))
    tom = result["takeoff_minimums_obstacles"]
    # §3-5-2.a: 300 ft above the airport; 1.5 NM is 1.73 SM -> 1 3/4.
    assert tom["ceiling_ft"] == 300
    assert tom["visibility_sm"] == 1.75
    crossing = math.ceil(300 - OCS_FT_NM * near)
    assert tom["der_crossing_ft"] == crossing
    proc = _proc(published_gradient(cg))
    text = takeoff_minimums(proc, result)
    assert text == (
        f"300-1 3/4 OR STANDARD WITH MINIMUM CLIMB OF {cg} FT/NM TO 5000 OR "
        f"STANDARD AND CROSSING DER {crossing} FT ABOVE DER ELEV CLEARS TAKEOFF "
        "MINIMUMS OBSTACLES."
    )
    vcoa = {"vcoa": {"ceiling_agl_ft": 3000, "visibility_sm": 3}}
    assert takeoff_minimums(proc, result, vcoa).endswith(", OR 3000-3 FOR VCOA.")
    notes = _obstacle_notes("36", result)
    assert notes[-1].startswith("RWY 36 TAKEOFF MINIMUMS OBSTACLES: ")
    assert "300 FT MSL, 300 FT ABOVE DER" in notes[-1]
    assert notes[-1].endswith(
        f"CROSSING DER {crossing} FT ABOVE DER ELEV CLEARS TAKEOFF MINIMUMS OBSTACLES."
    )


def test_ica_options_carry_the_outside_gradient_and_yield_to_a_higher_one(tmp_path):
    end, grid, _, _ = _single_obstacle(tmp_path, 1.5, 300.0)
    result = _initial(end, grid, airport_ft=0.0)
    cg = result["gradient_ft_nm"]
    # Outside CG lower than the ICA CG: options keep the outside CG (§2-1-3.f(2)).
    text = takeoff_minimums(_proc(cg, 4000, 230), result)
    assert text.startswith("300-1 3/4 WITH MINIMUM CLIMB OF 230 FT/NM TO 4000 OR ")
    assert text.endswith("OBSTACLES WITH MINIMUM CLIMB OF 230 FT/NM TO 4000.")
    # Outside CG higher: only the route CG applies (§2-1-3.f(3)).
    assert takeoff_minimums(_proc(400, 6000, 400), result) == (
        "STANDARD WITH MINIMUM CLIMB OF 400 FT/NM TO 6000."
    )
    kinds = [o["kind"] for o in takeoff_options(_proc(cg), result)]
    assert kinds == ["ceiling", "standard", "der"]


def test_takeoff_ceiling_uses_airport_elevation_and_300_ft_floor(tmp_path):
    end, grid, _, _ = _single_obstacle(tmp_path, 1.5, 300.0)
    assert (
        _initial(end, grid, airport_ft=150.0)["takeoff_minimums_obstacles"][
            "ceiling_ft"
        ]
        == 300
    )
    assert (
        _initial(end, grid, airport_ft=-150.0)["takeoff_minimums_obstacles"][
            "ceiling_ft"
        ]
        == 500
    )


@pytest.mark.parametrize(
    ("sm", "reported"),
    [
        (0.4, 1),
        (1.0, 1),
        (1.01, 1.125),
        (1.73, 1.75),
        (2.1, 2.25),
        (3.0, 3),
        (3.01, None),
    ],
)
def test_reportable_visibility(sm, reported):
    assert reportable_visibility(sm) == reported


# --- 3. obstacle note format ---------------------------------------------------


@pytest.mark.parametrize(
    ("ft", "up", "label"),
    [
        (0, False, None),
        (499, False, None),
        (500, False, "500 FT"),
        (999, False, "500 FT"),
        (1518, False, "1000 FT"),
        (1600, False, "1/4 NM"),
        (3100, False, "1/2 NM"),
        (6100, False, "1 NM"),
        (1.84 * NM * FT, False, "1.8 NM"),
        (2.58 * NM * FT, False, "2.5 NM"),
        (300, True, "500 FT"),
        (700, True, "1000 FT"),
        (1001, True, "1500 FT"),
        (1510, True, "1/4 NM"),
        (1520, True, "1/2 NM"),
        (4000, True, "3/4 NM"),
        (5000, True, "1 NM"),
        (1.81 * NM * FT, True, "1.9 NM"),
        (2.55 * NM * FT, True, "2.6 NM"),
        (3.2 * NM * FT, True, "2.6 NM"),
    ],
)
def test_obstacle_distance_bands(ft, up, label):
    assert obstacle_distance(ft, up) == label


@pytest.mark.parametrize(
    ("sides", "text"),
    [
        ({"left"}, "LEFT OF CENTERLINE"),
        ({"left", "right"}, "LEFT AND RIGHT OF CENTERLINE"),
        ({"crossing"}, "CROSSING CENTERLINE"),
        ({"right", "crossing"}, "RIGHT AND CROSSING CENTERLINE"),
        ({"left", "right", "crossing"}, "LEFT, RIGHT, AND CROSSING CENTERLINE"),
    ],
)
def test_lateral_limits(sides, text):
    assert _lateral(sides) == text


def test_crossing_centerline_is_100_ft_not_runway_half_width(tmp_path):
    # 25 m (82 ft) right of a 30-m-wide runway's centerline: crossing.
    end, grid, _, _ = _single_obstacle(tmp_path, 0.15, 100.0, lateral_m=25.0)
    assert _initial(end, grid)["low_close_in"][0]["sides"] == ["crossing"]
    # 60 m (197 ft) right of a 200-m-wide runway's centerline: right.
    end, grid, _, _ = _single_obstacle(tmp_path, 0.15, 100.0, 60.0, 200.0)
    assert _initial(end, grid)["low_close_in"][0]["sides"] == ["right"]


def test_multiple_obstacles_use_beginning_extending_and_up_to(tmp_path):
    end = runway_end()
    grid = make_terrain(tmp_path, cells=1024, spacing=8.0)
    spots = [
        (-80.0, end["der_z"] + 0.12 * NM, 90.0),
        (80.0, end["der_z"] + 0.4 * NM, 140.0),
    ]
    obstacles = [
        dict(zip(("x", "z"), cell_center(grid.fine, x, z)), top_ft=top)
        for x, z, top in spots
    ]
    grid = make_terrain(tmp_path, cells=1024, spacing=8.0, obstacles=obstacles)
    result = _initial(end, grid)
    (note,) = _obstacle_notes("36", result)
    assert re.fullmatch(
        r"RWY 36 LOW, CLOSE-IN OBSTACLES: TERRAIN/OBSTACLES BEGINNING 500 FT FROM "
        r"DER EXTENDING TO 1/2 NM, LEFT AND RIGHT OF CENTERLINE, UP TO 140 FT MSL, "
        r"140 FT ABOVE DER\. CROSSING DER \d+ FT ABOVE DER ELEV CLEARS LOW, "
        r"CLOSE-IN OBSTACLES\.",
        note,
    ), note


# --- 4. VCOA wording -------------------------------------------------------------


def _vcoa_parts():
    site = {"name": "Testfield"}
    station = {"ident": "MTN", "family": "VOR"}
    ex = {"airway": "V11", "toward": "OKN"}
    return site, station, ex


def test_vcoa_route_text_follows_8260_46k():
    site, station, ex = _vcoa_parts()
    text = _vcoa_text(site, "TF", "NDB", station, ex, 5000, 6200, 92, 2.5, False)
    assert text[0] == "OBTAIN ATC APPROVAL FOR VCOA WHEN REQUESTING IFR CLEARANCE."
    assert text[1] == (
        "CLIMB IN VISUAL CONDITIONS TO CROSS TF NDB EASTBOUND AT OR ABOVE 5000, "
        "THEN DIRECT MTN VOR/DME."
    )
    assert text[2] == "CROSS MTN VOR/DME AT OR ABOVE 6200, THEN ON V11 TO OKN."
    assert "DO NOT EXCEED 120 KIAS UNTIL TF NDB." in text[3]


def test_vcoa_overhead_airway_text():
    site, station, ex = _vcoa_parts()
    text = _vcoa_text(site, "TF", "VOR", station, ex, 8100, 8100, 28, 2.5, True)
    assert text[1] == (
        "CLIMB IN VISUAL CONDITIONS TO CROSS TF VOR/DME NORTHEASTBOUND AT OR ABOVE "
        "8100, THEN ON V11 TO OKN."
    )


def test_graphic_odp_carries_vcoa_in_route_description(tmp_path):
    a, g, terrain = airport(), ground(), Terrain()
    vcoa = {
        "runways": ["27"],
        "instructions": [
            "VCOA RWY 27: OBTAIN ATC APPROVAL FOR VCOA WHEN REQUESTING IFR CLEARANCE.",
            "CLIMB IN VISUAL CONDITIONS TO CROSS TF VOR WESTBOUND AT OR ABOVE 6000, "
            "THEN ON V11 TO OKN.",
        ],
        "vcoa": {"ceiling_agl_ft": 5100, "visibility_sm": 3},
    }
    lines = route_lines(graphic_departure(), vcoa)
    assert " ".join(lines).startswith("TAKE-OFF RWY 27: ")
    dp = graphic_departure() | {
        "index": "10-3",
        "title": "MORTON 1 DEPARTURE",
        "takeoff_minimums": {
            "27": "STANDARD WITH MINIMUM CLIMB OF 250 FT/NM TO 5000, OR 5100-3 FOR VCOA."
        },
        "obstacle_notes": [
            "RWY 27 LOW, CLOSE-IN OBSTACLES: OBSTACLES 35 FT AND BELOW. CROSSING DER "
            "12 FT ABOVE DER ELEV CLEARS LOW, CLOSE-IN OBSTACLES."
        ],
    }
    path = tmp_path / "dp.pdf"
    c = Canvas(str(path), pagesize=(W, H))
    draw_departure(c, a, g, dp, 4, terrain, MSA, vcoa=vcoa)
    c.showPage()
    c.save()
    text = _clean(" ".join(page_text(path)))
    # The 8260.46K content in Jeppesen case (house convention).
    assert (
        "VCOA RWY 27: Obtain ATC approval for VCOA when requesting IFR clearance."
        in text
    )
    assert (
        "Climb in visual conditions to cross TF VOR westbound at or above 6,000′"
        in text
    )
    assert "see airport chart" not in text
    assert (
        "Rwy 27: Standard with minimum climb of 250′ per NM to 5,000′, or 5100-3 "
        "for VCOA." in text
    )
    assert "TAKE-OFF OBSTACLE NOTES:" in text
    assert "Crossing DER 12′ above DER elev clears low, close-in obstacles." in text


# --- 5./6. speed note and standard gradient -------------------------------------


def _instrument(gradient, speed=120):
    return {
        "course_deg": 270,
        "initial_turn_altitude_ft": 1384,
        "turn_direction": "left",
        "turn_degrees": -30.0,
        "speed_limit_kt": speed,
        "gradient_ft_nm": gradient,
        "gradient_until_ft": 5000,
        "join": {
            "ident": "MTN",
            "family": "VOR",
            "airway": "V11",
            "toward": "OKN",
            "course_deg": 240,
        },
    }


def test_speed_restriction_uses_standard_note():
    text = " ".join(_instrument_text(_instrument(250), None))
    # 8260.46K ¶2-1-5.c(4)(a) note follows the instructions.
    assert text.startswith(
        "CLIMB ON HEADING 270° TO 1384, THEN CLIMBING LEFT TURN DIRECT MTN VOR/DME. "
        "DO NOT EXCEED 120 KIAS UNTIL MTN VOR/DME."
    )
    assert "MAXIMUM 120 KIAS" not in text
    # The minimum climb is published in the takeoff minimums only.
    assert "FT/NM" not in text


def test_standard_gradient_is_not_charted_as_requirement():
    text = " ".join(_instrument_text(_instrument(200), None))
    assert "200 FT/NM" not in text and "MINIMUM CLIMB" not in text
    assert (
        "CROSS MTN VOR/DME AT OR ABOVE 5000, THEN ON V11 OUTBOUND 240° TO OKN." in text
    )
    p = _instrument(200) | {"runways": ["27"]}
    assert _odp_rows("27", p) == [("27  ODP\nStandard", "—", "1", "½")]
    assert takeoff_minimums(_proc(200), {"gradient_ft_nm": 200}) == "STANDARD."


def test_radial_route_speed_and_gradient_wording():
    source = open(departure_radial.__file__).read()
    assert "MAXIMUM 120 KIAS" not in source
    assert "DO NOT EXCEED 120 KIAS UNTIL" in source


def test_airport_page_renders_takeoff_text_and_options(tmp_path):
    a, g = airport(), ground()
    proc = {
        "airport": a["name"],
        "runway": "09",
        "runways": ["09"],
        "format": "textual",
        "kind": "instrument",
        "title": "OBSTACLE DEPARTURE",
        "gradient_ft_nm": 200,
        "gradient_until_ft": 3000,
        "instructions": ["Climb on runway course 090° to 1,384 ft MSL."],
        "join": {"ident": "MTN", "family": "VOR", "frequency": 114.5},
        "takeoff_options": [
            {
                "kind": "ceiling",
                "gradient_ft_nm": None,
                "until_ft": None,
                "ceiling_ft": 400,
                "visibility_sm": 1.75,
            },
            {"kind": "standard", "gradient_ft_nm": 264, "until_ft": 3000},
            {
                "kind": "der",
                "gradient_ft_nm": None,
                "until_ft": None,
                "der_crossing_ft": 73,
            },
        ],
        "takeoff_minimums": {
            "09": "400-1 3/4 OR STANDARD WITH MINIMUM CLIMB OF 264 FT/NM TO 3000 OR "
            "STANDARD AND CROSSING DER 73 FT ABOVE DER ELEV CLEARS TAKEOFF MINIMUMS "
            "OBSTACLES."
        },
        "obstacle_notes": [
            "RWY 09 TAKEOFF MINIMUMS OBSTACLES: TERRAIN/OBSTACLE 1.5 NM FROM DER, "
            "CROSSING CENTERLINE, 1284 FT MSL, 300 FT ABOVE DER. CROSSING DER 73 FT "
            "ABOVE DER ELEV CLEARS TAKEOFF MINIMUMS OBSTACLES."
        ],
    }
    rows = airport_pages(a, g, [], [proc])
    path = tmp_path / "airport.pdf"
    c = Canvas(str(path), pagesize=(W, H))
    for number, chunk in enumerate(rows):
        draw_airport_page(c, a, g, "10-9" + ("A" if number else ""), 2, chunk)
        c.showPage()
    c.save()
    text = _clean(" ".join(page_text(path)))
    assert (
        "Rwy 09: 400-1¾ or standard with minimum climb of 264′ per NM to 3,000′ or "
        "standard and crossing DER 73′ above DER elev clears take-off minimums "
        "obstacles." in text
    )
    assert "TAKE-OFF OBSTACLE NOTES:" in text
    assert (
        "Rwy 09 Take-off Minimums Obstacles: Terrain/obstacle 1.5 NM from DER" in text
    )
    assert "Cross DER 73′ above DER elev" in text
    assert "200′/NM" not in text


# --- 8. airport elevation in diverse B and ceilings ------------------------------


def test_airport_elevation_is_highest_landing_surface_point():
    ends = [
        {"elevation_ft": 100.0, "der_elevation_ft": 130.0},
        {
            "elevation_ft": 130.0,
            "der_elevation_ft": 100.0,
            "tdz_pavement_max_ft": 141.0,
            "tdz_pavement_coverage": 0.95,
        },
        {"elevation_ft": None, "der_elevation_ft": None, "tdz_pavement_max_ft": 999},
    ]
    assert airport_elevation(ends) == 141.0
    assert airport_elevation([]) is None


def test_diverse_b_surface_starts_at_airport_elevation(tmp_path):
    # A 1,200-ft summit 3.5 NM behind a sea-level runway: Formula 13-2-2 with
    # b = 0 is penetrated; with b = 1000 the same summit no longer proves it.
    grid = make_terrain(tmp_path, cells=1024, spacing=16.0)
    end = runway_end(length_m=1000.0, der_z=4000.0)
    i = int((4000 - 3.5 * NM - grid.z0) / grid.step)
    j = int(-grid.x0 / grid.step)
    grid.elev[i - 20 : i + 20, j - 20 : j + 20] = 1200 / FT
    assert dep._diverse(end, 0.0, grid)["status"] == "penetrated"
    assert dep._diverse(end, 1000.0, grid)["status"] == "unresolved"


# --- 9./10. CG method and rounding ------------------------------------------------


def test_outside_ica_gradient_uses_icae_origin_and_shortest_distance():
    # O - (DER + 303.8) = 0.76 * 300 * 1 NM -> 300 ft/NM (Formula 3-5-2).
    top = 1000 + 303.8 + 0.76 * 300
    assert outside_ica_gradient(top, 1000, 1.0) == pytest.approx(300)
    assert outside_ica_gradient(1000 + 300, 1000, 1.0) == 0
    # The radial/DME design imports the same evaluation.
    assert departure_radial.outside_ica_gradient is outside_ica_gradient


def test_gradient_rounds_up_to_whole_foot():
    assert published_gradient(355.8) == 356
    assert published_gradient(356.0) == 356
    assert published_gradient(203.2) == 204
    assert published_gradient(500.4) is None
    assert np.isclose(published_gradient(200.0), 200)
