"""Terminal publication guards and fix naming, independent of a game install."""

import copy
import warnings

import pytest

from bleakrock_charts.terminal.fix_names import (
    _additional_name,
    assign_fix_names,
    radio_text,
)
from bleakrock_charts.terminal.generate import check_ground_build, envelope_verification

# --- ground survey provenance ---------------------------------------------


def test_envelope_verification_tolerates_missing_envelope():
    assert envelope_verification({"terrain_envelope": None}) is None
    assert envelope_verification({}) is None
    assert envelope_verification({"terrain_envelope": {"verification": "ok"}}) == "ok"


def test_ground_build_must_match_extraction():
    with pytest.raises(ValueError, match="build 27120040"):
        check_ground_build({"build": "27120041"}, {"build": "27120040"})


def test_matching_ground_build_passes_silently():
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        check_ground_build({"build": "27120041"}, {"build": "27120041"})
        # Numeric and string serializations of one build are the same build.
        check_ground_build({"build": "27120041"}, {"build": 27120041})


def test_older_ground_survey_without_build_warns():
    with pytest.warns(UserWarning, match="no game build"):
        check_ground_build({"build": "27120041"}, {"airports": {}})


# --- fix names ------------------------------------------------------------


def dme_proc(station, x, z, radial, distance, **extra):
    desc = f"{station} R-{radial:03d} / {distance:.1f} DME"
    return {
        "facility": {"x": 0, "z": 0, "ident": station, "family": "VOR"},
        "fixes": [
            {
                "x": x,
                "z": z,
                "role": "FAF",
                "label": f"D{distance:.1f}",
                "description": desc,
            },
            {"x": 0, "z": 0, "role": "MAP", "label": station},
            {"x": 0, "z": 0, "role": "MAHF", "label": station},
        ],
        "legs": [{"points": [[x, z], [0, 0]]}],
        "notes": [f"Cross {desc}."],
        "missed": {"text": "Climb."},
        **extra,
    }


def test_new_positions_receive_stable_pronounceable_names():
    proc = dme_proc("QQ", 1234, 5678, 42, 7.5)
    assign_fix_names([proc])
    faf = proc["fixes"][0]
    assert len(faf["name"]) == 5 and faf["name"].isalpha() and faf["name"].isupper()
    assert faf["label"] == faf["name"] == proc["legs"][0]["from_fix"]
    assert faf["radio_label"] == "D7.5"
    assert faf["definition"] == {
        "type": "VOR/DME",
        "station": "QQ",
        "radial_deg": 42,
        "distance_nm": 7.5,
    }
    assert radio_text(faf) == "D7.5 QQ"
    assert proc["notes"] == [f"Cross {faf['name']} (QQ R-042 / 7.5 DME)."]
    again = dme_proc("QQ", 1234, 5678, 42, 7.5)
    assign_fix_names([again])
    assert again["fixes"][0]["name"] == faf["name"]


def test_one_position_is_named_once_across_procedures():
    a = dme_proc("QQ", 1000, 2000, 10, 5.0)
    b = dme_proc("QQ", 1000.2, 2000.4, 10, 5.0)
    c = dme_proc("QQ", 3000, 2000, 80, 6.0)
    assign_fix_names([a, b, c])
    assert a["fixes"][0]["name"] == b["fixes"][0]["name"]
    assert c["fixes"][0]["name"] != a["fixes"][0]["name"]


def test_station_passage_fixes_keep_their_beacon_identifier():
    proc = dme_proc("QQ", 1000, 2000, 10, 5.0)
    proc["fixes"][0].update(x=0, z=0)
    proc["legs"][0]["points"] = [[0, 0], [0, 0]]
    assign_fix_names([proc])
    assert proc["fixes"][0]["label"] == "D5.0"
    assert "name" not in proc["fixes"][0]


def test_reserved_names_are_not_reused():
    proc = dme_proc("QQ", 1234, 5678, 42, 7.5)
    probe = copy.deepcopy(proc)
    assign_fix_names([probe])
    first = probe["fixes"][0]["name"]
    assign_fix_names([proc], reserved_names={first})
    assert proc["fixes"][0]["name"] != first


def test_additional_name_skips_used_names():
    first = _additional_name((1, 2), set())
    assert _additional_name((1, 2), set()) == first
    assert _additional_name((1, 2), {first}) != first
