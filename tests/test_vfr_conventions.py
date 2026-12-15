"""FAA sectional conventions: obstructions, MEFs, Class E/G, NAVAID boxes, legend."""

import datetime as dt
import math
from io import BytesIO

import numpy as np
import pymupdf
import pytest
from PIL import Image
from reportlab.pdfgen.canvas import Canvas
from shapely.geometry import Point, box

from bleakrock_charts.cartography import aviation_symbols as av
from bleakrock_charts.cartography import sheets
from bleakrock_charts.cartography.drawing import Labels
from bleakrock_charts.cartography.margins import (
    chart_edition,
    legend_airports,
    legend_radio_site,
    margin,
)
from bleakrock_charts.cartography.names import settlement_sites
from bleakrock_charts.cartography.terrain import (
    maximum_elevation_figures,
    mef_value,
    obstruction_mef,
    peaks,
    round_up_hundred,
    terrain_mef,
)
from bleakrock_charts.cartography.topographic_labels import (
    CONTOUR_INK,
    coastal_relief_name,
    contour_value_ink,
    contrast,
    mef_parts,
)
from bleakrock_charts.edition import ChartEdition, printed_editions
from bleakrock_charts.frequencies import dme_channel

NM = 1852.0


def pdf(draw, size=(400, 400)):
    out = BytesIO()
    c = Canvas(out, pagesize=size)
    draw(c)
    c.showPage()
    c.save()
    return pymupdf.open(stream=out.getvalue(), filetype="pdf")[0]


def hex_rgb(color):
    return tuple(round(int(color[i : i + 2], 16) / 255, 3) for i in (1, 3, 5))


def rgb(values):
    return tuple(round(v, 3) for v in values) if values else None


def test_settlements_follow_game_property_and_include_penance():
    sites = [
        {"id": "AIRPORT_ISOLATED_0", "name": "Three Corners", "property": "Settlement"},
        {"id": "AIRPORT_ISOLATED_20", "name": "Penance", "property": "Dock"},
        {"name": "Other dock", "property": "Dock"},
        {"name": "Mission marker", "property": "Settlement", "chart_role": "mission"},
    ]
    data = {"airports": [dict(site, kind="Isolated") for site in sites]}
    assert [s["name"] for s in settlement_sites(data)] == ["Three Corners", "Penance"]


# --- Obstructions -----------------------------------------------------------


def test_obstruction_symbol_is_an_inverted_v_with_a_base_dot():
    page = pdf(lambda c: av.obstruction_symbol(c, 100, 100))
    drawings = page.get_drawings()
    strokes = [d for d in drawings if d["type"] == "s"]
    fills = [d for d in drawings if d["type"] == "f"]
    assert len(strokes) == 1 and len(fills) == 1
    # PDF y runs down in PyMuPDF: the apex is above the base (smaller y).
    points = [p for item in strokes[0]["items"] for p in item[1:3]]
    apex = min(points, key=lambda p: p.y)
    feet = sorted({(round(p.x, 2), round(p.y, 2)) for p in points if p != apex})
    assert apex.x == pytest.approx(100) and apex.y == pytest.approx(300 - 6.0)
    assert feet == [(97.9, 300.0), (102.1, 300.0)]  # no bar between the feet
    dot = fills[0]["rect"]
    assert dot.width == pytest.approx(2 * av.OBSTRUCTION_DOT, abs=0.05)
    assert (dot.x0 + dot.x1) / 2 == pytest.approx(100)
    assert (dot.y0 + dot.y1) / 2 == pytest.approx(300)
    assert rgb(strokes[0]["color"]) == hex_rgb(av.OBSTRUCTION_INK)


def test_obstruction_type_follows_appendix_9():
    rows = av.obstruction_rows({"top_elevation_m": 436.4, "height_above_base_m": 70.6})
    (msl, msl_size, _, msl_font), (agl, agl_size, _, agl_font) = rows
    assert (msl, msl_size, msl_font) == ("1432", 6.5, "Helvetica-Oblique")
    assert (agl, agl_size, agl_font) == ("(232)", 7.0, "Helvetica")


def test_obstruction_inside_an_airport_symbol_is_displaced_clear_of_it():
    footprints = [(200, 200, 6.4)]
    x, y, moved = av.displaced_position(201, 201, footprints)
    assert moved == footprints[0]
    assert math.hypot(x - 200, y - 200) >= 6.4 + 3
    # It moves away along its own bearing from the field.
    assert x > 200 and y > 200
    # A clear obstruction stays at its true position.
    assert av.displaced_position(250, 250, footprints) == (250, 250, None)


def test_obstruction_is_drawn_after_the_airports(monkeypatch, tmp_path):
    calls = []
    real_facilities = sheets.draw_vfr_facilities

    def facilities(*args):
        calls.append("airports")
        return real_facilities(*args)

    def obstructions(c, mp, towers, labels):
        calls.append("obstructions")
        # The obstruction sees the airport footprints it must avoid.
        assert labels.facilities
        return []

    monkeypatch.setattr(sheets, "draw_vfr_facilities", facilities)
    monkeypatch.setattr(sheets, "draw_obstructions", obstructions)
    monkeypatch.setattr(
        "bleakrock_charts.cartography.margins.margin", lambda *a, **k: None
    )
    n, s = 160, 64.0
    elev = np.full((n, n), 50.0, dtype=np.float32)
    origin = -n * s / 2
    terrain = dict(
        x0=origin,
        z0=origin,
        spacing=s,
        basemap_bounds=[origin, origin, -origin, -origin],
    )
    site = {
        "name": "Beggs",
        "ident": "BS",
        "id": "A",
        "kind": "Major",
        "x": 0.0,
        "z": 0.0,
        "elevation_m": 15,
        "runways": [{"heading": 40, "length_m": 900, "surface": "Paved"}],
    }
    data = {
        "build": "1",
        "airports": [site],
        "terrain": terrain,
        "towers": [],
        "landmarks": [],
    }
    empty = box(0, 0, 0, 0).difference(box(0, 0, 1, 1))
    design = ([], [], empty, empty)
    sheets.render_chart(
        "vfr",
        data,
        elev,
        Image.new("RGB", (8, 8), (230, 230, 190)),
        tmp_path / "vfr.pdf",
        design,
        False,
        36,
    )
    assert calls == ["airports", "obstructions"]


# --- Maximum elevation figures ----------------------------------------------


def test_mef_rounding_follows_iac2_and_cug_examples():
    assert obstruction_mef(2424) == 2600  # IAC 2 §3.9.8.7.2.1
    assert terrain_mef(2424) == 2800  # IAC 2 §3.9.8.7.2.2
    assert obstruction_mef(2649) == 2800  # CUG p. 12
    assert terrain_mef(13161) == 13500  # CUG p. 13
    assert round_up_hundred(2500) == 2500
    assert round_up_hundred(2500.4) == 2600


def test_obstruction_governs_only_more_than_200_ft_above_terrain():
    assert mef_value(2000, [2150]) == terrain_mef(2000) == 2300
    assert mef_value(2000, [2350]) == obstruction_mef(2350) == 2500
    assert mef_value(None, []) is None  # open water, no obstruction
    assert mef_value(-3, [400]) == 500  # obstruction offshore
    assert mef_parts(13500) == ("13", "5") and mef_parts(800) == ("0", "8")


def test_mef_per_quadrangle_uses_native_maxima_and_skips_unmeasured_land():
    s = 100.0
    elev = np.zeros((41, 41), dtype=np.float32)
    elev[10, 10] = 2000 * 0.3048
    elev[30:, 30:] = np.nan  # an unmeasured corner
    maxima = elev.copy()
    maxima[10, 10] = 2050 * 0.3048
    terrain = {"x0": 0, "z0": 0, "spacing": s, "basemap_bounds": [0, 0, 4000, 4000]}
    cells = [(0, 0, 2000, 2000), (2000, 2000, 4000, 4000), (2000, 0, 4000, 2000)]
    land = Image.new("RGB", (40, 40), (230, 230, 190))
    sea = Image.new("RGB", (40, 40), (120, 170, 230))
    found = maximum_elevation_figures(
        elev, terrain, cells, [(2500, 500, 900.0)], maxima, land
    )
    assert found[0]["mef_ft"] == terrain_mef(2050)
    assert found[1]["reliable"] is False and found[1]["mef_ft"] is None
    assert found[2]["mef_ft"] == obstruction_mef(900)  # sea-level terrain
    over_sea = maximum_elevation_figures(elev, terrain, cells[1:2], (), None, sea)
    assert over_sea[0]["reliable"] is True


def test_quadrangles_are_the_lettered_10_nm_grid_cells():
    bounds = (-12 * NM, -3 * NM, 15 * NM, 9 * NM)
    cells = sheets.chart_quadrangles(bounds)
    xs = sorted({c[0] for c in cells} | {c[2] for c in cells})
    assert xs == pytest.approx([-12 * NM, -10 * NM, 0, 10 * NM, 15 * NM])
    assert sum((c[2] - c[0]) * (c[3] - c[1]) for c in cells) == pytest.approx(
        27 * 12 * NM * NM
    )


def test_spot_height_uses_the_native_summit_value():
    s = 16.0
    yy, xx = np.mgrid[0:200, 0:200]
    elev = (6000 - np.hypot(xx - 100, yy - 100) * 20).astype(np.float32)
    maxima = elev + 0.6  # a native sample between lattice points
    terrain = {"x0": 0, "z0": 0, "spacing": s}
    bounds = (0, 0, 199 * s, 199 * s)
    (_, _, sampled), *_ = peaks(elev, terrain, bounds)
    (_, _, native), *_ = peaks(elev, terrain, bounds, maxima)
    assert native == round(6000.6 / 0.3048) and sampled == round(6000 / 0.3048)


# --- Class E and Class G ----------------------------------------------------


def test_class_g_runs_are_the_700_ft_edge_outside_the_1200_ft_area():
    low = Point(0, 0).buffer(6 * NM)
    high = box(-20 * NM, 0, 20 * NM, 20 * NM)  # covers the northern half
    runs = av.class_g_runs(low, high, 2 * NM)
    assert len(runs) == 1
    assert runs[0].length == pytest.approx(math.pi * 6 * NM, rel=0.02)
    assert all(z <= 1 for _, z in runs[0].coords)
    assert av.class_g_runs(low, Point(0, 0).buffer(9 * NM), 2 * NM) == []
    (options,) = av.class_g_anchors(runs[0], low, 20 * NM)
    for x, z, nx, nz in options:
        assert not low.contains(Point(x + nx * 50, z + nz * 50))


def test_class_g_note_is_placed_outside_the_700_ft_area():
    mp = sheets.Map((-20 * NM, -20 * NM, 20 * NM, 20 * NM), 250000)
    low = Point(0, 0).buffer(6 * NM)
    labels = Labels(mp.frame, sectional=True)
    page = pdf(
        lambda c: av.draw_class_g_notes(c, mp, low, box(0, 0, 0, 0), labels),
        size=(mp.right + 20, mp.top + 20),
    )
    assert "CLASS G" in page.get_text()
    cx, cy = mp.point(0, 0)
    radius = 6 * NM * mp.scale
    for x0, y0, x1, y1 in labels.used:
        nearest = (min(max(cx, x0), x1), min(max(cy, y0), y1))
        assert math.dist(nearest, (cx, cy)) > radius


def test_vignette_is_three_sixteenths_of_an_inch():
    assert av.VIGNETTE_WIDTH == pytest.approx(13.5)
    assert av.SURFACE_WIDTH == pytest.approx(1.44)
    assert av.vignette_alpha(0) == av.VIGNETTE_ALPHA
    assert av.vignette_alpha(av.VIGNETTE_STEPS) == 0
    page = pdf(lambda c: av.vignette_strip(c, 10, 10, 20, av.FLOOR_700_TINT))
    rects = [d["rect"] for d in page.get_drawings()]
    top, bottom = min(r.y0 for r in rects), max(r.y1 for r in rects)
    assert bottom - top == pytest.approx(13.5, abs=0.01)


def test_floor_band_spans_the_vignette_width():
    mp = sheets.Map((0, 0, 40 * NM, 40 * NM), 250000)
    shape = box(10 * NM, 10 * NM, 30 * NM, 30 * NM)
    page = pdf(
        lambda c: sheets.floor_band(c, mp, shape, av.FLOOR_700_TINT),
        size=(mp.right + 20, mp.top + 20),
    )
    rings = page.get_drawings()
    assert len(rings) == av.VIGNETTE_STEPS
    left = mp.point(10 * NM, 0)[0]
    inner = max(
        p.x
        for d in rings
        for item in d["items"]
        for p in item[1:3]
        if hasattr(p, "x") and p.x < mp.point(20 * NM, 0)[0]
    )
    assert inner - left == pytest.approx(av.VIGNETTE_WIDTH, abs=0.05)


# --- Airport and NAVAID data ------------------------------------------------


def test_automatic_night_lighting_is_l_not_star_l():
    assert av.lighting_code({"runway_lighting": True}) == "L"
    assert av.lighting_code({"runway_lighting": False}) == "–"
    limited = {"runway_lighting": True, "lighting_limitations": True}
    assert av.lighting_code(limited) == "*L"


@pytest.mark.parametrize(
    "mhz, channel",
    [
        (108.00, "17"),
        (108.05, "17Y"),
        (112.20, "59"),
        (112.25, "59Y"),
        (112.30, "70"),
        (112.75, "74Y"),
        (113.00, "77"),  # CUG p. 33 example: 113.0 Ch 77
        (114.50, "92"),
        (116.20, "109"),
        (117.95, "126Y"),
    ],
)
def test_vor_dme_channel_pairing(mhz, channel):
    assert dme_channel(mhz) == channel


@pytest.mark.parametrize("bad", [107.95, 118.0, 114.52])
def test_channel_pairing_rejects_frequencies_off_the_vor_band(bad):
    with pytest.raises(ValueError):
        dme_channel(bad)


def test_vor_dme_box_reads_name_frequency_channel_ident():
    assert av.sectional_vor_type("VOR/DME") == "VOR-DME"
    assert av.channel_text(114.5) == "Ch 92"
    assert av.channel_text(112.75) == "Ch 74(Y)"
    site = {
        "name": "Morton",
        "ident": "MTN",
        "vor": 114.5,
        "ndb": 421,
        "charted_vor_kind": "VOR/DME",
        "dme_available": True,
    }
    label = av._NavLabel(0, 0, site)
    assert label.type_title == "VOR-DME"
    assert [f[0] for f in label.fragments] == ["421", "114.5", "Ch 92", "MTN"]
    assert [f[3] for f in label.fragments] == [True, True, False, False]
    # The name's capitals clear the title's baseline.
    assert av.NAV_NAME_DROP - 6.5 * 0.72 - av.NAV_TITLE_DROP >= 2.5


# --- Legend -----------------------------------------------------------------


def field(name, paved, fuel, **extra):
    return {
        "name": name,
        "ident": name[:2].upper(),
        "kind": "Major" if extra.get("vor") else "Minor",
        "x": 0.0,
        "z": 0.0,
        "elevation_m": 100,
        "fuel_stock": fuel,
        "vor": None,
        "ndb": None,
        "runways": [
            {
                "heading": 40,
                "length_m": 900 if paved else 500,
                "surface": "Paved" if paved else "Gravel",
            }
        ],
        **extra,
    }


AIRPORTS = [
    field("Morton", True, True, vor=114.5, ndb=421, dme_available=True),
    field("Oakden", True, False, vor=112.75, ndb=300, dme_available=True),
    field("Beggs", True, False, vor=114.7, ndb=232, dme_available=True),
    field("Cole", True, False),
    field("Boyce", False, True),
    field("Jones", False, False),
]


def test_legend_samples_every_airport_class_and_a_typical_radio_field():
    found = {d: s["name"] for d, s in legend_airports(AIRPORTS)}
    assert found == {
        "Hard-surface runway with fuel": "Morton",
        "Hard-surface runway, no fuel": "Cole",
        "Soft field with fuel": "Boyce",
        "Soft field": "Jones",
    }
    assert legend_radio_site(AIRPORTS)["fuel_stock"] is False


def render_margin(data, kind="vfr"):
    mp = sheets.Map((0, 0, 50 * NM, 110 * NM), 250000)
    return pdf(
        lambda c: margin(c, mp, data, kind, True, [], 250000, None),
        size=(mp.right + 20, mp.top + 40),
    )


def test_legend_class_e_samples_use_the_map_constants():
    page = render_margin({"airports": AIRPORTS, "build": "27120041"})
    drawings = page.get_drawings()
    fills = {rgb(d.get("fill")) for d in drawings}
    assert hex_rgb(av.FLOOR_700_TINT) in fills
    assert hex_rgb(av.FLOOR_1200_TINT) in fills
    dashed = [d for d in drawings if d.get("dashes") and d["dashes"] != "[] 0"]
    surface = [d for d in dashed if rgb(d["color"]) == hex_rgb(av.SURFACE_LINE)]
    assert surface and surface[0]["width"] == pytest.approx(av.SURFACE_WIDTH)
    assert "5.2 3.2" in surface[0]["dashes"]
    text = page.get_text()
    assert "CLASS G" in text and "Maximum elevation figure" in text
    assert "Class E areas and Victor airways are fictional." in " ".join(text.split())
    assert "1:250,000 sheet" in text and "1:500,000" in text
    assert "*L" not in text


@pytest.mark.parametrize("kind", ["vfr", "ifr"])
def test_margin_title_block_prints_the_edition_line(kind):
    edition = ChartEdition.create("v1.4.0", dt.date(2026, 12, 15), "27120041")
    page = render_margin(
        {"airports": AIRPORTS, "build": "27120041", "edition": edition}, kind
    )
    text = page.get_text()
    assert "REV 1.4.0  EFF 15 DEC 26  BUILD 27120041" in text
    assert printed_editions(text) == [edition]
    assert "© 2026 Tim Morgan" in text
    updates = "https://riscfuture.github.io/bleakrock-charts/"
    assert updates in text
    links = {link["uri"]: link["from"] for link in page.get_links()}
    assert set(links) == {"https://tim.codes/", updates}
    (name,) = page.search_for("Tim Morgan")
    assert links["https://tim.codes/"].x0 == pytest.approx(name.x0, abs=0.1)
    assert links["https://tim.codes/"].x1 == pytest.approx(name.x1, abs=0.1)


def test_margin_without_an_edition_prints_a_preview_of_the_build():
    data = {"airports": AIRPORTS, "build": "27120041"}
    assert chart_edition(data) == ChartEdition.create(None, None, "27120041")
    assert "PREVIEW  NOT FOR RELEASE  BUILD 27120041" in render_margin(data).get_text()


# --- Topographic lettering --------------------------------------------------


def test_contour_values_stay_legible_on_dark_tints():
    assert contour_value_ink("#deeac4") == CONTOUR_INK
    for mask in ("#b68f40", "#8a6a2c", "#6b5120"):
        assert contrast(contour_value_ink(mask), mask) >= 4.5


def test_islands_points_and_capes_are_coastal_italic_names():
    assert coastal_relief_name({"name": "Hammerhead Island", "kind": "island"})
    assert coastal_relief_name({"name": "Cape of Skingle", "kind": "terrain"})
    assert coastal_relief_name({"name": "Pining Point", "kind": "terrain"})
    assert not coastal_relief_name({"name": "Mount Lewis", "kind": "terrain"})
