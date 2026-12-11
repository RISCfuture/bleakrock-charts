"""Jeppesen approach chart conventions on the 13-x/16-x style terminal IAPs.

References are to the approach chart legend in the Jeppesen Introduction to
Navigation Charts (PDF pp. 76-84) and to the El Monte VOR-A and Aspen
VOR/DME-C charts used as examples.
"""

import copy
import re

import numpy as np
import pymupdf
import pytest
from reportlab.pdfgen.canvas import Canvas
from shapely.geometry import LineString, Point, box
from test_plates import MSA, Terrain, airport, approach, ground
from test_terminal_compliance_approach import make_terrain, runway

from bleakrock_charts.terminal import approach as ta
from bleakrock_charts.terminal.plates import approach_page as ap
from bleakrock_charts.terminal.plates import approach_plan as plan_view
from bleakrock_charts.terminal.plates.msa_symbols import (
    briefing_caption,
    caption_size,
)
from bleakrock_charts.terminal.plates.type import ITALIC, H, W
from bleakrock_charts.terminal.terrain import FT, NM


def render(tmp_path, procedures, a=None, g=None):
    path = tmp_path / "iap.pdf"
    c = Canvas(str(path), pagesize=(W, H))
    for i, p in enumerate(procedures):
        ap.draw_approach(c, a or airport(), g or ground(), p, i + 3, Terrain(), MSA)
        c.showPage()
    c.save()
    return pymupdf.open(path)


def lines(page):
    """Each printed text line with its spans: [(text, [span, ...]), ...]."""
    out = []
    for block in page.get_text("dict")["blocks"]:
        for line in block.get("lines", ()):
            spans = line["spans"]
            out.append(("".join(s["text"] for s in spans), spans))
    return out


def straight_in():
    return approach() | {"index": "13-1"}


def circling_timed():
    p = copy.deepcopy(straight_in())
    p.update(
        title="VOR/DME-A",
        circling=True,
        straight_in_aligned=True,
        index="13-3",
        timed_map={"distance_nm": 3.5},
    )
    p["minima"]["hat_ft"] = 680
    return p


@pytest.fixture(scope="module")
def ndb_procedure(tmp_path_factory):
    """A designed no-FAF NDB procedure with a procedure turn (16-1 style)."""
    grid = make_terrain(tmp_path_factory.mktemp("ndb"))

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

    st, other = beacon("Test", "TT", 0.0), beacon("Other", "OT", 10 * NM)
    end = runway(z=-0.3 * NM)
    accepted, _ = ta._ndb_attempts(
        {"name": "Test", "elevation_m": 0.0},
        end,
        [end],
        st,
        [st, other],
        grid,
        {"Other": [("V1", 3000)]},
        None,
        {"sea_ft": 405 * FT},
    )
    p = accepted[0] | {"index": "16-1"}
    a = airport() | {"name": "Test", "ident": "TST", "elevation_m": 0.0}
    g = {
        "runways": [{"pair": "36/18", "length_m": 1500, "ends": [end]}],
        "ends": [end],
    }
    return p, a, g


# --- Finding 1/6: highest-terrain arrow -------------------------------------


@pytest.mark.parametrize("placement", [(1, 1), (-1, 1), (1, -1), (-1, -1)])
@pytest.mark.parametrize("value", [8804, 17566, 6043])
def test_terrain_arrow_never_touches_its_elevation(placement, value):
    spot = np.array([150.0, 300.0])
    label, _ = plan_view.spot_label_box(spot, f"{value}′", placement)
    _, unit, shape = plan_view.terrain_arrow(spot, label)
    assert not shape.intersects(label)
    assert shape.distance(label) >= 1.2
    # It points at the dot from close by, its base on the side away from the label.
    assert shape.distance(Point(spot)) < 2.5
    assert np.dot(-unit, np.array(label.centroid.coords[0]) - spot) < 0


class StubPlan:
    def __init__(self, c, highest=None):
        self.c = c
        self.rect = (0, 0, 300, 300)
        self.used = []
        self.highest = highest

    def page(self, pt):
        return pt


def test_arrow_marks_only_the_highest_terrain_in_the_frame(tmp_path):
    c = Canvas(str(tmp_path / "t.pdf"))
    points = [((100.0, 100.0), 8804), ((200.0, 200.0), 7351)]
    plan = StubPlan(c, ((100.0, 100.0), 8804, False))
    seen = plan_view.spot_heights(plan, points)
    assert [v for _, v, _ in seen] == [8804, 7351]
    shape, label = plan.terrain_arrow
    assert not shape.intersects(label)
    # Higher shaded terrain without a spot elevation: no arrow (13-1 at Oakden).
    plan = StubPlan(c, ((295.0, 150.0), 13950, False))
    plan_view.spot_heights(plan, points)
    assert not hasattr(plan, "terrain_arrow")


# --- Finding 3: fix label order along the track -----------------------------


def test_adjacent_fix_labels_keep_track_order(tmp_path):
    # 33-1 at Beggs: D2.9 BS is labelled below and right of its fix. The D1.1
    # BS label must not then be set to the left with a crossing leader.
    c = Canvas(str(tmp_path / "t.pdf"))
    plan = StubPlan(c)
    far, near = np.array([140.0, 150.0]), np.array([158.0, 150.0])
    first = box(150, 112, 184, 123)
    plan.leaders = [LineString([far, (150.5, 123)])]
    plan.annotations = [(tuple(far), first)]
    plan.used += [
        LineString([(20, 150), (280, 150)]).buffer(1.5),
        box(20, 151.5, 280, 190),
        first,
        plan.leaders[0].buffer(0.7),
        box(150, 125, 200, 148.5),
        box(186, 60, 215, 148.5),
    ]
    plan_view.fix_annotation(plan, near, [("D1.1 BS", "Helvetica-Bold", 8.3)])
    assert not any(plan.leaders[0].crosses(other) for other in plan.leaders[1:])
    label = plan.annotations[-1][1]
    assert label.centroid.x > far[0]


# --- Finding 4/10: briefing strip notes -------------------------------------


def test_alt_set_line_and_numbered_notes_are_inside_the_strip(tmp_path):
    p = straight_in()
    p["facility"] = p["facility"] | {"family": "NDB", "frequency": 421}
    p["remote_faf"] = {"name": "Boyce", "ident": "BC", "frequency": 506}
    notes = ap.procedure_notes(ground(), p)
    assert notes[0] == "Current local QNH required."
    assert any(n.startswith("Cross BC (506 kHz) inbound") for n in notes)
    assert any("MTN VOR/DME (114.5) required" in n for n in notes)
    c = Canvas(str(tmp_path / "strip.pdf"), pagesize=(W, H))
    bottom = ap.brief(c, airport(), ground(), p, MSA)
    c.save()
    page = pymupdf.open(tmp_path / "strip.pdf")[0]
    text = dict(lines(page))
    assert any(t.startswith("Alt Set: QNH") for t in text)
    assert "Trans alt: 18000′" in text
    numbered = [t for t in text if t.startswith("1. ")]
    assert numbered
    for line in page.get_text("dict")["blocks"]:
        for row in line.get("lines", ()):
            joined = "".join(s["text"] for s in row["spans"])
            if "Cross BC" in joined or joined.startswith("1. "):
                # PyMuPDF measures from the top; the strip ends at `bottom`.
                assert H - row["bbox"][3] > bottom


# --- Finding 5: procedure turn headings --------------------------------------


def test_procedure_turn_heading_pair():
    pt = {"outbound_deg": 195, "side": "right"}
    assert plan_view.procedure_turn_headings(pt) == ("240°", "060°")
    pt = {"outbound_deg": 195, "side": "left"}
    assert plan_view.procedure_turn_headings(pt) == ("150°", "330°")


def test_procedure_turn_headings_are_printed(tmp_path, ndb_procedure):
    p, a, g = ndb_procedure
    text = render(tmp_path, [p], a, g)[0].get_text()
    for heading in plan_view.procedure_turn_headings(p["procedure_turn"]):
        assert heading in text


# --- Finding 7: VDA row of the conversion table ------------------------------


def test_descent_rates_match_the_jeppesen_table():
    # Legend p. 82: VDA 3.10 deg at 70/90/100/120/140/160 kt.
    expected = [384, 494, 548, 658, 768, 878]
    speeds = [70, 90, 100, 120, 140, 160]
    assert [ap.descent_rate(gs, 3.10) for gs in speeds] == expected


def test_vda_row_and_tch_replace_free_standing_descent_note(tmp_path):
    p = straight_in()
    rows = ap.conversion_rows(p)
    assert rows[0] == ("Gnd speed-Kts", ["60", "75", "90"])
    rate = [str(ap.descent_rate(gs, 3.0)) for gs in (60, 75, 90)]
    assert rows[1] == ("VDA 3.00°", rate)
    text = render(tmp_path, [p])[0].get_text()
    assert "Descent angle" not in text
    assert "TCH 40′" in text
    assert "TDZE 984′" in text


def test_vda_omitted_when_not_charted():
    p = straight_in() | {"circling": True, "straight_in_aligned": False}
    assert ap.conversion_rows(p) == []


# --- Finding 8: no-FAF briefing column ---------------------------------------


def test_no_faf_column_shows_procedure_turn_minimum(tmp_path, ndb_procedure):
    p, a, g = ndb_procedure
    keys, altitude, _ = ap.fix_column(p, None, 0)
    assert keys == ["Minimum Alt", "Procedure Turn"]
    assert altitude == p["procedure_turn"]["altitude_ft"]
    text = render(tmp_path, [p], a, g)[0].get_text()
    assert "No FAF" not in text
    assert "Minimum Alt" in text and "Procedure Turn" in text


# --- Finding 9: MSA caption --------------------------------------------------


@pytest.mark.parametrize("width", [56, 69])
def test_msa_caption_clears_the_box_rules(width):
    from reportlab.pdfbase.pdfmetrics import stringWidth

    caption = briefing_caption("OKN NDB", 12.5)
    size = caption_size(caption, width)
    assert stringWidth(caption, ITALIC, size) <= width - 5 + 1e-6


# --- Finding 12: bold only at the FAF in the profile -------------------------


def test_profile_bolds_faf_altitude_only(tmp_path):
    page = render(tmp_path, [straight_in()])[0]
    profile = [
        s
        for _, spans in lines(page)
        for s in spans
        if s["text"] in ("3000′", "1500′") and abs(s["size"] - 8.4) < 0.05
    ]
    fonts = {s["text"]: s["font"] for s in profile}
    assert "Bold" in fonts["3000′"]
    assert "Bold" not in fonts["1500′"]


# --- Finding 13/14: transition annotations -----------------------------------


def test_transition_reads_course_distance_altitude(tmp_path):
    page = render(tmp_path, [straight_in()])[0]
    texts = [t for t, _ in lines(page)]
    assert any(re.fullmatch(r"090°\s+5\.0\s+6000′", t.strip()) for t in texts)


def test_distances_round_half_up_consistently():
    leg = {"distance_nm": 16.95, "altitude_ft": 7100}
    assert plan_view.transition_text(leg) == "17.0  7100′"
    assert ap.tenths(16.95) == "17.0"


# --- Finding 15: timed MAP ----------------------------------------------------


def test_timed_map_names_the_fix_without_a_radial(tmp_path):
    p = circling_timed()
    rows = ap.conversion_rows(p)
    assert rows[-1][0] == "D8.0 MTN to MAP 3.5"
    assert rows[-1][1] == ["3:30", "2:48", "2:20"]
    text = render(tmp_path, [p])[0].get_text()
    assert "D8.0 MTN to MAP 3.5" in text
    assert "by time from" not in text
    assert "R-090" not in text


# --- Finding 16: missed approach text ----------------------------------------


def test_missed_text_names_navaids_by_ident():
    p = straight_in()
    p["missed"] = p["missed"] | {
        "text": "Climb on 019° to 9,400 ft direct Ede NDB EDE 353 kHz. Hold 019° inbound, left turns, one minute."
    }
    assert "direct EDE NDB. Hold" in ap.chart_missed(p)
    assert "Ede" not in ap.chart_missed(p)
    assert "at MTN VOR/DME." in ap.chart_missed(straight_in())


# --- Finding 17: icons, lighting and categories ------------------------------


def test_minimums_list_each_category(tmp_path):
    p = circling_timed()
    assert ap.minima_categories(p) == [
        ("A", 90, True),
        ("B", 120, False),
        ("C", 140, False),
        ("D", 165, False),
    ]
    page = render(tmp_path, [p])[0]
    texts = [t.strip() for t, _ in lines(page)]
    assert "B–D" not in page.get_text()
    for cat, knots in (("B", "120"), ("C", "140"), ("D", "165")):
        assert cat in texts and knots in texts


def test_missed_icons_include_hold_fix_and_lighting_box(tmp_path):
    text = render(tmp_path, [straight_in(), circling_timed()])
    assert "No ALS" in text[0].get_text()
    assert "Airport Chart" in text[1].get_text()
    assert ap.hold_fix_text(straight_in()) == "MTN"
    p = straight_in()
    p["missed"]["hold"] = p["missed"]["hold"] | {"fix": "D18.9", "facility": "BS"}
    assert ap.hold_fix_text(p) == "D18.9 BS"
