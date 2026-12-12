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

    def end_headers(self):
        if self.command == "GET":
            self.send_header("Cache-Control", "max-age=600")
        super().end_headers()


@pytest.fixture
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
        yield f"http://127.0.0.1:{server.server_address[1]}/bleakrock-charts/", site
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


@pytest.fixture(scope="module", autouse=True)
def require_browser():
    problem = browser_available()
    if problem:
        if os.environ.get("BLEAKROCK_MAP_UI") == "require":
            pytest.fail(f"Chrome channel {CHANNEL!r} did not start: {problem}")
        pytest.skip(f"Chrome channel {CHANNEL!r} unavailable: {problem}")


def test_airport_navaid_and_plate_clicks(fixture_site):
    url, _ = fixture_site
    check_map_ui.check(url, CHANNEL)


def test_table_fetch_failures_and_switching_aircraft(fixture_site):
    """A delayed table cannot replace another configuration or disable navigation."""
    url, site = fixture_site
    root = site / "performance"
    catalog = json.loads((root / "catalog.json").read_text())
    steed = catalog["aircraft"][0]
    stock = steed["tables"]["A-13A-0-0-0"]
    fine = steed["tables"]["B-13A-0-0-0"]
    second = dict(
        steed,
        id="sample",
        name="Example",
        options=[{"id": "option", "label": "Example switch", "default": False}],
        tables={"0": fine, "1": stock},
        defaults={"weight": 640, "altitude": 5000, "power": "economy"},
    )
    catalog["aircraft"].append(second)
    with playwright.sync_playwright() as p:
        browser = p.chromium.launch(channel=CHANNEL)
        page = browser.new_page()
        expect = playwright.expect
        page.route(
            "**/performance/catalog.json*", lambda req: req.fulfill(json=catalog)
        )
        page.route(f"**/{stock}.json", lambda req: req.fulfill(status=503), times=1)
        page.goto(url + "airport/bc/?route=MTN+V11+OKN&fpl=flight")
        expect(page.locator("#retry-flight")).to_be_visible()
        expect(page.locator("#navlog-total")).to_have_text("32.9 NM")
        expect(page.locator("#fpl-navlog [data-total=fuel]")).to_have_text("—")
        page.locator("#retry-flight").click()
        expect(page.locator("#cruise-kt")).to_have_text("97 kt")
        pending = []
        page.route(f"**/{fine}.json", lambda req: pending.append(req), times=1)
        with page.expect_request(f"**/{fine}.json"):
            page.locator("#flight-aircraft").select_option("sample")
        expect(page.locator("#flight-message")).to_contain_text("Loading")
        page.locator("#flight-aircraft").select_option(steed["id"])
        expect(page.locator("#cruise-kt")).to_have_text("97 kt")
        with page.expect_response(f"**/{fine}.json"):
            pending.pop().fulfill(status=500)
        page.wait_for_load_state("networkidle")
        expect(page.locator("#flight-message")).to_be_empty()
        page.locator("#flight-aircraft").select_option("sample")
        expect(page.get_by_role("radio", name="Economy")).to_be_checked()
        expect(page.locator("#cruise-card")).to_be_visible()
        page.locator("#configure").click()
        page.get_by_label("Example switch").check()
        page.get_by_role("button", name="Apply").click()
        expect(page.locator("#cruise-kt")).to_have_text("85 kt")
        page.route("**/performance/catalog.json*", lambda req: req.fulfill(status=503))
        page.reload()
        expect(page.locator("#flight-message")).to_contain_text("unavailable")
        page.locator("#tab-navlog").click()
        expect(page.locator("#navlog-total")).to_have_text("32.9 NM")
        expect(page.locator("#copy-plan")).to_be_enabled()
        browser.close()


@pytest.mark.parametrize("new_edition", [False, True])
def test_warm_cache_and_open_tab_after_deploy(fixture_site, new_edition):
    url, site = fixture_site
    manifest = site / "map-assets.json"
    # SimpleHTTPRequestHandler compares Last-Modified to whole seconds.
    os.utime(manifest, (1, 1))
    (previous,) = (site / "map-tiles").iterdir()
    with playwright.sync_playwright() as p:
        browser = p.chromium.launch(channel=CHANNEL)
        context = browser.new_context()
        tab = context.new_page()
        tab.goto(url + "vfr/?route=APT:MTN+VPTCR")
        playwright.expect(
            tab.locator(f'.leaflet-tile-loaded[src*="/{previous.name}/vfr/"]').first
        ).to_be_visible()
        # The first rendered tile can precede other reads of the same directory.
        # Windows cannot rename it while the fixture server still holds a tile open.
        tab.wait_for_load_state("networkidle")

        # Simulate a second deployment at the same origin.
        previous.rename(previous.with_name("replacement"))
        data = json.loads(manifest.read_text().replace(previous.name, "replacement"))
        if new_edition:
            data["edition"] = "v99.0.0"
        manifest.write_text(json.dumps(data), encoding="utf-8")

        # The first tab still has the old template. A new layer needs uncached tiles.
        tab.get_by_role("button", name="IFR enroute").click()
        playwright.expect(tab).to_have_url(url + "ifr/?route=APT:MTN+VPTCR")
        if new_edition:
            playwright.expect(tab.locator("#notice a")).to_have_text("Reload")
            playwright.expect(tab.locator("#notice")).to_contain_text("updated chart")
            playwright.expect(tab.locator('img[src*="/replacement/"]')).to_have_count(0)
            browser.close()
            return

        playwright.expect(
            tab.locator('.leaflet-tile-loaded[src*="/replacement/ifr/"]').first
        ).to_be_visible()
        playwright.expect(tab.locator("#notice")).to_be_hidden()
        warm = context.new_page()
        warm.goto(url + "vp/vptcr/")
        playwright.expect(
            warm.locator('.leaflet-tile-loaded[src*="/replacement/vfr/"]').first
        ).to_be_visible()
        browser.close()
