"""Exercise chart switching and terminal plate selection against a running atlas."""

import argparse
import re
from urllib.parse import urlencode, urljoin, urlsplit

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
        expect(legs.nth(i).locator("td").nth(4)).to_have_text(f"{leg['mea_ft']:,}MEA")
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
    # Direct legs take 2,000 ft over the highest obstacle within 4 NM (91.177).
    page.goto(base_url + "vfr/?route=MTN+SPK&fpl=navlog")
    expected = page.evaluate(
        """(() => {
          const [a, b] = nav.parse("APT:MTN APT:SPK").waypoints.map((w) => w.point);
          return nav.offAirway(a, b);
        })()"""
    )
    assert expected and expected % 100 == 0, expected
    cell = legs.locator("td").nth(4)
    expect(cell).to_have_text(f"{expected:,}91.177")
    expect(cell).to_have_attribute("title", re.compile("91.177"))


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
    panel.locator(".checkpoint-row").filter(has_text="VPTCR").click()
    expect(page).to_have_url(base_url + "vp/vptcr/?chart=ifr")
    panel.get_by_role("button", name="Add to route").click()
    assert page.evaluate("plan.text") == "VPTCR"
    panel.locator(".checkpoint-row").filter(has_text="Boyce").click()
    expect(page).to_have_url(base_url + "airport/bc/?chart=ifr&route=VPTCR")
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
    panel.locator(".checkpoint-row").filter(has_text="Crowe").click()
    expect(page).to_have_url(base_url + "airport/cw/")
    panel.get_by_role("button", name="Add to route").click()
    assert page.evaluate("plan.text") == "APT:CW"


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
            tabs = panel.locator(".facility-options")
            expect(tabs).to_be_visible()
            page.wait_for_function(
                "!document.querySelector('.leaflet-pan-anim, .leaflet-zoom-anim')"
            )
            top = tabs.bounding_box()["y"]
            for label, family in (
                ("NDB", "ndb"),
                ("VOR/DME", "vor"),
                ("Airport", "airport"),
            ):
                tab = tabs.get_by_role("button", name=label, exact=True)
                tab.click()
                expect(tab).to_have_attribute("aria-pressed", "true")
                expect(page).to_have_url(base_url + f"{family}/{code}/" + suffix)
                assert abs(tabs.bounding_box()["y"] - top) < 1
                panel.get_by_role("button", name="Copy link").click()
                assert page.evaluate("window.copied") == page.url
            if airport["remarks"]:
                expect(panel.locator(".airport-remarks li")).to_have_text(
                    airport["remarks"]
                )
            else:
                expect(panel.locator(".airport-remarks")).to_have_count(0)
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
                expect(panel.locator(".airport-remarks")).to_have_count(0)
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
        picker = dialog.get_by_role("combobox")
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
