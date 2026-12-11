import hashlib
import io
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch
from zipfile import ZipFile

from reportlab.pdfgen.canvas import Canvas

from tools import edition

LINE = "REV 1.0.0  EFF 15 DEC 26  BUILD {build}"


def chart(path, title, build="12345", line=LINE):
    pdf = Canvas(str(path))
    pdf.drawString(10, 100, f"{title} SIMULATION ONLY")
    pdf.drawString(10, 20, line.format(build=build))
    if title == "AIRPORT INDEX":
        pdf.drawString(10, 80, f"BUILD {build}")
        pdf.showPage()
        pdf.drawString(10, 100, "Airport diagram")
        pdf.drawString(10, 20, line.format(build=build))
    pdf.save()


class PilotEditionTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.directory = Path(temp.name)
        self.charts = self.directory / "charts"
        self.charts.mkdir()
        self.guide = (
            b"Steam build **12345**\n"
            + "\n".join(
                f"[Open]({name})" for name in (*edition.PDFS, *edition.REGISTERS)
            ).encode()
        )
        for name, title in edition.PDFS.items():
            chart(self.charts / name, title)
        for name, heading in edition.REGISTERS.items():
            (self.charts / Path(name).name).write_text(
                f"{heading}\n\nChart edition {LINE.format(build='12345')}.\n\n"
                "Deadstick game build 12345.\n",
                encoding="utf-8",
            )

    def pack(self):
        return edition.make_archive(self.charts, self.guide)

    def test_deterministic_pack_and_release_checksums(self):
        first = self.pack()
        (self.charts / "local-cache.json").write_text("{}")
        self.assertEqual(first, self.pack())
        printed, pdfs = edition.verify(first, self.guide, "v1.0.0")
        self.assertEqual(printed.build, "12345")
        out = self.directory / "release"
        edition.write_assets(out, first, pdfs)
        edition.write_assets(out, first, pdfs)
        for line in (out / "SHA256SUMS").read_text().splitlines():
            digest, name = line.split("  ")
            self.assertEqual(
                digest, hashlib.sha256((out / name).read_bytes()).hexdigest()
            )
        self.assertEqual(
            {p.name for p in out.iterdir()},
            {*edition.PDFS, edition.ARCHIVE, "SHA256SUMS"},
        )
        (out / "SHA256SUMS").write_bytes(b"previous release")
        with self.assertRaisesRegex(ValueError, "existing edition differs"):
            edition.write_assets(out, first, pdfs)
        self.assertEqual((out / "SHA256SUMS").read_bytes(), b"previous release")

    def test_unexpected_archive_member(self):
        stream = io.BytesIO(self.pack())
        with ZipFile(stream, "a") as archive:
            archive.writestr("../extra.txt", "file")
        with self.assertRaisesRegex(ValueError, "exactly"):
            edition.verify(stream.getvalue(), self.guide, "v1.0.0")

    def test_packed_guide_matches_the_checkout(self):
        with self.assertRaisesRegex(ValueError, "differs from the pilot guide"):
            edition.verify(self.pack(), self.guide + b"\nUpdated guidance", "v1.0.0")

    def test_guide_link_must_resolve(self):
        self.guide = self.guide.replace(b"References/", b"WrongFolder/")
        with self.assertRaisesRegex(ValueError, "links must resolve"):
            edition.verify(self.pack(), self.guide, "v1.0.0")

    def test_register_build_matches_guide(self):
        name = next(iter(edition.REGISTERS))
        register = self.charts / Path(name).name
        register.write_bytes(register.read_bytes().replace(b"12345", b"54321"))
        with self.assertRaisesRegex(ValueError, "must identify Steam build 12345"):
            edition.verify(self.pack(), self.guide, "v1.0.0")

    def test_terminal_pdf_build_matches_guide(self):
        chart(
            self.charts / "Bleakrock-Terminal-Charts.pdf", "AIRPORT INDEX", build="9988"
        )
        with self.assertRaisesRegex(ValueError, "must identify Steam build 12345"):
            edition.verify(self.pack(), self.guide, "v1.0.0")

    def test_swapped_pdf_is_detected(self):
        wrong_pdf = (self.charts / "Bleakrock-IFR-Enroute.pdf").read_bytes()
        (self.charts / "Bleakrock-VFR-Sectional.pdf").write_bytes(wrong_pdf)
        with self.assertRaisesRegex(ValueError, "chart title"):
            edition.verify(self.pack(), self.guide, "v1.0.0")

    def test_verify_command_reads_the_guide_from_the_edition_tag(self):
        archive = self.directory / edition.ARCHIVE
        archive.write_bytes(self.pack())
        tagged = self.directory / "edition" / "pilot" / "README.md"
        tagged.parent.mkdir(parents=True)
        tagged.write_bytes(self.guide)
        argv = ["edition.py", "verify", str(archive), "--edition", "v1.0.0"]
        argv += ["--guide", str(tagged)]
        output = io.StringIO()
        with patch.object(sys, "argv", argv), redirect_stdout(output):
            edition.main()
        self.assertEqual(output.getvalue(), "12345\n")
        tagged.write_bytes(self.guide + b"\nA later main-branch guide")
        with patch.object(sys, "argv", argv), self.assertRaises(SystemExit) as exit:
            edition.main()
        self.assertEqual(exit.exception.code, 1)
