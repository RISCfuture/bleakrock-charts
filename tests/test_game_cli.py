import json
import os
import struct

import pytest

from bleakrock_charts import cli
from bleakrock_charts.game import ground, paths


@pytest.fixture(autouse=True)
def no_steam(tmp_path, monkeypatch):
    monkeypatch.setattr(paths.sys, "platform", "linux")
    monkeypatch.setattr(paths.Path, "home", lambda: tmp_path / "home")
    monkeypatch.delenv(paths.BUILD_ENV, raising=False)


def fake_install(root, bundle=b"not a bundle"):
    game = root / "steamapps/common/Deadstick"
    aa = game / "Deadstick_Data/StreamingAssets/aa"
    (aa / "StandaloneWindows64").mkdir(parents=True)
    (aa / "catalog.json").write_text("{}")
    (game / "Deadstick_Data/resources.assets").touch()
    (aa / "StandaloneWindows64/scenes_scenes_all_0.bundle").write_bytes(bundle)
    (root / "steamapps/appmanifest_1.acf").write_text(
        '"AppState" { "installdir" "Deadstick" "buildid" "27120041" }'
    )
    return game


def fails(argv, capsys):
    with pytest.raises(SystemExit) as exit_info:
        cli.main(argv)
    assert exit_info.value.code == 1
    return capsys.readouterr().err


@pytest.mark.parametrize(
    "argv",
    [
        ["survey", "--out", "x.json", "--game"],
        ["enroute", "--chart", "vfr", "--game"],
        ["terminal", "--game"],
    ],
)
def test_bad_game_folder_is_a_friendly_error(tmp_path, capsys, argv):
    err = fails([*argv, str(tmp_path / "missing")], capsys)
    assert err.startswith("Chart generation failed: Expected one Deadstick Unity data")
    assert "Traceback" not in err


def test_unknown_build_is_reported(tmp_path, capsys):
    game = fake_install(tmp_path)
    (tmp_path / "steamapps/appmanifest_1.acf").unlink()
    err = fails(["survey", "--game", str(game), "--out", str(tmp_path / "g")], capsys)
    assert "Cannot determine the Deadstick build" in err and "--build" in err


@pytest.mark.parametrize("blob", [b"", b"UnityFS\0\0\0", b"garbage bytes"])
def test_corrupt_bundle_is_reported(tmp_path, capsys, blob):
    game = fake_install(tmp_path, blob)
    err = fails(["survey", "--game", str(game), "--out", str(tmp_path / "g")], capsys)
    assert "Cannot read UnityFS bundle" in err


@pytest.mark.parametrize(
    "exc", [struct.error("unpack requires 4 bytes"), EOFError("eof"), KeyError("Foo")]
)
def test_handler_covers_low_level_read_errors(tmp_path, capsys, monkeypatch, exc):
    def run(args):
        raise exc

    monkeypatch.setattr(ground, "run", run)
    err = fails(["survey", "--game", str(tmp_path), "--out", "x"], capsys)
    assert err.startswith("Chart generation failed:")


def test_build_option_reaches_generators_without_environment(tmp_path, monkeypatch):
    seen = []
    monkeypatch.delenv(paths.BUILD_ENV, raising=False)

    def run(args):
        seen.append((args.build, os.environ.get(paths.BUILD_ENV)))
        out = {"build": paths.game_build(args.game, args.build)}
        args.out.write_text(json.dumps(out))

    monkeypatch.setattr(ground, "run", run)
    game = fake_install(tmp_path)
    (tmp_path / "steamapps/appmanifest_1.acf").unlink()
    out = tmp_path / "g.json"
    cli.main(["survey", "--game", str(game), "--out", str(out), "--build", "31234567"])
    assert seen == [("31234567", None)]
    assert json.loads(out.read_text()) == {"build": "31234567"}


def test_generators_pass_build_to_extraction(tmp_path, monkeypatch):
    from types import SimpleNamespace

    from bleakrock_charts.enroute import generate as enroute

    calls = []

    def fake_extract(game, root, step, build=None):
        calls.append(build)
        raise ValueError("stop")

    monkeypatch.setattr(enroute, "load_or_extract", fake_extract)
    args = SimpleNamespace(
        from_cache=None, game=tmp_path, cache=tmp_path, terrain_step=4, build="42"
    )
    with pytest.raises(ValueError, match="stop"):
        enroute.run(args)
    assert calls == ["42"]


def test_survey_build_stamp_and_envelope_verification():
    stock = ground._envelope_verification("27120041")
    assert stock == {
        "build": "27120041",
        "native_land_cells": 27751,
        "zero_instance_land_cells": 3247,
        "largest_native_underestimate_m": 15.94,
        "median_native_error_m": -0.4,
        "note": "Compared against native 4 m sample maxima on 36 tiles. The 30 m allowance is a simulator planning assumption outside the measured overlap.",
    }
    other = ground._envelope_verification("30000000")
    assert other["build"] == "30000000" and other["verified"] is False
    assert other["measured_build"] == "27120041"
    assert "largest_native_underestimate_m" not in other


def test_extract_ground_stamps_build(tmp_path, monkeypatch):
    game = fake_install(tmp_path)
    monkeypatch.setattr(ground, "_scene_context", lambda g: ("data", "b", "s", {}, 0))
    monkeypatch.setattr(ground, "_design_tables", lambda d: ({}, {}))
    monkeypatch.setattr(ground, "_inventory", lambda *a: ({}, {}))
    monkeypatch.setattr(ground, "MeshLibrary", lambda *a: None)
    monkeypatch.setattr(ground, "_runway_lights", lambda *a: None)
    monkeypatch.setattr(ground, "_attach_points", lambda *a: [])
    envelope = []
    monkeypatch.setattr(
        ground, "_terrain_envelope", lambda *a: envelope.append(a[-1]) or {"x": 1}
    )
    survey = ground.extract_ground(game)
    assert survey["build"] == "27120041" and envelope == ["27120041"]
    assert list(survey)[0] == "build"
    assert ground.extract_ground(game, "42")["build"] == "42"
