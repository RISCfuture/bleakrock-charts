"""Stage a Bleakrock pilot edition, verify a ZIP and check its effective date."""

import argparse
import datetime as dt
import hashlib
import io
import json
import re
import stat
import sys
import tempfile
from pathlib import Path
from zipfile import BadZipFile, ZipFile, ZipInfo

from pypdf import PdfReader
from pypdf.errors import PyPdfError

ROOT = Path(__file__).resolve().parents[1]
# The release workflow runs this file from a checkout without installing the
# generator. The edition module needs only the standard library.
if str(ROOT / "src") not in sys.path:
    sys.path.append(str(ROOT / "src"))

from bleakrock_charts.edition import printed_editions  # noqa: E402

GUIDE = ROOT / "pilot" / "README.md"
TAG = re.compile(r"v\d+\.\d+\.\d+")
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


def check_build(text, build, name, required=True):
    builds = re.findall(r"\bbuild\s+(\d+)\b", text, re.IGNORECASE)
    if set(builds) != {build} and (required or builds):
        raise ValueError(f"{name} must identify Steam build {build}")


def page_text(page):
    return " ".join(page.extract_text().upper().split())


def check_tag(tag):
    if not TAG.fullmatch(tag or ""):
        raise ValueError(f"Use an edition tag such as v1.0.0, not {tag!r}")
    return tag


def read_editions(texts, tag):
    """Require one released edition line on every page and register.

    ``texts`` maps a location (file and page) to its whitespace-normalized text.
    """
    found = {}
    for where, text in texts.items():
        editions = printed_editions(text)
        if not editions:
            raise ValueError(f"{where} does not print the chart edition")
        if not all(e.published for e in editions):
            raise ValueError(
                f"{where} is a PREVIEW, not a release edition. "
                f"Regenerate with --edition {tag} --effective YYYY-MM-DD"
            )
        for e in editions:
            found.setdefault(e, where)
    if len(found) != 1:
        raise ValueError(
            "The charts print different editions: "
            + "; ".join(f"{e.line()} ({where})" for e, where in found.items())
        )
    return next(iter(found))


def verify(data, guide, tag):
    """Check a pilot ZIP and return its printed edition and the three PDFs."""
    check_tag(tag)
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
    texts = {}
    for name, heading in REGISTERS.items():
        text = files[name].decode("utf-8")
        texts[name] = " ".join(text.split())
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
        first_page = page_text(pdf.pages[0])
        if title not in first_page or "SIMULATION ONLY" not in first_page:
            raise ValueError(f"{name} is missing its chart title or simulation notice")
        for number, page in enumerate(pdf.pages, 1):
            where = f"{name} page {number}" if terminal else name
            texts[where] = page_text(page)
            # A page without the edition line is reported below.
            check_build(texts[where], build, where, required=False)
    edition = read_editions(texts, tag)
    if edition.tag != tag:
        raise ValueError(
            f"The charts print revision {edition.revision}, not {tag}. "
            f"Regenerate with --edition {tag}"
        )
    if edition.build != build:
        raise ValueError(
            f"The charts print build {edition.build}, but the pilot guide names {build}"
        )
    return edition, {name: files[name] for name in PDFS}


def pdf_edition(charts, tag):
    """The edition printed on the three PDFs in a directory of verified assets."""
    texts = {}
    for name in PDFS:
        pdf = PdfReader(charts / name, strict=True)
        for number, page in enumerate(pdf.pages, 1):
            texts[f"{name} page {number}"] = page_text(page)
    edition = read_editions(texts, tag)
    if edition.tag != tag:
        raise ValueError(f"The charts print revision {edition.revision}, not {tag}")
    return edition


def utc_today():
    return dt.datetime.now(dt.timezone.utc).date()


def release_date(release, today=None):
    """The date GitHub gives a release: its publication date in UTC.

    ``release`` is the REST API release object. A draft is dated when the
    workflow publishes it, which is today in UTC.
    """
    if release["draft"]:
        return today or utc_today()
    published = dt.datetime.fromisoformat(
        release["published_at"].replace("Z", "+00:00")
    )
    return published.astimezone(dt.timezone.utc).date()


def check_release_date(edition, release, today=None):
    """Require the printed effective date to be the release's publication date."""
    expected = release_date(release, today)
    if edition.effective == expected:
        return expected
    printed = edition.effective.isoformat()
    if release["draft"]:
        raise ValueError(
            f"The charts are effective {printed}, but GitHub would publish "
            f"{edition.tag} today, {expected.isoformat()} (UTC). Regenerate with "
            f"--effective {expected.isoformat()} and stage a new pack, or publish on "
            f"{printed} (UTC)"
        )
    raise ValueError(
        f"The charts are effective {printed}, but GitHub published {edition.tag} "
        f"on {expected.isoformat()} (UTC)"
    )


def read_release(path, tag):
    release = json.loads(Path(path).read_text(encoding="utf-8"))
    if release.get("tag_name") != tag:
        raise ValueError(f"{path} does not describe release {tag}")
    return release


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
    stage.add_argument(
        "--edition",
        required=True,
        metavar="vX.Y.Z",
        help="release tag the charts were generated for",
    )
    check = sub.add_parser(
        "verify", help="verify a pack and print its Steam build number"
    )
    check.add_argument("zip", type=Path)
    check.add_argument(
        "--edition",
        required=True,
        metavar="vX.Y.Z",
        help="release tag the charts must print",
    )
    check.add_argument(
        "--release",
        type=Path,
        help="GitHub REST release JSON: also require the printed effective date to "
        "be its publication date (today in UTC for a draft)",
    )
    check.add_argument(
        "--out", type=Path, help="also write the verified release assets here"
    )
    check.add_argument(
        "--guide",
        type=Path,
        default=GUIDE,
        help="pilot guide from the edition tag (default: this checkout)",
    )
    dated = sub.add_parser(
        "release-date",
        help="check that verified PDFs are effective on a release's publication date",
    )
    dated.add_argument("charts", type=Path, help="directory of verified release assets")
    dated.add_argument("--edition", required=True, metavar="vX.Y.Z")
    dated.add_argument("--release", type=Path, required=True)
    args = parser.parse_args()
    try:
        if args.command == "release-date":
            check_tag(args.edition)
            release = read_release(args.release, args.edition)
            check_release_date(pdf_edition(args.charts, args.edition), release)
            return
        guide = guide_bytes(getattr(args, "guide", GUIDE))
        data = (
            make_archive(args.charts, guide)
            if args.command == "stage"
            else args.zip.read_bytes()
        )
        edition, pdfs = verify(data, guide, args.edition)
        if getattr(args, "release", None):
            check_release_date(edition, read_release(args.release, args.edition))
        if args.out:
            write_assets(args.out, data, pdfs)
    except (OSError, ValueError, KeyError, BadZipFile, PyPdfError) as error:
        parser.exit(1, f"edition: {error}\n")
    if args.command == "verify":
        print(edition.build)
    else:
        print(f"{hashlib.sha256(data).hexdigest()}  {args.out / ARCHIVE}")
        print(
            f"{edition.line()}: publish on {edition.effective.isoformat()} (UTC)",
            file=sys.stderr,
        )


if __name__ == "__main__":
    main()
