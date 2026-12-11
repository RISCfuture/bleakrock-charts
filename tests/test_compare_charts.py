import sys

import pymupdf
import pytest

from tools import compare_charts

REGISTERS = ("Bleakrock-airway-register.md", "Bleakrock-terminal-register.md")


def chart(path, text, created="D:20260101000000Z", link=True):
    with pymupdf.open() as document:
        for number in range(2):
            page = document.new_page(width=200, height=200)
            page.insert_text((20, 40), f"{text} {number + 1}")
        if link:
            document[0].insert_link(
                {
                    "kind": pymupdf.LINK_GOTO,
                    "from": pymupdf.Rect(10, 10, 80, 50),
                    "page": 1,
                }
            )
        document.set_toc([[1, "Airport index", 1], [1, "Airport", 2]])
        document.set_metadata({"creationDate": created, "modDate": created})
        document.save(path)


def pack(directory, created, nested=True, register="# Register\n"):
    directory.mkdir()
    for name in compare_charts.CHARTS:
        chart(directory / name, "CHART", created=created)
    registers = directory / "References" if nested else directory
    registers.mkdir(exist_ok=True)
    for name in REGISTERS:
        (registers / name).write_text(register, encoding="utf-8")
    return directory


def run(monkeypatch, reference, candidate):
    monkeypatch.setattr(sys, "argv", ["compare_charts", str(reference), str(candidate)])
    compare_charts.main()


def test_identical_render_matches_despite_new_timestamps(tmp_path):
    first, second = tmp_path / "a.pdf", tmp_path / "b.pdf"
    chart(first, "CHART", created="D:20250101000000Z")
    chart(second, "CHART", created="D:20261211120000Z")
    assert first.read_bytes() != second.read_bytes()
    compare_charts.compare_chart(first, second)


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({"text": "OTHER"}, "layout or text changed"),
        ({"link": False}, "navigation links changed"),
    ],
)
def test_changed_render_is_reported(tmp_path, change, message):
    first, second = tmp_path / "a.pdf", tmp_path / "b.pdf"
    chart(first, "CHART")
    chart(second, **({"text": "CHART"} | change))
    with pytest.raises(ValueError, match=message):
        compare_charts.compare_chart(first, second)


def test_changed_bookmarks_are_reported(tmp_path):
    first, second = tmp_path / "a.pdf", tmp_path / "b.pdf"
    chart(first, "CHART")
    chart(second, "CHART")
    with pymupdf.open(second) as document:
        document.set_toc([[1, "Airport index", 1]])
        document.saveIncr()
    with pytest.raises(ValueError, match="page count or bookmarks changed"):
        compare_charts.compare_chart(first, second)


def test_changed_ink_without_text_is_reported(tmp_path):
    first, second = tmp_path / "a.pdf", tmp_path / "b.pdf"
    chart(first, "CHART")
    chart(second, "CHART")
    with pymupdf.open(second) as document:
        document[1].draw_line((10, 150), (190, 150))
        document.saveIncr()
    with pytest.raises(ValueError, match="rendered image changed"):
        compare_charts.compare_chart(first, second)


def test_packs_match_published_layout_against_generator_output(tmp_path, monkeypatch):
    reference = pack(tmp_path / "published", "D:20250101000000Z")
    candidate = pack(tmp_path / "generated", "D:20261211120000Z", nested=False)
    run(monkeypatch, reference, candidate)


def test_changed_register_is_reported(tmp_path, monkeypatch):
    reference = pack(tmp_path / "published", "D:20250101000000Z")
    candidate = pack(
        tmp_path / "generated", "D:20250101000000Z", nested=False, register="# New\n"
    )
    with pytest.raises(ValueError, match="register changed"):
        run(monkeypatch, reference, candidate)


def edition_chart(path, line, extra=None):
    with pymupdf.open() as document:
        page = document.new_page(width=300, height=200)
        page.insert_text((20, 40), "CHART BUILD 27120041")
        page.insert_text((20, 180), line, fontsize=6)
        if extra:
            page.insert_text((20, 100), extra)
        document.save(path)


RELEASED = "REV 1.3.0  EFF 01 NOV 26  BUILD 27120041"
PREVIEWED = "PREVIEW  NOT FOR RELEASE  BUILD 27120041"


def test_edition_line_change_is_reported_separately(tmp_path):
    first, second = tmp_path / "a.pdf", tmp_path / "b.pdf"
    edition_chart(first, RELEASED)
    edition_chart(second, PREVIEWED)
    assert compare_charts.compare_chart(first, second) == [
        ([" ".join(RELEASED.split())], [" ".join(PREVIEWED.split())])
    ]
    assert compare_charts.compare_chart(first, first) == []


def test_edition_mask_keeps_other_changes(tmp_path):
    first, second, third = (tmp_path / f"{n}.pdf" for n in "abc")
    edition_chart(first, RELEASED)
    edition_chart(second, PREVIEWED, extra="NEW LABEL")
    with pytest.raises(ValueError, match="layout or text changed"):
        compare_charts.compare_chart(first, second)
    edition_chart(third, PREVIEWED)
    with pymupdf.open(third) as document:
        document[0].draw_line((200, 100), (290, 100))
        document.saveIncr()
    with pytest.raises(ValueError, match="rendered image changed"):
        compare_charts.compare_chart(first, third)


def test_register_edition_line_is_ignored(tmp_path, monkeypatch, capsys):
    reference = pack(
        tmp_path / "published",
        "D:20250101000000Z",
        register=f"# Register\n\nChart edition {RELEASED}.\n",
    )
    candidate = pack(
        tmp_path / "generated",
        "D:20250101000000Z",
        nested=False,
        register=f"# Register\n\nChart edition {PREVIEWED}.\n",
    )
    run(monkeypatch, reference, candidate)
    assert "Ignored edition line REV 1.3.0" in capsys.readouterr().out


def test_mixed_case_plate_heading_date_is_masked(tmp_path):
    first, second = tmp_path / "a.pdf", tmp_path / "b.pdf"
    for path, heading, line in (
        (first, "REV 1.3.0 Eff 1 Nov 26", RELEASED),
        (second, "PREVIEW Not for release", PREVIEWED),
    ):
        edition_chart(path, line, extra=heading)
    assert len(compare_charts.compare_chart(first, second)) == 1
