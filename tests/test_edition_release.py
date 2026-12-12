"""Chart edition options, generator outputs and release-date verification."""

import datetime as dt
import json
import sys
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest
from PIL import Image
from reportlab.pdfgen.canvas import Canvas

from bleakrock_charts import cli
from bleakrock_charts.edition import ChartEdition, parse_date_text, printed_editions
from bleakrock_charts.enroute import generate as enroute
from bleakrock_charts.terminal import generate as terminal
from tools import edition

RELEASE = ChartEdition.create("v1.4.0", "2026-12-15", "27120041")
PREVIEW = ChartEdition.create(None, None, "27120041")


# --- printed line ---------------------------------------------------------


def test_printed_line_reads_back_from_extracted_text():
    wrapped = f"NOTICE {RELEASE.line()} AND\n{PREVIEW.line().replace('  ', chr(10))}"
    assert printed_editions(wrapped) == [RELEASE, PREVIEW]
    assert parse_date_text("05 JAN 27") == dt.date(2027, 1, 5)
    assert ChartEdition.from_json(RELEASE.as_json()) == RELEASE
    assert RELEASE.register_text() == f"Chart edition {RELEASE.line()}."


def test_inconsistent_printed_line_is_rejected():
    with pytest.raises(ValueError, match="Inconsistent"):
        printed_editions("PREVIEW EFF 15 DEC 26 BUILD 1")


# --- command line ---------------------------------------------------------


@pytest.fixture
def captured(monkeypatch):
    seen = []
    for module in (enroute, terminal):
        monkeypatch.setattr(module, "run", seen.append)
    return seen


@pytest.mark.parametrize("command", ["enroute", "terminal"])
def test_cli_passes_edition_options(captured, command):
    cli.main([command, "--edition", "v1.4.0", "--effective", "2026-12-15"])
    args = captured.pop()
    assert ChartEdition.from_args(args, "27120041") == RELEASE
    cli.main([command])
    assert ChartEdition.from_args(captured.pop(), "27120041") == PREVIEW


@pytest.mark.parametrize(
    ("options", "message"),
    [
        (["--edition", "v1.4.0"], "both"),
        (["--effective", "2026-12-15"], "both"),
        (["--edition", "1.4", "--effective", "2026-12-15"], "vX.Y.Z"),
        (["--edition", "v1.4.0", "--effective", "15/12/2026"], "YYYY-MM-DD"),
    ],
)
@pytest.mark.parametrize("command", ["enroute", "terminal"])
def test_cli_rejects_bad_edition_options(captured, capsys, command, options, message):
    with pytest.raises(SystemExit) as exit_info:
        cli.main([command, *options])
    assert exit_info.value.code == 2 and not captured
    err = capsys.readouterr().err
    assert message in err and "Traceback" not in err


def test_survey_has_no_edition():
    with pytest.raises(SystemExit):
        cli.main(["survey", "--game", "g", "--out", "o", "--edition", "v1.0.0"])


# --- generator outputs ----------------------------------------------------


def enroute_cache(directory):
    directory.mkdir()
    (directory / "data.json").write_text(
        json.dumps({"build": "27120041", "airports": []})
    )
    grid = np.zeros((4, 4), dtype=np.float32)
    np.savez(directory / "terrain.npz", elevation=grid, max_elevation=grid)
    Image.new("RGB", (4, 4)).save(directory / "island.png")
    return directory


def test_enroute_sets_the_edition_for_renderers_and_outputs(tmp_path, monkeypatch):
    rendered = []

    def render(kind, data, elev, basemap, file, *rest, maxima=None, published=None):
        rendered.append((kind, data["edition"]))
        file.write_bytes(b"%PDF")
        return []

    def register(path, legs, build):
        path.write_text(
            f"# Bleakrock airway register\n\nDeadstick build {build} · Chart.\n",
            encoding="utf-8",
        )

    monkeypatch.setattr(enroute, "render_chart", render)
    monkeypatch.setattr("bleakrock_charts.reporting.resolve", lambda *args: [])
    monkeypatch.setattr(enroute, "design_airspace", lambda *a, **k: ([], [], 0, 0))
    monkeypatch.setattr(enroute, "design_features", lambda *a: {})
    monkeypatch.setattr(enroute, "write_register", register)
    out = tmp_path / "charts"
    args = SimpleNamespace(
        from_cache=enroute_cache(tmp_path / "cache"),
        source_only=False,
        chart="both",
        terminal_procedures=None,
        out=out,
        dpi=72,
        edition="v1.4.0",
        effective="2026-12-15",
    )
    monkeypatch.setattr(enroute, "files", lambda _: tmp_path / "none")
    enroute.run(args)
    assert rendered == [("vfr", RELEASE), ("ifr", RELEASE)]
    airspace = json.loads((out / "Bleakrock-airspace.json").read_text())
    assert airspace["edition"] == RELEASE.as_json()
    text = (out / "Bleakrock-airway-register.md").read_text(encoding="utf-8")
    assert text.startswith(
        f"# Bleakrock airway register\n\n{RELEASE.register_text()}\n\nDeadstick build"
    )


def test_terminal_sets_the_edition_before_publishing(tmp_path, monkeypatch):
    cache = tmp_path / "cache"
    cache.mkdir()
    (cache / "data.json").write_text(json.dumps({"build": "27120041", "airports": []}))
    ground = tmp_path / "ground.json"
    ground.write_text(json.dumps({"build": "27120041", "airports": {}}))
    air = tmp_path / "air.json"
    air.write_text(json.dumps({"game_build": "27120041"}))
    published = []
    monkeypatch.setattr(terminal, "TerminalTerrain", lambda *a: None)
    monkeypatch.setattr(terminal, "design_approaches", lambda *a: {})
    monkeypatch.setattr(terminal, "design_departures", lambda *a: {})
    monkeypatch.setattr(terminal, "publish", lambda *a: published.append(a[1]))
    args = SimpleNamespace(
        game=None,
        from_cache=cache,
        ground=ground,
        airspace=air,
        out=tmp_path / "charts",
        edition=None,
        effective=None,
    )
    terminal.run(args)
    assert published[0]["edition"] == PREVIEW


def test_terminal_outputs_carry_the_edition(tmp_path, monkeypatch):
    books = []

    def book(path, data, *rest):
        books.append(data["edition"])
        path.write_bytes(b"%PDF")
        return []

    monkeypatch.setattr(terminal, "build_book", book)
    data = {"build": "27120041", "edition": RELEASE}
    ground = {"obstacle_method": "survey"}
    out = tmp_path / "charts"
    terminal.publish(
        out, data, ground, None, {"procedures": [], "screening": []}, {"runways": []}
    )
    assert books == [RELEASE]
    procedures = json.loads((out / "Bleakrock-terminal-procedures.json").read_text())
    assert procedures["edition"] == RELEASE.as_json()
    register = (out / "Bleakrock-terminal-register.md").read_text(encoding="utf-8")
    assert register.splitlines()[2] == RELEASE.register_text()


# --- release verification -------------------------------------------------


def chart(path, title, line, pages=1):
    pdf = Canvas(str(path))
    for number in range(pages):
        pdf.drawString(10, 100, f"{title} SIMULATION ONLY" if not number else "Plate")
        if line:
            pdf.drawString(10, 20, line)
        pdf.showPage()
    pdf.save()


@pytest.fixture
def pack(tmp_path):
    """Build a pilot ZIP whose PDFs and registers print the given edition lines."""
    guide = (
        b"Steam build **27120041**\n"
        + "\n".join(
            f"[Open]({name})" for name in (*edition.PDFS, *edition.REGISTERS)
        ).encode()
    )

    def build(line=RELEASE.line(), lines=None, register_line=None):
        charts = tmp_path / "charts"
        charts.mkdir(exist_ok=True)
        lines = lines or {}
        for name, title in edition.PDFS.items():
            pages = 3 if title == "AIRPORT INDEX" else 1
            chart(charts / name, title, lines.get(name, line), pages)
        for name, heading in edition.REGISTERS.items():
            (charts / Path(name).name).write_text(
                f"{heading}\n\nChart edition {register_line or line}.\n\n"
                "Deadstick game build 27120041.\n",
                encoding="utf-8",
            )
        return edition.make_archive(charts, guide), guide

    return build


def test_verify_accepts_the_tagged_edition(pack):
    printed, pdfs = edition.verify(*pack(), "v1.4.0")
    assert printed == RELEASE and set(pdfs) == set(edition.PDFS)


@pytest.mark.parametrize(
    ("kwargs", "tag", "message"),
    [
        ({}, "v1.4.1", "print revision 1.4.0, not v1.4.1"),
        ({}, "1.4.0", "edition tag"),
        ({"line": PREVIEW.line()}, "v1.4.0", "PREVIEW.*--edition v1.4.0"),
        (
            {"line": RELEASE.line().replace("27120041", "27120042")},
            "v1.4.0",
            "Steam build 27120041",
        ),
        (
            {
                "lines": {
                    "Bleakrock-IFR-Enroute.pdf": RELEASE.line().replace("15", "16")
                }
            },
            "v1.4.0",
            "different editions",
        ),
        ({"lines": {"Bleakrock-VFR-Sectional.pdf": ""}}, "v1.4.0", "VFR.*does not"),
        ({"register_line": "PREVIEW"}, "v1.4.0", "airway-register.md does not"),
    ],
)
def test_verify_rejects_another_edition(pack, kwargs, tag, message):
    with pytest.raises(ValueError, match=message):
        edition.verify(*pack(**kwargs), tag)


def test_every_terminal_page_prints_the_edition(pack, tmp_path):
    archive, guide = pack()
    book = tmp_path / "charts" / "Bleakrock-Terminal-Charts.pdf"
    pdf = Canvas(str(book))
    pdf.drawString(10, 100, "AIRPORT INDEX SIMULATION ONLY")
    pdf.drawString(10, 20, RELEASE.line())
    pdf.showPage()
    pdf.drawString(10, 100, "Plate without a margin")
    pdf.save()
    archive = edition.make_archive(tmp_path / "charts", guide)
    with pytest.raises(ValueError, match="Terminal-Charts.pdf page 2 does not"):
        edition.verify(archive, guide, "v1.4.0")


def release(draft=True, published_at=None):
    return {"tag_name": "v1.4.0", "draft": draft, "published_at": published_at}


def test_draft_release_is_dated_today_in_utc():
    today = dt.date(2026, 12, 15)
    assert edition.check_release_date(RELEASE, release(), today) == today
    with pytest.raises(ValueError, match="Regenerate with --effective 2026-12-16"):
        edition.check_release_date(RELEASE, release(), dt.date(2026, 12, 16))


def test_published_release_is_dated_by_github():
    late = release(False, "2026-12-15T23:59:59Z")
    assert edition.release_date(late) == dt.date(2026, 12, 15)
    edition.check_release_date(RELEASE, late)
    with pytest.raises(ValueError, match="published v1.4.0 on 2026-12-16"):
        edition.check_release_date(RELEASE, release(False, "2026-12-16T00:00:01Z"))


def run_tool(monkeypatch, *argv):
    monkeypatch.setattr(sys, "argv", ["edition.py", *argv])
    try:
        edition.main()
    except SystemExit as exc:
        return exc.code
    return 0


def test_verify_and_release_date_commands(pack, tmp_path, monkeypatch, capsys):
    archive, guide = pack()
    zip_path = tmp_path / edition.ARCHIVE
    zip_path.write_bytes(archive)
    (tmp_path / "guide.md").write_bytes(guide)
    snapshot = tmp_path / "release.json"
    snapshot.write_text(json.dumps(release()))
    verified = tmp_path / "verified"
    common = ["--edition", "v1.4.0", "--guide", str(tmp_path / "guide.md")]
    monkeypatch.setattr(edition, "utc_today", lambda: dt.date(2026, 12, 14))
    assert (
        run_tool(
            monkeypatch, "verify", str(zip_path), *common, "--release", str(snapshot)
        )
        == 1
    )
    assert "--effective 2026-12-14" in capsys.readouterr().err
    assert not verified.exists()

    monkeypatch.setattr(edition, "utc_today", lambda: dt.date(2026, 12, 15))
    argv = ["verify", str(zip_path), *common, "--release", str(snapshot)]
    assert run_tool(monkeypatch, *argv, "--out", str(verified)) == 0
    assert capsys.readouterr().out == "27120041\n"

    dated = ["release-date", str(verified), "--edition", "v1.4.0", "--release"]
    snapshot.write_text(json.dumps(release(False, "2026-12-15T08:00:00Z")))
    assert run_tool(monkeypatch, *dated, str(snapshot)) == 0
    snapshot.write_text(json.dumps(release(False, "2026-12-16T00:00:00Z")))
    assert run_tool(monkeypatch, *dated, str(snapshot)) == 1
    assert "published v1.4.0 on 2026-12-16" in capsys.readouterr().err
    snapshot.write_text(json.dumps({**release(), "tag_name": "v1.3.0"}))
    assert run_tool(monkeypatch, *dated, str(snapshot)) == 1


def test_stage_requires_the_edition_tag(pack, tmp_path, monkeypatch, capsys):
    pack()
    charts = str(tmp_path / "charts")
    out = tmp_path / "_editions" / "v1.4.0"
    monkeypatch.setattr(edition, "GUIDE", tmp_path / "guide.md")
    (tmp_path / "guide.md").write_bytes(pack()[1])
    stage = ["stage", "--charts", charts, "--out", str(out), "--edition"]
    assert run_tool(monkeypatch, *stage, "v1.4.1") == 1
    assert "not v1.4.1" in capsys.readouterr().err
    assert run_tool(monkeypatch, *stage, "v1.4.0") == 0
    captured = capsys.readouterr()
    assert captured.out.endswith(f"{out / edition.ARCHIVE}\n")
    assert "publish on 2026-12-15 (UTC)" in captured.err
