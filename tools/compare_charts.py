"""Compare a fresh render with a known-good chart edition after a code refactor."""

import argparse
from pathlib import Path

import pymupdf

CHARTS = (
    "Bleakrock-VFR-Sectional.pdf",
    "Bleakrock-IFR-Enroute.pdf",
    "Bleakrock-Terminal-Charts.pdf",
)


def compare_chart(reference, candidate):
    """Compare geometry, text, rendered ink, bookmarks and link targets."""
    with pymupdf.open(reference) as before, pymupdf.open(candidate) as after:
        if len(before) != len(after) or before.get_toc() != after.get_toc():
            raise ValueError(f"{reference.name}: page count or bookmarks changed")
        for first, second in zip(before, after):
            where = f"{reference.name}, page {first.number + 1}"
            if first.rect != second.rect or first.get_text() != second.get_text():
                raise ValueError(f"{where}: layout or text changed")
            first_links = [
                (link["from"], link.get("page")) for link in first.get_links()
            ]
            second_links = [
                (link["from"], link.get("page")) for link in second.get_links()
            ]
            if first_links != second_links:
                raise ValueError(f"{where}: navigation links changed")
            if first.get_pixmap().digest != second.get_pixmap().digest:
                raise ValueError(f"{where}: rendered image changed")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("reference", type=Path, help="Previous chart pack directory")
    parser.add_argument("candidate", type=Path, help="Generator output directory")
    args = parser.parse_args()
    for chart in CHARTS:
        compare_chart(args.reference / chart, args.candidate / chart)
        print(f"Matched {chart}")
    for name in ("Bleakrock-airway-register.md", "Bleakrock-terminal-register.md"):
        original = args.reference / "References" / name
        generated = args.candidate / name
        if original.read_text(encoding="utf-8") != generated.read_text(
            encoding="utf-8"
        ):
            raise ValueError(f"{name}: register changed")
        print(f"Matched {name}")


if __name__ == "__main__":
    main()
