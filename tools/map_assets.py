"""Build the atlas tile pyramids and individual terminal plates from a release."""

import argparse
import hashlib
import json
import math
import secrets
from pathlib import Path
from tempfile import TemporaryDirectory

import pymupdf
from PIL import Image

if __package__:
    from . import night_charts
else:
    import night_charts

ROOT = Path(__file__).resolve().parents[1]
FEATURES = ROOT / "site" / "map" / "features.json"
LAYERS = {"vfr": "Bleakrock-VFR-Sectional.pdf", "ifr": "Bleakrock-IFR-Enroute.pdf"}
TERMINAL = "Bleakrock-Terminal-Charts.pdf"
TILE_SIZE = 256
MAX_ZOOM = 5
PLATE_WIDTH = 1584


def registered_frame(page, coordinates, world_bounds):
    """Verify the top-left PDF frame against the actual, oriented basemap image."""
    frame = pymupdf.Rect(coordinates)
    if page.rotation or frame.is_empty or not page.rect.contains(frame):
        raise ValueError("Map frame is outside the unrotated release sheet")
    west, south, east, north = world_bounds
    points_per_metre = 72 / (0.0254 * 250000)
    if not (
        math.isclose(frame.width, (east - west) * points_per_metre, abs_tol=0.01)
        and math.isclose(frame.height, (north - south) * points_per_metre, abs_tol=0.01)
    ):
        raise ValueError("Map frame differs from the published 1:250,000 scale")
    images = page.get_image_info()
    if not images:
        raise ValueError("No terrain image found on the release sheet")
    basemap = max(images, key=lambda image: pymupdf.Rect(image["bbox"]).get_area())
    expected = (frame.width, 0, 0, frame.height, frame.x0, frame.y0)
    if not all(
        math.isclose(a, b, abs_tol=0.01, rel_tol=0)
        for a, b in zip(expected, basemap["transform"], strict=True)
    ):
        raise ValueError("Map frame or orientation differs from the release basemap")
    return frame


def native_size(frame):
    scale = (TILE_SIZE << MAX_ZOOM) / max(frame.width, frame.height)
    return round(frame.width * scale), round(frame.height * scale)


def render_layer(page, frame, target):
    width, height = native_size(frame)
    display = page.get_displaylist()
    for zoom in range(MAX_ZOOM + 1):
        divisor = 1 << (MAX_ZOOM - zoom)
        level_width = math.ceil(width / divisor)
        level_height = math.ceil(height / divisor)
        sx = width / divisor / frame.width
        sy = height / divisor / frame.height
        # Translation places the shared north-west corner on pixel (0, 0).
        matrix = pymupdf.Matrix(sx, 0, 0, sy, -frame.x0 * sx, -frame.y0 * sy)
        columns = []
        for x in range(math.ceil(level_width / TILE_SIZE)):
            column = target / str(zoom) / str(x)
            column.mkdir(parents=True)
            columns.append(column)

        # Render PDF text and linework directly at every scale. Two tile rows
        # fit in memory, with a small overlap for antialiasing at strip edges.
        for top in range(0, level_height, 2 * TILE_SIZE):
            bottom = min(top + 2 * TILE_SIZE, level_height)
            clip = pymupdf.Rect(0, top - 2, level_width, bottom + 2) * ~matrix
            pix = display.get_pixmap(matrix=matrix, clip=clip & frame, alpha=False)
            region = pymupdf.IRect(0, top, level_width, bottom)
            if not pymupdf.IRect(pix.irect).contains(region):
                raise ValueError(
                    f"Rendered strip misses pixels at zoom {zoom}: {region}"
                )
            strip = Image.frombytes("RGB", (pix.width, pix.height), pix.samples_mv)
            for row in range(top, bottom, TILE_SIZE):
                for x, column in enumerate(columns):
                    left = x * TILE_SIZE
                    tile = strip.crop(
                        (
                            left - pix.x,
                            row - pix.y,
                            min(left + TILE_SIZE, level_width) - pix.x,
                            min(row + TILE_SIZE, level_height) - pix.y,
                        )
                    )
                    if tile.size != (TILE_SIZE, TILE_SIZE):
                        padded = Image.new("RGBA", (TILE_SIZE, TILE_SIZE))
                        padded.paste(tile, (0, 0))
                        tile = padded
                    tile.save(
                        column / f"{row // TILE_SIZE}.webp", lossless=True, method=3
                    )
    return width, height


def plate_links(page):
    """Keep printed links clickable when the viewer scales a plate image."""
    links = []
    words = page.get_text("words")
    for link in page.get_links():
        url = link.get("uri", "")
        if not url.startswith("https://"):
            continue
        rect = link["from"] & page.rect
        if rect.is_empty:
            continue
        # Adjacent footer rows can overlap at the font's ascenders and
        # descenders. Test word centers to keep just the linked text.
        label = " ".join(
            word
            for x0, y0, x1, y1, word, *_ in words
            if pymupdf.Point((x0 + x1) / 2, (y0 + y1) / 2) in rect
        )
        links.append(
            {
                "url": url,
                "label": label or url,
                "box": [
                    rect.x0 / page.rect.width,
                    rect.y0 / page.rect.height,
                    rect.width / page.rect.width,
                    rect.height / page.rect.height,
                ],
            }
        )
    return links


def render_plates(source, stage):
    plates = []
    (stage / "plates").mkdir()
    with pymupdf.open(source) as document:
        index = [p for _, title, p in document.get_toc() if title == "Airport index"]
        if index != [1] or len(document) < 2:
            raise ValueError("Expected a terminal book starting with its airport index")
        for number in range(2, len(document) + 1):
            page = document[number - 1]
            pdf = f"plates/{number}.pdf"
            image = f"plates/{number}.webp"
            with pymupdf.open() as single:
                single.insert_pdf(document, from_page=number - 1, to_page=number - 1)
                # insert_pdf copies page links, but no document credits.
                single.set_metadata(
                    {k: document.metadata[k] for k in ("author", "subject")}
                )
                single.save(stage / pdf, garbage=4, deflate=True, no_new_id=True)
            plates.append(
                {
                    "page": number,
                    "pdf": pdf,
                    "image": image,
                    "darkImage": f"plates/{number}-dark.webp",
                    "links": plate_links(page),
                }
            )
        # Export the original single-page PDFs before changing any inks.
        for key in ("image", "darkImage"):
            if key == "darkImage":
                night_charts.recolor(document, "plate")
            for plate in plates:
                page = document[plate["page"] - 1]
                scale = PLATE_WIDTH / page.rect.width
                pix = page.get_pixmap(matrix=pymupdf.Matrix(scale, scale), alpha=False)
                raster = Image.frombytes("RGB", (pix.width, pix.height), pix.samples_mv)
                raster.save(stage / plate[key], lossless=True, method=3)
    return plates


def publish(stage, output):
    # A failed render never touches an earlier build. Preserve unrelated files
    # in the site root and replace only the two generated trees and manifest.
    backup = stage / "previous"
    backup.mkdir()
    replaced = []
    installed = []
    try:
        for name in ("map-tiles", "plates", "map-assets.json"):
            if (output / name).exists():
                (output / name).rename(backup / name)
                replaced.append(name)
            (stage / name).rename(output / name)
            installed.append(name)
    except OSError:
        for name in reversed(installed):
            (output / name).rename(stage / name)
        for name in replaced:
            (backup / name).rename(output / name)
        raise


def build(charts, output, features_path=FEATURES):
    source = json.loads(features_path.read_text(encoding="utf-8"))
    for name in (*LAYERS.values(), TERMINAL):
        with (charts / name).open("rb") as stream:
            if (
                hashlib.file_digest(stream, "sha256").hexdigest()
                != source["pdfs"][name]
            ):
                raise ValueError(
                    f"SHA-256 differs from the reviewed edition for {name}"
                )
    manifest = {
        "edition": source["edition"],
        "gameBuild": source["game_build"],
        "tileSize": TILE_SIZE,
        "maxZoom": MAX_ZOOM,
        "layers": {},
    }
    output.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix=".atlas-", dir=output) as temporary:
        stage = Path(temporary)
        # A Pages rebuild can change the renderer without changing the edition.
        # Keep one cache key for the entire build, including both chart layers.
        tile_root = Path("map-tiles") / secrets.token_hex(8)
        for layer, name in LAYERS.items():
            with pymupdf.open(charts / name) as document:
                if len(document) != 1:
                    raise ValueError(f"Expected one enroute sheet in {name}")
                page = document[0]
                frame = registered_frame(
                    page, source["frame"], source["world_bounds_m"]
                )
                width, height = render_layer(page, frame, stage / tile_root / layer)
                night_charts.recolor(document, layer)
                render_layer(document[0], frame, stage / tile_root / (layer + "-dark"))
            manifest.update(width=width, height=height)
            manifest["layers"][layer] = {
                "tiles": f"{tile_root.as_posix()}/{layer}/{{z}}/{{x}}/{{y}}.webp",
                "darkTiles": f"{tile_root.as_posix()}/{layer}-dark/{{z}}/{{x}}/{{y}}.webp",
            }
        manifest["plates"] = render_plates(charts / TERMINAL, stage)
        (stage / "map-assets.json").write_text(
            json.dumps(manifest, indent=2) + "\n", encoding="utf-8"
        )
        publish(stage, output)
    return manifest


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--charts", required=True, type=Path, help="Release PDF directory"
    )
    parser.add_argument(
        "--output", required=True, type=Path, help="Static site directory"
    )
    parser.add_argument(
        "--features", type=Path, default=FEATURES, help="Reviewed atlas JSON"
    )
    args = parser.parse_args()
    try:
        result = build(args.charts, args.output, args.features)
    except (OSError, ValueError, KeyError) as exc:
        parser.exit(1, f"{parser.prog}: {exc}\n")
    print(
        f"Built {result['edition']} atlas at {result['width']} × {result['height']} px "
        f"and {len(result['plates'])} terminal plates in {args.output}"
    )


if __name__ == "__main__":
    main()
