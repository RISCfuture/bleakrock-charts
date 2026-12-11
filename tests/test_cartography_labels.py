"""Label placement reporting, IFR course text and enroute facility positions."""

import warnings
from io import BytesIO
from types import SimpleNamespace

import pytest
from reportlab.pdfgen.canvas import Canvas

from bleakrock_charts.cartography import sheets
from bleakrock_charts.cartography.drawing import (
    Label,
    LabelPlacementError,
    Labels,
)
from bleakrock_charts.cartography.ifr_symbols import EnroutePlate, course_text


def canvas():
    return Canvas(BytesIO(), pagesize=(400, 400))


def label(x, y, priority, text="LABEL", **kwargs):
    return Label(x, y, [(text, 6, "#000000", "Helvetica")], priority=priority, **kwargs)


# --- Labels.place -----------------------------------------------------------


def test_label_outside_frame_is_dropped_and_reported_by_priority():
    labels = Labels((0, 0, 100, 100))
    low, high = label(500, 500, 10, "LOW"), label(500, 500, 90, "HIGH")
    labels.items += [low, high]
    with pytest.warns(UserWarning, match="Chart labels omitted: 'HIGH'") as caught:
        labels.place(canvas())
    assert [lb for lb, _ in labels.dropped] == [high, low]
    assert all("LOW" not in str(w.message) for w in caught)


def test_required_label_outside_frame_is_an_error():
    labels = Labels((0, 0, 100, 100))
    labels.items.append(label(500, 500, 87, "MCA 9400  TO BAL (A7)", required=True))
    with pytest.raises(LabelPlacementError, match="MCA 9400"):
        labels.place(canvas())


def test_forced_overlap_is_recorded_and_reported_for_station_labels():
    labels = Labels((0, 0, 400, 400))
    labels.used.append((0, 0, 400, 400))  # Every position collides.
    minor, station = label(200, 200, 30, "MINOR"), label(200, 200, 95, "STATION")
    tiny = label(200, 200, 20, "TINY")
    labels.items += [minor, station, tiny]
    with pytest.warns(UserWarning, match="placed over other labels: 'STATION'"):
        labels.place(canvas())
    assert {lb.rows[0][0] for lb, _ in labels.overlapped} == {"MINOR", "STATION"}
    assert all(area > 0 for _, area in labels.overlapped)
    # Below priority 25 an overlapping label is still omitted, without warning.
    assert [lb for lb, _ in labels.dropped] == [tiny]


def test_sectional_required_label_is_forced_instead_of_dropped():
    labels = Labels((0, 0, 400, 400), sectional=True)
    labels.used.append((0, 0, 400, 400))
    plain = label(200, 200, 90, "PLAIN")
    needed = label(200, 200, 90, "NEEDED", required=True)
    labels.items += [plain, needed]
    with pytest.warns(UserWarning):
        labels.place(canvas())
    assert [lb for lb, _ in labels.overlapped] == [needed]
    assert [lb for lb, _ in labels.dropped] == [plain]


def test_clean_placement_reports_nothing():
    labels = Labels((0, 0, 400, 400))
    labels.items += [label(100, 100, 90), label(300, 300, 87, required=True)]
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        labels.place(canvas())
    assert labels.dropped == labels.overlapped == []
    assert len(labels.used) == 2


# --- MEA group frame check ----------------------------------------------------


def test_outside_frame_measures_clipped_area():
    frame = (0, 0, 100, 100)
    assert sheets._outside_frame((10, 10, 20, 20), frame) == 0
    assert sheets._outside_frame((-5, 10, 5, 20), frame) == pytest.approx(50)
    assert sheets._outside_frame((200, 200, 210, 220), frame) == pytest.approx(200)


# --- course text and bearings ---------------------------------------------------


@pytest.mark.parametrize(
    "value, expected",
    [
        (8, "008"),  # Reads 800 upside down, which is not a course.
        (45, "045"),
        (61, "061°"),  # Reads 190 upside down.
        (90, "090°"),  # Reads 060.
        (100, "100°"),  # Reads 001.
        (111, "111"),  # Symmetric.
        (180, "180°"),  # Reads 081.
        (69, "069"),  # Reads 690.
        (360, "360"),
    ],
)
def test_course_text_marks_numbers_readable_as_other_courses(value, expected):
    assert course_text(value) == expected


@pytest.mark.parametrize(
    "course, end, victor, expected",
    [
        (45.4, "a", True, "045"),  # Outbound radial from a.
        (45.4, "b", True, "225"),  # Outbound radial from b.
        (45.4, "a", False, "225"),  # LF bearing inbound to a.
        (45.4, "b", False, "045"),  # LF bearing inbound to b.
        (179.6, "a", True, "180°"),
        (0.2, "a", True, "360"),  # North is charted as 360.
        (180.0, "a", False, "360"),
        (180.0, "b", False, "180°"),
    ],
)
def test_route_bearing_reciprocals_and_inbound_lf(course, end, victor, expected):
    assert sheets.route_bearing(course, end, victor) == expected


# --- IFR facility symbols ---------------------------------------------------


def record_symbols(monkeypatch):
    calls = []
    for name in ("rose", "airport_symbol", "ndb_symbol", "vor_symbol"):
        monkeypatch.setattr(
            sheets,
            name,
            lambda c, x, y, *a, _n=name, **k: calls.append((_n, round(x), round(y))),
        )
    return calls


def site(**extra):
    return {
        "name": "Oakden",
        "ident": "OK",
        "x": 100.0,
        "z": 100.0,
        "elevation_m": 10,
        "runways": [],
        "kind": "Major",
        "vor": 114.5,
        "ndb": 350,
        **extra,
    }


MAP = SimpleNamespace(point=lambda x, z: (x, z))


def test_ifr_symbols_sit_on_their_radio_components(monkeypatch):
    calls = record_symbols(monkeypatch)
    labels = Labels((0, 0, 400, 400))
    sheets.ifr_facilities(
        None,
        MAP,
        [site(vor_x=130.0, vor_z=90.0, ndb_x=80.0, ndb_z=120.0)],
        labels,
    )
    assert sorted(calls) == [
        ("airport_symbol", 100, 100),
        ("ndb_symbol", 80, 120),
        ("rose", 130, 90),
        ("vor_symbol", 130, 90),
    ]
    (plate,) = [lb for lb in labels.items if isinstance(lb, EnroutePlate)]
    assert (plate.x, plate.y) == (130, 90)
    (airport,) = [lb for lb in labels.items if not isinstance(lb, EnroutePlate)]
    assert (airport.x, airport.y) == (100, 100)
    centres = {((a + c) / 2, (b + d) / 2) for a, b, c, d in labels.used}
    assert {(100, 100), (130, 90), (80, 120)} <= centres


def test_ndb_only_plate_points_at_the_beacon(monkeypatch):
    calls = record_symbols(monkeypatch)
    labels = Labels((0, 0, 400, 400))
    sheets.ifr_facilities(None, MAP, [site(vor=None, ndb_x=60.0, ndb_z=70.0)], labels)
    assert sorted(calls) == [("airport_symbol", 100, 100), ("ndb_symbol", 60, 70)]
    (plate,) = [lb for lb in labels.items if isinstance(lb, EnroutePlate)]
    assert (plate.x, plate.y) == (60, 70)


def test_ifr_symbols_fall_back_to_the_airport_reference(monkeypatch):
    calls = record_symbols(monkeypatch)
    labels = Labels((0, 0, 400, 400))
    sheets.ifr_facilities(None, MAP, [site(vor_x=None, vor_z=None)], labels)
    assert sorted(calls) == [
        ("airport_symbol", 100, 100),
        ("ndb_symbol", 100, 100),
        ("rose", 100, 100),
        ("vor_symbol", 100, 100),
    ]
    assert sheets.component_position({"x": 1, "z": 2, "ndb_x": 3}, "ndb") == (1, 2)
    assert sheets.component_position(
        {"x": 1, "z": 2, "vor_x": 3, "vor_z": 4}, "vor"
    ) == (
        3,
        4,
    )
