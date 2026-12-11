"""Smoke-render the terminal book and its plates from a small synthetic airport."""

import copy
from types import SimpleNamespace

import numpy as np
import pymupdf
import pytest
from reportlab.pdfgen.canvas import Canvas

from bleakrock_charts.terminal.plates.airport_page import (
    airport_pages,
    draw_airport_page,
)
from bleakrock_charts.terminal.plates.approach_page import draw_approach
from bleakrock_charts.terminal.plates.book import build_book
from bleakrock_charts.terminal.plates.map import NM
from bleakrock_charts.terminal.plates.odp_page import draw_departure
from bleakrock_charts.terminal.plates.type import H, W, mhz, radio_frequency

AIRPORT = "Testfield"


class Terrain(SimpleNamespace):
    """A flat island with one ridge, in the shape the plates and MSA code read."""

    def __init__(self):
        n = 160
        elev = np.full((n, n), 250.0)
        elev[100:110, 40:60] = 900.0
        super().__init__(
            x0=-40 * NM,
            z0=-40 * NM,
            step=80 * NM / n,
            elev=elev,
            margin=0.0,
            envelope=None,
            envelope_grid=None,
            ocean_perimeter=False,
            obstacles=[{"x": -3 * NM, "z": 1500.0, "top_ft": 1400, "kind": "tower"}],
            chart_airports=[],
            rivers=[],
        )

    def elevation(self, x, z):
        col = int((x - self.x0) / self.step)
        row = int((z - self.z0) / self.step)
        return float(self.elev[row, col]) * 3.28084

    def window(self, bounds):
        west, south, east, north = bounds
        x = np.arange(west, east, self.step) + self.step / 2
        z = (np.arange(south, north, self.step) + self.step / 2)[:, None]
        cols = np.clip(
            ((x - self.x0) / self.step).astype(int), 0, self.elev.shape[1] - 1
        )
        rows = np.clip(
            ((z[:, 0] - self.z0) / self.step).astype(int), 0, self.elev.shape[0] - 1
        )
        tops = self.elev[np.ix_(rows, cols)] * 3.28084
        return x, z, None, tops, None


def runway_ends():
    return [
        {
            "ident": "09",
            "x": -600.0,
            "z": 0.0,
            "der_x": 600.0,
            "der_z": 0.0,
            "course": 90,
            "elevation_ft": 984,
            "tdze_ft": 984,
        },
        {
            "ident": "27",
            "x": 600.0,
            "z": 0.0,
            "der_x": -600.0,
            "der_z": 0.0,
            "course": 270,
            "elevation_ft": 984,
            "tdze_ft": 984,
        },
    ]


def airport():
    return {
        "name": AIRPORT,
        "ident": "TF",
        "kind": "Major",
        "elevation_m": 300.0,
        "unicom_mhz": 122.8,
        "x": 0.0,
        "z": 0.0,
    }


def ground():
    ends = runway_ends()
    return {
        "runways": [
            {
                "pair": "09/27",
                "length_m": 1200,
                "width_m": 30,
                "surface": "Paved",
                "edge_lights_stock": True,
                "ends": ends,
            }
        ],
        "ends": ends,
        "structures": [],
        "facilities": [],
        "surfaces": [],
        "parking": [],
        "weather_station_stock": True,
    }


VOR = {
    "name": "Morton",
    "ident": "MTN",
    "family": "VOR",
    "frequency": 114.5,
    "x": -12 * NM,
    "z": 0.0,
    "elevation_ft": 900,
    "range_nm": None,
}


def _fix(role, label, x, altitude, description):
    return {
        "role": role,
        "label": label,
        "x": x,
        "z": 0.0,
        "altitude_ft": altitude,
        "description": description,
    }


def _leg(kind, start, end, altitude):
    run = end["x"] - start["x"]
    return {
        "kind": kind,
        "course_deg": 90.0 if run > 0 else 270.0,
        "distance_nm": round(abs(run) / NM, 2),
        "points": [[start["x"], 0.0], [end["x"], 0.0]],
        "altitude_ft": altitude,
    }


def approach():
    feeder = _fix("FEEDER", "MTN", -12 * NM, 6000, "V11 at Morton MTN VOR/DME")
    initial = _fix("IAF/IF", "D5.0", -7 * NM, 4000, "MTN R-090 / 5.0 DME")
    final = _fix("FAF", "D8.0", -4 * NM, 3000, "MTN R-090 / 8.0 DME")
    missed = _fix("MAP", "D11.5", -0.5 * NM, 1500, "MTN R-090 / 11.5 DME")
    hold = _fix(
        "MAHF",
        "MTN",
        -12 * NM,
        5000,
        "Morton VOR/DME MTN; hold at or above assigned altitude",
    )
    return {
        "airport": AIRPORT,
        "title": "VOR/DME RWY 09",
        "runway": "09",
        "category": "A",
        "facility": dict(VOR),
        "fixes": [feeder, initial, final, missed, hold],
        "course_deg": 90.0,
        "feeder_airway": "V11",
        "if_hold": {
            "fix": "D5.0",
            "inbound_deg": 90.0,
            "turns": "right",
            "minutes": 1,
            "altitude_ft": 4000,
            "maximum_ias_kt": 175,
            "maximum_altitude_ft": 9000,
            "entry_altitude_ft": 4000,
        },
        "legs": [
            _leg("feeder", feeder, initial, 6000),
            _leg("intermediate", initial, final, 4000),
            _leg("final", final, missed, 3000),
            _leg("missed", missed, hold, 5000),
        ],
        "missed": {
            "text": "Climb on 270° to 5,000 ft at Morton VOR/DME MTN; hold 090° inbound, right turns, one minute.",
            "altitude_ft": 5000,
            "gradient_ft_nm": 200,
            "hold": {
                "fix": "MTN",
                "inbound_deg": 90.0,
                "turns": "right",
                "minutes": 1,
                "altitude_ft": 5000,
                "maximum_altitude_ft": 9000,
                "facility": "MTN",
                "name": "Morton",
                "family": "VOR",
                "frequency": 114.5,
            },
        },
        "minima": {
            "mda_ft": 1500,
            "hat_ft": 516,
            "visibility_sm": 1,
            "night": False,
            "reference": "HAT",
            "alternate_ceiling_ft": 800,
            "alternate_visibility_sm": 2,
        },
        "circling": False,
        "vda_deg": 3.0,
        "tch_ft": 40,
    }


def graphic_departure():
    station = (-8 * NM, -4 * NM)
    return {
        "id": "TF-27",
        "airport": AIRPORT,
        "runway": "27",
        "runways": ["27"],
        "format": "graphic",
        "kind": "instrument",
        "hold": None,
        "course_deg": 270,
        "gradient_ft_nm": 250,
        "gradient_until_ft": 5000,
        "join": {
            "name": "Morton",
            "id": "Morton",
            "ident": "MTN",
            "x": station[0],
            "z": station[1],
            "altitude_ft": 5000,
            "airway": "V11",
            "toward": "Beggs",
            "course_deg": 240,
            "family": "VOR",
            "frequency": 114.5,
            "mea_ft": 5000,
        },
        "waypoints": [
            {"name": "DER", "x": -600.0, "z": 0.0, "elevation_ft": 984},
            {"name": "400 FT", "x": -2500.0, "z": 0.0, "altitude_ft": 1384},
            {"name": "TURN", "x": -4000.0, "z": -600.0},
            {"name": "MTN", "x": station[0], "z": station[1], "altitude_ft": 5000},
        ],
        "turn_direction": "left",
        "turn_degrees": -30.0,
        "speed_limit_kt": 175,
        "initial_turn_altitude_ft": 1384,
        "instructions": [
            "Climb on heading 270° to 1,384 ft MSL, then turn left and proceed direct MTN VOR.",
            "Maintain at least 250 ft/NM to 5,000 ft MSL.",
        ],
        "design": {"terrain_gradient_ft_nm": 180, "controlling_cell": None},
        "low_close_in": [],
        "obstacle_notes": [],
    }


def text_departure():
    return {
        "airport": AIRPORT,
        "runway": "09",
        "runways": ["09"],
        "format": "textual",
        "kind": "instrument",
        "gradient_ft_nm": 230,
        "gradient_until_ft": 3000,
        "instructions": ["Climb on heading 090° to 3,000 ft, then proceed direct"],
        "join": {"ident": "MTN", "family": "VOR", "frequency": 114.5},
        "obstacle_notes": ["Rwy 09 tower right of centerline, 1,200 ft from DER."],
    }


MSA = {
    "facility": "MTN",
    "family": "VOR",
    "x": VOR["x"],
    "z": 0.0,
    "radius_nm": 25,
    "sectors": [{"start_deg": 0, "end_deg": 360, "altitude_ft": 4200}],
}


def page_text(path):
    with pymupdf.open(path) as document:
        return [page.get_text() for page in document]


def test_frequency_formatter():
    assert mhz(122.8) == "122.8"
    assert mhz(114.5) == "114.5"
    assert mhz(109.55) == "109.55"
    assert mhz("112.75") == "112.75"
    assert mhz(118) == "118.0"
    assert radio_frequency(114.5, "VOR") == "114.5"
    assert radio_frequency(393, "NDB") == "393"
    assert radio_frequency(506.0, "NDB") == "506"


def test_airport_page_renders_routing_and_unicom(tmp_path):
    a, g = airport(), ground()
    departure = text_departure() | {"title": "OBSTACLE DEPARTURE"}
    rows = airport_pages(a, g, [], [departure])
    path = tmp_path / "airport.pdf"
    c = Canvas(str(path), pagesize=(W, H))
    for number, chunk in enumerate(rows):
        draw_airport_page(c, a, g, "10-9" + ("A" if number else ""), 2, chunk)
        c.showPage()
    c.save()
    text = " ".join(page_text(path))
    assert "122.8" in text
    assert "MTN VOR/DME 114.5 MHz." in text
    assert "TAKE-OFF MINIMUMS" in text and "SIMULATION ONLY" in text


def test_approach_and_departure_pages_render(tmp_path):
    a, g, terrain = airport(), ground(), Terrain()
    path = tmp_path / "plates.pdf"
    c = Canvas(str(path), pagesize=(W, H))
    p = approach() | {"index": "13-1"}
    draw_approach(c, a, g, p, 3, terrain, MSA)
    c.showPage()
    dp = graphic_departure() | {"index": "10-3", "title": "MORTON 1 DEPARTURE"}
    draw_departure(c, a, g, dp, 4, terrain, MSA)
    c.showPage()
    c.save()
    approach_text, departure_text = page_text(path)
    for expected in ("VOR/DME RWY 09", "13-1", "114.5", "122.8", "MDA(H)"):
        assert expected in approach_text
    assert "114.50" not in approach_text and "122.80" not in approach_text
    for expected in ("MORTON 1 DEPARTURE", "(RWY 27)", "TAKE-OFF MINIMUMS", "114.5"):
        assert expected in departure_text


@pytest.fixture
def book(tmp_path):
    data = {"airports": [airport()], "build": "12345", "rivers": []}
    survey = {"airports": {AIRPORT: ground()}}
    apps = {"procedures": [approach()]}
    deps = {"procedures": [text_departure(), graphic_departure()], "runways": {}}
    path = tmp_path / "Bleakrock-Terminal-Charts.pdf"
    catalog = build_book(
        path, copy.deepcopy(data), survey, Terrain(), apps, copy.deepcopy(deps)
    )
    return path, catalog


def test_book_bookmarks_index_links_and_page_sequence(book):
    path, catalog = book
    (entry,) = catalog
    assert entry["chart_series"] == 10 and entry["page"] == 2
    assert [p["index"] for p in entry["graphics"]] == ["10-3"]
    assert [p["index"] for p in entry["apps"]] == ["13-1"]
    with pymupdf.open(path) as document:
        toc = document.get_toc()
        diagrams = [title for level, title, _ in toc if "Airport" in title][1:]
        assert toc[0] == [1, "Airport index", 1]
        assert toc[1] == [1, "Testfield  TF", 2]
        assert [title for _, title, _ in toc[2:]] == [
            *diagrams,
            "10-3 MORTON 1 DEPARTURE",
            "13-1 VOR/DME RWY 09",
        ]
        assert diagrams[0] == "10-9 Airport diagram"
        assert all(t.startswith("10-9A ") for t in diagrams[1:])
        # Each bookmark lands on the page that carries its own chart index.
        for level, title, page in toc[2:]:
            assert level == 2
            index = title.split()[0]
            assert index in document[page - 1].get_text()
            assert f"\n{page}\n" in document[page - 1].get_text() + "\n"
        assert len(document) == toc[-1][2]
        index_page = document[0]
        text = index_page.get_text()
        assert "AIRPORT INDEX" in text and "BUILD 12345" in text
        assert "13-1  VOR/DME RWY 09" in text
        links = [link for link in index_page.get_links() if "page" in link]
        assert [link["page"] for link in links] == [1]  # zero-based page 2
        approach_page = document[toc[-1][2] - 1].get_text()
        assert "114.5" in approach_page and "122.8" in approach_page
