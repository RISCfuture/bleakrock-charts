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
            page = book.new_page(width=396, height=612)
            page.insert_text((20, 40), f"Fixture page {number}")
            page.insert_text((36, 584), "Simulation only", fontsize=6)
            page.insert_text((36, 592), "Tim Morgan", fontsize=6)
            page.insert_link(
                {
                    "kind": pymupdf.LINK_URI,
                    "uri": "https://tim.codes/",
                    "from": pymupdf.Rect(36, 586, 69, 594),
                }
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


def test_appearance_follows_system_and_persists_without_changing_links(fixture_site):
    url, _ = fixture_site
    with playwright.sync_playwright() as p:
        browser = p.chromium.launch(channel=CHANNEL)
        page = browser.new_page(color_scheme="dark")
        page.goto(url + "airport/mtn/?chart=ifr")
        picker = page.locator(".masthead .appearance select")
        root = page.locator("html")
        expect = playwright.expect
        expect(picker).to_have_value("system")
        expect(root).to_have_attribute("data-theme", "dark")
        page.wait_for_selector('.leaflet-tile-loaded[src*="/ifr-dark/"]')
        # Let Leaflet finish bringing the airport card inside the viewport.
        page.wait_for_selector(".leaflet-popup.pinned")
        page.wait_for_selector(".leaflet-pan-anim", state="detached")
        pos = page.evaluate("[map.getCenter(), map.getZoom()]")
        page.emulate_media(color_scheme="light")
        page.wait_for_selector('.leaflet-tile-loaded[src*="/ifr/"]')
        picker.select_option("dark")
        page.wait_for_selector('.leaflet-tile-loaded[src*="/ifr-dark/"]')
        assert page.evaluate("[map.getCenter(), map.getZoom()]") == pos
        expect(page.locator(".leaflet-popup")).to_be_visible()
        expect(page).to_have_url(url + "airport/mtn/?chart=ifr")

        page.goto(url + "plate/23-1/")
        page.wait_for_selector('.leaflet-tile-loaded[src*="/vfr-dark/"]')
        page.wait_for_selector('#plate-image[src*="-dark.webp"]')
        plate_picker = page.locator("#plate-dialog .appearance select")
        expect(plate_picker).to_have_value("dark")
        paper = page.locator(".plate-paper")
        paper.evaluate("node => node.scrollTop = 120")
        plate_picker.select_option("light")
        page.wait_for_selector('#plate-image:not([src*="-dark.webp"])')
        assert paper.evaluate("node => node.scrollTop") == 120
        expect(page.locator("#plate-pdf")).to_have_attribute(
            "href", url + "plate/23-1.pdf"
        )
        expect(page).to_have_url(url + "plate/23-1/")
        page.emulate_media(color_scheme="dark")
        expect(root).to_have_attribute("data-theme", "light")
        page.reload()
        expect(plate_picker).to_have_value("light")
        plate_picker.select_option("system")
        page.wait_for_selector('#plate-image[src*="-dark.webp"]')
        expect(picker).to_have_value("system")
        browser.close()


def test_credit_links_follow_the_printed_plate_on_resize(fixture_site):
    url, _ = fixture_site
    with playwright.sync_playwright() as p:
        browser = p.chromium.launch(channel=CHANNEL)
        page = browser.new_page()
        page.goto(url + "plate/23-1/")
        preview = page.locator("#plate-image")
        credit = page.locator("#plate-links").get_by_role(
            "link", name="Tim Morgan", exact=True
        )
        for width in (1280, 375):
            page.set_viewport_size({"width": width, "height": 720})
            credit.scroll_into_view_if_needed()
            assert credit.get_attribute("href") == "https://tim.codes/"
            image, box = preview.bounding_box(), credit.bounding_box()
            assert (box["x"] - image["x"]) / image["width"] == pytest.approx(
                36 / 396, abs=0.001
            )
            assert (box["y"] - image["y"]) / image["height"] == pytest.approx(
                586 / 612, abs=0.001
            )
            credit.click(trial=True)
        browser.close()


def test_app_links_and_widget_after_navigation(fixture_site):
    url, _ = fixture_site
    with playwright.sync_playwright() as p:
        browser = p.chromium.launch(channel=CHANNEL)
        page = browser.new_page()
        page.goto(url + "airport/mtn/")
        page.locator("#airport-panel").wait_for()
        page.get_by_role("button", name="Close details").click()
        page.locator("[data-chart=ifr]").click()
        assert page.url == url + "ifr/"
        for rel, asset in [
            ("manifest", "manifest.json"),
            ("apple-touch-icon", "apple-touch-icon.png"),
        ]:
            target = page.locator(f'link[rel="{rel}"]').evaluate("el => el.href")
            assert target.startswith(url + asset + "?v=")
        manifest = page.context.new_cdp_session(page).send("Page.getAppManifest")
        assert not manifest["errors"]
        assert manifest["url"].startswith(url + "manifest.json?")
        app = json.loads(manifest["data"])
        page.wait_for_function(
            "async () => (await navigator.serviceWorker.getRegistration())?.active?.state === 'activated'",
            timeout=10000,
        )
        scope = page.evaluate("async () => (await navigator.serviceWorker.ready).scope")
        assert scope == url

        # Exercise the real worker and site data without installing an OS widget in CI.
        rendered = page.context.service_workers[0].evaluate(
            """async definition => {
              const widget = {definition: {...definition, msAcTemplate: definition.ms_ac_template}};
              let result, done;
              Object.defineProperty(self, "widgets", {value: {
                updateByTag: (tag, payload) => {result = {tag, ...JSON.parse(payload.data)};}
              }});
              const event = Object.assign(new Event("widgetinstall"), {
                widget, waitUntil: promise => {done = promise;}
              });
              self.dispatchEvent(event);
              await done;
              return result;
            }""",
            app["widgets"][0],
        )
        assert rendered["tag"] == app["widgets"][0]["tag"]
        assert rendered["VFR"] == url + "vfr/" and rendered["IFR"] == url + "ifr/"
        page.goto(rendered["FPL"])
        playwright.expect(page.locator("#fpl-route")).to_be_visible()
        browser.close()


def weather_file(speed=0, *, scripted=False):
    """Synthetic ES3 save, including a nonfinite value found in real ocean records."""
    data = {
        "SaveProfile": {"PlayerPosition": {"x": -50000, "z": -51000}},
        "GameTime:GameTime": {"ElapsedTimeInternal": 3.5},
        "WeatherStation:Oakden": {
            "MetarIssuedTime": 3.458333,
            "LastValidTime": 3.958333,
            "METAR": {},
        },
        "RegionCloudDatas:Valley": {
            "generatedCloudData": {
                "AerosolDensity": 0.7,
                "RainIntensity": 0.55,
                "LightningEnabled": True,
            }
        },
        "WeatherRailRoad:WeatherController": {"weatherRailRoadActive": scripted},
        "IntroStep7:Step7": {
            "introMissionTracker": [
                {"isMissionActive": True, "introWeatherIndexStart": 2}
            ]
        },
        "MapRegion:SouthOcean": {"unused": float("nan")},
    }
    keys = [dict(time=t, value=2, inTangent=0, outTangent=0) for t in (0, 1)]
    for name in (
        "Autumn",
        "Wetlands",
        "Valley",
        "Glacial Coast",
        "Snowy",
        "HardSlope",
        "WildFlower",
        "HardSlope2",
        "Bleak",
        "Snowy Dense",
        "Tundra",
    ):
        data[f"MapRegion:{name}"] = {
            "regionalTemperatureData": {
                "currentDayTimeTemperature": {"keys": keys},
                "currentDayDewPoint": {"keys": [dict(k, value=-3) for k in keys]},
            }
        }
        data[f"RegionalWindDatas:{name}"] = {"currentRegionWindSpeed": speed}
    return {
        "name": "private-weather.DSG",
        "mimeType": "application/octet-stream",
        "buffer": json.dumps({k: {"value": v} for k, v in data.items()}).encode(),
    }


def test_airport_tabs_and_shared_weather(fixture_site):
    url, _ = fixture_site
    with playwright.sync_playwright() as p:
        browser = p.chromium.launch(channel=CHANNEL)
        page = browser.new_page(
            viewport={"width": 1200, "height": 800}, reduced_motion="reduce"
        )
        expect = playwright.expect
        page.goto(url + "airport/okn/?fpl=flight")
        panel = page.locator(".feature")
        info = panel.get_by_role("tab", name="Info")
        expect(panel.locator(".runway")).to_have_count(3)
        expect(panel.locator(".wind-component")).to_have_count(0)
        tab = panel.get_by_role("tab", name="Weather")
        tab.click()
        body = panel.get_by_role("tabpanel")
        expect(body.locator(".flight-warning")).to_contain_text("Using ISA")
        upload = panel.locator("#airport-upload")
        expect(upload).to_have_text("Upload .dsg")
        setup = body.get_by_role("button", name="Install Connect")
        setup.click()
        expect(page.locator("#sim-install-dialog")).to_be_visible()
        page.keyboard.press("Escape")
        expect(setup).to_be_focused()
        expect(body.locator("dl")).to_have_count(0)
        top = panel.bounding_box()["y"]
        upload.click()
        expect(page.locator("#weather-intro")).to_contain_text("weather briefing")
        expect(page.locator("#weather-intro")).to_contain_text("manual career save")
        page.locator("#weather-file").set_input_files(weather_file(5))
        page.locator("#weather-apply").click()
        expect(page.locator("#weather-status")).to_have_text("Saved 12:00 game time")
        expect(body.locator("dd")).to_have_text(
            [
                "1 h 0 min",
                "23:00",
                "180° · 10 kt",
                "400 m",
                "Heavy rain",
                "Yes",
                "2 / −3 °C",
                "1013 hPa",
            ]
        )
        expect(body.locator("table")).to_have_count(0)
        expect(setup).to_have_count(1)
        expect(setup).to_be_visible()
        expect(body).to_contain_text("Estimated wind")
        expect(body).not_to_contain_text("after sleeping")
        body.locator("#airport-wx-help").hover()
        expect(page.get_by_role("tooltip")).to_contain_text("after sleeping")
        page.keyboard.press("Escape")
        expect(page.get_by_role("tooltip")).to_be_hidden()
        expect(body).not_to_contain_text("Tomorrow low")
        assert "METAR" not in body.inner_text() and "TAF" not in body.inner_text()
        assert abs(panel.bounding_box()["y"] - top) < 1
        panel_box = panel.bounding_box()
        planner_box = page.locator("#fpl-panel").bounding_box()
        assert panel_box["x"] + panel_box["width"] < planner_box["x"]
        info.click()
        expect(body.locator(".runway-heading")).to_contain_text("Estimated wind (kt)")
        expect(body.locator(".runway.with-wind")).to_have_count(3)
        first = body.locator(".runway").first
        expect(first.locator("strong")).to_have_text(["01", "19"])
        expect(first.locator(".wind-component")).to_have_text(
            ["9TW", "2XW", "9HW", "2XW"]
        )
        expect(first.locator(".wind-component").nth(1)).to_have_accessible_name(
            "2 knots crosswind from the right"
        )
        expect(first.locator(".wind-component").last).to_have_accessible_name(
            "2 knots crosswind from the left"
        )
        expect(first).to_contain_text("5,509 × 203 ft")
        page.locator("#weather-remove").click()
        expect(first).to_contain_text("01/19")
        expect(body.locator(".wind-component")).to_have_count(0)
        page.locator("#weather-upload").click()
        page.locator("#weather-file").set_input_files(weather_file())
        page.locator("#weather-apply").click()
        expect(body.locator(".wind-component")).to_have_count(0)
        tab.click()
        expect(body).to_contain_text("Calm")
        for station, message in (
            (None, "No briefing for this airport."),
            ({"MetarIssuedTime": 2, "LastValidTime": 2.5}, "Briefing expired."),
        ):
            file = weather_file()
            data = json.loads(file["buffer"])
            if station:
                data["WeatherStation:Oakden"]["value"] = station
            else:
                del data["WeatherStation:Oakden"]
            upload.click()
            page.locator("#weather-file").set_input_files(
                dict(file, buffer=json.dumps(data).encode())
            )
            page.locator("#weather-apply").click()
            expect(body.locator(".flight-warning")).to_contain_text(message)
            expect(body).not_to_contain_text("Valid until")
            expect(body).to_contain_text("Heavy rain")
            expect(body).to_contain_text("400 m")
            expect(page.locator("#weather-status")).to_have_text(
                "Saved 12:00 game time"
            )
        page.locator("#weather-remove").click()
        expect(upload).to_have_text("Upload .dsg")
        page.locator("#weather-upload").click()
        page.locator("#weather-file").set_input_files(weather_file(scripted=True))
        page.locator("#weather-apply").click()
        expect(body).to_contain_text("270° · 10 kt")
        expect(body).to_contain_text("10 km or more")
        body.locator("#airport-wx-help").hover()
        expect(page.get_by_role("tooltip")).to_contain_text("Scripted")
        page.keyboard.press("Escape")
        expect(body).to_contain_text("Possible")
        expect(body.locator(".flight-warning")).to_have_count(0)
        page.locator("#fpl-close").click()
        page.set_viewport_size({"width": 320, "height": 680})
        expect(panel).to_be_in_viewport(ratio=0.99)
        assert body.evaluate("e => e.scrollWidth <= e.clientWidth")
        info.click()
        expect(body.locator(".runway.with-wind")).to_have_count(3)
        assert body.evaluate("e => e.scrollWidth <= e.clientWidth")
        body.locator(".runway").last.scroll_into_view_if_needed()
        expect(tab).to_be_in_viewport()
        assert (
            panel.bounding_box()["y"] + panel.bounding_box()["height"]
            < (page.locator(".zoom-tools").bounding_box()["y"])
        )
        tab.click()
        selector = panel.get_by_role("combobox")
        selector.select_option("VOR/DME")
        expect(panel.get_by_role("tablist")).to_be_hidden()
        expect(page).to_have_url(url + "vor/okn/")
        panel.get_by_role("button", name="Add to route").click()
        assert page.evaluate("plan.text") == "VOR:OKN"
        selector.select_option("Airport")
        expect(tab).to_have_attribute("aria-selected", "true")
        expect(body).to_contain_text("270° · 10 kt")
        page.reload()
        tab.click()
        expect(body).to_contain_text("Using ISA")
        page.locator("#fpl").click()
        page.locator("#tab-flight").click()
        page.locator("#find").click()
        page.locator("#query").fill("Ball")
        page.locator("#search-results button").filter(has_text="Airport").first.click()
        expect(page.locator("#fpl-panel")).to_be_hidden()
        expect(page).to_have_url(url + "airport/bl/?route=VOR:OKN")
        panel.get_by_role("tab", name="Plates").click()
        expect(body).to_have_text("No published terminal plates.")
        browser.close()


def test_saved_weather_import(fixture_site):
    url, _ = fixture_site
    with playwright.sync_playwright() as p:
        browser = p.chromium.launch(channel=CHANNEL)
        page = browser.new_page()
        # Exercise the standard input used on browsers without a picker ID.
        page.add_init_script("window.showOpenFilePicker = undefined")
        page.add_init_script(
            "Object.defineProperty(navigator,'clipboard',{value:{writeText:async s=>{window.copied=s}}})"
        )
        expect = playwright.expect
        link = url + "vfr/?route=APT:MTN+V11+APT:OKN&fpl=flight"
        page.goto(link)
        status = page.locator("#weather-status")
        wind = page.locator(".leg-wind")
        direction = page.locator("td.navlog-direction")
        error = page.locator("#weather-error")
        fuel = page.locator("[data-total=fuel]")
        picker = page.locator("#weather-file")
        upload = page.locator("#weather-upload")
        modal = page.locator("#weather-dialog")
        apply = page.locator("#weather-apply")
        expect(status).to_contain_text("Using ISA")
        expect(fuel).to_have_text("60.3 L")
        page.locator("#copy-plan").click()
        original = page.evaluate("window.copied")
        page.wait_for_load_state("networkidle")
        requests = []
        page.on("request", lambda req: requests.append(req.url))
        setup = page.locator("#fpl-flight .connect-setup")
        setup.press("Enter")
        install = page.locator("#sim-install-dialog")
        expect(install).to_be_visible()
        expect(install).to_contain_text("BleakrockConnect.dll")
        page.keyboard.press("Escape")
        expect(setup).to_be_focused()
        page.get_by_role("button", name="Upload .dsg").press("Enter")
        expect(modal).to_be_visible()
        expect(apply).to_be_disabled()
        expect(page.locator("#weather-choose")).to_be_focused()
        with page.expect_file_chooser() as dialog:
            page.locator("#weather-choose").press("Enter")
        dialog.value.set_files(weather_file())
        # Looking up the connector must not submit or clear a pending import.
        modal.get_by_role("button", name="Install Connect").click()
        expect(install).to_be_visible()
        page.keyboard.press("Escape")
        expect(modal).to_be_visible()
        expect(apply).to_be_enabled()
        expect(page.locator("#weather-filename")).to_have_text("private-weather.DSG")
        expect(page.locator("#weather-hint")).to_contain_text("12:00")
        expect(status).to_contain_text("Using ISA")
        apply.click()
        expect(modal).to_be_hidden()
        expect(upload).to_be_focused()
        expect(status).to_have_text("Saved 12:00 game time")
        expect(wind).to_have_text("Calm")
        expect(page.locator("#cruise-lph")).not_to_have_text("26.1 L/h")
        calm = fuel.text_content()
        assert calm != "60.3 L"
        page.locator("#power-help").click()
        expect(page.locator("#power-profiles dt span").nth(1)).to_contain_text(
            page.locator("#cruise-lph").inner_text()
        )
        page.keyboard.press("Escape")
        page.locator("#copy-plan").click()
        assert page.evaluate("window.copied") == original
        assert not requests
        assert page.url == link
        upload.click()
        picker.set_input_files(weather_file(5))
        expect(apply).to_be_enabled()
        expect(fuel).to_have_text(calm)
        page.locator("#weather-cancel").click()
        expect(fuel).to_have_text(calm)
        upload.click()
        expect(apply).to_be_disabled()
        picker.set_input_files(weather_file(5))
        apply.click()
        expect(status).to_have_text("Saved 12:00 game time")
        expect(wind).to_have_text("180°/10 kt")
        expect(page.locator(".leg-speed")).to_have_text("100")
        tailwind = fuel.text_content()
        assert float(tailwind.split()[0]) < float(calm.split()[0])
        upload.click()
        picker.set_input_files(dict(weather_file(), buffer=b"{}"))
        expect(error).to_contain_text("Previous weather retained")
        expect(apply).to_be_disabled()
        page.keyboard.press("Escape")
        expect(modal).to_be_hidden()
        expect(fuel).to_have_text(tailwind)
        page.locator("#tab-route").click()
        page.locator("#route-reverse").click()
        page.locator("#tab-navlog").click()
        assert float(fuel.text_content().split()[0]) > float(tailwind.split()[0])
        page.locator("#tab-flight").click()
        page.set_viewport_size({"width": 320, "height": 680})
        upload.click()
        page.locator("#weather-choose").evaluate(
            """(el, contents) => {
            const dataTransfer = new DataTransfer();
            dataTransfer.items.add(new File([contents], "example.dsg"));
            el.dispatchEvent(new DragEvent("drop", {dataTransfer}));
        }""",
            weather_file(scripted=True)["buffer"].decode(),
        )
        expect(apply).to_be_enabled()
        assert modal.evaluate("el=>el.scrollWidth<=el.clientWidth")
        apply.click()
        expect(status).to_have_text("Saved 12:00 game time")
        expect(error).to_be_empty()
        assert page.locator("#fpl-flight").evaluate(
            "el=>el.scrollWidth<=el.clientWidth"
        )
        page.locator("#tab-navlog").click()
        expect(wind).to_have_text("270°/10 kt")
        expect(direction.locator(".navlog-course")).to_have_text("189°")
        expect(direction.locator(".leg-heading")).to_have_text("195°")
        expect(page.locator(".leg-speed")).to_have_text("87")
        assert page.locator(".navlog-scroll").evaluate(
            "el=>el.scrollWidth<=el.clientWidth"
        )
        page.locator("#tab-flight").click()
        page.locator("#weather-remove").click()
        expect(status).to_contain_text("Using ISA")
        expect(wind).to_have_text("Calm")
        expect(direction.locator(".leg-heading")).to_have_text("189°")
        expect(page.locator(".leg-speed")).to_have_text("90")
        expect(page.locator("#weather-upload")).to_be_focused()
        upload.click()
        picker.set_input_files(weather_file())
        apply.click()
        expect(status).to_have_text("Saved 12:00 game time")
        expect(wind).to_have_text("Calm")
        page.reload()
        expect(status).to_contain_text("Using ISA")
        browser.close()


def test_weather_picker_location(fixture_site):
    """Both actions use the same browser-managed location across page loads."""
    url, _ = fixture_site
    with playwright.sync_playwright() as p:
        browser = p.chromium.launch(channel=CHANNEL)
        page = browser.new_page(viewport={"width": 320, "height": 680})
        page.add_init_script("""
            Object.defineProperty(navigator, 'clipboard', {value:{
                writeText: async s => { window.copied = s; }
            }});
            window.showOpenFilePicker = async options => {
                window.picked = options;
                if (window.failure) throw new DOMException('Picker unavailable', window.failure);
                return [{getFile: async () => new File([window.saveText], 'test.dsg')}];
            };
        """)
        page.goto(url + "vfr/?fpl=flight")
        expect = playwright.expect
        copy_path = page.get_by_role("button", name="Copy path")
        upload = page.locator("#weather-upload")
        choose = page.locator("#weather-choose")
        apply = page.locator("#weather-apply")
        status = page.locator("#weather-status")
        upload.click()
        copy_path.click()
        path = r"%USERPROFILE%\AppData\LocalLow\Mythwright\Deadstick - Bush Pilot Simulator\Saves"
        assert page.evaluate("window.copied") == path
        assert page.locator("#fpl-flight").evaluate(
            "el=>el.scrollWidth<=el.clientWidth"
        )
        page.evaluate("s => window.saveText = s", weather_file()["buffer"].decode())
        fallback_dialogs = []
        page.on("filechooser", lambda _: fallback_dialogs.append(True))
        choose.click()
        apply.click()
        expect(status).to_contain_text("Saved 12:00")
        expect(copy_path).to_be_hidden()
        options = page.evaluate("window.picked")
        assert options["id"] == "deadstick-saves"
        assert options["types"][0]["accept"]["application/octet-stream"] == [".dsg"]
        page.evaluate("window.picked = null; window.failure = 'AbortError'")
        upload.click()
        choose.click()
        assert page.evaluate("window.picked") == options
        expect(apply).to_be_disabled()
        expect(status).to_contain_text("Saved 12:00")
        assert not fallback_dialogs
        page.reload()
        expect(status).to_contain_text("Using ISA")
        page.evaluate("window.failure = 'SecurityError'")
        upload.click()
        with page.expect_file_chooser() as dialog:
            choose.click()
        assert page.evaluate("window.picked") == options
        dialog.value.set_files(weather_file())
        apply.click()
        expect(status).to_contain_text("Saved 12:00")
        browser.close()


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
        expect(page.locator("#cruise-kt")).to_have_text("84 kt")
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
