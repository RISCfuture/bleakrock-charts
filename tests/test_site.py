import hashlib
import html
import json
import re
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urlsplit

import pytest

from tools import build_site


class AssetLinks(HTMLParser):
    def __init__(self):
        super().__init__()
        self.paths = []

    def handle_starttag(self, tag, attributes):
        attrs = dict(attributes)
        if tag == "script" and "src" in attrs:
            self.paths.append(attrs["src"])
        if tag == "link" and attrs.get("rel") == "stylesheet":
            self.paths.append(attrs["href"])


def test_map_can_be_served_from_repository_subdirectory(tmp_path):
    index = build_site.read_index()
    out = tmp_path / "forked-charts"
    build_site.write_frontend(out, "example/forked-charts", index)
    markup = (out / "index.html").read_text(encoding="utf-8")
    assert "https://github.com/example/forked-charts" in markup
    assert "__EDITION__" not in markup and "__GAME_BUILD__" not in markup
    links = AssetLinks()
    links.feed(markup)
    assert links.paths
    for path in links.paths:
        path = urlsplit(path)
        assert not path.netloc and not path.path.startswith("/")
        assert (out / path.path).is_file()
    assert json.loads((out / "features.json").read_text(encoding="utf-8")) == index
    assert (out / ".nojekyll").is_file()
    for name, query in build_site.OLD_LINKS.items():
        redirect = (out / name).read_text(encoding="utf-8")
        assert f"index.html{query}" in html.unescape(redirect)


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
