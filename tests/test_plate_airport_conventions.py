"""Jeppesen conventions on the airport chart (10-9/10-9A), plate heading and index."""

import math

import pymupdf
import pytest
from reportlab.pdfgen.canvas import Canvas
from shapely.geometry import Point
from test_plates import (
    AIRPORT,
    Terrain,
    airport,
    approach,
    graphic_departure,
    ground,
    text_departure,
)

from bleakrock_charts.data.catalog import airport_remarks
from bleakrock_charts.edition import ChartEdition
from bleakrock_charts.terminal.plates import diagram
from bleakrock_charts.terminal.plates.airport_page import (
    _runway_table,
    airport_pages,
    draw_airport_page,
    papi_text,
)
from bleakrock_charts.terminal.plates.book import build_book
from bleakrock_charts.terminal.plates.map import NM, Plan
from bleakrock_charts.terminal.plates.type import (
    MARGIN,
    H,
    L,
    R,
    W,
    ceiling_vis,
    grid_position,
    vis_text,
)

EDITION = ChartEdition.create("v1.4.0", "2026-12-15", "27120041")


def _course(a, b):
    return math.degrees(math.atan2(b[0] - a[0], b[1] - a[1])) % 360


def crossing_field():
    """Two runways whose 26 and 33 thresholds lie close together, as at Oakden,
    with approach lights on 08 and a mast beside the aircraft spawn."""
    a1, a2 = (-700.0, -50.0), (500.0, 120.0)
    b2 = (430.0, 40.0)
    b1 = (b2[0] - 500, b2[1] + 866)

    def end(ident, here, there, elev):
        return {
            "ident": ident,
            "x": here[0],
            "z": here[1],
            "der_x": there[0],
            "der_z": there[1],
            "course": _course(here, there),
            "elevation_ft": elev,
            "tdze_ft": elev,
        }

    e08, e26 = end("08", a1, a2, 4990), end("26", a2, a1, 4994)
    e15, e33 = end("15", b1, b2, 4980), end("33", b2, b1, 4994)
    rad = math.radians(e08["course"])
    u, p = (math.sin(rad), math.cos(rad)), (math.cos(rad), -math.sin(rad))
    e08["approach_light_fixtures"] = [
        {
            "x": a1[0] + u[0] * -30 * k + p[0] * side,
            "z": a1[1] + u[1] * -30 * k + p[1] * side,
            "along_m": -30.0 * k,
            "cross_m": side,
        }
        for k in range(1, 11)
        for side in ((-15, -7.5, 0, 7.5, 15) if k == 5 else (0,))
    ]
    e26["papi"] = {
        "banks": [{"side": "L"}, {"side": "R"}],
        "nominal_angle_deg": 2.8,
        "nominal_tch_ft": 50,
    }

    def square(x, z, r):
        return [[x - r, z - r], [x + r, z - r], [x + r, z + r], [x - r, z + r]]

    return {
        "runways": [
            {
                "pair": "08/26",
                "length_m": 1212,
                "width_m": 30,
                "surface": "Paved",
                "edge_lights_stock": True,
                "ends": [e08, e26],
            },
            {
                "pair": "15/33",
                "length_m": 1000,
                "width_m": 25,
                "surface": "Gravel",
                "edge_lights_stock": False,
                "ends": [e15, e33],
            },
        ],
        "ends": [e08, e26, e15, e33],
        "structures": [
            {
                "name": "radio mast",
                "kind": "mast",
                "x": 300.0,
                "z": 260.0,
                "built_stock": True,
                "top_ft": 5126,
                "base_ft": 4990,
                "polygon": square(300, 260, 3),
            }
        ],
        "facilities": [],
        "surfaces": [],
        "parking": [{"name": "spawn", "kind": "aircraft spawn", "x": 290, "z": 245}],
        "weather_station_stock": True,
    }


def render_airport(path, a, g, apps=(), deps=(), edition=EDITION):
    c = Canvas(str(path), pagesize=(W, H))
    if edition is not None:
        c.chart_edition = edition
    for n, chunk in enumerate(airport_pages(a, g, list(apps), list(deps))):
        draw_airport_page(c, a, g, "10-9" + ("A" if n else ""), 2 + n, chunk)
        c.showPage()
    c.save()
    return pymupdf.open(path)


@pytest.fixture
def synthetic_book(tmp_path):
    data = {
        "airports": [airport()],
        "build": "27120041",
        "rivers": [],
        "edition": EDITION,
    }
    path = tmp_path / "book.pdf"
    build_book(
        path,
        data,
        {"airports": {AIRPORT: ground()}},
        Terrain(),
        {"procedures": [approach()]},
        {"procedures": [text_departure(), graphic_departure()], "runways": {}},
    )
    with pymupdf.open(path) as document:
        yield document


# --- shared lettering helpers ----------------------------------------------


@pytest.mark.parametrize(
    ("ceiling", "vis", "text"),
    [
        (800, 2.5, "800-2½"),
        (400, 1.75, "400-1¾"),
        (3200, 2, "3200-2"),
        (300, 0.75, "300-¾"),
        (None, 1, "1"),
    ],
)
def test_ceiling_vis_uses_jeppesen_notation(ceiling, vis, text):
    assert ceiling_vis(ceiling, vis) == text


def test_vis_text_fraction_glyphs():
    assert [vis_text(v) for v in (0.25, 0.5, 1.25, 3)] == ["¼", "½", "1¼", "3"]
    assert vis_text(1.375) == "1 3/8"  # no glyph in the face: spaced fraction


def test_grid_position_reads_like_latitude_then_longitude():
    assert grid_position(12345, -6789) == "S6.79 E12.35"
    assert grid_position(-500, 2000) == "N2.00 W0.50"


def test_papi_text_always_has_one_decimal():
    assert papi_text({"banks": [{"side": "L"}], "nominal_angle_deg": 3}) == (
        "PAPI-L (angle 3.0°)"
    )
    both = {"banks": [{"side": "L"}, {"side": "R"}], "nominal_angle_deg": 2.8}
    assert papi_text(both) == "PAPI (angle 2.8°)"


# --- airport chart ------------------------------------------------------------


def test_heading_carries_edition_position_and_airport_name(tmp_path):
    a = airport() | {"x": 12345.0, "z": -6789.0}
    with render_airport(tmp_path / "a.pdf", a, ground()) as doc:
        text = doc[0].get_text()
    assert "REV 1.4.0" in text and "Eff 15 Dec 26" in text
    assert EDITION.line() in text  # footer: the line tools/edition.py reads
    assert "Apt Elev" in text and "S6.79 E12.35" in text
    assert "TESTFIELD, BLEAKROCK" in text
    assert text.count("TESTFIELD\n") == 1  # airport name once, under the location
    assert "AIRPORT BRIEFING" not in text and "\nAIRPORT\n" not in text


def test_heading_without_edition_is_a_preview(tmp_path):
    with render_airport(tmp_path / "a.pdf", airport(), ground(), edition=None) as doc:
        text = doc[0].get_text()
    assert "PREVIEW" in text and "Not for release" in text


def test_plan_shows_hangar_without_player_or_spawn_metadata(tmp_path):
    field = ground()
    field["facilities"] = [
        {"kind": "Hangar", "enabled_stock": True, "points": [{"x": 120, "z": 85}]}
    ]
    field["parking"] = [{"kind": "aircraft spawn", "x": -200, "z": 65}]
    with render_airport(tmp_path / "plan.pdf", airport(), field) as doc:
        text = doc[0].get_text().lower()
        assert "hangar" in text
        assert "player" not in text and "spawn" not in text


@pytest.mark.parametrize("name", ["Beggs", "Jones", "Morton", "Oakden"])
def test_airport_plan_leaves_remarks_to_the_supplement(tmp_path, name):
    # FAA airport diagrams carry no remarks box; remarks stay on the map.
    with render_airport(
        tmp_path / "plan.pdf", airport() | {"name": name}, ground()
    ) as doc:
        text = doc[0].get_text()
        assert "AIRPORT REMARKS" not in text and "CAUTION" not in text
        for remark in airport_remarks(name):
            assert remark not in " ".join(text.split())


def test_alternate_minimums_use_ceiling_vis(tmp_path):
    app = approach() | {"title": "NDB-B"}
    app["minima"] = dict(
        app["minima"],
        alternate_standard=False,
        alternate_ceiling_ft=1000,
        alternate_visibility_sm=2.5,
    )
    with render_airport(tmp_path / "a.pdf", airport(), ground(), [app]) as doc:
        text = doc[0].get_text()
    assert "1000-2½" in text and "′ – " not in text


def test_runway_information_pairs_both_ends_in_one_row():
    table = _runway_table(crossing_field())
    assert table.headings[0] == "RWY" and "WIDTH" in table.headings
    assert table.rows[0] == (
        "08\n26",
        "RL  ALS\nRL  PAPI (angle 2.8°)  TCH 50′",
        "Paved",
        "98′",
    )
    assert table.rows[1] == ("15/33", "—", "Gravel", "82′")
    assert not any("×" in cell for row in table.rows for cell in row)


def test_threshold_elevations_have_leaders_to_their_own_threshold(
    tmp_path, monkeypatch
):
    placed = []
    original = diagram._pick_label

    def spy(c, text, anchor, layout, *args, **kwargs):
        ok = original(c, text, anchor, layout, *args, **kwargs)
        if text.startswith("Elev"):
            placed.append((ok, anchor, layout.labels[-1], layout.leaders[-1]))
        return ok

    monkeypatch.setattr(diagram, "_pick_label", spy)
    g = crossing_field()
    render_airport(tmp_path / "a.pdf", airport() | {"name": "Oakden"}, g).close()
    assert len(placed) == 4
    for ok, anchor, box, leader in placed:
        assert ok
        start, finish = leader.coords[0], leader.coords[-1]
        assert math.dist(start, anchor) < 1e-6
        assert box.distance(Point(finish)) < 0.1


def test_grid_scale_obstacle_and_badges(tmp_path):
    with render_airport(tmp_path / "a.pdf", airport(), crossing_field()) as doc:
        text = doc[0].get_text()
    assert "0 km" in text and "E 0 km" not in text and "N 0 km" not in text
    assert "Feet" in text and "Meters" in text and " m / " not in text
    assert "5126′" in text


@pytest.mark.parametrize(
    ("course", "angle"), [(0, 0), (180, 0), (90, 90), (270, 90), (130, 50), (45, -45)]
)
def test_runway_badges_turn_with_the_runway(course, angle):
    assert diagram.badge_angle(course) == pytest.approx(angle)


def test_scale_bars_use_round_graduations():
    for scale in (0.05, 0.12, 0.25, 0.6):
        for unit in (1.0, 0.3048):
            step, count = diagram.scale_bar_values(85, scale, unit)
            assert step in diagram.SCALE_STEPS and 2 <= count <= 6
            assert step * count * unit * scale <= 85
            assert step * unit * scale >= 17


def test_approach_lights_are_drawn_to_scale(tmp_path):
    c = Canvas(str(tmp_path / "a.pdf"))
    end = crossing_field()["ends"][0]
    scale = 0.25
    shape = diagram._approach_lights(c, lambda x, z: (x * scale, z * scale), end, scale)
    threshold = Point(end["x"] * scale, end["z"] * scale)
    # 300 m of lights at 0.25 pt/m is 75 pt (plus the 0.45 pt keep-clear).
    reach = max(threshold.distance(Point(p)) for p in shape.exterior.coords)
    assert reach == pytest.approx(75.45, abs=0.3)
    # The 30 m crossbar keeps its true 7.5 pt width.
    assert shape.minimum_rotated_rectangle.length > 2 * (75 + 7.5)


# --- index ------------------------------------------------------------------


def test_index_map_labels_are_nearer_their_own_airport(tmp_path):
    c = Canvas(str(tmp_path / "i.pdf"), pagesize=(W, H))
    sites = {
        "OAKDEN": (-8 * NM, 10 * NM),
        "MORTON": (-6.5 * NM, -12 * NM),
        "JONES": (-6.5 * NM, -11.3 * NM),
        "BEGGS": (2 * NM, -13 * NM),
    }
    plan = Plan(c, (L, 157, R - L, 228), list(sites.values()), Terrain())
    for p in sites.values():
        plan.symbol(p, "airport")
    spots = {n: Point(plan.page(p)) for n, p in sites.items()}
    assert spots["MORTON"].distance(spots["JONES"]) < 8
    for name, spot in spots.items():
        plan.label((spot.x, spot.y), [name, "XX"], size=6.8, owner=(spot.x, spot.y))
        bounds = plan.used[-1]
        mine = bounds.distance(spot)
        others = min(bounds.distance(s) for n, s in spots.items() if n != name)
        assert others >= mine + 3, name
    plan.finish()


def test_index_uses_embedded_plate_faces_and_full_edition_line(synthetic_book):
    page = synthetic_book[0]
    # ReportLab lists Helvetica as each page's initial font; no text uses it.
    used = {
        span["font"]
        for block in page.get_text("dict")["blocks"]
        for line in block.get("lines", [])
        for span in line["spans"]
    }
    assert used and all("BleakrockTerminal" in f for f in used), used
    embedded = {f[3] for f in page.get_fonts() if f[1] == "ttf"}
    # Span font names come back truncated; each starts an embedded subset.
    assert all(any(e.split("+")[-1].startswith(f) for e in embedded) for f in used)
    assert EDITION.line() in page.get_text()


def test_bookmarks_name_the_second_sheet_like_its_band(synthetic_book):
    titles = [t for _, t, _ in synthetic_book.get_toc()]
    assert "10-9 Airport diagram" in titles


def _ink_margin(page):
    """Smallest distance from any glyph's ink (cap height to descender) to the trim."""
    width, height = page.rect.width, page.rect.height
    least = math.inf
    for block in page.get_text("rawdict")["blocks"]:
        for line in block.get("lines", []):
            level = abs(line["dir"][1]) < 1e-3
            for span in line["spans"]:
                size = span["size"]
                for ch in span["chars"]:
                    if not ch["c"].strip():
                        continue
                    x0, y0, x1, y1 = ch["bbox"]
                    ox, oy = ch["origin"]
                    if level:
                        y0, y1 = oy - 0.72 * size, oy + 0.22 * size
                    least = min(least, x0, y0, width - x1, height - y1)
    return least


def test_index_and_airport_sheets_keep_a_quarter_inch_margin(synthetic_book, tmp_path):
    assert _ink_margin(synthetic_book[0]) >= MARGIN - 0.05
    with render_airport(tmp_path / "a.pdf", airport(), crossing_field()) as doc:
        for page in doc:
            assert _ink_margin(page) >= MARGIN - 0.05


def test_every_plate_credits_the_author_and_links_to_updates(synthetic_book):
    url = "https://riscfuture.github.io/bleakrock-charts/"
    assert synthetic_book.metadata["author"] == "Tim Morgan"
    for page in synthetic_book:
        assert "© 2026 Tim Morgan" in page.get_text()
        for text, target in (("Tim Morgan", "https://tim.codes/"), (url, url)):
            (label,) = page.search_for(text)
            (link,) = [item for item in page.get_links() if item.get("uri") == target]
            assert (link["from"] & label).width >= label.width - 0.1
            assert abs(link["from"].width - label.width) < 0.1


def test_every_page_heading_and_footer_keep_the_margin(synthetic_book):
    for page in synthetic_book:
        for block in page.get_text("dict")["blocks"]:
            for line in block.get("lines", []):
                for span in line["spans"]:
                    oy = span["origin"][1]
                    if oy < 40 or oy > H - 40:  # heading and footer bands
                        assert oy - 0.72 * span["size"] >= MARGIN - 0.05
                        assert H - (oy + 0.22 * span["size"]) >= MARGIN - 0.05
