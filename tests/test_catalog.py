import copy
import json
from importlib.resources import files

import pytest

from bleakrock_charts.data.catalog import load_airways, load_terminal

AIRWAYS = json.loads(
    files("bleakrock_charts.data").joinpath("airways.json").read_text()
)
TERMINAL = json.loads(
    files("bleakrock_charts.data").joinpath("terminal.json").read_text()
)


def write(tmp_path, data, name):
    path = tmp_path / name
    path.write_text(json.dumps(data))
    return path


def airways_with(tmp_path, change):
    data = copy.deepcopy(AIRWAYS)
    change(data)
    return write(tmp_path, data, "airways.json")


def terminal_with(tmp_path, change):
    data = copy.deepcopy(TERMINAL)
    change(data)
    return write(tmp_path, data, "terminal.json")


def test_packaged_catalogs_load():
    assert len(load_airways().station_routes) == len(AIRWAYS["station_routes"])
    assert len(load_terminal().fix_names) == len(TERMINAL["fixes"])


def v16(data):
    return next(r for r in data["intersection_routes"] if r["id"] == "V16")


@pytest.mark.parametrize(
    "change,message",
    [
        (
            lambda d: d["station_routes"][0]["alignments"].append(
                ["Oakden", "Eastell", "Oakden"]
            ),
            "two or more different stations",
        ),
        (
            lambda d: d["station_routes"][0]["alignments"].append(["Oakden", "Oakden"]),
            "two or more different stations",
        ),
        (lambda d: d["station_routes"][0].update(aligments=[]), "unknown aligments"),
        (lambda d: d["station_routes"][0].pop("title"), "missing title"),
        (lambda d: d.update(intersection_route=[]), "unknown intersection_route"),
        (lambda d: v16(d).update(altitude_change=None), "unknown altitude_change"),
        (
            lambda d: v16(d)["altitude_change_fix"].update(cross_radial=8),
            "unknown cross_radial",
        ),
        (
            lambda d: v16(d)["altitude_change_fix"].update(cross_station=5),
            "cross_station must be a non-empty string",
        ),
        (
            lambda d: v16(d)["altitude_change_fix"].update(cross_station=" "),
            "cross_station must be a non-empty string",
        ),
        (
            lambda d: v16(d)["altitude_change_fix"].update(cross_station="Sparks"),
            "cross station other than Sparks",
        ),
        (lambda d: v16(d).update(stations=["Oakden", 7]), "different stations"),
        (lambda d: v16(d).update(radials_deg=32), "radials_deg must be a JSON list"),
        (lambda d: d["station_routes"][1].update(family="LOC"), "VOR or NDB"),
        (lambda d: d["station_routes"].append("V99"), "must be a JSON object"),
    ],
)
def test_airway_validation_errors(tmp_path, change, message):
    with pytest.raises(ValueError, match=message):
        load_airways(airways_with(tmp_path, change))


@pytest.mark.parametrize(
    "change,message",
    [
        (lambda d: d["fixes"][0].update(radial=5), "unknown radial"),
        (lambda d: d["fixes"][0].pop("distance_nm"), "missing distance_nm"),
        (lambda d: d["fixes"][0].update(station=""), "station must be"),
        (lambda d: d.update(fix=[]), "unknown fix"),
        (lambda d: d["approach_search"].update(map_advance=[1]), "unknown map_advance"),
        (
            lambda d: d["approach_search"].update(map_advance_nm_by_airport=[]),
            "must be an object",
        ),
        (lambda d: d.update(msa_sector_boundaries_deg=[]), "must be a JSON object"),
        (lambda d: d["fixes"].append(dict(d["fixes"][0])), "Duplicate terminal fix"),
    ],
)
def test_terminal_validation_errors(tmp_path, change, message):
    with pytest.raises(ValueError, match=message):
        load_terminal(terminal_with(tmp_path, change))
