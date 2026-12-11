"""Stage a Bleakrock pilot edition or verify the contents of an existing ZIP."""

import argparse
import hashlib
import io
import re
import stat
import tempfile
from pathlib import Path
from zipfile import BadZipFile, ZipFile, ZipInfo

from pypdf import PdfReader
from pypdf.errors import PyPdfError

GUIDE = Path(__file__).resolve().parents[1] / "pilot" / "README.md"
ARCHIVE = "Bleakrock-Pilot-Chart-Pack.zip"
PDFS = {
    "Bleakrock-VFR-Sectional.pdf": "BLEAKROCK SECTIONAL AERONAUTICAL CHART",
    "Bleakrock-IFR-Enroute.pdf": "BLEAKROCK LOW ALTITUDE ENROUTE CHART",
    "Bleakrock-Terminal-Charts.pdf": "AIRPORT INDEX",
}
REGISTERS = {
    "References/Bleakrock-airway-register.md": "# Bleakrock airway register",
    "References/Bleakrock-terminal-register.md": "# Bleakrock terminal procedure register",
}
MEMBERS = sorted([*PDFS, *REGISTERS, "README.md"])


def guide_bytes(path):
    # A Windows checkout may use CRLF. The guide in the portable edition uses LF.
    return path.read_text(encoding="utf-8").encode("utf-8")


def make_archive(charts, guide):
    stream = io.BytesIO()
    with ZipFile(stream, "w") as archive:
        for name in MEMBERS:
            data = (
                guide
                if name == "README.md"
                else (charts / Path(name).name).read_bytes()
            )
            # Stored members and fixed metadata produce the same bytes on each platform.
            entry = ZipInfo(name, (1980, 1, 1, 0, 0, 0))
            entry.create_system = 3
            entry.external_attr = (stat.S_IFREG | 0o644) << 16
            archive.writestr(entry, data)
    return stream.getvalue()


def check_build(text, build, name):
    builds = re.findall(r"\bbuild\s+(\d+)\b", text, re.IGNORECASE)
    if set(builds) != {build}:
        raise ValueError(f"{name} must identify Steam build {build}")


def verify(data, guide):
    with ZipFile(io.BytesIO(data)) as archive:
        if sorted(archive.namelist()) != MEMBERS:
            raise ValueError(
                "ZIP must contain exactly the three charts, two registers and README.md"
            )
        for entry in archive.infolist():
            kind = stat.S_IFMT(entry.external_attr >> 16)
            if kind not in (0, stat.S_IFREG):
                raise ValueError(f"{entry.filename} must be a regular file")
        files = {name: archive.read(name) for name in MEMBERS}

    if files["README.md"] != guide:
        raise ValueError("README.md differs from the pilot guide in this checkout")
    text = guide.decode("utf-8")
    match = re.search(r"\bSteam build \*\*(\d+)\*\*", text)
    if not match:
        raise ValueError("missing Steam build in pilot/README.md")
    build = match[1]
    links = re.findall(r"\]\(([^)]+)\)", text)
    local_links = {
        url for url in links if not url.startswith(("https://", "http://", "#"))
    }
    if local_links != set(MEMBERS) - {"README.md"}:
        raise ValueError(
            "pilot guide links must resolve to the five chart and register files"
        )
    for name, heading in REGISTERS.items():
        text = files[name].decode("utf-8")
        if not text.startswith(heading + "\n") and not text.startswith(
            heading + "\r\n"
        ):
            raise ValueError(f"{name} has the wrong register heading")
        check_build(text, build, name)
    for name, title in PDFS.items():
        pdf = PdfReader(io.BytesIO(files[name]), strict=True)
        pages = len(pdf.pages)
        terminal = title == "AIRPORT INDEX"
        if pages < 1 or (terminal and pages < 2) or (not terminal and pages != 1):
            raise ValueError(f"{name} has an unexpected page count ({pages})")
        first_page = " ".join(pdf.pages[0].extract_text().upper().split())
        if title not in first_page or "SIMULATION ONLY" not in first_page:
            raise ValueError(f"{name} is missing its chart title or simulation notice")
        if terminal:
            check_build(first_page, build, name)
    return build, {name: files[name] for name in PDFS}


def write_assets(out, archive, pdfs):
    assets = {ARCHIVE: archive, **pdfs}
    checksums = "".join(
        f"{hashlib.sha256(assets[name]).hexdigest()}  {name}\n"
        for name in sorted(assets)
    )
    assets["SHA256SUMS"] = checksums.encode("ascii")
    out.parent.mkdir(parents=True, exist_ok=True)
    if out.exists():
        if out.is_dir() and {item.name for item in out.iterdir()} == set(assets):
            if all(
                (out / name).is_file() and (out / name).read_bytes() == data
                for name, data in assets.items()
            ):
                return
        raise ValueError(
            f"existing edition differs at {out}. Choose a new output directory"
        )
    with tempfile.TemporaryDirectory(dir=out.parent) as tmp:
        stage = Path(tmp) / "edition"
        stage.mkdir()
        for name, data in assets.items():
            (stage / name).write_bytes(data)
        stage.rename(out)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    stage = sub.add_parser("stage", help="package the generator output")
    stage.add_argument(
        "--charts",
        type=Path,
        required=True,
        help="directory with the PDFs and registers",
    )
    stage.add_argument("--out", type=Path, required=True, help="new edition directory")
    check = sub.add_parser(
        "verify", help="verify a pack and print its Steam build number"
    )
    check.add_argument("zip", type=Path)
    check.add_argument(
        "--out", type=Path, help="also write the verified release assets here"
    )
    check.add_argument(
        "--guide",
        type=Path,
        default=GUIDE,
        help="pilot guide from the edition tag (default: this checkout)",
    )
    args = parser.parse_args()
    try:
        guide = guide_bytes(getattr(args, "guide", GUIDE))
        data = (
            make_archive(args.charts, guide)
            if args.command == "stage"
            else args.zip.read_bytes()
        )
        build, pdfs = verify(data, guide)
        if args.out:
            write_assets(args.out, data, pdfs)
    except (OSError, ValueError, BadZipFile, PyPdfError) as error:
        parser.exit(1, f"edition: {error}\n")
    if args.command == "verify":
        print(build)
    else:
        print(f"{hashlib.sha256(data).hexdigest()}  {args.out / ARCHIVE}")


if __name__ == "__main__":
    main()
