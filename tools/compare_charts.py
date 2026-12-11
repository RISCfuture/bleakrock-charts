"""Compare a fresh render with a known-good chart edition after a code refactor.

Each chart prints its edition (revision, effective date and game build). A new
render of an unchanged chart differs from a published edition in that line
only, so the comparison masks the line and reports its text separately.
"""

import argparse
import re
from pathlib import Path

import pymupdf

# The parts of the printed edition line: REV 1.4.0  EFF 15 DEC 26  BUILD 27120041,
# or PREVIEW  NOT FOR RELEASE  BUILD 27120041 without --edition. Plate headings
# repeat the revision and date in Jeppesen's mixed case (Eff 5 Dec 26).
PART = r"REV \d+\.\d+\.\d+|PREVIEW|EFF \d{1,2} [A-Z]{3} \d\d|NOT FOR RELEASE"
EDITION_PARTS = re.compile(PART, re.IGNORECASE)
EDITION_LINE = re.compile(
    rf"(?:{PART})(?:\s+(?:{PART}))*(?:\s+BUILD \d+)?", re.IGNORECASE
)

CHARTS = (
    "Bleakrock-VFR-Sectional.pdf",
    "Bleakrock-IFR-Enroute.pdf",
    "Bleakrock-Terminal-Charts.pdf",
)


def edition_lines(text):
    """The printed edition lines in a page's or register's text."""
    return [" ".join(m[0].split()) for m in EDITION_LINE.finditer(text)]


def without_edition(text):
    return EDITION_LINE.sub("<EDITION>", text)


def edition_areas(page):
    """Page rectangles of the printed edition lines, with room for halos."""
    areas = []
    for match in EDITION_LINE.finditer(page.get_text()):
        # Text extraction can break one printed line into several.
        line = " ".join(match[0].split())
        pieces = [" ".join(p.split()) for p in match[0].splitlines() if p.strip()]
        parts = {line, *pieces, *EDITION_PARTS.findall(line)}
        build = re.search(r"BUILD \d+", line)
        rects = [r for part in sorted(parts) for r in page.search_for(part)]
        if build:
            # The build is also printed elsewhere. Mask it only beside the line.
            rects += [
                r
                for r in page.search_for(build[0])
                if any(abs(r.y1 - other.y1) < 1 for other in rects)
            ]
        areas += [r + (-2, -2, 2, 2) for r in rects]
    return areas


def ink(page, areas):
    pixmap = page.get_pixmap()
    for area in areas:
        box = area.irect & pixmap.irect
        if not box.is_empty:
            pixmap.set_rect(box, (255,) * pixmap.n)
    return pixmap.digest


def compare_chart(reference, candidate):
    """Compare geometry, text, rendered ink, bookmarks and link targets.

    Return the (reference, candidate) edition lines that differ.
    """
    editions = []
    with pymupdf.open(reference) as before, pymupdf.open(candidate) as after:
        if len(before) != len(after) or before.get_toc() != after.get_toc():
            raise ValueError(f"{reference.name}: page count or bookmarks changed")
        for first, second in zip(before, after):
            where = f"{reference.name}, page {first.number + 1}"
            old, new = first.get_text(), second.get_text()
            if first.rect != second.rect or without_edition(old) != without_edition(
                new
            ):
                raise ValueError(f"{where}: layout or text changed")
            change = (edition_lines(old), edition_lines(new))
            if change[0] != change[1] and change not in editions:
                editions.append(change)
            first_links = [
                (link["from"], link.get("page")) for link in first.get_links()
            ]
            second_links = [
                (link["from"], link.get("page")) for link in second.get_links()
            ]
            if first_links != second_links:
                raise ValueError(f"{where}: navigation links changed")
            areas = edition_areas(first) + edition_areas(second)
            if ink(first, areas) != ink(second, areas):
                raise ValueError(f"{where}: rendered image changed")
    return editions


def describe(change):
    before, after = (", ".join(lines) or "none" for lines in change)
    return f"edition line {before} -> {after}"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("reference", type=Path, help="Previous chart pack directory")
    parser.add_argument("candidate", type=Path, help="Generator output directory")
    args = parser.parse_args()
    for chart in CHARTS:
        editions = compare_chart(args.reference / chart, args.candidate / chart)
        print(f"Matched {chart}")
        for change in editions:
            print(f"  Ignored {describe(change)}")
    for name in ("Bleakrock-airway-register.md", "Bleakrock-terminal-register.md"):
        original = (args.reference / "References" / name).read_text(encoding="utf-8")
        generated = (args.candidate / name).read_text(encoding="utf-8")
        if without_edition(original) != without_edition(generated):
            raise ValueError(f"{name}: register changed")
        print(f"Matched {name}")
        change = (edition_lines(original), edition_lines(generated))
        if change[0] != change[1]:
            print(f"  Ignored {describe(change)}")


if __name__ == "__main__":
    main()
