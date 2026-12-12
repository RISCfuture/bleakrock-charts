"""Run the published-map browser check against a small fixture site.

The fixture uses the committed feature index with synthetic chart PDFs, so pull
requests exercise the map frontend without downloading a released edition.
Set BLEAKROCK_MAP_UI=require to fail, rather than skip, when no browser starts.
"""

import functools
import hashlib
import io
import json
import os
import threading
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from unittest.mock import patch

import pymupdf
import pytest
from PIL import Image

from tools import atlas_routes, build_site, map_assets

playwright = pytest.importorskip("playwright.sync_api")
check_map_ui = pytest.importorskip("tools.check_map_ui")

CHANNEL = os.environ.get("BLEAKROCK_MAP_UI_CHANNEL", "chrome")


def fixture_charts(directory, index):
    frame = pymupdf.Rect(index["frame"])
    terrain = Image.new("RGB", (64, 64), "lightsteelblue")
    png = io.BytesIO()
    terrain.save(png, "PNG")
    for layer, name in map_assets.LAYERS.items():
        with pymupdf.open() as sheet:
            page = sheet.new_page(width=frame.x1 + 20, height=frame.y1 + 20)
            page.insert_image(frame, stream=png.getvalue(), keep_proportion=False)
            page.insert_text((frame.x0 + 20, frame.y0 + 40), layer.upper())
            sheet.save(directory / name)
    pages = max(
        plate["page"]
        for group in index["groups"]
        if group["airport"]
        for plate in group["airport"]["plates"]
    )
    with pymupdf.open() as book:
        for number in range(1, pages + 1):
            book.new_page(width=396, height=612).insert_text(
                (20, 40), f"Fixture page {number}"
            )
        book.set_toc(
            [[1, "Airport index", 1]]
            + [
                [2, p["index"] + " " + p["title"], p["page"]]
                for g in index["groups"]
                if g["airport"]
                for p in g["airport"]["plates"]
            ]
        )
        book.save(directory / map_assets.TERMINAL)
    return {
        name: hashlib.sha256((directory / name).read_bytes()).hexdigest()
        for name in index["pdfs"]
    }


class QuietHandler(SimpleHTTPRequestHandler):
    def log_message(self, *args):
        pass


@pytest.fixture(scope="module")
def fixture_site(tmp_path_factory):
    root = tmp_path_factory.mktemp("map-ui")
    charts = root / "charts"
    charts.mkdir()
    index = build_site.read_index()
    features = root / "features.json"
    features.write_text(
        json.dumps(index | {"pdfs": fixture_charts(charts, index)}), encoding="utf-8"
    )
    site = root / "site" / "bleakrock-charts"
    # Four zoom levels keep every label hit box several pixels wide.
    with (
        patch.object(map_assets, "MAX_ZOOM", 4),
        patch.object(map_assets, "PLATE_WIDTH", 396),
    ):
        map_assets.build(charts, site, features)
    routes = build_site.write_frontend(site, "example/bleakrock-charts", index)
    atlas_routes.publish_media(charts, site, index, routes)
    for route in routes:
        with Image.open(site / route.image) as card:
            assert card.size == (1200, 630)
        if route.page:
            pdf = site / (route.path + ".pdf")
            assert pdf.read_bytes() == (site / f"plates/{route.page}.pdf").read_bytes()
    for path, name in {**map_assets.LAYERS, "terminal": map_assets.TERMINAL}.items():
        assert (site / (path + ".pdf")).read_bytes() == (charts / name).read_bytes()

    server = ThreadingHTTPServer(
        ("127.0.0.1", 0), functools.partial(QuietHandler, directory=str(site.parent))
    )
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_address[1]}/bleakrock-charts/"
    finally:
        server.shutdown()
        server.server_close()


def browser_available():
    try:
        with playwright.sync_playwright() as p:
            p.chromium.launch(channel=CHANNEL).close()
    except playwright.Error as error:
        return str(error).splitlines()[0]
    return None


def test_airport_navaid_and_plate_clicks(fixture_site):
    problem = browser_available()
    if problem:
        if os.environ.get("BLEAKROCK_MAP_UI") == "require":
            pytest.fail(f"Chrome channel {CHANNEL!r} did not start: {problem}")
        pytest.skip(f"Chrome channel {CHANNEL!r} unavailable: {problem}")
    check_map_ui.check(fixture_site, CHANNEL)
