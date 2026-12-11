import datetime as dt

import pytest

from bleakrock_charts.edition import ChartEdition


def test_release_edition_lettering():
    e = ChartEdition.create("v1.4.0", "2026-12-05", 27120041)
    assert e.tag == "v1.4.0" and e.revision == "1.4.0"
    assert e.effective == dt.date(2026, 12, 5)
    assert e.line() == "REV 1.4.0  EFF 05 DEC 26  BUILD 27120041"
    assert e.as_json() == {
        "revision": "1.4.0",
        "effective": "2026-12-05",
        "build": "27120041",
    }


def test_preview_edition_is_marked():
    e = ChartEdition.create(None, None, "27120041")
    assert not e.published
    assert e.line() == "PREVIEW  NOT FOR RELEASE  BUILD 27120041"


@pytest.mark.parametrize(
    ("revision", "effective"),
    [("1.4", "2026-12-05"), ("v1.4.0-rc1", "2026-12-05"), ("v1.4.0", "12/05/2026")],
)
def test_rejects_malformed_values(revision, effective):
    with pytest.raises(ValueError):
        ChartEdition.create(revision, effective, "1")


def test_requires_both_revision_and_date():
    with pytest.raises(ValueError):
        ChartEdition.create("v1.4.0", None, "1")
