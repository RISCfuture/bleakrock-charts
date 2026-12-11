import json
import tempfile
import unittest
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urlsplit

from tools import build_site


class PageLinks(HTMLParser):
    def __init__(self):
        super().__init__()
        self.urls = []
        self.anchors = set()
        self.images = []

    def handle_starttag(self, tag, attributes):
        attrs = dict(attributes)
        if "id" in attrs:
            self.anchors.add(attrs["id"])
        for attribute in ("href", "src"):
            if attribute in attrs:
                self.urls.append(attrs[attribute])
        if tag == "img":
            self.images.append(attrs)


class PreviewSiteTests(unittest.TestCase):
    def setUp(self):
        self.charts = json.loads(
            (build_site.SITE / "library.json").read_text(encoding="utf-8")
        )

    def test_project_site_links_and_images(self):
        manifest = build_site.verify(self.charts)
        repo = "https://github.com/example/island-charts"
        with tempfile.TemporaryDirectory() as tmp:
            output = Path(tmp) / "island-charts"
            build_site.build(self.charts, manifest, output, "example/island-charts")
            pages = {
                sample["page"] for chart in self.charts for sample in chart["previews"]
            }
            self.assertEqual({p.name for p in output.glob("*.html")}, pages)
            for page in pages:
                parser = PageLinks()
                parser.feed((output / page).read_text(encoding="utf-8"))
                self.assertIn(
                    f"{repo}/releases/latest/download/{build_site.PACK_NAME}",
                    parser.urls,
                )
                self.assertIn(f"{repo}/releases/tag/{manifest['edition']}", parser.urls)
                self.assertEqual(len(parser.images), 1)
                self.assertTrue(parser.images[0]["alt"])
                for url in parser.urls:
                    parsed = urlsplit(url)
                    if parsed.scheme:
                        self.assertTrue(url == repo or url.startswith(repo + "/"))
                    elif parsed.path:
                        self.assertFalse(parsed.path.startswith("/"), url)
                        self.assertTrue((output / parsed.path).is_file(), url)
                    else:
                        self.assertIn(parsed.fragment, parser.anchors)

    def test_changed_pdf_requires_fresh_previews(self):
        with tempfile.TemporaryDirectory() as tmp:
            first = self.charts[0]["pdf"]
            (Path(tmp) / first).write_bytes(b"another edition")
            with self.assertRaisesRegex(ValueError, "differs from the preview source"):
                build_site.verify(self.charts, Path(tmp))

    def test_changed_crop_requires_fresh_previews(self):
        self.charts[0]["previews"][0]["crop"][0] += 1
        with self.assertRaisesRegex(ValueError, "after editing the crop"):
            build_site.verify(self.charts)

    def test_preview_tag_must_match_release(self):
        with self.assertRaisesRegex(ValueError, "Preview edition"):
            build_site.verify(self.charts, edition="v0.0.0-test")
