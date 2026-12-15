"""Build the interactive atlas from the PDFs and feature index for one chart edition."""

import argparse
import hashlib
import json
import re
import shutil
import subprocess
import sys
from html import escape
from pathlib import Path
from urllib.parse import quote, urlsplit

if __package__:
    from . import atlas_routes
else:
    import atlas_routes

ROOT = Path(__file__).resolve().parents[1]
SITE = ROOT / "site" / "map"
FEATURES = SITE / "features.json"
MARK = ROOT / "src/bleakrock_charts/data/app-icon.svg"
PDFS = {
    "Bleakrock-VFR-Sectional.pdf",
    "Bleakrock-IFR-Enroute.pdf",
    "Bleakrock-Terminal-Charts.pdf",
}

# Keep links shared from the original chart gallery useful.
OLD_LINKS = {
    "enroute.html": "?chart=ifr",
    "terminal.html": "?airport=BS&plate=33-1",
    "diagram.html": "?airport=BS&plate=30-9",
    "departure.html": "?airport=BS&plate=30-3",
}


def read_index(path=FEATURES):
    index = json.loads(Path(path).read_text(encoding="utf-8"))
    if not re.fullmatch(r"v[0-9]+\.[0-9]+\.[0-9]+", index["edition"]):
        raise ValueError("The map must identify its chart edition as vX.Y.Z")
    if not re.fullmatch(r"[0-9]+", str(index["game_build"])):
        raise ValueError("The map must identify a Steam build number")
    # Indexes registered before charts printed an effective date have none.
    if "effective" in index and not re.fullmatch(
        r"\d{4}-\d\d-\d\d", str(index["effective"])
    ):
        raise ValueError("The map must give its effective date as YYYY-MM-DD")
    if set(index["pdfs"]) != PDFS or not index["groups"]:
        raise ValueError("The map needs all three source PDFs and its facility index")
    return index


def verify_edition(index, charts, edition=None, game_build=None):
    if edition is not None and edition != index["edition"]:
        raise ValueError(f"Map edition {index['edition']} differs from {edition}")
    if game_build is not None and str(game_build) != str(index["game_build"]):
        raise ValueError(
            f"Map Steam build {index['game_build']} differs from {game_build}"
        )
    for name, expected in index["pdfs"].items():
        with (charts / name).open("rb") as source:
            actual = hashlib.file_digest(source, "sha256").hexdigest()
        if actual != expected:
            raise ValueError(
                f"{name} differs from the chart used to register map features"
            )


def app_icon(*, rounded=True, maskable=False):
    """Put Folded Range on navy, preserving its original 100-unit icon canvas."""
    # Allow the OS to apply its own corners. The extra inset for maskable
    # icons keeps both lower tips within the central 80%-diameter circle.
    x, y, side = (-14, -10, 128) if maskable else (0, 0, 100)
    radius = 22 if rounded else 0
    paths = (
        MARK.read_text(encoding="utf-8").split(">", 1)[1].strip().removesuffix("</svg>")
    )
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" width="512" height="512" viewBox="{x} {y} {side} {side}">\n'
        f'  <rect x="{x}" y="{y}" width="{side}" height="{side}" rx="{radius}" fill="#102747"/>\n'
        f"  {paths}</svg>\n"
    )


def atlas_template(filename):
    """Inline the selected Lucide icons so nested and offline pages need no icon requests."""
    page = (SITE / filename).read_text(encoding="utf-8")
    source = SITE.parent / "lucide"
    license_text = (source / "LICENSE").read_text(encoding="utf-8").replace("---", "")
    icons = {}
    for path in sorted(source.glob("*.svg")):
        svg = path.read_text(encoding="utf-8")
        icons[path.stem] = svg[svg.index("<svg") :].strip()

    def image(svg):
        svg = svg.replace("currentColor", "#102546")
        return "data:image/svg+xml," + quote(" ".join(svg.split()))

    symbols = []
    for name, svg in icons.items():
        shapes = svg.split(">", 1)[1].removesuffix("</svg>").strip()
        symbols.append(f'<symbol id="i-{name}" viewBox="0 0 24 24">{shapes}</symbol>')
    return (
        page.replace("__LUCIDE_LICENSE__", f"<!-- {license_text.strip()} -->")
        .replace("__THEME__", (SITE / "theme.js").read_text(encoding="utf-8"))
        .replace(
            "__APPEARANCE__", (SITE / "appearance.html").read_text(encoding="utf-8")
        )
        .replace("__LUCIDE_SYMBOLS__", "\n".join(symbols))
        .replace("__MARK__", image(MARK.read_text(encoding="utf-8")))
        .replace("__FAVICON__", image(app_icon()))
        .replace("__SELECT_CHEVRON__", image(icons["chevron-down"]))
        .replace(
            "__DARK_CHEVRON__",
            image(icons["chevron-down"].replace("currentColor", "#e6eef8")),
        )
    )


def write_app_metadata(output, repository, index):
    """One install identity per Pages project, even when added from a deep link."""
    import pymupdf
    from PIL import Image

    shutil.copyfile(MARK, output / "mark.svg")
    (output / "icon.svg").write_text(app_icon(), encoding="utf-8", newline="\n")
    for name, size, svg, transparent in (
        ("mark", 512, MARK.read_bytes(), True),
        ("apple-touch-icon", 180, app_icon(rounded=False).encode(), False),
        ("icon-192", 192, app_icon().encode(), True),
        ("icon-512", 512, app_icon().encode(), True),
        ("icon-maskable", 512, app_icon(rounded=False, maskable=True).encode(), False),
    ):
        with pymupdf.open(stream=svg, filetype="svg") as icon:
            scale = size / icon[0].rect.width
            pixels = icon[0].get_pixmap(
                matrix=pymupdf.Matrix(scale, scale), alpha=transparent
            )
            # MuPDF returns premultiplied alpha. Convert before saving to avoid
            # dark edges on the snow and on the rounded corners.
            mode = "RGBa" if transparent else "RGB"
            image = Image.frombytes(mode, (size, size), pixels.samples)
            if transparent:
                image = image.convert("RGBA")
        image.save(output / f"{name}.png")
        if name != "mark":
            # Connect 0.3 serves WebP, its only supported image format.
            image.save(output / f"{name}.webp", lossless=True)

    path = output / "manifest.json"
    manifest = json.loads(path.read_text(encoding="utf-8"))
    # Unlike start_url and scope, id resolves against the origin.
    manifest["id"] = urlsplit(atlas_routes.site_url(repository)).path
    path.write_text(
        json.dumps(manifest, indent=2) + "\n", encoding="utf-8", newline="\n"
    )
    airports = [g["airport"] for g in index["groups"] if g["airport"]]
    plates = sum(len(a["plates"]) for a in airports)
    data = {
        "edition": index["edition"],
        "coverage": f"{len(airports)} airports · {plates} terminal plates",
        "links": {s["short_name"]: s["url"] for s in manifest["shortcuts"]},
    }
    (output / "widget-data.json").write_text(
        json.dumps(data) + "\n", encoding="utf-8", newline="\n"
    )


def write_frontend(output, repository, index):
    if not re.fullmatch(r"[\w.-]+/[\w.-]+", repository, flags=re.ASCII):
        raise ValueError("Use OWNER/REPOSITORY for --repository")
    shutil.copytree(
        SITE,
        output,
        dirs_exist_ok=True,
        ignore=shutil.ignore_patterns("index.html", "appearance.html", "theme.js"),
    )
    # A local review may use a fresh sectional with the previous released
    # terminal book. The routed HTML and the downloaded index must agree.
    if read_index(output / "features.json") != index:
        (output / "features.json").write_text(
            json.dumps(index, indent=2) + "\n", encoding="utf-8", newline="\n"
        )
    write_app_metadata(output, repository, index)
    page = atlas_template("index.html")
    if index.get("preview"):
        page = page.replace(
            "__REPOSITORY_URL__/releases/download/__EDITION__/Bleakrock-Pilot-Chart-Pack.zip",
            "__BASE__vfr.pdf",
        )
        page = page.replace("Download chart pack", "Preview sectional")
        page = page.replace(
            "__REPOSITORY_URL__/releases/tag/__EDITION__", "__BASE__vfr.pdf"
        ).replace("Edition __EDITION__", "VFR preview")
    feature_digest = hashlib.sha256((output / "features.json").read_bytes()).hexdigest()
    page = page.replace("__FEATURES_DIGEST__", feature_digest[:12])
    # Pages caches files independently. Bind each HTML build to its own UI
    # assets even when the chart edition stays the same between deploys.
    catalog = SITE / "performance/catalog.json"
    page = page.replace(
        "__AIRCRAFT_DIGEST__", hashlib.sha256(catalog.read_bytes()).hexdigest()[:12]
    )
    for name in (
        "manifest.json",
        "apple-touch-icon.png",
        "style.css",
        "theme.css",
        "navdata.js",
        "routes.js",
        "weather.js",
        "moving.css",
        "instruments.css",
        "overlays.css",
        "help.js",
        "help.css",
        "environment.js",
        "atmosphere.js",
        "overlays.js",
        "vertical.js",
        "diagram.js",
        "moving.js",
        "services.js",
        "meteogram.js",
        "instruments.js",
        "survey.json",
        "layers.js",
        "ruler.js",
        "layers.css",
        "connect.js",
        "telemetry.js",
        "telemetry.css",
        "Bleakrock-Connect.zip",
        "performance.js",
        "profile-terrain.bin",
        "profile.js",
        "profile_view.js",
        "flight.js",
        "airport.js",
        "app.js",
    ):
        digest = hashlib.sha256((output / name).read_bytes()).hexdigest()[:12]
        page = page.replace(f"__BASE__{name}", f"__BASE__{name}?v={digest}")
    page = page.replace("__REPOSITORY_URL__", f"https://github.com/{repository}")
    page = page.replace("__EDITION__", index["edition"])
    page = page.replace("__GAME_BUILD__", str(index["game_build"]))
    page = page.replace("__EFFECTIVE__", index.get("effective", ""))
    page = page.replace("__COPYRIGHT_YEAR__", index.get("effective", "")[:4])
    routes = atlas_routes.write_routes(
        output,
        repository,
        index,
        page,
        atlas_template("404.html"),
    )
    for filename, query in OLD_LINKS.items():
        target = escape(f"index.html{query}", quote=True)
        (output / filename).write_text(
            '<!doctype html><html lang="en"><meta charset="utf-8">'
            f'<meta http-equiv="refresh" content="0;url={target}">'
            f'<title>Bleakrock charts</title><a href="{target}">Open the chart map</a></html>\n',
            encoding="utf-8",
        )
    (output / ".nojekyll").touch()
    return routes


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--check-pack", type=Path, metavar="PDF_DIRECTORY")
    mode.add_argument("--print-edition", action="store_true")
    mode.add_argument(
        "--charts", type=Path, default=ROOT / "charts", metavar="PDF_DIRECTORY"
    )
    parser.add_argument(
        "--features",
        type=Path,
        default=FEATURES,
        help="feature index to check (default: site/map/features.json)",
    )
    parser.add_argument("--edition")
    parser.add_argument("--game-build")
    parser.add_argument("--output", type=Path, default=ROOT / "_site")
    parser.add_argument("--repository", default="RISCfuture/bleakrock-charts")
    args = parser.parse_args()
    try:
        index = read_index(args.features)
        if args.features.resolve() != FEATURES and not (
            args.check_pack or args.print_edition
        ):
            raise ValueError("--features applies to --check-pack and --print-edition")
        if args.print_edition:
            print(index["edition"])
            return
        charts = (args.check_pack or args.charts).resolve()
        verify_edition(index, charts, args.edition, args.game_build)
        if args.check_pack:
            print(f"Verified map registration sources for {index['edition']}.")
            return
        out = args.output.resolve()
        if (
            out == ROOT
            or out in ROOT.parents
            or out.is_relative_to(ROOT / "site")
            or out == charts
        ):
            raise ValueError("Choose a separate site output directory, such as _site")
        subprocess.run(
            [
                sys.executable,
                str(ROOT / "tools" / "map_assets.py"),
                "--charts",
                str(charts),
                "--output",
                str(out),
            ],
            check=True,
        )
        routes = write_frontend(out, args.repository, index)
        atlas_routes.publish_media(charts, out, index, routes)
        print(f"Built interactive chart map in {out}")
    except (OSError, ValueError, KeyError, subprocess.CalledProcessError) as exc:
        parser.exit(1, f"build_site: {exc}\n")


if __name__ == "__main__":
    main()
