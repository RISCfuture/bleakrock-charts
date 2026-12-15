"""Browser contracts for optional Bleakrock Connect channels. No simulator required."""

from urllib.parse import urlsplit
from zipfile import ZipFile

from test_tools_check_map_ui import CHANNEL, playwright
from test_tools_check_map_ui import fixture_site as fixture_site
from test_tools_check_map_ui import require_browser as require_browser

from tools.atlas_bundle import build as build_tablet

SAMPLE = """
() => {
  telemetry.toggle(true);
  const point = nav.resolve("APT:MTN");
  const sample = {
    state:"ready", x:point.x, z:point.z, feet:2400, fpm:565, knots:106,
    heading:6, track:3, paused:false, onFoot:false, extra:{
      fuelL:14, flowLph:26.4, rpm:2265, tasMps:53.2, iasMps:46.3, windEastMps:-4,
      windNorthMps:-6.5, oatC:18, aglM:304.8, gameDays:3.5, clock:6
    }
  };
  telemetry.link.token = "fixture";
  telemetry.show(sample);
  telemetry.link.token = null;
  telemetry.instruments.show(sample, {eta:60,fuel:19,next:"NORVA",nm:12,bearing:211});
}
"""

# Use real forecast interpolation but only synthetic curves and airport data.
SNAPSHOT = """
() => {
  const field = nav.resolve("APT:MTN").facility;
  const curve = peak => [0,.5,1].map(time => ({
    time, value:time === .5 ? peak : peak - 12, inTangent:0, outTangent:0
  }));
  const cloud = {AerosolDensity:0, RainIntensity:0, LightningEnabled:false};
  const regions = SavedWeather.centers.map(([name,x,z]) => ({
    name,x,z,kt:16,baseC:18,dewC:8,temperature:curve(18),dew:curve(8),
    nextTemperature:curve(14),nextDew:curve(7),nextKt:13,cloud:{...cloud,sky:"BKN"},
    nextCloud:{...cloud,RainIntensity:.3,LightningEnabled:true,sky:"OVC"}
  }));
  const airports = [{name:field.name, sky:"OVC", nextSky:"SCT",
    baseM:(field.elevation_ft + 430) * .3048, east:0, north:12}];
  flightPanel.setLive({
    v:1, weather:{v:1,elapsed:3.5,regions,airports}, airports:{
      [field.name]:{discovered:true,fuel:3.64,landing:35,services:["fuel","maintenance"]},
      Boyce:{discovered:false,fuel:null,landing:0,services:[]}
    }
  });
}
"""


def test_instrument_strip_and_airport_outlook(fixture_site):
    url, _ = fixture_site
    with playwright.sync_playwright() as p:
        browser = p.chromium.launch(channel=CHANNEL)
        page = browser.new_page(viewport={"width": 1200, "height": 860})
        errors = []
        page.on("pageerror", lambda issue: errors.append(str(issue)))
        expect = playwright.expect
        page.goto(url + "airport/mtn/")
        body = page.locator("#airport-panel")
        expect(body).to_be_visible()
        page.evaluate(SAMPLE)
        picks = page.locator("#sim-data select")
        expect(picks).to_have_count(6)
        expect(page.locator("#sim-nearest")).to_have_text("MTN")
        picks.first.select_option("fuel")
        picks.nth(1).select_option("fuel")
        expect(page.locator("#sim-fuel")).to_have_count(1)
        expect(page.locator("#sim-usable-fuel")).to_have_text("14.0")
        for i, field in enumerate(["ias", "tas", "agl", "eta", "arrival", "wind"]):
            picks.nth(i).select_option(field)
        for field, text in {
            "ias": "90",
            "tas": "103",
            "agl": "1,000",
            "eta": "12:06",
            "arrival": "-5.0",
            "wind": "032°",
        }.items():
            expect(page.locator("#sim-" + field)).to_have_text(text)
        expect(page.locator(".instrument-warning #sim-arrival")).to_be_visible()
        picks.nth(2).select_option(label="Climb gradient")
        gradient = page.locator("#sim-gradient")
        # Use 565 fpm, not the vertical speed cell's rounded 570 fpm.
        expect(gradient).to_have_text("+320")
        expect(page.locator("#sim-gradient + span")).to_have_text("ft/NM")
        for fpm, knots, expected in [
            (300, 90, "+200"),
            (-500, 75, "−400"),
            (0, 75, "0"),
            (10, 0.8, "—"),
            (0, 0, "—"),
        ]:
            page.evaluate(
                "v => telemetry.instruments.show({...telemetry.latest, ...v})",
                {"fpm": fpm, "knots": knots},
            )
            expect(gradient).to_have_text(expected)
        page.evaluate(SAMPLE)
        page.evaluate(SNAPSHOT)
        expect(body).to_contain_text("$3.64 / L")
        expect(body).to_contain_text("Maintenance")
        expect(body.locator(".best-headwind")).to_have_text("18")
        page.locator("#airport-tab-weather").click()
        expect(body).to_contain_text("430 ft AGL")
        expect(body.locator("dd[data-flight-category]")).to_have_text("LIFR")
        graph = body.locator(".meteogram")
        expect(graph.locator("th[scope=col]")).to_have_count(25)
        expect(graph.locator("svg path")).to_have_count(2)
        expect(
            graph.locator("tr").filter(has_text="Wind kt").locator("td").last
        ).to_contain_text("13")
        expect(body.locator(".meteogram-heading button:not(.help)")).to_have_count(0)
        expect(graph.locator(".forecast-category td").first).to_have_text("LIFR")
        # This hour has a measured overcast. The next has no station sky
        # report. Tomorrow's scattered layer places no ceiling restriction.
        expect(graph.locator(".forecast-category td").nth(1)).to_have_text("—")
        expect(graph.locator(".forecast-category td").last).to_have_text("VFR")
        expect(
            graph.get_by_role("row", name="Wind kt").locator("td").nth(1)
        ).to_have_attribute("data-threat", "moderate")
        expect(
            graph.get_by_role("row", name="Sky").locator("td").first
        ).to_have_attribute("data-flight-category", "LIFR")
        expect(
            graph.get_by_role("row", name="Vis km").locator("td").first
        ).to_have_attribute("data-flight-category", "VFR")
        expect(
            graph.get_by_role("row", name="Precip.").locator("td").last
        ).to_have_attribute("data-threat", "moderate")
        expect(
            graph.get_by_role("row", name="Thunder").locator("td").last
        ).to_have_attribute("data-threat", "high")
        expect(graph.locator("td[data-threat]").filter(has_text="None")).to_have_count(
            0
        )
        graph.focus()
        page.keyboard.press("ArrowRight")
        page.wait_for_function("document.querySelector('.meteogram').scrollLeft > 0")
        graph.evaluate("el => el.scrollLeft = el.scrollWidth")
        offset = graph.evaluate("el => el.scrollLeft")
        assert offset > 0
        page.evaluate(SNAPSHOT)
        assert graph.evaluate("el => el.scrollLeft") == offset
        assert body.evaluate("el => el.scrollWidth <= el.clientWidth")
        page.locator("#find").click()
        page.locator("#search-service").select_option("maintenance")
        expect(page.locator("#search-results button")).to_have_count(1)
        expect(page.locator("#search-results button")).to_contain_text("Morton")
        page.keyboard.press("Escape")
        expect(
            page.locator("#wx-discovered,#moving-diagrams,#moving-leg,#wx-storm")
        ).to_have_count(0)
        expect(
            page.locator("#sim-data option:is([value=left],[value=right])")
        ).to_have_count(0)
        page.evaluate("flightPanel.setLive(null)")
        expect(graph).to_have_count(0)
        page.set_viewport_size({"width": 360, "height": 800})
        page.reload()
        expect(body).to_be_visible()
        page.evaluate(SAMPLE)
        expect(picks).to_have_count(2)
        expect(picks.first).to_have_value("ias")
        picks.first.select_option("rpm")
        page.set_viewport_size({"width": 1440, "height": 800})
        page.reload()
        expect(body).to_be_visible()
        page.evaluate(SAMPLE)
        expect(picks).to_have_count(8)
        expect(picks.first).to_have_value("rpm")
        expect(picks.nth(2)).to_have_value("gradient")
        expect(gradient).to_have_text("+320")
        assert page.locator("#sim-data dd").evaluate_all(
            "els => els.every(el => el.scrollWidth <= el.clientWidth)"
        )
        assert not errors
        browser.close()


def test_instruments_fit_one_row_and_keep_selections(fixture_site):
    url, _ = fixture_site
    with playwright.sync_playwright() as p:
        browser = p.chromium.launch(channel=CHANNEL)
        page = browser.new_page(viewport={"width": 3840, "height": 800})
        errors = []
        page.on("pageerror", lambda issue: errors.append(str(issue)))
        expect = playwright.expect
        page.goto(url + "vfr/")
        expect(page.locator("#telemetry")).to_be_enabled()
        page.evaluate(SAMPLE)
        picks = page.locator("#sim-data select")
        # At this width the default strip should show each menu option once.
        expect(picks).to_have_count(23)
        assert picks.evaluate_all("""els => {
          const keys = new Set(els.map(e => e.value));
          return keys.size === els.length && [...els[0].options].every(o => keys.has(o.value));
        }""")
        page.evaluate("""() => {
          const strip = telemetry.instruments;
          strip.airports = [{ident:"WWWW", x:185200, z:0}];
          strip.show({...telemetry.latest, x:0, z:0, feet:22340, fpm:-15999, knots:1,
            extra:{...telemetry.latest.extra, aglM:6800, oatC:-49, windEastMps:65, flowLph:123.4}
          }, {eta:363493, fuel:1234, next:"S123.45W123.45", nm:398.2, bearing:359});
        }""")
        expect(page.locator("#sim-gradient")).to_have_text("−959,940")
        expect(page.locator("#sim-ete")).to_have_text("100:58:13")
        expect(page.locator("#sim-range")).to_have_text("100.0")
        expect(page.locator("#sim-next")).to_have_text("S123.45W123.45")
        assert page.locator("#sim-data dt, #sim-data dd").evaluate_all("""els =>
          els.every(el => el.scrollWidth <= el.clientWidth &&
            [...el.querySelectorAll("span")].every(span => span.getClientRects().length <= 1))
        """)
        picks.nth(10).select_option("next")
        picks.first.select_option("gradient")
        picks.first.focus()
        for width, count in [(1920, 11), (820, 4), (320, 2), (1024, 5), (1920, 11)]:
            page.set_viewport_size({"width": width, "height": 800})
            expect(picks).to_have_count(count)
            expect(picks.first).to_be_focused()
            assert page.locator("#sim-data").evaluate("""el => {
              const boxes = [...el.children].map(c => c.getBoundingClientRect());
              return boxes.every(b => b.width === 150 && b.top === boxes[0].top) &&
                el.scrollWidth <= el.clientWidth && el.clientWidth - boxes.length * 150 < 150;
            }""")
            if width == 320:
                picks.nth(1).select_option("next")
                expect(page.locator("#sim-next")).to_have_text("S123.45W123.45")
        expect(picks.nth(10)).to_have_value("next")
        expect(page.locator("#sim-next")).to_have_count(1)
        page.reload()
        expect(page.locator("#telemetry")).to_be_enabled()
        page.evaluate(SAMPLE)
        expect(picks.nth(1)).to_have_value("next")
        expect(picks.nth(10)).to_have_value("next")
        assert not errors
        browser.close()


def test_aircraft_altitude_reset_fits_slider(fixture_site):
    url, _ = fixture_site
    with playwright.sync_playwright() as p:
        browser = p.chromium.launch(channel=CHANNEL)
        page = browser.new_page()
        page.goto(url + "vfr/")
        playwright.expect(page.locator("#telemetry")).to_be_enabled()
        page.evaluate(SAMPLE)
        page.click("#wx")
        page.select_option("#wx-field", "terrain")
        page.click("#wx-close")
        slider = page.locator("#overlay-level")
        reset = page.locator("#level-auto")
        for width, height in [(1280, 800), (820, 1180), (320, 568)]:
            page.set_viewport_size({"width": width, "height": height})
            x = slider.bounding_box()["x"]
            slider.fill("8500")
            playwright.expect(reset).to_have_text("Aircraft")
            playwright.expect(reset.locator("svg")).to_be_visible()
            assert slider.bounding_box()["x"] == x
            assert reset.evaluate("""button => {
              const frame = button.parentElement.getBoundingClientRect();
              const rect = button.getBoundingClientRect();
              return button.scrollWidth <= button.clientWidth &&
                rect.left > frame.left && rect.right < frame.right;
            }""")
            reset.click()
            playwright.expect(reset).to_be_disabled()
            playwright.expect(reset.locator("svg")).to_be_hidden()
            playwright.expect(reset).to_have_text("Aircraft")
            # Manual steps are 500 ft. Automatic altitude follows the live readout.
            playwright.expect(page.locator("#level-readout")).to_have_text("2,400")
            playwright.expect(slider).to_have_attribute(
                "aria-valuetext", "2,400 ft MSL"
            )
        browser.close()


def test_tablet_pairing_resume_and_revoke(fixture_site, tmp_path):
    url, site = fixture_site
    with ZipFile(build_tablet(site, tmp_path)) as bundle:
        (site / "ifr/index.html").write_bytes(bundle.read("ifr/index.html"))
        (site / "Bleakrock-Connect.bin").write_bytes(
            bundle.read("Bleakrock-Connect.bin")
        )
    origin = url.split("/bleakrock-charts/")[0]
    calls = []
    mode = "waiting"

    def api(route):
        request = route.request
        action = urlsplit(request.url).path
        calls.append((action, request.headers.get("authorization")))
        if action == "/v1/pair":
            assert request.headers["origin"] == origin
            route.fulfill(status=202)
        elif mode == "offline":
            route.abort()
        elif mode == "revoked":
            route.fulfill(status=401)
        else:
            route.fulfill(json={"v": 1, "state": "waiting"})

    with playwright.sync_playwright() as p:
        browser = p.chromium.launch(channel=CHANNEL)
        page = browser.new_page(viewport={"width": 820, "height": 1180}, has_touch=True)
        page.route("**/v1/*", api)
        page.goto(url + "ifr/")
        strip = page.locator("#instruments")
        expect = playwright.expect
        expect(strip).to_be_visible()
        expect(page.locator("#sim-install")).to_be_hidden()
        page.tap("#wx")
        page.tap("#wx-panel .connect-setup")
        expect(page.locator("#sim-setup-intro")).to_contain_text("already running")
        with page.expect_download() as result:
            page.tap("#sim-download")
        assert result.value.suggested_filename == "Bleakrock-Connect.zip"
        assert (
            result.value.path().read_bytes()
            == (site / "Bleakrock-Connect.zip").read_bytes()
        )
        page.keyboard.press("Escape")
        page.tap("#wx-close")
        assert not calls
        page.tap("#sim-connect")
        expect(strip).to_have_attribute("data-state", "pairing")
        action, key = calls[0]
        assert action == "/v1/pair" and key.startswith("Bearer ")
        expect(page.locator("#sim-message")).to_contain_text(key[7:13].upper())
        expect(strip).to_have_attribute("data-state", "waiting")
        page.reload()
        expect(strip).to_have_attribute("data-state", "waiting")
        mode = "offline"
        expect(strip).to_have_attribute("data-state", "retrying")
        mode = "waiting"
        page.evaluate("window.dispatchEvent(new Event('pageshow'))")
        expect(strip).to_have_attribute("data-state", "waiting")
        mode = "revoked"
        expect(strip).to_have_attribute("data-state", "expired")
        assert not page.evaluate("sessionStorage.getItem('bleakrock.connect.v1')")
        assert calls[1:] and all(item == ("/v1/aircraft", key) for item in calls[1:])
        browser.close()


def test_fuel_rings_follow_chart_not_plan(fixture_site):
    url, _ = fixture_site
    with playwright.sync_playwright() as p:
        browser = p.chromium.launch(channel=CHANNEL)
        page = browser.new_page(viewport={"width": 1200, "height": 800})
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        expect = playwright.expect
        page.goto(url + "vfr/")
        expect(page.locator("#telemetry")).to_be_enabled()
        page.evaluate(SAMPLE.replace("fuelL:14", "fuelL:38"))
        page.click("#wx")
        page.check("#moving-range")
        tip = page.get_by_role("tooltip")
        page.hover("#moving-range-help")
        expect(tip).to_contain_text("Live fuel. VFR reserve uses")
        expect(tip).not_to_contain_text("30 min")
        expect(page.locator("#moving-estimate")).to_be_hidden()
        page.hover("#wx-close")
        expect(tip).to_be_hidden()
        page.click("#wx-close")
        key = page.locator("#fuel-key")
        expect(key).to_contain_text("30 min reserve")
        expect(key).to_contain_text("Zero fuel")
        outer = page.locator(".fuel-limit")
        inner = page.locator(".fuel-reserve")
        zero = outer.get_attribute("d")
        reserve = inner.get_attribute("d")
        assert zero != reserve
        page.click('[data-chart="ifr"]')
        expect(key).to_contain_text("45 min reserve")
        page.click("#wx")
        page.hover("#moving-range-help")
        expect(tip).to_contain_text("Live fuel. IFR reserve uses")
        page.keyboard.press("Escape")
        expect(tip).to_be_hidden()
        expect(page.locator("#wx-panel")).to_be_visible()
        page.click("#wx-close")
        expect(outer).to_have_attribute("d", zero)
        assert inner.get_attribute("d") != reserve
        page.go_back()
        expect(key).to_contain_text("30 min reserve")
        page.evaluate(SAMPLE.replace("fuelL:14", "fuelL:5"))
        expect(key).to_contain_text("In reserve", timeout=7500)
        expect(key).to_contain_text("Zero fuel")
        page.click("#wx")
        page.click("#wx-reset")
        expect(key).to_have_count(0)
        assert not errors
        browser.close()


def test_help_touch_and_dialog(fixture_site):
    url, _ = fixture_site
    with playwright.sync_playwright() as p:
        browser = p.chromium.launch(channel=CHANNEL)
        page = browser.new_page(viewport={"width": 360, "height": 680}, has_touch=True)
        expect = playwright.expect
        page.goto(url + "vfr/")
        page.tap("#wx")
        control = page.locator("#wx-runways-help")
        page.locator(".wx-body").evaluate(
            "e => { e.style.maxHeight='270px'; e.scrollTop=100; }"
        )
        assert page.locator("button.help, #power-help").evaluate_all("""buttons =>
          buttons.every(b => b.textContent === "" &&
            b.querySelector('svg use')?.getAttribute('href') === '#i-circle-question-mark' &&
            getComputedStyle(b, '::before').content === 'none')
        """)
        tip = page.get_by_role("tooltip")
        control.tap()
        expect(tip).to_contain_text("5 NM")
        expect(control).to_have_attribute("aria-describedby", "atlas-tip")
        assert control.evaluate("""b => {
          const button = b.getBoundingClientRect(), svg = b.querySelector('svg').getBoundingClientRect();
          return svg.width > 12 && Math.abs(svg.x + svg.width/2 - button.x - button.width/2) < 1 &&
            Math.abs(svg.y + svg.height/2 - button.y - button.height/2) < 1;
        }""")
        box = tip.bounding_box()
        assert 0 <= box["x"] <= 360 - box["width"]
        assert 0 <= box["y"] <= 680 - box["height"]
        control.tap()
        expect(tip).to_be_hidden()
        expect(page.locator("#wx-runways")).not_to_be_checked()
        page.tap("#wx-upload")
        page.tap("#import-help")
        expect(page.locator("#weather-dialog #atlas-tip")).to_be_visible()
        page.keyboard.press("Escape")
        expect(tip).to_be_hidden()
        expect(page.locator("#weather-dialog")).to_be_visible()

        page.goto(url + "airport/mtn/")
        expect(page.locator("#airport-panel")).to_be_visible()
        page.evaluate(SAMPLE)
        page.evaluate(SNAPSHOT)
        page.tap("#airport-tab-weather")
        page.tap("#airport-wx-help")
        expect(tip).to_contain_text("regional")
        page.evaluate(SNAPSHOT)
        expect(tip).to_contain_text("regional")
        page.tap("#airport-wx-help")
        expect(tip).to_be_hidden()
        browser.close()


def test_connected_layers_forecast_and_fallback(fixture_site):
    url, _ = fixture_site
    with playwright.sync_playwright() as p:
        browser = p.chromium.launch(channel=CHANNEL)
        page = browser.new_page(viewport={"width": 1366, "height": 900})
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        expect = playwright.expect
        page.goto(url + "vfr/?route=APT:MTN+VOR:OKN+NORVA+APT:SPK&fpl=profile")
        expect(page.locator(".profile-flight")).to_be_visible()
        page.evaluate("""() => {
          const data = {
            SaveProfile:{value:{PlayerPosition:{x:0,z:0}}},
            "GameTime:GameTime":{value:{ElapsedTimeInternal:2.25}},
            "WeatherRailRoad:WeatherController":{value:{weatherRailRoadActive:false}}
          };
          const curve = {keys:[0,1].map(time => ({time,value:4,inTangent:0,outTangent:0}))};
          for (const [name] of SavedWeather.areas) {
            data["MapRegion:"+name]={value:{regionalTemperatureData:{currentDayTimeTemperature:curve}}};
            data["RegionalWindDatas:"+name]={value:{currentRegionWindSpeed:1}};
            data["RegionCloudDatas:"+name]={value:{generatedCloudData:{AerosolDensity:.5}}};
          }
          flightPanel.setWeather(new SavedWeather(data, []));
        }""")
        expect(page.locator("#weather-status")).to_contain_text("Saved 06:00")
        # Exercise request routing, revision caching and the original wire units.
        page.evaluate(SNAPSHOT)
        page.evaluate("""() => {
          const env = flightPanel.snapshot;
          flightPanel.setLive(null);
          const codes = btoa(String.fromCharCode(255,240,240,240));
          env.weather.grid={width:2,height:2,cloud:codes,rain:codes,threshold:.1,baseM:500,topM:2150};
          env.weather.strikes=[{x:-50110,z:-50960,ageSeconds:27}];
          const point = nav.resolve("APT:MTN");
          window.requests = [];
          window.fetch = ((fallback) => async (url, init) => {
            if (!String(url).startsWith('http://127.0.0.1:26773/')) return fallback(url, init);
            const action = url.split('/').pop();
            window.requests.push([action,init.method]);
            const packet = {v:1, state:'ready', x:point.x,z:point.z, altitudeM:457, heading:42,
              paused:false, onFoot:false, eastMps:12, northMps:15, upMps:1, environment:2,
              extra:{weightLb:722, fuelL:2, equipment:{...flightPanel.settings.equipment,Slats:true}}};
            return Response.json(action==='environment' ? env : packet);
          })(fetch);
        }""")
        page.click("#telemetry")
        page.click("#sim-connect")
        expect(page.locator("#weather-status")).to_contain_text("Live 12:00")
        expect(page.locator("#fuel-warning")).to_contain_text("2.0 L usable")
        page.click("#wx")
        page.select_option("#wx-airports", "category")
        expect(page.locator("#outlook-row")).to_be_hidden()
        expect(page.locator("#level-row")).to_be_hidden()
        expect(page.locator("#map.show-active-leg")).to_have_count(1)
        page.select_option("#wx-field", "cloud")
        expect(page.locator("#outlook-row")).to_be_hidden()
        expect(page.locator("#level-row")).to_be_hidden()
        expect(page.locator("#map-key")).to_contain_text("Simulated visible")
        page.check("#wx-rain")
        page.check("#wx-wind")
        page.check("#wx-strikes")
        expect(page.locator(".wx-cloud")).to_be_visible()
        expect(page.locator(".wx-precip-grid")).to_be_visible()
        expect(page.locator(".lightning-strike")).to_have_count(1)
        expect(page.locator(".wind-field").first).to_be_visible()
        expect(page.locator("#map-key")).to_contain_text("LIFR")
        page.select_option("#wx-field", "ice")
        expect(page.locator(".wx-ice")).to_be_visible()
        page.click("#wx-close")
        expect(page.locator("#outlook-row")).to_be_visible()
        altitude = page.locator("#overlay-level")
        assert altitude.bounding_box()["height"] > altitude.bounding_box()["width"]
        altitude.fill("8500")
        expect(page.locator(".wx-ice")).to_have_count(0)
        page.click("#level-auto")
        expect(page.locator(".wx-ice")).to_be_visible()
        page.locator("#outlook-time").fill("2")
        expect(page.locator("#outlook-clock")).to_contain_text("14:00")
        expect(page.locator("#toggle-key")).to_have_text("Legend")
        expect(page.locator("#weather-status")).to_contain_text("Live 12:00")
        expect(page.locator(".wx-ice")).to_be_visible()
        expect(page.locator(".wx-precip-grid,.lightning-strike")).to_have_count(0)
        page.click("#outlook-now")
        expect(page.locator(".lightning-strike")).to_have_count(1)
        page.click('[popovertarget="profile-conditions"]')
        for option in ("cloud", "rain", "wind", "ice", "freeze"):
            page.check("#wx-profile-" + option)
            expect(page.locator(".profile-" + option).first).to_have_count(1)
        page.check("#wx-profile-thunder")
        page.keyboard.press("Tab")
        expect(page.locator("#wx-profile-thunder-help")).to_be_focused()
        expect(page.get_by_role("tooltip")).to_contain_text("thunderstorm")
        page.keyboard.press("Escape")
        expect(page.get_by_role("tooltip")).to_be_hidden()
        expect(page.locator("#profile-conditions")).to_be_visible()
        expect(page.locator("#wx-profile-thunder")).to_be_checked()
        page.keyboard.press("Escape")
        expect(page.locator("#profile-weather")).to_be_hidden()
        page.locator("#outlook-time").fill("14")
        expect(page.locator(".profile-thunder")).to_have_count(1)
        expect(page.locator(".profile-ice")).to_have_count(1)
        page.click("#outlook-now")
        page.click('[popovertarget="profile-display"]')
        page.check("#profile-clearance")
        page.keyboard.press("Escape")
        expect(page.locator(".clearance-500").first).to_be_visible()
        page.click("#tab-flight")
        page.click("#sim-equipment")
        page.click("#sim-weight")
        assert page.evaluate("flightPanel.settings.equipment.Slats")
        expect(page.locator("#flight-weight")).to_have_value("722")
        assert page.evaluate("requests").count(["environment", "GET"]) == 1
        page.click("#sim-stop")
        expect(page.locator("#weather-status")).to_contain_text("Saved 06:00")
        expect(page.locator("#sim-import")).to_be_hidden()
        page.click("#weather-remove")
        expect(page.locator("#weather-status")).to_contain_text("ISA")
        assert not errors
        browser.close()
