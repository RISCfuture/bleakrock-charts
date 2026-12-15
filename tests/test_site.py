import hashlib
import html
import json
import re
import zipfile
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import unquote, urlsplit
from xml.etree import ElementTree

import pytest
from PIL import Image

from tools import atlas_routes, build_site


class AssetLinks(HTMLParser):
    def __init__(self):
        super().__init__()
        self.paths = []

    def handle_starttag(self, tag, attributes):
        attrs = dict(attributes)
        if tag == "script" and "src" in attrs:
            self.paths.append(attrs["src"])
        if tag == "link" and attrs.get("rel") in {
            "stylesheet",
            "manifest",
            "apple-touch-icon",
        }:
            self.paths.append(attrs["href"])


def test_map_can_be_served_from_repository_subdirectory(tmp_path):
    index = build_site.read_index()
    out = tmp_path / "forked-charts"
    build_site.write_frontend(out, "example/forked-charts", index)
    markup = (out / "index.html").read_text(encoding="utf-8")
    assert "https://github.com/example/forked-charts" in markup
    icon = re.search(r'<link rel="icon" href="([^"]+)"', markup)[1]
    mark = re.search(r'class="brand-mark" src="([^"]+)"', markup)[1]
    missing = (out / "404.html").read_text(encoding="utf-8")
    for uri, name in ((icon, "icon.svg"), (mark, "mark.svg")):
        assert uri in missing
        assert uri.startswith("data:image/svg+xml,")
        assert unquote(uri.split(",", 1)[1]) == " ".join(
            (out / name).read_text().split()
        )
    plain, tile = (
        ElementTree.parse(out / name).getroot() for name in ("mark.svg", "icon.svg")
    )
    assert tile[0].tag.endswith("rect") and float(tile[0].get("rx")) > 0
    assert [p.attrib for p in plain] == [p.attrib for p in tile[1:]]
    assert all(p.tag.endswith("path") for p in plain)
    assert f'© {index["effective"][:4]} <a href="https://tim.codes/"' in markup
    assert ">Tim Morgan</a>" in markup
    assert "__EDITION__" not in markup and "__GAME_BUILD__" not in markup
    symbols = set(re.findall(r'<symbol id="i-([a-z-]+)"', markup))
    assert "circle-question-mark" in symbols and "Lucide Icons" in markup
    assert set(re.findall(r'<use href="#i-([a-z-]+)"', markup)) <= symbols
    for script in build_site.SITE.glob("*.js"):
        assert (
            set(
                re.findall(r'\bicon\("([a-z-]+)"\)', script.read_text(encoding="utf-8"))
            )
            <= symbols
        )
    links = AssetLinks()
    links.feed(markup)
    assert links.paths
    for path in links.paths:
        path = urlsplit(path)
        assert not path.netloc and not path.path.startswith("/")
        assert (out / path.path).is_file()
        if not path.path.startswith("./vendor/"):
            digest = hashlib.sha256((out / path.path).read_bytes()).hexdigest()
            assert path.query == f"v={digest[:12]}"
    assert json.loads((out / "features.json").read_text(encoding="utf-8")) == index
    digest = hashlib.sha256((out / "features.json").read_bytes()).hexdigest()
    assert f'data-features="features.json?v={digest[:12]}"' in markup
    assert (out / ".nojekyll").is_file()
    for name, query in build_site.OLD_LINKS.items():
        redirect = (out / name).read_text(encoding="utf-8")
        assert f"index.html{query}" in html.unescape(redirect)


@pytest.mark.parametrize(
    "repo,app_id", [("forked-charts", "/forked-charts/"), ("example.github.io", "/")]
)
def test_install_assets_and_widget(tmp_path, repo, app_id):
    index = build_site.read_index()
    build_site.write_frontend(tmp_path, f"Example/{repo}", index)
    app = json.loads((tmp_path / "manifest.json").read_text())
    assert app["id"] == app_id and app["display"] == "standalone"
    assert app["scope"] == app["start_url"] == "./"
    assert {i["sizes"] for i in app["icons"]} >= {"192x192", "512x512"}
    (widget,) = app["widgets"]
    card = json.loads((tmp_path / widget["ms_ac_template"]).read_text())
    data = json.loads((tmp_path / widget["data"]).read_text())
    assert data["edition"] == index["edition"]
    assert data["links"] == {
        "VFR": "./vfr/",
        "IFR": "./ifr/",
        "FPL": "./vfr/?fpl=route",
    }
    assert {a["url"] for row in card["body"] for a in row.get("actions", [])} == {
        "${" + name + "}" for name in data["links"]
    }
    assert (tmp_path / "widget.js").is_file()
    for i in app["icons"] + widget["screenshots"]:
        with Image.open(tmp_path / i["src"]) as img:
            assert i["sizes"] == f"{img.width}x{img.height}"
            assert img.format == "PNG"
    for name in ("apple-touch-icon", "icon-192", "icon-512", "icon-maskable"):
        with (
            Image.open(tmp_path / f"{name}.png") as png,
            Image.open(tmp_path / f"{name}.webp") as webp,
        ):
            assert png.mode == webp.mode and png.size == webp.size
            assert png.tobytes() == webp.tobytes()
            if name in {"apple-touch-icon", "icon-maskable"}:
                assert png.mode == "RGB" and png.getpixel((0, 0)) == (16, 39, 71)
            else:
                assert png.mode == "RGBA" and png.getpixel((0, 0))[-1] == 0
            if name == "apple-touch-icon":
                assert png.size == (180, 180)


def test_maskable_icon_keeps_folded_corners_inside_safe_circle(tmp_path):
    build_site.write_frontend(tmp_path, "example/atlas", build_site.read_index())
    app = json.loads((tmp_path / "manifest.json").read_text())
    (icon,) = [i for i in app["icons"] if i.get("purpose") == "maskable"]
    with Image.open(tmp_path / icon["src"]) as tile:
        center = tile.width / 2
        navy = tile.getpixel((0, 0))
        assert tile.getpixel((center, center)) != navy
        for y in range(tile.height):
            for x in range(tile.width):
                if (x + 0.5 - center) ** 2 + (y + 0.5 - center) ** 2 > (
                    0.4 * tile.width
                ) ** 2:
                    assert tile.getpixel((x, y)) == navy


def test_connect_package_has_only_the_mod_and_current_instructions():
    package = build_site.SITE / "Bleakrock-Connect.zip"
    with zipfile.ZipFile(package) as archive:
        assert sorted(archive.namelist()) == ["Mods/BleakrockConnect.dll", "README.md"]
        assert archive.read("Mods/BleakrockConnect.dll").startswith(b"MZ")
        instructions = (build_site.ROOT / "connect/README.md").read_text(
            encoding="utf-8"
        )
        assert (
            archive.read("README.md").decode().splitlines() == instructions.splitlines()
        )


def test_edition_check_rejects_chart_drift(tmp_path):
    index = {"edition": "v1.0.0", "game_build": "27120041", "pdfs": {}}
    for name in build_site.PDFS:
        data = name.encode()
        (tmp_path / name).write_bytes(data)
        index["pdfs"][name] = hashlib.sha256(data).hexdigest()
    build_site.verify_edition(index, tmp_path, "v1.0.0", "27120041")
    with pytest.raises(ValueError, match="Map edition"):
        build_site.verify_edition(index, tmp_path, "v2.0.0")
    with pytest.raises(ValueError, match="Steam build"):
        build_site.verify_edition(index, tmp_path, game_build="1")
    (tmp_path / "Bleakrock-Terminal-Charts.pdf").write_bytes(b"changed")
    with pytest.raises(ValueError, match="differs from the chart"):
        build_site.verify_edition(index, tmp_path)


def test_every_destination_and_alias_has_share_metadata(tmp_path):
    index = build_site.read_index()
    routes = build_site.write_frontend(tmp_path, "Example/my-charts", index)
    # 87 chart destinations, 4 intersections, 18 VPs and the map-point address.
    # Crowe retains its existing airport URL when used as a checkpoint.
    assert len(routes) == 110
    assert {r.path for r in routes if r.path.startswith("vp/")} == {
        "vp/" + p["ident"].lower()
        for p in index["reporting_points"]
        if p["kind"] != "Airport"
    }
    assert len({r.image for r in routes}) == len(routes)
    for route in routes:
        for path in (route.path, *route.aliases):
            directory = tmp_path / path
            html_page = (directory / "index.html").read_text(encoding="utf-8")
            assert "__" not in html_page
            assert f'https://example.github.io/my-charts/{route.path}/"' in html_page
            assert 'property="og:title"' in html_page
            assert (
                'rel="apple-touch-icon"' in html_page and 'rel="manifest"' in html_page
            )
            assert 'name="apple-mobile-web-app-title" content="Bleakrock"' in html_page
            assert 'name="twitter:card" content="summary_large_image"' in html_page
            assert (
                html_page.count("https://example.github.io/my-charts/" + route.image)
                == 2
            )
            assert (
                html.escape(route.detail) in html_page
                and "simulation only" in html_page
            )
            assets = AssetLinks()
            assets.feed(html_page)
            assert all(
                (directory / urlsplit(name).path).is_file() for name in assets.paths
            )
    for path in (
        "airport/Morton",
        "airport/MTN",
        "vor/morton",
        "ndb/mtn",
        "plate/20-9A",
        "fix/tavri",
        "fix/TAVRI",
        "vp/vptcr",
        "vp/VPLNF",
        "point",
    ):
        assert (tmp_path / path / "index.html").exists()
    missing = (tmp_path / "404.html").read_text(encoding="utf-8")
    assert 'type="search"' in missing
    assert "https://example.github.io/my-charts/airport/mtn/" in missing


@pytest.mark.parametrize("field", ["ident", "name", "plate", "page"])
def test_ambiguous_chart_routes_stop_the_build(field):
    index = build_site.read_index()
    a, b = [g["airport"] for g in index["groups"] if g["airport"]["plates"]][:2]
    if field in ("ident", "name"):
        a[field] = b["ident"].lower()
    elif field == "plate":
        a["plates"][0]["index"] = b["plates"][0]["index"].lower()
    else:
        a["plates"][0]["page"] = b["plates"][0]["page"]
    with pytest.raises(ValueError, match="(?i)duplicate"):
        atlas_routes.destinations(index)


def test_reviewed_sources_have_sha256_digests():
    index = build_site.read_index()
    assert all(re.fullmatch(r"[a-f0-9]{64}", value) for value in index["pdfs"].values())
    assert all(Path(name).name == name for name in index["pdfs"])


def test_check_pack_reads_the_feature_index_from_the_edition_tag(tmp_path, monkeypatch):
    index = build_site.read_index()
    charts = tmp_path / "charts"
    charts.mkdir()
    digests = {}
    for name in build_site.PDFS:
        (charts / name).write_bytes(name.encode())
        digests[name] = hashlib.sha256(name.encode()).hexdigest()
    tagged = tmp_path / "edition" / "features.json"
    tagged.parent.mkdir()
    tagged.write_text(
        json.dumps(index | {"edition": "v9.9.9", "pdfs": digests}), encoding="utf-8"
    )
    argv = ["build_site.py", "--check-pack", str(charts), "--features", str(tagged)]
    monkeypatch.setattr(
        "sys.argv", argv + ["--edition", "v9.9.9", "--game-build", "27120041"]
    )
    build_site.main()
    # The committed index does not describe these PDFs.
    monkeypatch.setattr("sys.argv", argv[:3] + ["--edition", "v9.9.9"])
    with pytest.raises(SystemExit):
        build_site.main()
    # --features never replaces the index a deployed site is built from.
    monkeypatch.setattr(
        "sys.argv",
        ["build_site.py", "--charts", str(charts), "--features", str(tagged)],
    )
    with pytest.raises(SystemExit):
        build_site.main()


@pytest.mark.parametrize("edition", ["v1.4.0-rc1", "1.4.0", "v1.4"])
def test_map_requires_a_plain_release_tag(tmp_path, edition):
    index = build_site.read_index() | {"edition": edition}
    path = tmp_path / "features.json"
    path.write_text(json.dumps(index), encoding="utf-8")
    with pytest.raises(ValueError, match="vX.Y.Z"):
        build_site.read_index(path)


def test_map_effective_date_is_optional_but_checked(tmp_path):
    path = tmp_path / "features.json"
    index = build_site.read_index()
    path.write_text(json.dumps(index | {"effective": "2026-12-15"}), encoding="utf-8")
    assert build_site.read_index(path)["effective"] == "2026-12-15"
    path.write_text(json.dumps(index | {"effective": "15 DEC 26"}), encoding="utf-8")
    with pytest.raises(ValueError, match="YYYY-MM-DD"):
        build_site.read_index(path)
