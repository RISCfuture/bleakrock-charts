import base64
from collections import Counter
from io import BytesIO
from itertools import combinations

import pymupdf
import pytest
from reportlab.pdfgen.canvas import Canvas

from bleakrock_charts.cartography.aviation_symbols import _NavLabel
from bleakrock_charts.cartography.ifr_symbols import EnroutePlate
from bleakrock_charts.cartography.sheets import Map
from bleakrock_charts.data.catalog import airport_remarks
from tools import map_features


def test_release_index_matches_its_chart_inventory():
    index = map_features.read_json(map_features.DEFAULT_OUTPUT)
    groups = index["groups"]
    airports = [g["airport"] for g in groups]
    aids = [aid for g in groups for aid in g["navaids"]]
    assert len({a["ident"] for a in airports}) == len(groups) == 33
    for airport in airports:
        remarks = airport["remarks"]
        assert remarks == airport_remarks(airport["name"])
        assert all(r.strip() and r.endswith(".") for r in remarks)
        assert not any("spawn" in r.lower() or "player" in r.lower() for r in remarks)
    assert sum(len(a["runways"]) for a in airports) == 37
    assert Counter(a["type"] for a in aids) == {"VOR/DME": 5, "NDB": 33}
    assert {a["ident"]: a["frequency"] for a in aids if a["type"] == "VOR/DME"} == {
        "BS": 114.7,
        "ESL": 109.9,
        "MTN": 114.5,
        "OKN": 112.75,
        "SPK": 109.55,
    }
    assert {
        a["ident"]: [(p["index"], p["page"]) for p in a["plates"]]
        for a in airports
        if a["plates"]
    } == {
        "BS": [("30-9", 2), ("30-3", 3), ("33-1", 4)],
        "JS": [("40-9", 5), ("43-1", 6)],
        "MTN": [("20-9", 7), ("20-9A", 8), ("23-1", 9), ("26-1", 10)],
        "OKN": [("10-9", 11), ("10-9A", 12), ("10-3", 13), ("13-1", 14), ("16-1", 15)],
    }
    for layer in ("vfr", "ifr"):
        hits = [pymupdf.Rect(a["hits"][layer]) for a in aids]
        for rect in hits:
            assert not rect.is_empty and pymupdf.Rect(0, 0, 1, 1).contains(rect)
            assert not any(rect.contains(pymupdf.Point(g["x"], g["y"])) for g in groups)
        assert all((r & s).is_empty for r, s in combinations(hits, 2))


def test_grouping_uses_extraction_precision_and_resolves_runway_designators():
    site = {
        "name": "Example",
        "ident": "EX",
        "x": 21.0,
        "z": 2.0,
        "ndb": 232,
        "ndb_x": 21.003,
        "ndb_z": 2.0,
        "elevation_m": 304.8,
        "runways": [
            {
                "name": "Runway_07_25",
                "heading": 155.7,
                "length_m": 3048,
                "width_m": 30.48,
                "surface": "Paved",
            }
        ],
        "fuel_stock": True,
        "runway_lighting": False,
        "unicom_mhz": 122.8,
    }
    nearby = {
        "name": "Neighbor",
        "ident": "NN",
        "x": 21.05,
        "z": 2,
        "runways": [],
        "ndb": 398,
        "ndb_x": 21.05,
        "ndb_z": 2,
    }
    groups = map_features.feature_groups(
        {"airports": [site, nearby]},
        {"vor_stations": []},
        {},
        "| Example | 15 | foo |\n| Example | 33 | bar |",
        Map((0, -30, 40, 10), 250000),
    )
    main, separate = groups
    assert main["x"] == 0.525 and main["y"] == 0.2
    assert main["airport"]["elevation_ft"] == 1000
    assert main["airport"]["runways"] == [
        {"ends": "15/33", "length_ft": 10000, "width_ft": 100, "surface": "Paved"}
    ]
    assert main["navaids"][0]["ident"] == "EX"
    assert separate["airport"] is None and separate["x"] > main["x"]


def test_bookmarks_must_cover_every_registered_plate_page():
    with pymupdf.open() as book:
        for _ in range(3):
            book.new_page()
        book.set_toc(
            [
                [1, "Airport index", 1],
                [1, "Example  EX", 2],
                [2, "10-9 Airport diagram", 2],
                [2, "13-1 VOR/DME-A", 3],
            ]
        )
        procedures = {
            "airports": [
                {
                    "ident": "EX",
                    "name": "Example",
                    "page": 2,
                    "diagram_indices": ["10-9"],
                    "approaches": [{"index": "13-1", "title": "VOR/DME-A"}],
                    "departures": [],
                }
            ]
        }
        register = "| Example (EX) | 10-9 (p. 2) | Paved | 13-1 VOR/DME-A | — |"
        plates = map_features.plate_index(procedures, book, register)
        assert plates["EX"][-1] == {"title": "VOR/DME-A", "index": "13-1", "page": 3}
        toc = book.get_toc()
        toc[-1][-1] = 2
        book.set_toc(toc)
        with pytest.raises(ValueError, match="own non-index PDF page"):
            map_features.plate_index(procedures, book, register)


@pytest.mark.parametrize("paired", [True, False], ids=["paired-vor-dme", "ndb-only"])
def test_printed_station_hits_follow_frequency_and_callsign_on_each_sheet(paired):
    ndb = {"name": "Ede", "ident": "EDE", "frequency": 353, "type": "NDB"}
    vor = {"name": "Ede", "ident": "EDE", "frequency": 112.75, "type": "VOR/DME"}
    radios = [ndb, vor] if paired else [ndb]
    groups = [{"navaids": radios}]
    source = {"name": "Ede", "ident": "EDE", "ndb": 353}
    if paired:
        source.update(vor=112.75, dme_available=True, charted_vor_kind="VOR/DME")
    stream = BytesIO()
    canvas = Canvas(stream, pagesize=(260, 180))
    for label, x, y in ((_NavLabel, 35, 50), (EnroutePlate, 110, 100)):
        station = label(x, y, source)
        station.paint(canvas, x, y, *station.dimensions())
        canvas.showPage()
    canvas.save()
    with pymupdf.open(stream=stream.getvalue(), filetype="pdf") as document:
        for layer, page in zip(("vfr", "ifr"), document, strict=True):
            map_features.add_radio_hits(page, page.rect, groups, layer)
            for aid in radios:
                rect = page.search_for(str(aid["frequency"]))[0]
                center = pymupdf.Point(
                    (rect.x0 + rect.x1) / (2 * page.rect.width),
                    (rect.y0 + rect.y1) / (2 * page.rect.height),
                )
                assert pymupdf.Rect(aid["hits"][layer]).contains(center)
            if paired:
                assert (
                    pymupdf.Rect(ndb["hits"][layer]) & pymupdf.Rect(vor["hits"][layer])
                ).is_empty
    assert ndb["hits"]["vfr"] != ndb["hits"]["ifr"]


@pytest.mark.parametrize("edition", ["v1.4.0-rc1", "v1.4.0-beta.2", "1.4.0", "v1.4"])
def test_feature_index_requires_a_plain_release_tag(tmp_path, edition):
    # Pages and the release workflow accept only vX.Y.Z editions.
    with pytest.raises(ValueError, match="chart edition tag"):
        map_features.generate(tmp_path / "data.json", tmp_path, edition)


def test_feature_index_takes_the_effective_date_from_both_generators():
    printed = {"revision": "1.4.0", "effective": "2026-12-15", "build": "27120041"}
    airspace, procedures = {"edition": printed}, {"edition": dict(printed)}
    assert (
        map_features.source_edition("v1.4.0", "27120041", airspace, procedures)
        == "2026-12-15"
    )
    preview = printed | {"revision": None, "effective": None}
    for other in (
        {"edition": printed | {"effective": "2026-12-16"}},
        {"edition": preview},
        {},
    ):
        with pytest.raises(ValueError, match="--edition v1.4.0"):
            map_features.source_edition("v1.4.0", "27120041", airspace, other)
    with pytest.raises(ValueError, match="one chart edition"):
        map_features.source_edition("v1.4.1", "27120041", airspace, procedures)


def test_release_index_publishes_the_airway_network_for_the_planner():
    index = map_features.read_json(map_features.DEFAULT_OUTPUT)
    idents = {
        f["ident"] for g in index["groups"] for f in [g["airport"], *g["navaids"]] if f
    }
    fixes = {f["ident"]: f for f in index["fixes"]}
    assert set(fixes) == {"TAVRI", "NORVA", "LUMIR", "KELVO"}
    for fix in fixes.values():
        assert 0 <= fix["x"] <= 1 and 0 <= fix["y"] <= 1
        assert [r["ident"] in idents for r in fix["radials"]] == [True, True]
    assert {a["id"] for a in index["airways"]} == {
        "V11",
        "V12",
        "V13",
        "V15",
        "V16",
        "V17",
        "A7",
        "B9",
        "G16",
        "R18",
    }
    for airway in index["airways"]:
        assert len(airway["legs"]) == len(airway["fixes"]) - 1
        assert set(airway["fixes"]) <= idents | set(fixes)
        assert all(1000 < leg["mea_ft"] < 18000 for leg in airway["legs"])
    for turn in index["unavailable_turns"]:
        assert turn["via"] != turn["onto"]
    limits = {(t["at"], t["from"], t["to"]): t for t in index["crossing_limits"]}
    assert limits[("TAVRI", "BS", "OKN")]["mca_ft"] == 9100
    assert all(t["mca_ft"] or t["mta_ft"] for t in limits.values())
    grid = index["obstacle_grid"]
    codes = base64.b64decode(grid["data"])
    assert len(codes) == grid["cols"] * grid["rows"]
    assert grid["cell_m"] == pytest.approx(926)
    west, south, east, north = index["world_bounds_m"]
    assert grid["origin_m"] == [west, south]
    assert grid["cols"] * grid["cell_m"] >= east - west
    assert grid["rows"] * grid["cell_m"] >= north - south
    cells = index["oroca"]
    assert len(cells) == 48
    for cell in cells:
        x0, y0, x1, y1 = cell["bounds"]
        assert x0 < x1 and y0 < y1 and cell["ft"] % 100 == 0


def test_navigation_export_follows_the_generator_airspace():
    projection = Map((0, 0, 20000, 10000), 250000)
    groups = [
        {"airport": {"name": "Alpha", "ident": "AA"}, "navaids": []},
        {"airport": {"name": "Bravo", "ident": "BB"}, "navaids": []},
    ]
    fix = {
        "name": "FIXXA",
        "ident": "FIXXA",
        "x": 5000.0,
        "z": 5000.0,
        "intersection": True,
        "makeups": [
            {"ident": "AA", "radial": 45, "nm": 3.8142},
            {"ident": "BB", "radial": 270, "nm": 8.1},
        ],
    }
    turn = {
        "from": "Alpha",
        "from_route": "V1",
        "at": "FIXXA",
        "to_route": "V2",
        "to": "Bravo",
        "available_below_18000": False,
    }
    airspace = {
        "routes": [
            {
                "id": "V1",
                "route_title": "One",
                "family": "VOR",
                "from_ident": "AA",
                "to_ident": "FIXXA",
                "mea_ft": 9000,
                "moca_ft": 8000,
                # The first leg references an intersection defined on a later leg.
                "fixes": [],
                "turns": [
                    turn,
                    turn
                    | {"to_route": "V1", "available_below_18000": True, "mta_ft": None},
                ],
                "mca_evaluations": [{"mca_ft": None}, {"mca_ft": 9900}],
            },
            {
                "id": "V1",
                "route_title": "One",
                "family": "VOR",
                "from_ident": "FIXXA",
                "to_ident": "BB",
                "mea_ft": 9500,
                "moca_ft": 8000,
                "fixes": [fix],
                "turns": [],
            },
        ],
        "oroca": [{"bounds_m": [0, 0, 10000, 10000], "ft": 12300}],
        "obstacle_grid": {"cols": 1, "rows": 1, "data": "AA=="},
    }
    result = map_features.navigation(airspace, groups, projection)
    assert result["airways"] == [
        {
            "id": "V1",
            "title": "One",
            "family": "VOR",
            "fixes": ["AA", "FIXXA", "BB"],
            "legs": [
                {"mea_ft": 9000, "moca_ft": 8000},
                {"mea_ft": 9500, "moca_ft": 8000},
            ],
        }
    ]
    assert result["fixes"] == [
        {
            "name": "FIXXA",
            "ident": "FIXXA",
            "x": 0.25,
            "y": 0.5,
            "radials": [
                {"ident": "AA", "radial": 45, "nm": 3.8},
                {"ident": "BB", "radial": 270, "nm": 8.1},
            ],
        }
    ]
    assert result["unavailable_turns"] == [
        {"at": "FIXXA", "from": "AA", "via": "V1", "to": "BB", "onto": "V2"}
    ]
    assert result["crossing_limits"] == [
        {
            "at": "FIXXA",
            "from": "AA",
            "via": "V1",
            "to": "BB",
            "onto": "V1",
            "mca_ft": 9900,
            "mta_ft": None,
        }
    ]
    assert result["oroca"] == [{"bounds": [0.0, 0.0, 0.5, 1.0], "ft": 12300}]
    assert result["obstacle_grid"] == airspace["obstacle_grid"]
    airspace["routes"][1]["from_ident"] = "BB"
    with pytest.raises(ValueError, match="not contiguous"):
        map_features.navigation(airspace, groups, projection)
