"""FAA low-enroute conventions on the IFR sheet, tested on synthetic inputs."""

import math
from io import BytesIO
from types import SimpleNamespace

import pytest
from reportlab.pdfgen.canvas import Canvas
from shapely.geometry import LineString, Point, Polygon, box

from bleakrock_charts.cartography import drawing, margins, sheets
from bleakrock_charts.cartography.drawing import Label, Labels
from bleakrock_charts.cartography.ifr_symbols import (
    BLACK,
    BROWN,
    NDB_NORTH_ARROW,
    EnroutePlate,
    airport_data,
    airport_rows,
    channel_text,
    flag_outline,
    grid_cardinal,
    mca_lines,
    mta_line,
    restriction_rows,
)


def canvas():
    return Canvas(BytesIO(), pagesize=(600, 600))


MAP = SimpleNamespace(
    point=lambda x, z: (x, z), frame=(0, 0, 800, 800), bounds=(0, 0, 800, 800)
)


# --- Class G screen ----------------------------------------------------------


def test_class_g_is_the_sheet_outside_every_class_e_area():
    bounds = (0, 0, 100, 100)
    terminal = Point(20, 20).buffer(10)
    airway = LineString([(0, 80), (100, 80)]).buffer(4)
    area = sheets.class_g_area(bounds, terminal, airway)
    assert not area.contains(Point(20, 20))
    assert not area.contains(Point(50, 80))
    assert area.contains(Point(70, 30))
    expected = box(*bounds).difference(terminal.union(airway))
    assert area.symmetric_difference(expected).area < 1e-6


def test_class_g_screen_matches_the_alaska_charts():
    assert sheets.CLASS_G_SCREEN == "#e4dcd2"


# --- Leaders -----------------------------------------------------------------


def test_leader_is_finer_than_radials_and_dashed_with_an_arrow():
    assert drawing.LEADER_WIDTH < 0.504  # Radials and pointers: .007 in.
    assert drawing.LEADER_DASH and all(d > 0 for d in drawing.LEADER_DASH)
    assert drawing.LEADER_ARROW[0] > 0


def test_ifr_label_leader_uses_the_enroute_style(monkeypatch):
    calls = []
    monkeypatch.setattr(drawing, "enroute_leader", lambda c, *a: calls.append(a))
    labels = Labels((0, 0, 400, 400))
    # Crowd the near positions so the label needs a leader.
    for dx in range(-40, 41, 4):
        for dy in range(-40, 41, 4):
            if dx or dy:
                labels.protect(200 + dx, 200 + dy, 2)
    labels.items.append(
        Label(200, 200, [("TEXT", 6, BROWN, "Helvetica")], priority=55, leader_start=9)
    )
    labels.place(canvas())
    assert calls
    x0, y0, *_ = calls[0]
    assert math.hypot(x0 - 200, y0 - 200) == pytest.approx(9)


def test_text_stays_out_of_an_enroute_rose():
    labels = Labels((0, 0, 400, 400))
    labels.protect_rose(200, 200, 36, interior=True)
    labels.items.append(
        Label(203, 200, [("Beggs", 6, BROWN, "Helvetica")], priority=55)
    )
    labels.place(canvas())
    rect = labels.used[-1]
    assert drawing._rect_disc_area(rect, 200, 200, 36) == 0


def test_leader_never_runs_along_a_radial_or_north_arrow():
    labels = Labels((0, 0, 400, 400))
    labels.protect_rose(200, 200, 36, interior=True)
    labels.protect_spoke(200, 200, 0)  # North arrow.
    labels.protect_spoke(200, 200, 180)  # A radial.
    labels.items.append(
        Label(203, 200, [("Beggs", 6, BROWN, "Helvetica")], priority=55, leader_start=9)
    )
    labels.place(canvas())
    x0, y0, x1, y1 = labels.used[-1]
    endx, endy = max(x0 + 1, min(x1 - 1, 203)), max(y0 + 1, min(y1 - 1, 200))
    bearing = math.degrees(math.atan2(endx - 203, endy - 200)) % 360
    for spoke in (0, 180):
        assert abs((bearing - spoke + 180) % 360 - 180) >= drawing.SPOKE_CLEARANCE_DEG


def test_leader_cost_counts_a_crossed_route():
    labels = Labels((0, 0, 400, 400))
    lb = Label(100, 100, [("X", 6, BROWN, "Helvetica")], leader_start=3)
    labels.used.append((119, 50, 121, 150))  # A route between anchor and text.
    crossing = labels._enroute_cost(lb, 140, 95, 10, 10, None)
    clear = labels._enroute_cost(lb, 60, 95, 10, 10, None)
    assert crossing >= drawing.LEADER_CROSSING_COST > clear


# --- Airports ----------------------------------------------------------------


def field(**extra):
    return {
        "name": "Fisher",
        "ident": "FHR",
        "x": 100.0,
        "z": 100.0,
        "elevation_m": 155 / 3.280839895013123,
        "kind": "Minor",
        "runways": [
            {"heading": 170, "length_m": 1999 / 3.280839895013123, "surface": "Gravel"}
        ],
        "vor": None,
        "ndb": 213,
        **extra,
    }


def test_airport_data_soft_surface_and_no_lighting():
    assert airport_data(field()) == "155 - 20s"


def test_airport_data_lit_hard_runway_and_70_ft_division():
    site = field(
        runway_lighting=True,
        runways=[
            {"heading": 0, "length_m": 8070 / 3.280839895013123, "surface": "Paved"},
            {"heading": 90, "length_m": 2000 / 3.280839895013123, "surface": "Gravel"},
        ],
    )
    assert airport_data(site) == "155 L 81"
    site["runways"][0]["length_m"] = 8069 / 3.280839895013123
    assert airport_data(site) == "155 L 80"


def test_airport_name_is_printed_above_the_data_for_every_airport(monkeypatch):
    for name in ("rose", "airport_symbol", "ndb_symbol", "vor_symbol"):
        monkeypatch.setattr(sheets, name, lambda *a, **k: None)
    labels = Labels((0, 0, 400, 400))
    sites = [field(), field(name="Oakden", vor=112.75, dme_available=True, x=300.0)]
    sheets.ifr_facilities(None, MAP, sites, labels)
    airports = [lb for lb in labels.items if not isinstance(lb, EnroutePlate)]
    assert [lb.rows[0][0] for lb in airports] == ["Fisher", "Oakden"]
    assert airports[0].rows == airport_rows(sites[0], BROWN)
    assert airports[0].align_rows == "center"


# --- Radio facilities ----------------------------------------------------------


def test_ndb_north_arrow_except_inside_a_vor_rose(monkeypatch):
    calls = []
    for name in ("rose", "airport_symbol", "vor_symbol"):
        monkeypatch.setattr(sheets, name, lambda *a, **k: None)
    monkeypatch.setattr(
        sheets, "ndb_symbol", lambda c, x, y, *a, **k: calls.append((x, k))
    )
    labels = Labels((0, 0, 400, 400))
    sheets.ifr_facilities(None, MAP, [field()], labels)
    sheets.ifr_facilities(
        None, MAP, [field(vor=114.5, ndb_x=110.0, ndb_z=100.0)], labels
    )
    assert calls[0][1]["north_arrow"] == NDB_NORTH_ARROW
    assert calls[1][1]["north_arrow"] == 0
    # The arrow is reserved against labels and leaders.
    assert labels.spokes[0] == (100, 100, 0)


def test_ndb_symbol_draws_its_north_arrow_and_clears_an_airport_ring(monkeypatch):
    c = canvas()
    dots = []
    monkeypatch.setattr(c, "circle", lambda *a, **k: dots.append(a))
    heads = []
    monkeypatch.setattr(drawing, "polygon", lambda c, pts, *a, **k: heads.append(pts))
    drawing.ndb_symbol(c, 50, 50, BROWN, 6.3, north_arrow=17.5)
    assert heads and max(p[1] for p in heads[0]) == pytest.approx(67.5)
    full = len(dots)
    dots.clear()
    drawing.ndb_symbol(c, 50, 50, BROWN, 6.3, clear=(50, 50, 4.6, 8.1))
    assert len(dots) < full


def test_enroute_vor_symbol_has_no_centre_dot(monkeypatch):
    c = canvas()
    dots = []
    monkeypatch.setattr(c, "circle", lambda *a, **k: dots.append(a))
    drawing.vor_symbol(c, 10, 10, BLACK, 3.3, dme=True, dot=False)
    assert not dots
    drawing.vor_symbol(c, 10, 10, BLACK)
    assert dots


@pytest.mark.parametrize(
    "mhz, expected",
    [(114.5, "92"), (112.75, "74(Y)"), (109.55, "32(Y)")],
)
def test_vor_dme_box_prints_the_channel(mhz, expected):
    site = {
        "name": "Oakden",
        "ident": "OKN",
        "vor": mhz,
        "ndb": 351,
        "dme_available": True,
    }
    assert channel_text(site) == expected
    plate = EnroutePlate(0, 0, site)
    assert plate.radio_text.split() == [
        f"{mhz:.2f}".rstrip("0") if f"{mhz:.2f}".endswith("0") else f"{mhz:.2f}",
        "OKN",
        expected,
    ]


def test_vor_without_dme_has_no_channel():
    assert channel_text({"vor": 114.5}) == ""


# --- MCA and MTA ---------------------------------------------------------------


def test_grid_cardinal_directions():
    assert [grid_cardinal(d) for d in (0, 22, 23, 90, 181, 248, 293, 338)] == [
        "N",
        "N",
        "NE",
        "E",
        "S",
        "W",
        "NW",
        "N",
    ]


def test_mca_lines_follow_the_faa_format_and_consolidate():
    rows = mca_lines(
        [
            ("V15", 8700, "NE"),
            ("V15", 8500, "NE"),  # A lower transition-specific value.
            ("V11", 8700, "NE"),
            ("A7", 9400, "N"),
        ]
    )
    assert rows == [("A7 9400N", BROWN), ("V11-15 8700NE", BLACK)]


def test_mta_line_format():
    assert mta_line("V32", "W", "V257", "N", 11000) == ("V32 W to V257 N 11000", BLACK)
    assert mta_line("V11", "S", "B9", "E", 9600)[1] == BROWN


def test_restriction_headings_at_fix_and_navaid():
    mca = [("V16 12300E", BLACK)]
    mta = [("V16 E to V17 S 12700", BLACK)]
    assert restriction_rows(mca, [], at_fix=True) == mca
    assert restriction_rows(mca, [], at_fix=False) == [("MCA", BLACK), *mca]
    assert restriction_rows(mca, mta, at_fix=True) == [
        ("MCA", BLACK),
        *mca,
        ("MTA", BLACK),
        *mta,
    ]


def station(name, ident, x, z):
    return {"name": name, "ident": ident, "x": x, "z": z, "makeups": []}


def victor(name, a, b, seq, mea, moca=None):
    return {
        "name": name,
        "family": "VOR",
        "sequence": seq,
        "a": a,
        "b": b,
        "shape": LineString([(a["x"], a["z"]), (b["x"], b["z"])]),
        "nm": math.dist((a["x"], a["z"]), (b["x"], b["z"])) / 10,
        "course": math.degrees(math.atan2(b["x"] - a["x"], b["z"] - a["z"])) % 360,
        "mea_ft": mea,
        "moca_ft": moca,
        "turns": [],
        "mca_evaluations": [],
    }


def test_station_restrictions_go_to_the_facility_box_in_faa_form():
    south, mid, east = (
        station("South", "STH", 300, 100),
        station("Mid", "MID", 300, 300),
        station("East", "EST", 500, 300),
    )
    inbound = victor("V1", south, mid, 1, 6000)
    outbound = victor("V2", mid, east, 1, 9000)
    move = {
        "at": "Mid",
        "from": "South",
        "from_route": "V1",
        "to": "East",
        "to_route": "V2",
    }
    outbound["mca_evaluations"] = [{**move, "mca_ft": 8700, "status": "MCA"}]
    outbound["turns"] = [{**move, "mta_ft": 9500, "status": "ok"}]
    inbound["mca_evaluations"] = [
        {
            **move,
            "from": "East",
            "to": "South",
            "from_route": "V2",
            "to_route": "V1",
            "mca_ft": None,
            "status": "NE: no",
        }
    ]
    labels = Labels((0, 0, 800, 800))
    notes = sheets.planning_routes(canvas(), MAP, [inbound, outbound], labels)
    assert notes["Mid"]["rows"] == [
        ("MCA", BLACK),
        ("V2 8700E", BLACK),
        ("MTA", BLACK),
        ("V1 N to V2 E 9500", BLACK),
        ("RESTRICTED TRANSFERS", BLACK),
    ]
    # The notes join the facility box rather than a free-floating label.
    plate = EnroutePlate(
        300, 300, {**mid, "vor": 114.5, "ndb": None}, notes["Mid"]["rows"]
    )
    assert plate.required and plate.notes


def test_mca_flag_avoids_the_north_arrow_and_radials():
    labels = Labels((0, 0, 400, 400))
    strokes = LineString([(200, 202), (200, 236)]).union(
        LineString([(200, 200), (230, 217)])  # A radial at 060.
    )
    sheets._place_flag(canvas(), 200, 200, BLACK, labels, [], strokes)
    (chosen,) = [
        deg
        for deg in sheets.FLAG_ANGLES
        if _bounds(200, 200, deg) == pytest.approx(labels.used[-1])
    ]
    assert chosen != 0
    assert _outline(200, 200, chosen).buffer(0.8).intersection(strokes).length == 0


def _outline(x, y, deg):
    return Polygon(flag_outline(x, y, deg))


def _bounds(x, y, deg):
    return _outline(x, y, deg).bounds


# --- T bars --------------------------------------------------------------------


def test_t_bars_follow_charted_values_only():
    a, b = {"mea_ft": 9000, "moca_ft": 8800}, {"mea_ft": 9000, "moca_ft": 8700}
    for leg in (a, b):
        leg.update(
            a={"intersection": True, "makeups": [{"nm": 40}]},
            b={"intersection": True, "makeups": [{"nm": 40}]},
        )
    # Neither MOCA is charted (less than 500 ft below, no cardinal gain).
    assert sheets.charted_minima(a) == sheets.charted_minima(b) == (9000, None)
    a["moca_ft"] = 8000
    assert sheets.charted_minima(a) == (9000, 8000) != sheets.charted_minima(b)


# --- OROCA ---------------------------------------------------------------------


def test_obstacle_codes_round_up_tops_and_flag_unmeasured_land():
    def fig(terrain=None, obstruction=None, reliable=True):
        return {
            "terrain_ft": terrain,
            "obstruction_ft": obstruction,
            "reliable": reliable,
        }

    assert sheets.obstacle_code(fig(5092)) == 54  # 5,092 + 300 -> 5,400
    assert sheets.obstacle_code(fig(1000, 1450)) == 15
    assert sheets.obstacle_code(fig(0)) == 0
    assert sheets.obstacle_code(fig(None, 350)) == 4
    assert sheets.obstacle_code(fig(9000, reliable=False)) == 255


def test_obstacle_grid_covers_the_chart_in_half_mile_cells():
    import base64

    import numpy as np

    nm = sheets.NM
    spacing = 100.0
    maxima = np.zeros((40, 40))
    maxima[25, 5] = 1000 * 0.3048  # 1,000 ft at z≈2,550 m, x≈550 m: column 0, row 2
    data = {
        "terrain": {"x0": 0.0, "z0": 0.0, "spacing": spacing},
        "towers": [],
    }
    bounds = (0.0, 0.0, 1.5 * nm, 2 * nm)
    grid = sheets.obstacle_grid(maxima, data, bounds, maxima=maxima)
    assert (grid["cols"], grid["rows"]) == (3, 4)
    assert grid["cell_m"] == round(0.5 * nm, 3) and grid["unit_ft"] == 100
    codes = list(base64.b64decode(grid["data"]))
    # Rows run from the south; 1,000 ft + 300 ft rounds up to 1,300 ft.
    assert codes[6] == 13 and codes[0] == 0
    assert len(codes) == 12


def test_oroca_value_adds_clearance_and_rounds_up():
    assert sheets.oroca_value(10101, None) == 12500  # 10,401 + 2,000 -> 12,500
    assert sheets.oroca_value(1000, 3600) == 5600
    assert sheets.oroca_value(0, None) is None
    assert sheets.oroca_text(12500) == ("12", "5")


# --- Legend --------------------------------------------------------------------


def test_ifr_legend_lists_the_enroute_symbols(monkeypatch):
    written = []
    real = margins.text

    def record(c, x, y, s, *a, **k):
        written.append(str(s))
        return real(c, x, y, s, *a, **k)

    monkeypatch.setattr(margins, "text", record)
    mp = sheets.Map((0, 0, 40 * 1852, 300 * 1852), 250000)
    c = Canvas(BytesIO(), pagesize=(mp.right + 23, mp.top + 32))
    data = {"airports": [field(), field(name="Oakden", vor=112.75, dme_available=True)]}
    margins.margin(c, mp, data, "ifr", True, [], 250000)
    page = " | ".join(written)
    for entry in (
        "AIRPORTS",
        "RADIO FACILITIES",
        "Fix  •  non-compulsory reporting point",
        "MCA or MTA at a fix or NAVAID",
        "MEA or MOCA change",
        "Total NM between stations",
        "Victor airway",
        "Off-route obstruction clearance altitude",
        "uncontrolled (Class G)",
        "AIRSPACE",
    ):
        assert entry in page or entry.upper() in page, entry
    # Airport symbols are no longer listed as radio facilities.
    assert page.index("Airfield without") < page.index("RADIO FACILITIES")
