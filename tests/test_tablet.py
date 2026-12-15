"""Offline tablet packaging and connector checks with no game or LAN access."""

import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path
from zipfile import ZipFile

import pytest

from tools import atlas_bundle


def make_bundle(tmp_path):
    site = tmp_path / "website"
    site.mkdir()
    for name in atlas_bundle.ROOT_FILES:
        (site / name).write_bytes(b"test")
    (site / "index.html").write_bytes(
        b'<html lang="en"><link rel="manifest" href="./manifest.json?v=123">'
        b'<link rel="apple-touch-icon" href="./apple-touch-icon.png?v=abc"></html>'
    )
    (site / "manifest.json").write_text(
        (Path(__file__).resolve().parents[1] / "site/map/manifest.json").read_text()
    )
    for asset in ("widget-data.json", "widget.js", "widget.json"):
        (site / asset).write_bytes(b"public only")
    (site / "ifr").mkdir()
    (site / "ifr/index.html").write_bytes(
        b'<html lang="en"><a href="../Bleakrock-Connect.zip?v=abc" download="Bleakrock-Connect.zip">Download ZIP</a></html>'
    )
    (site / "Bleakrock-Connect.zip").write_bytes(b"mod package")
    (site / "another.zip").write_bytes(b"not on tablet")
    (site / "test.dsg").write_bytes(b"not on tablet")
    return atlas_bundle.build(site, site)


def test_offline_bundle_is_repeatable_and_marks_only_tablet_html(tmp_path):
    archive = make_bundle(tmp_path)
    digest = archive.with_suffix(".sha256").read_text().strip()
    assert hashlib.sha256(archive.read_bytes()).hexdigest() == digest
    with ZipFile(archive) as z:
        assert set(z.namelist()) == atlas_bundle.ROOT_FILES | {
            "ifr/index.html",
            atlas_bundle.CONNECT_ASSET,
        }
        manifest = json.loads(z.read("manifest.json"))
        assert manifest["id"] == "/" and "widgets" not in manifest
        for icon in manifest["icons"]:
            assert icon["type"] == "image/webp"
            assert icon["src"].endswith(".webp") and icon["src"] in z.namelist()
        for asset in ("manifest.json", "apple-touch-icon.webp"):
            version = hashlib.sha256(z.read(asset)).hexdigest()[:12]
            assert f"./{asset}?v={version}".encode() in z.read("index.html")
        assert z.read(atlas_bundle.CONNECT_ASSET) == b"mod package"
        assert (
            b'href="../Bleakrock-Connect.bin?v=abc" download="Bleakrock-Connect.zip"'
            in z.read("ifr/index.html")
        )
        for name in ("index.html", "ifr/index.html"):
            assert b'data-connect="lan"' in z.read(name)
            assert b"data-connect" not in (archive.parent / name).read_bytes()
        assert z.read("vfr.pdf") == b"test"
    atlas_bundle.build(archive.parent, archive.parent)
    assert digest == archive.with_suffix(".sha256").read_text().strip()


@pytest.mark.skipif(sys.platform != "win32", reason="Windows connector")
def test_managed_tablet_runtime(tmp_path):
    compiler = (
        Path(os.environ["WINDIR"]) / "Microsoft.NET/Framework64/v4.0.30319/csc.exe"
    )
    src = Path(__file__).resolve().parents[1] / "connect"
    exe = tmp_path / "TabletCheck.exe"
    archive = make_bundle(tmp_path)
    digest = archive.with_suffix(".sha256").read_text().strip()
    subprocess.run(
        [
            str(compiler),
            "/nologo",
            "/warnaserror+",
            "/reference:System.IO.Compression.dll",
            "/out:" + str(exe),
            str(Path(__file__).with_name("TabletCheck.cs")),
            *(
                str(src / name)
                for name in (
                    "Atlas.cs",
                    "Pages.cs",
                    "Bridge.cs",
                    "TabletHost.cs",
                    "TabletQr.cs",
                )
            ),
        ],
        check=True,
    )
    result = subprocess.run(
        [str(exe), str(archive), digest], check=True, capture_output=True
    )
    # Reference matrix for http://10.0.0.1:26774/ independently decoded with ZXing.
    assert (
        hashlib.sha256(result.stdout).hexdigest()
        == "271deddc62756c78cf2736e98575ba502360472907b1c4dc99fe1d9dacff866d"
    )
