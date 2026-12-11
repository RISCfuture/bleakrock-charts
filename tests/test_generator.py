import json
from importlib.resources import files
from types import SimpleNamespace

import numpy as np
import pytest

from bleakrock_charts.data.catalog import AIRWAYS, TERMINAL, load_airways, load_terminal
from bleakrock_charts.enroute.assessment import NM, _profile
from bleakrock_charts.game import paths
from bleakrock_charts.game.installation import cache_key
from bleakrock_charts.terminal.fix_names import assign_fix_names


def test_stock_airways_preserve_priority_and_define_cross_radials():
    routes = {route.ident: route for route in AIRWAYS.station_routes}
    assert routes["V11"].alignments == (
        ("Beggs", "Morton", "Oakden"),
        ("Beggs", "Oakden"),
    )
    crossing = next(
        route for route in AIRWAYS.intersection_routes if route.ident == "V16"
    )
    assert crossing.fix == "NORVA"
    assert crossing.stations == ("Oakden", "Sparks")
    assert crossing.radials_deg == (32, 290)
    assert crossing.altitude_change_fix.name == "LUMIR"
    assert (
        crossing.altitude_change_fix.cross_station,
        crossing.altitude_change_fix.cross_radial_deg,
    ) == ("Eastell", 8)


def test_victor_corridor_widens_toward_midpoint_in_both_directions():
    # At 3.5 NM offset the near-station peak falls outside the outer edge.
    # The 40 NM tracking distance puts the central ridge inside the secondary area.
    x = np.array([1, 40]) * NM
    z = np.array([[0], [3.5]]) * NM
    heights = np.array([[0, 0], [12000, 6000]], dtype=float)
    window = (x, z, heights, heights, np.zeros_like(heights, dtype=bool))
    grid = SimpleNamespace(
        margin=0, native_bounds=(-1e6,) * 2, window=lambda bounds: window
    )
    a, b = {"x": 0, "z": 0}, {"x": 80 * NM, "z": 0}
    for start, end in ((a, b), (b, a)):
        leg = {"a": start, "b": end, "nm": 80, "family": "VOR"}
        assert _profile(leg, grid)["moca"] == 7400
        assert _profile({**leg, "family": "NDB"}, grid)["moca"] == 14000


def test_stock_search_alternatives_depend_on_airport_and_sweep():
    search = TERMINAL.approach_search
    assert search.advances("Beggs", False) == (1.15, 2.5, 4)
    assert search.advances("Beggs", True) == search.advances("Jones", False) == (1.15,)
    assert (9.8, 12) in search.segment_lengths_nm


def test_rejects_incomplete_two_radial_definition(tmp_path):
    data = json.loads(
        files("bleakrock_charts.data").joinpath("airways.json").read_text()
    )
    data["intersection_routes"][0]["radials_deg"] = [312]
    path = tmp_path / "airways.json"
    path.write_text(json.dumps(data))
    with pytest.raises(ValueError, match="two stations and two defining radials"):
        load_airways(path)


def test_loader_checks_wrapping_msa_sector(tmp_path):
    data = json.loads(
        files("bleakrock_charts.data").joinpath("terminal.json").read_text()
    )
    data["msa_sector_boundaries_deg"]["BS"] = [10, 170, 325]
    path = tmp_path / "terminal.json"
    path.write_text(json.dumps(data))
    with pytest.raises(ValueError, match="90 degrees"):
        load_terminal(path)


def test_published_name_follows_fix_into_legs_and_missed_instructions():
    desc = "BS R-285 / 9.5 DME"
    proc = {
        "facility": {"x": 0, "z": 0, "ident": "BS", "family": "VOR"},
        "fixes": [
            {"x": 10, "z": 20, "role": "FAF", "label": "D9.5 BS", "description": desc},
            {"x": 0, "z": 0, "role": "MAP", "label": "BS"},
            {"x": 0, "z": 0, "role": "MAHF", "label": "BS"},
        ],
        "legs": [{"points": [[10, 20], [0, 0]]}],
        "notes": [desc],
        "missed": {"text": f"Cross {desc}."},
    }
    assign_fix_names([proc])
    assert proc["fixes"][0]["label"] == proc["legs"][0]["from_fix"] == "RISKA"
    assert proc["legs"][0]["to_fix"] == "BS"
    assert proc["missed"]["text"] == "Cross RISKA (BS R-285 / 9.5 DME)."
    once = json.dumps(proc, sort_keys=True)
    assign_fix_names([proc])
    assert json.dumps(proc, sort_keys=True) == once


def test_secondary_steam_library_and_cache_identity(tmp_path, monkeypatch):
    # Simulate a Unix home with a Windows-format VDF library path on Windows.
    monkeypatch.setattr(paths.sys, "platform", "linux")
    monkeypatch.setattr(paths.Path, "home", lambda: tmp_path)
    steamapps = tmp_path / ".local/share/Steam/steamapps"
    steamapps.mkdir(parents=True)
    secondary = tmp_path / "Secondary Steam Library"
    vdf_path = json.dumps(str(secondary))
    (steamapps / "libraryfolders.vdf").write_text(
        f'"1" {{ "path" {vdf_path} }}', encoding="utf-8"
    )
    game = secondary / "steamapps/common" / paths.TITLE
    data = game / "Deadstick_Data"
    aa = data / "StreamingAssets/aa"
    aa.mkdir(parents=True)
    (aa / "catalog.json").write_text("{}")
    (data / "resources.assets").touch()
    assert paths.find_game() == game
    assert paths.unity_data_directory(game) == paths.unity_data_directory(data) == data
    assert cache_key(game, 4) == cache_key(data, 4) != cache_key(data, 8)
    with pytest.raises(ValueError, match="Unity data directory"):
        paths.unity_data_directory(tmp_path / "missing")
