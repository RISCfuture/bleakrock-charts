"""Package the rendered atlas for the optional, same-origin tablet listener."""

import argparse
import hashlib
import json
import re
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZIP_STORED, ZipFile, ZipInfo

# The tablet listener serves downloads as binary assets. Keep the explicit
# download filename in the HTML and include only this one Windows package.
CONNECT_ZIP = "Bleakrock-Connect.zip"
CONNECT_ASSET = "Bleakrock-Connect.bin"
ROOT_FILES = {
    "index.html",
    "404.html",
    "app.js",
    "connect.js",
    "features.json",
    "map-assets.json",
    "manifest.json",
    "apple-touch-icon.webp",
    "icon-192.webp",
    "icon-512.webp",
    "icon-maskable.webp",
    "vfr.pdf",
    "ifr.pdf",
    "terminal.pdf",
    "profile-terrain.bin",
}
TYPES = {".html", ".css", ".js", ".json", ".bin", ".webp", ".pdf"}


def tablet_manifest(site: Path) -> bytes:
    """The PC hosts the app at / over HTTP, without Windows widget services."""
    manifest = json.loads((site / "manifest.json").read_text(encoding="utf-8"))
    manifest["id"] = "/"
    manifest.pop("widgets", None)
    for icon in manifest["icons"]:
        icon["src"] = icon["src"].removesuffix(".png") + ".webp"
        icon["type"] = "image/webp"
    return json.dumps(manifest, indent=2).encode("utf-8") + b"\n"


def build(site: Path, output: Path) -> Path:
    if not all((site / name).is_file() for name in ROOT_FILES | {CONNECT_ZIP}):
        raise ValueError("Build the complete atlas first")
    output.mkdir(parents=True, exist_ok=True)
    archive = output / "atlas-v1.zip"
    manifest = tablet_manifest(site)
    app_assets = {
        b"manifest.json": manifest,
        b"apple-touch-icon.webp": (site / "apple-touch-icon.webp").read_bytes(),
    }
    with ZipFile(archive, "w", allowZip64=False) as bundle:
        for path in sorted(site.rglob("*")):
            name = path.relative_to(site).as_posix()
            if path.is_symlink():
                raise ValueError(f"Unexpected symlink {name}")
            if name in {"widget.js", "widget.json", "widget-data.json"}:
                continue
            if not path.is_file() or (
                path.suffix not in TYPES and name not in {"vendor/LICENSE", CONNECT_ZIP}
            ):
                continue
            if not re.fullmatch(r"[a-zA-Z0-9_.-]+(?:/[a-zA-Z0-9_.-]+)*", name):
                raise ValueError(f"Unexpected file name {name}")
            data = path.read_bytes()
            if name == CONNECT_ZIP:
                name = CONNECT_ASSET
            elif name == "manifest.json":
                data = manifest
            elif path.suffix == ".html":
                data = data.replace(b"apple-touch-icon.png", b"apple-touch-icon.webp")
                for asset, content in app_assets.items():
                    digest = hashlib.sha256(content).hexdigest()[:12].encode()
                    data = re.sub(
                        re.escape(asset) + rb"\?v=[a-f0-9]+",
                        asset + b"?v=" + digest,
                        data,
                    )
                data = data.replace(
                    f"{CONNECT_ZIP}?v=".encode(), f"{CONNECT_ASSET}?v=".encode()
                )
                data = data.replace(
                    b'<html lang="en"', b'<html lang="en" data-connect="lan"', 1
                )
                if name == "404.html":
                    data = re.sub(rb'href="https://[^/]+/[^/]+/', b'href="/', data)
                if name == "index.html" and b'data-connect="lan"' not in data:
                    raise ValueError("Missing atlas HTML marker")
            entry = ZipInfo(
                name
            )  # Fixed timestamps keep identical builds byte-for-byte stable.
            entry.create_system = 3
            compression = (
                ZIP_STORED if path.suffix in (".webp", ".pdf", ".zip") else ZIP_DEFLATED
            )
            bundle.writestr(entry, data, compress_type=compression)
    if archive.stat().st_size > 160 * 1024 * 1024:
        raise ValueError("Bundle exceeds connector size limit")
    with archive.open("rb") as source:
        digest = hashlib.file_digest(source, "sha256").hexdigest()
    archive.with_suffix(".sha256").write_text(digest + "\n", encoding="ascii")
    return archive


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("site", type=Path)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    print(build(args.site, args.output or args.site))
