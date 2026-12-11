import warnings

import pytest

from bleakrock_charts.game.radios import UnverifiedBuildWarning, apply_receiver_data


def sites():
    return [
        {"name": "Plain", "vor": 114.5, "vor_kind": "VOR", "vor_x": 1.0, "vor_z": 2.0},
        {"name": "Unplaced", "vor": 115.1, "vor_kind": "VOR"},
        {"name": "Paired", "vor": 116.2, "vor_kind": "VOR/DME", "vor_x": 0, "vor_z": 0},
        {"name": "Localizer", "vor": 110.3, "vor_kind": "LOC", "vor_x": 0, "vor_z": 0},
        {"name": "NDB only", "vor": None, "ndb": 506},
    ]


def charted(data):
    return {
        s["name"]: (s["dme_available"], s["charted_vor_kind"])
        for s in data["airports"]
        if "dme_available" in s
    }


@pytest.mark.parametrize("build", ["27120041", 27120041])
def test_verified_build_gives_dme_at_every_positioned_vor(build):
    data = {"build": build, "airports": sites()}
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        apply_receiver_data(data)
    assert charted(data) == {
        "Plain": (True, "VOR/DME"),
        "Unplaced": (False, "VOR"),
        "Paired": (True, "VOR/DME"),
        "Localizer": (False, "LOC"),
    }
    assert "dme_available" not in data["airports"][-1]


def test_unknown_build_warns_and_charts_dme_only_where_serialized():
    data = {"build": "99999999", "airports": sites()}
    with pytest.warns(UnverifiedBuildWarning, match="99999999.*1 plain VOR.*Plain"):
        apply_receiver_data(data)
    assert charted(data) == {
        "Plain": (False, "VOR"),
        "Unplaced": (False, "VOR"),
        "Paired": (True, "VOR/DME"),
        "Localizer": (False, "LOC"),
    }


def test_unknown_build_without_plain_vors_is_silent():
    data = {"build": "1", "airports": [s for s in sites() if s["name"] != "Plain"]}
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        apply_receiver_data(data)
    assert charted(data)["Paired"] == (True, "VOR/DME")
