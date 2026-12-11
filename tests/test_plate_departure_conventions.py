"""Jeppesen presentation of the 8260.46K graphic ODP (10-3) and 10-9A text."""

import copy

import numpy as np
import pymupdf
import pytest
from reportlab.pdfgen.canvas import Canvas
from shapely.geometry import box
from test_plates import MSA, Terrain, airport, graphic_departure, ground

from bleakrock_charts.terminal.departure import _instrument_text
from bleakrock_charts.terminal.plates.airport_page import (
    airport_pages,
    draw_airport_page,
)
from bleakrock_charts.terminal.plates.departure_text import body_text, plain, runs
from bleakrock_charts.terminal.plates.map import NM, Plan
from bleakrock_charts.terminal.plates.odp_page import (
    _extent,
    _Frame,
    draw_departure,
    protected,
)
from bleakrock_charts.terminal.plates.type import BOLD, REGULAR, H, W

NOTES = [
    "RWY 27 LOW, CLOSE-IN OBSTACLES: OBSTACLES 35 FT AND BELOW. CROSSING DER 12 "
    "FT ABOVE DER ELEV CLEARS LOW, CLOSE-IN OBSTACLES.",
    "RWY 27 TAKEOFF MINIMUMS OBSTACLES: TERRAIN/OBSTACLES BEGINNING 1.5 NM FROM DER "
    "EXTENDING TO 2.3 NM, LEFT AND RIGHT OF CENTERLINE, UP TO 1284 FT MSL, 300 FT "
    "ABOVE DER. CROSSING DER 42 FT ABOVE DER ELEV CLEARS TAKEOFF MINIMUMS OBSTACLES.",
]
VCOA = {
    "runways": ["27"],
    "instructions": [
        "VCOA RWY 27: OBTAIN ATC APPROVAL FOR VCOA WHEN REQUESTING IFR CLEARANCE.",
        "CLIMB IN VISUAL CONDITIONS TO CROSS TF VOR/DME WESTBOUND AT OR ABOVE 6000, "
        "THEN ON V11 TO OKN.",
    ],
    "vcoa": {"ceiling_agl_ft": 5100, "visibility_sm": 3},
}
HOLD = {"fix": "MTN", "inbound_deg": 60, "turns": "Right", "climb_to_ft": 6000}


def departure(**extra):
    p = graphic_departure() | {
        "index": "10-3",
        "title": "MORTON 1 DEPARTURE",
        "speed_limit_kt": 120,
        "takeoff_minimums": {
            "27": "STANDARD WITH MINIMUM CLIMB OF 250 FT/NM TO 5000, OR 5100-3 FOR "
            "VCOA."
        },
        "obstacle_notes": NOTES,
    }
    p |= extra
    p["instructions"] = _instrument_text(p, None)
    return p


def render(tmp_path, p, terrain=None, name="dp.pdf"):
    path = tmp_path / name
    c = Canvas(str(path), pagesize=(W, H))
    layout = draw_departure(
        c, airport(), ground(), p, 4, terrain or Terrain(), MSA, vcoa=VCOA
    )
    c.showPage()
    c.save()
    return pymupdf.open(path)[0], layout


def spans(page):
    return [
        s
        for b in page.get_text("dict")["blocks"]
        for line in b.get("lines", [])
        for s in line["spans"]
    ]


def span(page, text):
    return next(s for s in spans(page) if text in s["text"])


def page_box(bbox):
    """A PyMuPDF bbox (top-left origin) in PDF points."""
    x0, y0, x1, y1 = bbox
    return box(x0, H - y1, x1, H - y0)


# --- text conventions ------------------------------------------------------------


def test_8260_text_in_jeppesen_case_and_units():
    assert body_text(
        "400-1 3/4 OR STANDARD WITH MINIMUM CLIMB OF 390 FT/NM TO 5000."
    ) == ("400-1¾ or standard with minimum climb of 390′ per NM to 5,000′.")
    assert plain(
        "TAKEOFF RWY 26: CLIMB ON HEADING 264° TO 1384, THEN CLIMBING RIGHT TURN "
        "DIRECT MTN VOR/DME. DO NOT EXCEED 120 KIAS UNTIL MTN VOR/DME."
    ) == (
        "TAKE-OFF RWY 26: Climb on heading 264° to 1,384′, then climbing RIGHT "
        "turn direct MTN VOR/DME. Do not exceed 120 KIAS until MTN VOR/DME."
    )
    assert plain(NOTES[0]) == (
        "Rwy 27 Low, Close-in Obstacles: Obstacles 35′ and below. Crossing DER 12′ "
        "above DER elev clears low, close-in obstacles."
    )
    assert plain(NOTES[1]).startswith(
        "Rwy 27 Take-off Minimums Obstacles: Terrain/obstacles beginning 1.5 NM "
        "from DER extending to 2.3 NM, LEFT and RIGHT of centerline, up to 1,284′ "
        "MSL, 300′ above DER."
    )
    # Station, airway and procedure names keep their capitals.
    assert plain("RWY 27: USE MORTON 1 DEPARTURE (10-3).") == (
        "Rwy 27: Use MORTON 1 DEPARTURE (10-3)."
    )


def test_labels_8260_bolds_are_separate_bold_runs():
    text = " ".join(VCOA["instructions"])
    assert runs("TAKEOFF RWY 27: CLIMB ON HEADING 270°. " + text)[0] == (
        "TAKE-OFF RWY 27:",
        BOLD,
    )
    assert ("VCOA RWY 27:", BOLD) in runs("CLIMB. " + text)
    assert runs("RWY 18, 36: STANDARD.") == [
        ("Rwy 18, 36:", BOLD),
        (" Standard.", REGULAR),
    ]


def test_route_text_follows_8260_46k_phrasing():
    text = " ".join(departure(hold=HOLD)["instructions"])
    assert text.startswith(
        "CLIMB ON HEADING 270° TO 1384, THEN CLIMBING LEFT TURN DIRECT MTN VOR/DME."
    )
    assert "DO NOT EXCEED 120 KIAS UNTIL MTN VOR/DME." in text
    assert "CLIMB IN HOLDING TO 6000, THEN ON V11 OUTBOUND 240° TO BEGGS." in text


# --- 10-3 plan view --------------------------------------------------------------


def test_frame_matches_the_plan_projection():
    a, p = airport(), departure(hold=HOLD)
    rect = (18, 150, 360, 330)
    extent = _extent(a, p)[3]
    c = Canvas(str("/dev/null"), pagesize=(W, H))
    plan = Plan(c, rect, extent, Terrain())
    frame = _Frame(rect, extent)
    assert frame.scale == pytest.approx(plan.scale)
    assert frame.page((1000.0, -2000.0)) == pytest.approx(plan.page((1000.0, -2000.0)))


@pytest.mark.parametrize("hold", [None, HOLD])
def test_obstacle_notes_never_cover_route_hold_navaid_or_airway(tmp_path, hold):
    p = departure(hold=hold, obstacle_notes=NOTES * 2)
    page, layout = render(tmp_path, p)
    assert layout["notes"] in ("plan", "below", "10-9A")
    if layout["notes"] == "plan":
        x, y, w, h = layout["note_box"]
        frame = _Frame(layout["plan"], _extent(airport(), p)[3])
        for name, shape in protected(frame, airport(), p).items():
            assert not box(x, y, x + w, y + h).intersects(shape), name
        drawn = page_box(span(page, "TAKE-OFF OBSTACLE NOTES:")["bbox"])
        assert drawn.within(box(x, y, x + w, y + h).buffer(1))


def test_notes_that_cannot_fit_move_off_the_plan(tmp_path):
    p = departure(hold=HOLD, obstacle_notes=NOTES * 12)
    page, layout = render(tmp_path, p)
    assert layout["notes"] in ("below", "10-9A")
    text = page.get_text()
    if layout["notes"] == "10-9A":
        assert "TAKE-OFF OBSTACLE NOTES:" in text and "See 10-9A." in text
    x, b, w, h = layout["plan"]
    assert h >= 200


def test_bold_labels_are_set_in_bold(tmp_path):
    page, _ = render(tmp_path, departure())
    for label in (
        "TAKE-OFF MINIMUMS:",
        "TAKE-OFF OBSTACLE NOTES:",
        "Rwy 27 Low, Close-in Obstacles:",
        "Rwy 27 Take-off Minimums Obstacles:",
        "TAKE-OFF RWY 27:",
        "VCOA RWY 27:",
        "VOR required.",
    ):
        assert "Bold" in span(page, label)["font"], label
    assert "Bold" in span(page, "Rwy 27:")["font"]
    assert "Bold" not in span(page, "Standard with minimum climb")["font"]
    text = page.get_text()
    assert "250′ per NM" in text and "FT/NM" not in text and "TAKEOFF" not in text


def test_turn_altitude_is_black_and_underlined(tmp_path):
    page, _ = render(tmp_path, departure())
    s = span(page, "1384′")
    assert s["color"] == 0x151515
    x0, _, x1, y1 = s["bbox"]
    rules = [
        d
        for d in page.get_drawings()
        for item in d["items"]
        if item[0] == "l"
        and abs(item[1].y - item[2].y) < 0.1
        and abs(item[1].x - x0) < 1
        and abs(item[2].x - x1) < 1
        and abs(item[1].y - y1) < 3
    ]
    assert rules


def test_speed_limit_states_its_end_point(tmp_path):
    page, _ = render(tmp_path, departure())
    assert "Until MTN" in page.get_text()
    assert span(page, "MAX 120 KT")["color"] == 0xA22266


def test_direct_leg_has_track_and_distance(tmp_path):
    p = departure()
    page, _ = render(tmp_path, p)
    a, b = np.array(
        [[w["x"], w["z"]] for w in (p["waypoints"][-2], p["waypoints"][-1])]
    )
    course = round(np.degrees(np.arctan2(*(b - a))) % 360)
    text = page.get_text()
    assert f"{course:03d}°" in text
    assert f"{np.linalg.norm(b - a) / NM:.1f}" in text


def test_hold_is_labelled_and_kept_clear_of_crossing_altitude(tmp_path):
    page, layout = render(tmp_path, departure(hold=HOLD, obstacle_notes=[]))
    text = page.get_text()
    for label in ("060°", "1 Min", "MAX 175 KT", "Climb in hold to", "6000′"):
        assert label in text
    crossing = page_box(span(page, "5000′")["bbox"])
    assert not crossing.intersects(layout["track"])


def test_north_arrow_and_scale(tmp_path):
    page, _ = render(tmp_path, departure())
    words = [w[4] for w in page.get_text("words")]
    assert "GRID" in words and "N" in words
    assert "1 in =" in page.get_text()


def test_highest_terrain_is_arrowed(tmp_path):
    terrain = Terrain()
    # A 3,600-ft knoll inside the plan, south of the route.
    col = int((-5 * NM - terrain.x0) / terrain.step)
    row = int((-3 * NM - terrain.z0) / terrain.step)
    terrain.elev[row - 2 : row + 3, col - 2 : col + 3] = 1100.0
    page, _ = render(tmp_path, departure(obstacle_notes=[]), terrain)
    assert any(s["text"].strip() in ("3609′", "3608′") for s in spans(page))


def test_halo_labels_extract_once(tmp_path):
    page, _ = render(tmp_path, departure())
    text = page.get_text()
    assert text.count("MAX 120 KT") == 1
    assert text.count("Until MTN") == 1


# --- 10-9A ---------------------------------------------------------------------


def test_airport_sheet_names_graphic_odp_and_bolds_labels(tmp_path):
    a, g = airport(), ground()
    p = departure()
    rows = airport_pages(a, g, [], [copy.deepcopy(p)])
    path = tmp_path / "airport.pdf"
    c = Canvas(str(path), pagesize=(W, H))
    for n, chunk in enumerate(rows):
        draw_airport_page(c, a, g, "10-9" + ("A" if n else ""), 2, chunk)
        c.showPage()
    c.save()
    document = pymupdf.open(path)
    text = " ".join(" ".join(pg.get_text().split()) for pg in document)
    assert "Rwy 27: Use MORTON 1 DEPARTURE (10-3)." in text
    assert "Fly the departure" not in text
    for label in ("TAKE-OFF MINIMUMS:", "DEPARTURE PROCEDURE:", "Rwy 27:"):
        assert any(
            label in s["text"] and "Bold" in s["font"]
            for pg in document
            for s in spans(pg)
        ), label


def test_msa_sector_altitude_extracts_once(tmp_path):
    from bleakrock_charts.terminal.plates.msa_symbols import _map_number

    path = tmp_path / "msa.pdf"
    c = Canvas(str(path), pagesize=(W, H))
    _map_number(c, 100, 100, "4200", 10)
    c.showPage()
    c.save()
    assert pymupdf.open(path)[0].get_text().count("4200") == 1
