"""Exercise chart switching and terminal plate selection against a running atlas."""

import argparse
import base64
import hashlib
import json
from urllib.parse import parse_qs, urlencode, urljoin, urlsplit

from playwright.sync_api import expect, sync_playwright


def mhz(value):
    """Match the charts and atlas: 122.8, 114.5, 109.55."""
    text = f"{float(value):.2f}"
    return text[:-1] if text.endswith("0") else text


def click_on_chart(page, assets, layer, x, y):
    """Locate a chart point from a loaded tile without consulting the marker overlay."""
    page.wait_for_function(
        "!document.querySelector('.leaflet-pan-anim, .leaflet-zoom-anim')"
    )
    tile = page.locator(f'img.leaflet-tile-loaded[src*="/{layer}/"]').first
    expect(tile).to_be_visible()
    box = tile.bounding_box()
    z, col, row = (
        int(value)
        for value in urlsplit(tile.get_attribute("src"))
        .path.removesuffix(".webp")
        .split("/")[-3:]
    )
    divisor = 2 ** (assets["maxZoom"] - z) * assets["tileSize"]
    page.mouse.click(
        box["x"] + (x * assets["width"] / divisor - col) * box["width"],
        box["y"] + (y * assets["height"] / divisor - row) * box["height"],
    )


def check_planner(page, base_url, features, assets):
    """Enter, normalize and share a route; add an intersection and a chart point."""
    airway = next(
        a
        for a in features["airways"]
        if any(f in {x["ident"] for x in features["fixes"]} for f in a["fixes"])
    )
    start, end = airway["fixes"][0], airway["fixes"][-1]
    fix = next(f for f in features["fixes"] if f["ident"] in airway["fixes"])
    page.goto(base_url + "ifr/")
    page.get_by_role("button", name="Flight plan").click()
    text = page.locator("#route-text")
    text.fill(f"{start.lower()} dct {airway['id'].lower()} {end.lower()} zzzzz")
    text.press("Enter")
    normalized = f"APT:{start} {airway['id']} APT:{end}"
    expect(text).to_have_value(normalized)
    warnings = page.locator("#route-warnings li")
    expect(warnings).to_have_count(2)
    expect(warnings.nth(1)).to_contain_text("ZZZZZ")
    text.fill(normalized + " zzzzz")
    page.get_by_role("button", name="Update route").click()
    expect(warnings).to_have_count(1)
    expect(warnings).to_contain_text("ZZZZZ")
    query = normalized.replace(" ", "+")
    expect(page).to_have_url(base_url + f"ifr/?route={query}&fpl=route")
    page.get_by_role("tab", name="Navlog").click()
    expect(page.locator("#navlog-warnings")).to_contain_text("ZZZZZ")
    rows = page.locator("#navlog .navlog-fix-row")
    expect(rows).to_have_count(len(airway["fixes"]))
    legs = page.locator("#navlog .navlog-leg")
    for i, leg in enumerate(airway["legs"]):
        expect(legs.nth(i).locator(".navlog-alt")).to_have_text(f"{leg['mea_ft']:,}MEA")
    total = page.evaluate("plan.result.legs.at(-1).total")
    expect(page.locator("#navlog-total")).to_have_text(f"{total:.1f} NM")
    page.get_by_role("button", name="Copy link").first.click()
    copied = page.evaluate("window.copied")
    assert copied == base_url + f"ifr/?route={query}&fpl=navlog", copied
    page.goto(copied)
    expect(rows).to_have_count(len(airway["fixes"]))
    expect(page.locator(".route-line")).to_have_count(1)

    # Drag a dot off the first leg: dismissing its card restores the route,
    # and Insert in route places the point between that leg's fixes.
    def drag_first_leg():
        middle = page.evaluate("""() => {
          const fixes = plan.result.waypoints.map(w => coordinate(w.point.u, w.point.v));
          map.fitBounds(L.latLngBounds(fixes), {padding: [120, 120], animate: false});
          const [a, b] = plan.result.waypoints.map(w => map.latLngToContainerPoint(coordinate(w.point.u, w.point.v)));
          const r = document.getElementById("map").getBoundingClientRect();
          return [r.left + (a.x + b.x) / 2, r.top + (a.y + b.y) / 2];
        }""")
        page.mouse.move(middle[0] + 2, middle[1] + 2)
        dot = page.locator(".route-handle")
        expect(dot).to_be_visible()
        box = dot.bounding_box()
        page.mouse.move(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)
        page.mouse.down()
        page.mouse.move(box["x"] - 60, box["y"] + 60, steps=8)
        page.mouse.up()
        expect(page.locator(".leaflet-popup .add-route")).to_have_text(
            "Insert in route"
        )

    page.get_by_role("button", name="Close flight plan").click()
    drag_first_leg()
    page.get_by_role("button", name="Close details").click()
    expect(page.locator(".leaflet-popup")).to_have_count(0)
    assert page.evaluate("plan.text") == normalized
    expect(page.locator(".route-fix.pending")).to_have_count(0)
    drag_first_leg()
    page.locator(".leaflet-popup .add-route").click()
    inserted = page.evaluate("plan.text").split(" ")
    assert inserted[0] == f"APT:{start}" and len(inserted) > 3, inserted
    expect(page.locator(".leaflet-popup")).to_have_count(0)
    page.get_by_role("button", name="Flight plan").click()
    page.get_by_role("tab", name="Navlog").click()
    page.get_by_role("button", name=f"Remove {inserted[1]} from route").click()
    assert page.evaluate("plan.text") == normalized
    page.get_by_role("button", name=f"Move APT:{start} (arrow keys)").press("ArrowDown")
    assert page.evaluate("plan.text").split(" ")[1] == f"APT:{start}"
    page.locator("#tab-route").click()
    page.locator("#route-text").fill(normalized)
    page.locator("#route-text").press("Enter")
    page.get_by_role("button", name="Close flight plan").click()

    # Intersections are clickable on the chart and can be appended to the route.
    page.evaluate(
        "([x, y]) => map.setView(coordinate(x, y), map.getZoom(), {animate: false})",
        [fix["x"], fix["y"]],
    )
    click_on_chart(page, assets, "ifr", fix["x"], fix["y"])
    panel = page.locator(".leaflet-popup")
    expect(panel.locator("h2")).to_contain_text(fix["name"])
    for radial in fix["radials"]:
        expect(
            panel.get_by_text(f"{radial['ident']} R-{radial['radial']:03d}")
        ).to_be_visible()
    expect(page).to_have_url(
        base_url + f"fix/{fix['ident'].lower()}/?chart=ifr&route={query}"
    )
    panel.get_by_role("button", name="Add to route").click()
    assert page.evaluate("plan.text") == f"{normalized} {fix['ident']}"
    panel.get_by_role("button", name="Close details").click()

    # An empty chart area describes its grid position and can be added too.
    page.goto(base_url + "point/?x=-10000&z=20000")
    expect(panel.locator("h2")).to_have_text("Map point")
    expect(panel.get_by_text("N20.00 W10.00", exact=True)).to_be_visible()
    panel.get_by_role("button", name="Add to route").click()
    assert page.evaluate("plan.text") == "N20.00W10.00"
    parsed = page.evaluate(
        """[
          nav.parse("OKN163027").waypoints.length,
          nav.parse("APT:MTN DCT VOR:MTN").text,
          nav.parse("MORTON V11 OAKDEN").text,
        ]"""
    )
    assert parsed == [1, "APT:MTN VOR:MTN", "APT:MTN V11 APT:OKN"], parsed

    # The same two airways at Beggs have different restrictions by direction.
    page.goto(base_url + "ifr/?route=ESL+V15+BS+V17+SPK&fpl=navlog")
    warning = page.locator("#navlog-warnings")
    expect(warning).to_contain_text("turn at BS from V15 onto V17")
    page.locator("#tab-route").click()
    page.locator("#route-reverse").click()
    page.locator("#tab-navlog").click()
    expect(warning).to_be_empty()
    expect(rows.filter(has_text="BS")).to_contain_text("MTA 12,700")
    page.goto(base_url + "ifr/?route=BS+V13+OKN&fpl=navlog")
    expect(rows.filter(has_text="TAVRI")).to_contain_text("MCA 9,100")
    page.goto(base_url + "vfr/?route=MTN+SPK&fpl=navlog")
    expect(legs.locator(".navlog-alt")).to_have_text("25,100OROCA")


def check_reporting_points(page, base_url, features):
    """Check printed flags and labels independently of the point marker."""
    page.goto(base_url + "vfr/")
    expect(page.locator("#fpl")).to_be_enabled()
    for point in features["reporting_points"]:
        family = "airport" if point["kind"] == "Airport" else "vp"
        path = f"{family}/{point['ident'].lower()}/"
        for lft, top, right, bottom in point["hits"]:
            page.evaluate(
                "([x,y]) => map.setView(coordinate(x,y), assets.maxZoom, {animate: false})",
                [(lft + right) / 2, (top + bottom) / 2],
            )
            box = page.locator("#map").bounding_box()
            page.mouse.click(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)
            expect(page).to_have_url(base_url + path)
            page.get_by_role("button", name="Close details").click()
            # Leaflet leaves the fading popover over the next chart target.
            expect(page.locator(".leaflet-popup")).to_have_count(0)

    for query in ("Three Corners", "vptcr"):
        page.locator("#find").click()
        page.locator("#query").fill(query)
        page.locator("#search-results button").filter(has_text="Three Corners").click()
        expect(page).to_have_url(base_url + "vp/vptcr/")
        page.get_by_role("button", name="Close details").click()

    page.goto(base_url + "airport/mtn/?chart=ifr")
    panel = page.locator(".feature")
    panel.get_by_role("tab", name="Nearby").click()
    panel.locator(".checkpoint-row").filter(has_text="VPTCR").click()
    expect(page).to_have_url(base_url + "vp/vptcr/?chart=ifr")
    panel.get_by_role("button", name="Add to route").click()
    assert page.evaluate("plan.text") == "VPTCR"
    panel.locator(".checkpoint-row").filter(has_text="Boyce").click()
    expect(page).to_have_url(base_url + "airport/bc/?chart=ifr&route=VPTCR")
    panel.get_by_role("tab", name="Nearby").click()
    panel.locator(".checkpoint-row").filter(has_text="VPLNF").click()
    expect(page).to_have_url(base_url + "vp/vplnf/?chart=ifr&route=VPTCR")

    route = "APT:MTN VPTCR APT:BC VPLNF"
    page.goto(base_url + "vfr/?fpl=route")
    text = page.locator("#route-text")
    text.fill(route.lower())
    text.press("Enter")
    expect(text).to_have_value(route)
    page.locator("#route-reverse").click()
    expect(text).to_have_value("VPLNF APT:BC VPTCR APT:MTN")
    page.locator("#route-reverse").click()
    page.locator("#tab-navlog").click()
    page.locator("#copy-plan").click()
    copied = page.evaluate("window.copied")
    assert copied == base_url + "vfr/?route=APT:MTN+VPTCR+APT:BC+VPLNF&fpl=navlog"
    page.goto(copied)
    expect(page.locator("#navlog-total")).to_have_text("12.9 NM")
    page.get_by_role("button", name="Remove VPTCR from route").click()
    assert page.evaluate("plan.text") == "APT:MTN APT:BC VPLNF"
    page.goto(base_url + "airport/bs/")
    panel.get_by_role("tab", name="Nearby").click()
    panel.locator(".checkpoint-row").filter(has_text="Crowe").click()
    expect(page).to_have_url(base_url + "airport/cw/")
    panel.get_by_role("button", name="Add to route").click()
    assert page.evaluate("plan.text") == "APT:CW"


def check_flight(page, base_url):
    """Exercise the installed profiles, shared settings and two-line mobile log."""
    query = "APT:MTN+V11+APT:OKN"
    url = base_url + f"vfr/?route={query}&fpl=flight"
    page.goto(url)
    expect(page.locator("#cruise-kt")).to_have_text("97 kt")
    expect(page.locator("#cruise-card dt")).to_have_text(["TAS", "Fuel flow"])
    expect(page.locator("#fpl-route [data-total]")).to_have_count(0)
    help_button = page.get_by_role("button", name="About cruise power")
    help_button.press("Enter")
    help_dialog = page.locator("#power-dialog")
    expect(help_dialog).to_be_visible()
    expect(help_dialog.locator("dt span")).to_have_text(
        ["2,000 RPM · 19.0 L/h", "2,300 RPM · 26.1 L/h", "2,550 RPM · 36.1 L/h"]
    )
    expect(help_dialog.locator("p")).to_have_count(0)
    page.keyboard.press("Escape")
    expect(help_dialog).to_be_hidden()
    expect(help_button).to_be_focused()
    expect(page.locator("#cruise-lph")).to_have_text("26.1 L/h")
    page.locator("#tab-flight").press("ArrowLeft")
    expect(page.locator("#tab-navlog")).to_be_focused()
    expect(page.locator("#navlog-total")).to_have_text("32.9 NM")
    expect(page.locator("#fpl-navlog [data-total=fuel]")).to_have_text("60.3 L")
    expect(page.locator("#fpl-navlog [data-total=seconds]")).to_have_text("21:18")
    expect(page.locator("#fpl-navlog [data-total=gameSeconds]")).to_have_text("2:07:50")
    page.locator("#tab-navlog").press("ArrowRight")
    altitude = page.locator("#flight-altitude")
    altitude.fill("18001")
    expect(altitude).to_have_attribute("aria-invalid", "true")
    expect(page.locator("#cruise-card")).to_be_hidden()
    altitude.fill("7000")
    help_button.click()
    expect(help_dialog.locator("dt span").nth(1)).to_have_text("2,300 RPM · 24.1 L/h")
    page.keyboard.press("Escape")
    page.locator("#weight-unit").select_option("kg")
    expect(page.locator("#flight-weight")).to_have_value("290.3")
    page.locator("#flight-weight").fill("310")
    page.get_by_role("radio", name="Economy").check()
    expect(page.get_by_role("radio", name="Economy")).to_be_checked()
    stock = page.locator("#cruise-kt").inner_text()
    page.locator("#configure").click()
    dialog = page.locator("#aircraft-dialog")
    expect(dialog).to_be_visible()
    expect(dialog.locator('option[value="E"]')).to_be_disabled()
    dialog.get_by_label("Propeller").select_option("B")
    dialog.get_by_label("Main wheels").select_option("26")
    dialog.get_by_label("Slats").check()
    dialog.get_by_role("button", name="Apply").click()
    expect(page.locator("#cruise-kt")).not_to_have_text(stock)
    expect(page.locator("#cruise-card")).to_be_visible()
    speed = page.locator("#cruise-kt").inner_text()
    help_button.click()
    expect(help_dialog.locator("dt span").first).to_have_text(
        "2,000 RPM · " + page.locator("#cruise-lph").inner_text()
    )
    expect(help_dialog.locator("dt span").nth(1)).not_to_have_text(
        "2,300 RPM · 24.1 L/h"
    )
    page.keyboard.press("Escape")
    expect(page).to_have_url(url)
    page.reload()
    expect(page.locator("#cruise-kt")).to_have_text(speed)
    page.locator("#copy-plan").click()
    full = page.evaluate("window.copied")
    payload = parse_qs(urlsplit(full).query)["flight"][0]
    settings = json.loads(base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4)))
    assert settings["v"] == 1 and settings["equipment"]["Slats"] is True
    assert settings["unit"] == "kg" and settings["power"] == "economy"
    assert full.startswith(url + "&flight=")
    for tab in ("route", "navlog"):
        page.locator("#tab-" + tab).click()
        page.locator("#copy-plan").click()
        assert (
            page.evaluate("window.copied")
            == base_url + f"vfr/?route={query}&fpl=navlog"
        )
    # Change the device preferences before following the previously shared plan.
    page.locator("#tab-flight").click()
    page.locator("#configure").click()
    page.locator("#stock-equipment").click()
    expect(page.locator("#equipment-prop")).to_have_value("A")
    dialog.get_by_role("button", name="Apply").click()
    page.get_by_role("radio", name="Power").check()
    expect(page.get_by_role("radio", name="Power")).to_be_checked()
    page.goto(full)
    expect(page).to_have_url(url)
    expect(page.locator("#cruise-kt")).to_have_text(speed)
    page.get_by_role("button", name="IFR enroute").click()
    expect(page).to_have_url(url.replace("/vfr/", "/ifr/"))
    page.go_back()
    page.reload()
    expect(page.locator("#cruise-kt")).to_have_text(speed)
    page.go_forward()
    expect(page.locator("#cruise-kt")).to_have_text(speed)
    page.goto(url + "&flight=bad")
    expect(page.locator("#flight-import")).to_contain_text("invalid")
    expect(page.get_by_role("radio", name="Power")).to_be_checked()
    expect(page).to_have_url(url)
    page.goto(base_url + "vfr/?route=APT:MTN+VPTCR&fpl=flight")
    expect(page.locator("#flight-message")).to_contain_text("Maximum achievable")
    expect(page.locator("#fpl-navlog [data-total=fuel]")).to_have_text("—")
    expect(page.locator("#navlog-total")).to_have_text("3.0 NM")
    altitude.fill("2200")
    expect(page.locator("#flight-message")).to_be_empty()
    expect(page.locator("#fpl-navlog [data-total=fuel]")).not_to_have_text("—")
    altitude.fill("5000")
    page.goto(base_url + "vfr/?route=APT:MTN+VPTCR+APT:BC+VPLNF&fpl=navlog")
    expect(page.locator(".leg-speed")).to_have_count(3)
    expect(page.locator("#fpl-navlog [data-total=seconds]")).not_to_have_text("—")
    expect(page.locator(".leg-wind")).to_have_text(["Calm"] * 3)
    expect(page.locator(".leg-heading")).to_have_text(
        page.locator(".navlog-course").all_text_contents()
    )
    for width in (320, 390):
        page.set_viewport_size({"width": width, "height": 740})
        for tab in ("flight", "route", "navlog"):
            page.locator("#tab-" + tab).click()
            assert page.evaluate("""[...document.querySelectorAll('#fpl-panel, .fpl-body, .navlog-scroll, .navlog-leg, .fpl-head')]
              .every(el => el.scrollWidth <= el.clientWidth + 1)"""), (tab, width)
    page.set_viewport_size({"width": 1200, "height": 800})
    before = page.locator("#fpl-navlog [data-total=fuel]").inner_text()
    page.locator("#tab-route").click()
    page.locator("#route-reverse").click()
    expect(page.locator("#fpl-navlog [data-total=fuel]")).not_to_have_text(before)
    page.locator("#route-clear").click()
    expect(page.locator("#navlog-total")).to_have_text("0.0 NM")
    page.locator("#route-text").fill("APT:MTN VOR:OKN NORVA APT:SPK")
    page.locator("#route-text").press("Enter")
    page.locator("#tab-navlog").click()
    fuel = page.locator("#fpl-navlog [data-total=fuel]")
    expect(fuel).to_have_css("color", "rgb(180, 35, 24)")
    expect(page.locator("#fuel-warning")).to_contain_text("156.4 L")
    expect(page.locator(".leg-fuel small.over-capacity")).to_have_count(1)
    page.locator("#tab-flight").click()
    page.get_by_role("radio", name="Economy").check()
    page.locator("#tab-navlog").click()
    expect(fuel).not_to_have_css("color", "rgb(180, 35, 24)")
    expect(page.locator("#fuel-warning")).to_be_empty()
    expect(page.locator(".leg-fuel small.over-capacity")).to_have_count(0)


def check_profile(page, base_url):
    """Exercise both the chart overlay and the vertical profile."""
    page.evaluate("localStorage.removeItem('bleakrock.flight.v1')")
    page.goto(base_url + "vfr/?route=APT:MTN&fpl=profile")
    tab = page.locator("#tab-profile")
    expect(tab).to_be_disabled()
    expect(page.locator("#tab-route")).to_have_attribute("aria-selected", "true")
    page.locator("#tab-route").press("End")
    expect(page.locator("#tab-flight")).to_be_focused()
    page.locator("#tab-route").click()
    page.locator("#route-text").fill("MTN BS")
    expect(tab).to_be_enabled()
    tab.click()
    expect(page.locator("#profile-land polygon")).to_have_count(1)
    expect(page.locator(".profile-flight")).to_be_visible()
    expect(page.locator(".profile-strike")).to_have_count(0)
    expect(page.locator(".profile-corridor")).to_have_count(2)
    expect(page.locator("#profile-estimate")).to_be_hidden()
    page.locator("#fpl-close").click()
    expect(page.locator(".profile-corridor")).to_have_count(0)
    url = base_url + "ifr/?route=APT:BS+V17+APT:SPK&fpl=profile"
    page.goto(url)
    expect(page.locator("#profile-estimate")).to_be_visible()
    expect(page.locator("#profile-chart .strike-symbol").first).to_be_visible()
    markers = page.locator(".profile-strike")
    expect(markers).to_have_count(page.locator("#profile-chart .strike-symbol").count())
    expect(page.locator("#profile-chart")).to_contain_text("KELVO")
    expect(page.locator("#profile-readout")).to_contain_text("5,000 ft")
    page.locator("#profile-chart svg").press("ArrowRight")
    expect(page.locator(".profile-cursor")).to_have_count(1)
    expect(page.locator("#profile-readout")).to_contain_text("Terrain")
    page.locator("#copy-plan").click()
    shared = page.evaluate("window.copied")
    assert shared.startswith(url + "&flight=")
    page.locator("#tab-flight").click()
    expect(markers).to_have_count(0)
    expect(page.locator(".profile-cursor")).to_have_count(0)
    expect(page.locator(".profile-corridor")).to_have_count(0)
    page.locator("#flight-altitude").fill("8000")
    page.locator("#tab-flight").press("ArrowRight")
    expect(tab).to_be_focused()
    expect(page.locator("#profile-readout")).to_contain_text("8,000 ft")
    page.goto(shared)
    expect(page).to_have_url(url)
    expect(page.locator("#profile-readout")).to_contain_text("5,000 ft")
    for width in (320, 390, 900, 1280):
        page.set_viewport_size({"width": width, "height": 760})
        page.wait_for_function("""() => {
            const graph = document.querySelector('#profile-chart svg');
            return graph && graph.viewBox.baseVal.width === graph.parentElement.clientWidth;
        }""")
        assert page.evaluate("""[...document.querySelectorAll('#fpl-profile, .fpl-head, #profile-chart')]
            .every(el => el.scrollWidth <= el.clientWidth + 1)"""), width
    page.locator("#tab-route").click()
    page.locator("#route-clear").click()
    expect(tab).to_be_disabled()
    expect(markers).to_have_count(0)
    page.set_viewport_size({"width": 1200, "height": 800})


def check_telemetry(page, base_url):
    """Use a synthetic simulator on CI. No game or local permissions required."""
    endpoint = "http://127.0.0.1:26773/v1/*"
    calls = []
    sample = {"v": 1, "state": "waiting"}

    def bridge(route):
        request = route.request
        action = request.url.rsplit("/", 1)[1]
        headers = {
            "Access-Control-Allow-Origin": request.headers.get("origin", "*"),
            "Access-Control-Allow-Methods": "GET, POST",
            "Access-Control-Allow-Headers": "Authorization",
        }
        if request.method == "OPTIONS":
            route.fulfill(status=200, headers=headers)
            return
        assert request.method == ("GET" if action == "aircraft" else "POST")
        assert request.headers["authorization"].startswith("Bearer ")
        calls.append(action)
        route.fulfill(
            status=202 if action == "pair" else 200, json=sample, headers=headers
        )

    page.route(endpoint, bridge)
    # Navigate away from a nested permalink before downloading the mod.
    page.goto(base_url + "airport/mtn/")
    page.get_by_role("button", name="Close details").click()
    expect(page).to_have_url(base_url + "vfr/")
    button = page.get_by_role("button", name="Telemetry")
    strip = page.locator("#instruments")
    plane = page.locator(".ownship")
    button.click()
    expect(strip).to_have_attribute("data-state", "idle")
    install = page.locator("#sim-install")
    install.click()
    dialog = page.get_by_role("dialog", name="Install Bleakrock Connect")
    expect(dialog).to_contain_text("BleakrockConnect.dll")
    with page.expect_download() as download:
        dialog.get_by_role("link", name="Download ZIP").click()
    package = download.value
    assert package.suggested_filename == "Bleakrock-Connect.zip"
    digest = hashlib.sha256(package.path().read_bytes()).hexdigest()[:12]
    assert package.url == base_url + f"Bleakrock-Connect.zip?v={digest}"
    page.keyboard.press("Escape")
    expect(dialog).to_be_hidden()
    expect(install).to_be_focused()
    assert not calls
    page.locator("#sim-connect").click()
    expect(strip).to_have_attribute("data-state", "pairing")
    expect(install).to_be_hidden()
    expect(strip).to_have_attribute("data-state", "waiting")
    expect(plane).to_have_count(0)
    sample.update(
        state="ready",
        x=-49895,
        z=-50345,
        eastMps=51.44444,
        northMps=0,
        upMps=2.54,
        heading=95,
        altitudeM=1524,
        paused=False,
        onFoot=False,
    )
    expect(page.locator("#sim-speed")).to_have_text("100")
    expect(page.locator("#sim-track")).to_have_text("090°")
    expect(page.locator("#sim-heading")).to_have_text("095°")
    expect(page.locator("#sim-alt")).to_have_text("5,000")
    expect(page.locator("#sim-vs")).to_have_text("+500")
    expect(page.locator("#sim-nearest")).to_have_text("MTN")
    follow = page.locator(".zoom-tools #moving-follow")
    follow.click()
    expect(follow).to_have_attribute("aria-pressed", "true")
    expect(plane).to_be_in_viewport()
    previous = plane.bounding_box()["x"]
    sample.update(x=sample["x"] + 1852, heading=118)
    expect(page.locator("#sim-heading")).to_have_text("118°")
    assert abs(plane.bounding_box()["x"] - previous) < 2
    follow.click()
    expect(follow).to_have_attribute("aria-pressed", "false")
    before = plane.bounding_box()
    sample.update(x=sample["x"] + 1852, heading=140)
    expect(page.locator("#sim-heading")).to_have_text("140°")
    assert plane.bounding_box()["x"] > before["x"]
    assert plane.locator("svg").evaluate("s=>s.style.transform") == "rotate(140deg)"
    for width in [320, 360, 375, 390, 391, 412, 620, 621, 940, 941, 1200]:
        page.set_viewport_size({"width": width, "height": 800})
        assert page.evaluate("""() => {
          const rect = selector => document.querySelector(selector).getBoundingClientRect();
          return rect(".chart-tools").right < rect(".fpl-button").left &&
            rect("#map").bottom <= rect("#instruments").top + 1 &&
            document.body.scrollWidth <= innerWidth &&
            [...document.querySelectorAll("#sim-data dd")].every(el => el.clientWidth >= el.scrollWidth);
        }"""), width
    button.click()
    expect(strip).to_be_hidden()
    expect(plane).to_be_visible()
    page.get_by_role("button", name="IFR enroute").click()
    expect(plane).to_have_count(1)
    page.reload()
    expect(strip).to_have_attribute("data-state", "ready")
    assert calls.count("pair") == 1
    sample.update(paused=True, eastMps=0)
    expect(page.locator("#sim-status")).to_have_text("Paused")
    expect(page.locator("#sim-track")).to_have_text("—")
    sample.update(state="stale")
    expect(plane).to_have_count(0)
    expect(page.locator("#sim-data")).to_be_hidden()
    sample.update(state="ready")
    expect(plane).to_have_count(1)
    with page.expect_response("http://127.0.0.1:26773/v1/disconnect"):
        page.locator("#sim-stop").click()
    expect(plane).to_have_count(0)
    assert page.evaluate("sessionStorage.getItem('bleakrock.connect.v1')") is None
    expect(install).to_be_visible()
    page.locator("#sim-connect").click()
    expect(strip).to_have_attribute("data-state", "pairing")
    with page.expect_response("http://127.0.0.1:26773/v1/disconnect"):
        button.click()
    expect(strip).to_have_attribute("data-state", "idle")
    expect(strip).to_be_hidden()
    page.unroute(endpoint, bridge)


def check_layers(page, base_url):
    """Use a synthetic career snapshot. No local game or user data needed."""
    page.goto(base_url + "vfr/?route=APT:MTN+VOR:OKN+NORVA+APT:SPK&fpl=profile")
    expect(page.locator("#profile-land polygon")).to_have_count(1)
    expect(page.locator("#fpl-profile #wx-profile-vis")).to_be_disabled()
    page.locator("#profile-sources .connect-setup").click()
    expect(page.locator("#sim-install-dialog")).to_be_visible()
    page.keyboard.press("Escape")
    page.locator("#profile-upload").click()
    expect(page.locator("#weather-dialog")).to_be_visible()
    page.keyboard.press("Escape")
    page.get_by_role("button", name="Layers", exact=True).click()
    expect(
        page.locator("#wx-radio, #wx-alt, #wx-follow, #wx-panel #profile-options")
    ).to_have_count(0)
    expect(page.locator("#wx-rain")).to_be_disabled()
    page.locator("#wx-upload").click()
    snapshot = page.evaluate("""() => {
        const curve = value => ({keys:[0,1].map(time => ({time,value,inTangent:0,outTangent:0}))});
        const data = {
            SaveProfile:{value:{PlayerPosition:{x:0,z:0}}},
            "WeatherRailRoad:WeatherController":{value:{weatherRailRoadActive:false}},
            "GameTime:GameTime":{value:{ElapsedTimeInternal:4.5}},
            "Airport:Morton":{value:{FacilityUnlocked:[false,true,true,true,true,true,false,false]}},
            "Lockdown:Morton":{value:{enabled:false}}
        };
        for (const [name] of SavedWeather.areas) {
            const wet = name === "Glacial Coast";
            data["MapRegion:" + name] = {value:{regionalTemperatureData:{
                currentDayTimeTemperature:curve(-5),currentDayRelativeHumidity:curve(0)}}};
            data["RegionalWindDatas:" + name] = {value:{currentRegionWindSpeed:1}};
            data["RegionCloudDatas:" + name] = {value:{generatedCloudData:{
                RainIntensity:wet ? .4 : 0, AerosolDensity:wet ? .7 : 0, LightningEnabled:false}}};
        }
        return JSON.stringify(data);
    }""")
    page.locator("#weather-file").set_input_files(
        {
            "name": "sample.dsg",
            "mimeType": "application/octet-stream",
            "buffer": snapshot.encode(),
        }
    )
    page.locator("#weather-apply").click()
    page.locator("#wx-field").select_option("visibility")
    page.locator("#wx-rain").check()
    page.locator("#wx-close").click()
    expect(page.locator("#profile-upload")).to_be_hidden()
    expect(page.locator("#profile-sources .connect-setup")).to_be_hidden()
    expect(page.locator(".profile-vis, .profile-precip")).to_have_count(0)
    page.locator('[popovertarget="profile-conditions"]').click()
    page.locator("#wx-profile-vis").check()
    page.locator("#wx-profile-rain").check()
    page.keyboard.press("Escape")
    expect(page.locator(".weather-regions")).to_be_visible()
    expect(page.locator(".profile-precip")).to_have_count(1)
    expect(page.locator(".profile-precip title")).to_have_text("Moderate snow")
    expect(page.locator(".profile-vis")).to_have_count(6)
    page.locator("#wx").click()
    page.locator("#wx-reset").click()
    expect(page.locator(".weather-regions")).to_have_count(0)
    expect(page.locator(".profile-precip")).to_have_count(1)
    expect(page.locator(".profile-vis")).to_have_count(6)
    expect(page.locator("#wx.enabled")).to_have_count(0)
    page.locator("#wx-airports").select_option("fuel")
    expect(page.locator(".wx-label")).to_contain_text("$3.25")
    page.locator("#wx-remove").click()
    expect(
        page.locator(".wx-label, .weather-regions, .profile-precip, .profile-vis")
    ).to_have_count(0)
    page.locator("#wx-field").select_option("terrain")
    expect(page.locator(".wx-raster")).to_be_visible()
    page.get_by_role("checkbox", name="Centerlines").check()
    expect(page.locator(".centerline")).to_have_count(2)
    expect(page.locator(".centerline[stroke-dasharray]")).to_have_count(0)
    expect(page.locator(".runway-number").first).to_be_attached()
    page.locator("#wx-close").click()
    page.locator("#tab-flight").click()
    altitude = page.locator("#flight-altitude")
    original = altitude.input_value()
    altitude.fill("7200")
    expect(page.locator("#map-key")).to_contain_text("7,200 ft MSL")
    altitude.fill(original)
    page.locator("#wx").click()
    page.locator("#wx-reset").click()
    expect(page.locator(".centerline, .runway-number, .wx-raster")).to_have_count(0)
    page.keyboard.press("Escape")
    expect(page.locator("#wx-panel")).to_be_hidden()
    page.locator("#fpl-close").click()
    page.locator("#ruler").click()
    chart = page.locator("#map").bounding_box()
    for x in (360, 510):
        page.mouse.click(x, chart["y"] + chart["height"] / 2)
    expect(page.locator("#ruler-reading")).to_contain_text("090° grid")
    expect(page.locator(".leaflet-popup")).to_have_count(0)
    page.keyboard.press("Escape")
    expect(page.locator("#ruler-panel")).to_be_hidden()
    assert "route=APT:MTN+VOR:OKN+NORVA+APT:SPK" in page.url


def check(base_url, browser_channel):
    base_url = base_url.rstrip("/") + "/"
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(channel=browser_channel)
        page = browser.new_page(viewport={"width": 1200, "height": 800})
        # Capture the copied address without changing the machine's clipboard.
        page.add_init_script("""Object.defineProperty(navigator, 'clipboard', {
          configurable: true, value: {writeText: async link => { window.copied = link; }}
        });""")
        errors = []
        page.on("pageerror", lambda error: errors.append(str(error)))
        page.on(
            "response",
            lambda response: (
                errors.append(f"{response.status} {response.url}")
                if response.status >= 400 and response.url.startswith(base_url)
                else None
            ),
        )
        features = page.request.get(urljoin(base_url, "features.json")).json()
        station = next(
            group
            for group in features["groups"]
            if group["airport"]
            and len(group["airport"]["plates"]) > 1
            and len(group["navaids"]) > 1
        )
        airport = station["airport"]
        code = airport["ident"].lower()
        assets = page.request.get(urljoin(base_url, "map-assets.json")).json()
        page.goto(base_url)
        expect(
            page.locator('img.leaflet-tile-loaded[src*="/vfr/"]').first
        ).to_be_visible()
        page.get_by_role("button", name="IFR enroute").click()
        expect(page).to_have_url(base_url + "ifr/")
        expect(
            page.locator('img.leaflet-tile-loaded[src*="/ifr/"]').first
        ).to_be_visible()
        page.get_by_role("button", name="Zoom in", exact=True).click()
        page.get_by_role("button", name="Fit island", exact=True).click()

        for layer in ("vfr", "ifr"):
            suffix = "?chart=ifr" if layer == "ifr" else ""
            page.goto(
                base_url
                + "?"
                + urlencode({"airport": airport["ident"], "chart": layer})
            )
            close = page.get_by_role("button", name="Close details")
            panel = page.locator(".leaflet-popup")
            expect(page).to_have_url(base_url + f"airport/{code}/" + suffix)
            selector = panel.get_by_role("combobox", name="Facilities at this location")
            expect(selector).to_be_visible()
            page.wait_for_function(
                "!document.querySelector('.leaflet-pan-anim, .leaflet-zoom-anim')"
            )
            top = selector.bounding_box()["y"]
            for label, family in (
                ("NDB", "ndb"),
                ("VOR/DME", "vor"),
                ("Airport", "airport"),
            ):
                selector.select_option(label)
                expect(selector).to_have_value(label)
                expect(page).to_have_url(base_url + f"{family}/{code}/" + suffix)
                assert abs(selector.bounding_box()["y"] - top) < 1
                panel.get_by_role("button", name="Copy link").click()
                assert page.evaluate("window.copied") == page.url
            if airport["remarks"]:
                expect(panel.locator(".airport-remarks li")).to_have_text(
                    airport["remarks"]
                )
            else:
                expect(panel.locator(".airport-remarks")).to_have_count(0)
            expect(panel.get_by_role("tab")).to_have_text(
                ["Info", "Weather", "Nearby", "Plates"]
            )
            panel.get_by_role("tab", name="Info").press("ArrowRight")
            expect(panel.get_by_role("tab", name="Weather")).to_be_focused()
            expect(panel.locator("#airport-upload")).to_be_visible()
            panel.get_by_role("tab", name="Nearby").click()
            for reference in airport.get("reference_msas", []):
                summary = panel.get_by_text(
                    f"{reference['radius_nm']} NM MSA · {reference['facility']}",
                    exact=True,
                )
                summary.click()
                for sector in reference["sectors"]:
                    expect(
                        panel.get_by_text(f"{sector['altitude_ft']:,}", exact=True)
                    ).to_be_visible()
                summary.click()
            panel.get_by_role("tab", name="Plates").click()
            items = panel.locator(".airport-plates button")
            expect(items).to_have_count(len(airport["plates"]))
            items.last.click()
            expect(page.locator("#viewer-select")).to_have_value(
                airport["plates"][-1]["index"]
            )
            page.get_by_role("button", name="Close plate").click()
            expect(page).to_have_url(base_url + f"airport/{code}/" + suffix)
            assert abs(selector.bounding_box()["y"] - top) < 1
            close.click()
            expect(panel).to_have_count(0)
            click_on_chart(page, assets, layer, station["x"], station["y"])
            expect(panel.get_by_role("combobox")).to_be_visible()
            if airport.get("unicom"):
                unicom = f"{mhz(airport['unicom'])} MHz"
                expect(panel.get_by_text(unicom, exact=True)).to_be_visible()
            close.click()
            expect(panel).to_have_count(0)
            for radio in station["navaids"]:
                left, top, right, bottom = radio["hits"][layer]
                click_on_chart(
                    page, assets, layer, (left + right) / 2, (top + bottom) / 2
                )
                freq = radio["frequency"]
                tuning = f"{freq} kHz" if radio["type"] == "NDB" else f"{mhz(freq)} MHz"
                expect(panel.get_by_text(tuning, exact=True)).to_be_visible()
                family = "ndb" if radio["type"] == "NDB" else "vor"
                expect(page).to_have_url(base_url + f"{family}/{code}/" + suffix)
                panel.get_by_role("button", name="Copy link").click()
                assert page.evaluate("window.copied") == page.url
                expect(panel.locator(".airport-remarks")).to_be_hidden()
                expect(panel.get_by_role("tablist")).to_be_hidden()
                close.click()
                expect(panel).to_have_count(0)

        # Use the same public permalink and controls as someone following a shared plate.
        first, second = airport["plates"][:2]
        query = urlencode(
            {"chart": "ifr", "airport": airport["ident"], "plate": first["index"]}
        )
        page.goto(base_url + "?" + query)
        dialog = page.locator("#plate-dialog")
        expect(dialog).to_be_visible()
        picker = dialog.get_by_role("combobox", name="Terminal plate", exact=True)
        expect(picker.locator("option")).to_have_count(len(airport["plates"]))
        copy_plate = dialog.get_by_role("button", name="Copy link")
        copy_plate.click()
        assert (
            page.evaluate("window.copied")
            == base_url + f"plate/{first['index'].lower()}/?chart=ifr"
        )
        picker.select_option(index=1)
        href = dialog.locator("#plate-pdf").get_attribute("href")
        pdf = page.request.get(urljoin(base_url, href))
        assert pdf.ok and pdf.body().startswith(b"%PDF")
        assert href == base_url + f"plate/{second['index'].lower()}.pdf"
        expect(page).to_have_url(
            base_url + f"plate/{second['index'].lower()}/?chart=ifr"
        )
        copy_plate.click()
        assert page.evaluate("window.copied") == page.url
        page.go_back()
        expect(picker).to_have_value(first["index"])
        copy_plate.click()
        assert page.evaluate("window.copied") == page.url
        expect(dialog.locator("#plate-pdf")).to_have_attribute(
            "href", base_url + f"plate/{first['index'].lower()}.pdf"
        )
        page.go_forward()
        expect(picker).to_have_value(second["index"])
        page.reload()
        expect(picker).to_have_value(second["index"])
        page.wait_for_function(
            "document.querySelector('#plate-image').naturalWidth > 0"
        )
        dialog.get_by_role("button", name="Close plate").click()
        expect(dialog).not_to_be_visible()
        expect(page).to_have_url(base_url + f"airport/{code}/?chart=ifr")
        check_planner(page, base_url, features, assets)
        if features.get("reporting_points"):
            check_reporting_points(page, base_url, features)
        check_flight(page, base_url)
        check_profile(page, base_url)
        check_layers(page, base_url)
        check_telemetry(page, base_url)
        page.goto(base_url + "airport/" + code + "/?chart=ifr")
        page.get_by_role("button", name="Close details").click()
        page.get_by_role("button", name="Copy map view").click()
        view = page.evaluate("window.copied")
        assert view.startswith(base_url + "ifr/?x=")
        page.goto(view)
        expect(page.locator("#copy-view")).to_be_enabled()
        expect(page.locator(".leaflet-popup")).to_have_count(0)
        page.get_by_role("button", name="Copy map view").click()
        assert page.evaluate("window.copied") == view
        page.evaluate(
            "delete navigator.clipboard; Object.defineProperty(navigator,'clipboard',{value:null})"
        )
        page.get_by_role("button", name="Copy map view").click()
        expect(page.locator("#copy-url")).to_have_value(view)
        browser.close()
        if errors:
            raise RuntimeError("\n".join(errors))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", required=True)
    parser.add_argument(
        "--browser-channel",
        help="Installed Chrome or Edge channel, e.g. chrome or msedge",
    )
    args = parser.parse_args()
    check(args.url, args.browser_channel)
    print("Verified chart switching, terminal plate links and flight planning.")
