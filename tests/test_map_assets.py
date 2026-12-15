import hashlib
import io
import json
import math
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import pymupdf
from PIL import Image, ImageChops

from tools import map_assets


class AtlasAssetsTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.output = self.root / "site"
        self.features = self.root / "features.json"
        self.frame = pymupdf.Rect(42, 9, 102, 109)

        terrain = Image.new("RGB", (6, 10), "turquoise")
        terrain.paste("navy", (0, 5, 6, 10))
        png = io.BytesIO()
        terrain.save(png, "PNG")
        for layer, name in map_assets.LAYERS.items():
            with pymupdf.open() as sheet:
                page = sheet.new_page(width=112, height=128)
                page.draw_rect(page.rect, fill=(1, 0, 0))
                page.insert_image(self.frame, stream=png.getvalue())
                page.insert_text((46, 64), layer.upper(), fontsize=10)
                sheet.save(self.root / name)
        with pymupdf.open() as book:
            for title in ("Airport index", "Airport diagram", "Departure"):
                book.new_page(width=120, height=180).insert_text((5, 30), title)
            book.set_metadata({"author": "Tim Morgan", "subject": "Chart updates"})
            for page in book:
                page.insert_link(
                    {
                        "kind": pymupdf.LINK_URI,
                        "from": pymupdf.Rect(10, 150, 110, 160),
                        "uri": "https://riscfuture.github.io/bleakrock-charts/",
                    }
                )
            book.set_toc(
                [
                    [1, "Airport index", 1],
                    [1, "Airport diagram", 2],
                    [1, "Departure", 3],
                ]
            )
            book.save(self.root / map_assets.TERMINAL)
        metres_per_point = 0.0254 * 250000 / 72
        self.metadata = {
            "edition": "v1.0.0",
            "game_build": "123",
            "frame": list(self.frame),
            "world_bounds_m": [0, 0, 60 * metres_per_point, 100 * metres_per_point],
            "pdfs": {
                p.name: hashlib.sha256(p.read_bytes()).hexdigest()
                for p in self.root.glob("*.pdf")
            },
        }
        self.features.write_text(json.dumps(self.metadata), encoding="utf-8")

    @patch.object(map_assets, "MAX_ZOOM", 2)
    @patch.object(map_assets, "PLATE_WIDTH", 240)
    def test_bounds_tiles_plate_assets_and_rebuild(self):
        self.output.mkdir()
        (self.output / "index.html").write_text("library", encoding="utf-8")
        manifest = map_assets.build(self.root, self.output, self.features)
        self.assertEqual(
            manifest, json.loads((self.output / "map-assets.json").read_text())
        )
        self.assertEqual((manifest["width"], manifest["height"]), (614, 1024))
        self.assertEqual((manifest["tileSize"], manifest["maxZoom"]), (256, 2))
        self.assertEqual(
            (manifest["edition"], manifest["gameBuild"]), ("v1.0.0", "123")
        )
        for layer in ("vfr", "ifr"):
            template = manifest["layers"][layer]["tiles"]
            dark = manifest["layers"][layer]["darkTiles"]
            self.assertNotEqual(template, dark)
            with pymupdf.open(self.root / map_assets.LAYERS[layer]) as source:
                for zoom in range(3):
                    divisor = 1 << (2 - zoom)
                    sx, sy = 614 / divisor / 60, 1024 / divisor / 100
                    matrix = pymupdf.Matrix(sx, 0, 0, sy, -42 * sx, -9 * sy)
                    pix = source[0].get_pixmap(matrix=matrix, clip=self.frame)
                    expected = Image.frombytes(
                        "RGB", (pix.width, pix.height), pix.samples
                    )
                    stitched = Image.new("RGB", expected.size)
                    for x in range(math.ceil(pix.width / 256)):
                        for y in range(math.ceil(pix.height / 256)):
                            with Image.open(
                                self.output / dark.format(z=zoom, x=x, y=y)
                            ) as night:
                                self.assertEqual(night.size, (256, 256))
                            with Image.open(
                                self.output / template.format(z=zoom, x=x, y=y)
                            ) as tile:
                                self.assertEqual(tile.size, (256, 256))
                                stitched.paste(tile, (x * 256, y * 256))
                                if x * 256 + 256 > pix.width:
                                    self.assertEqual(tile.getpixel((255, 0))[3], 0)
                    self.assertIsNone(
                        ImageChops.difference(stitched, expected).getbbox()
                    )
        self.assertEqual([p["page"] for p in manifest["plates"]], [2, 3])
        for plate, title in zip(
            manifest["plates"], ("Airport diagram", "Departure"), strict=True
        ):
            with pymupdf.open(self.output / plate["pdf"]) as extracted:
                self.assertEqual(len(extracted), 1)
                self.assertEqual(extracted[0].get_text().strip(), title)
                self.assertEqual(extracted.metadata["author"], "Tim Morgan")
                self.assertEqual(extracted.metadata["subject"], "Chart updates")
                self.assertEqual(
                    extracted[0].get_links()[0]["uri"],
                    "https://riscfuture.github.io/bleakrock-charts/",
                )
            with Image.open(self.output / plate["image"]) as image:
                self.assertEqual(image.size, (240, 360))
                self.assertEqual(image.getpixel((0, 0)), (255, 255, 255))
            with Image.open(self.output / plate["darkImage"]) as dark_image:
                self.assertEqual(dark_image.size, (240, 360))
                self.assertEqual(dark_image.getpixel((0, 0)), (0, 0, 0))
        self.assertFalse((self.output / "plates/1.pdf").exists())
        original_plate = (self.output / "plates/2.pdf").read_bytes()
        (self.output / "plates/obsolete.pdf").touch()
        rebuilt = map_assets.build(self.root, self.output, self.features)
        for layer in map_assets.LAYERS:
            old = self.output / manifest["layers"][layer]["tiles"].format(z=0, x=0, y=0)
            new = self.output / rebuilt["layers"][layer]["tiles"].format(z=0, x=0, y=0)
            self.assertNotEqual(old, new)
            self.assertFalse(old.exists())
            self.assertTrue(new.is_file())
        self.assertEqual((self.output / "plates/2.pdf").read_bytes(), original_plate)
        self.assertFalse((self.output / "plates/obsolete.pdf").exists())
        self.assertEqual((self.output / "index.html").read_text(), "library")

    def test_digest_each_release_pdf_before_rendering(self):
        for name in self.metadata["pdfs"]:
            with self.subTest(pdf=name):
                changed = self.metadata | {
                    "pdfs": self.metadata["pdfs"] | {name: "bad"}
                }
                self.features.write_text(json.dumps(changed), encoding="utf-8")
                with self.assertRaisesRegex(ValueError, f"SHA-256.*{name}"):
                    map_assets.build(self.root, self.output, self.features)
                self.assertFalse(self.output.exists())

    def test_misregistered_frame_and_scale(self):
        for bounds, frame, error in (
            ([0, 0, 60, 100], self.frame, "scale"),
            (self.metadata["world_bounds_m"], [41, 9, 101, 109], "basemap"),
        ):
            with self.subTest(error=error):
                with pymupdf.open(self.root / map_assets.LAYERS["ifr"]) as doc:
                    with self.assertRaisesRegex(ValueError, error):
                        map_assets.registered_frame(doc[0], frame, bounds)
