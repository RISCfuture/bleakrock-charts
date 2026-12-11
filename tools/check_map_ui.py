"""Exercise chart switching and terminal plate selection against a running atlas."""

import argparse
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


def check(base_url, browser_channel):
    base_url = base_url.rstrip("/") + "/"
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(channel=browser_channel)
        page = browser.new_page(viewport={"width": 1200, "height": 800})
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
        assets = page.request.get(urljoin(base_url, "map-assets.json")).json()
        page.goto(base_url)
        expect(
            page.locator('img.leaflet-tile-loaded[src*="/vfr/"]').first
        ).to_be_visible()
        page.get_by_role("button", name="IFR enroute").click()
        expect(
            page.locator('img.leaflet-tile-loaded[src*="/ifr/"]').first
        ).to_be_visible()
        page.get_by_role("button", name="Zoom in", exact=True).click()
        page.get_by_role("button", name="Fit island", exact=True).click()

        for layer in ("vfr", "ifr"):
            page.goto(
                base_url
                + "?"
                + urlencode({"airport": airport["ident"], "chart": layer})
            )
            close = page.get_by_role("button", name="Close details")
            panel = page.locator(".leaflet-popup")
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
        picker.select_option(index=1)
        href = dialog.locator("#plate-pdf").get_attribute("href")
        pdf = page.request.get(urljoin(base_url, href))
        assert pdf.ok and pdf.body().startswith(b"%PDF")
        assert f"/{second['page']}.pdf" in href
        page.wait_for_function(
            "document.querySelector('#plate-image').naturalWidth > 0"
        )
        dialog.get_by_role("button", name="Close plate").click()
        expect(dialog).not_to_be_visible()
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
    print("Verified chart switching and terminal plate links.")
