import json
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from bleakrock_charts.game import extract, paths
from bleakrock_charts.game.installation import cache_key, load_or_extract

MODERN_VDF = """
"libraryfolders"
{{
	"0"
	{{
		"path"		{main}
		"label"		""
		"apps"
		{{
			"228980"		"29212173"
		}}
	}}
	"1"
	{{
		"path"		{other}  // second drive
		"apps" {{ "1" "2" }}
	}}
}}
"""

LEGACY_VDF = """
"LibraryFolders"
{{
	"TimeNextStatsReport"		"1700000000"
	"ContentStatsID"		"-123"
	"1"		{other}
}}
"""


def q(path):
    return json.dumps(str(path))


def install(library, folder, *, manifest=True, name=paths.TITLE, build="27120041"):
    """A minimal Steam install with Unity data and, optionally, its appmanifest."""
    game = library / "steamapps/common" / folder
    data = game / "Deadstick_Data"
    (data / "StreamingAssets/aa").mkdir(parents=True)
    (data / "StreamingAssets/aa/catalog.json").write_text("{}")
    (data / "resources.assets").touch()
    if manifest:
        (library / "steamapps" / "appmanifest_4242.acf").write_text(
            f'"AppState"\n{{\n\t"appid"\t\t"4242"\n\t"name"\t\t{q(name)}\n'
            f'\t"installdir"\t\t{q(folder)}\n\t"buildid"\t\t"{build}"\n}}\n',
            encoding="utf-8",
        )
    return game


@pytest.fixture
def linux_home(tmp_path, monkeypatch):
    monkeypatch.setattr(paths.sys, "platform", "linux")
    monkeypatch.setattr(paths.Path, "home", lambda: tmp_path)
    monkeypatch.delenv(paths.BUILD_ENV, raising=False)
    steam = tmp_path / ".local/share/Steam"
    (steam / "steamapps").mkdir(parents=True)
    return steam


def test_parse_keyvalues_escapes_comments_and_errors():
    doc = paths.parse_keyvalues(r'"a" { "b" "C:\\x \"y\"" // note' + "\n}")
    assert doc == {"a": {"b": 'C:\\x "y"'}}
    for bad in ('"a" {', '"a" }', "{", 'a "b"'):
        with pytest.raises(ValueError):
            paths.parse_keyvalues(bad)


def test_modern_vdf_and_manifest_installdir(linux_home, tmp_path):
    other = tmp_path / "Games Library"
    (linux_home / "steamapps/libraryfolders.vdf").write_text(
        MODERN_VDF.format(main=q(linux_home), other=q(other))
    )
    assert paths.library_folders(linux_home / "steamapps/libraryfolders.vdf") == [
        linux_home,
        other,
    ]
    # The folder name differs from the store title; the manifest identifies it.
    game = install(other, "DeadstickDemo")
    install(other, "Some Other Game", manifest=False)
    assert paths.find_game() == game
    assert paths.steam_build(game) == "27120041"


def test_legacy_vdf_numeric_keys(linux_home, tmp_path):
    other = tmp_path / "Old Library"
    vdf = linux_home / "steamapps/libraryfolders.vdf"
    vdf.write_text(LEGACY_VDF.format(other=q(other)))
    assert paths.library_folders(vdf) == [other]
    game = install(other, paths.TITLE, manifest=False)
    assert paths.find_game() == game  # Folder-name fallback without a manifest.
    assert paths.steam_build(game) is None


def test_manifest_for_another_title_is_not_matched(linux_home):
    install(linux_home, "Elsewhere", name="Another Game")
    with pytest.raises(ValueError, match="not found in Steam"):
        paths.find_game()


def test_windows_registry_steam_root(tmp_path, monkeypatch):
    steam = tmp_path / "Program Files (x86)" / "Steam"
    library = tmp_path / "D" / "SteamLibrary"
    (steam / "steamapps").mkdir(parents=True)
    (steam / "config").mkdir()
    (steam / "config/libraryfolders.vdf").write_text(
        MODERN_VDF.format(main=q(steam), other=q(library))
    )
    calls = []

    class Key:
        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

    def open_key(root, sub):
        calls.append((root, sub))
        return Key()

    winreg = SimpleNamespace(
        HKEY_CURRENT_USER="HKCU",
        OpenKey=open_key,
        QueryValueEx=lambda key, name: (str(steam), 1),
    )
    monkeypatch.setitem(sys.modules, "winreg", winreg)
    monkeypatch.setattr(paths.sys, "platform", "win32")
    monkeypatch.setenv("ProgramFiles(x86)", str(tmp_path / "nowhere"))
    game = install(library, "Deadstick Demo")
    assert paths.steam_roots() == [steam, tmp_path / "nowhere" / "Steam"]
    assert calls == [("HKCU", r"Software\Valve\Steam")]
    assert paths.find_game() == game
    assert paths.steam_build(game / "Deadstick_Data") == "27120041"

    def missing(root, sub):
        raise OSError("no key")

    winreg.OpenKey = missing
    assert paths.steam_roots() == [tmp_path / "nowhere" / "Steam"]


def test_build_from_layout_and_symlinked_install(linux_home, tmp_path):
    # Not a registered library: found from the steamapps folder above common.
    loose = tmp_path / "Unregistered"
    game = install(loose, "DeadstickDemo", build="31000000")
    assert paths.game_build(game) == "31000000"
    # A symlink elsewhere still resolves to the registered library's manifest.
    real = install(linux_home, "Deadstick Real", build="32000000")
    link = tmp_path / "linked"
    link.mkdir()
    alias = link / "Deadstick"
    try:
        alias.symlink_to(real, target_is_directory=True)
    except OSError as exc:
        if getattr(exc, "winerror", None) != 1314:
            raise
        # A junction exercises directory alias resolution on Windows accounts
        # without the Create symbolic links privilege.
        import _winapi

        _winapi.CreateJunction(str(real), str(alias))
    assert paths.steam_build(link / "Deadstick") == "32000000"


def test_build_override_and_missing_manifest(linux_home, tmp_path, monkeypatch, capsys):
    game = install(tmp_path / "Copy", "Deadstick", manifest=False)
    with pytest.raises(ValueError, match="Pass --build"):
        paths.game_build(game)
    assert paths.game_build(game, "123") == "123"
    monkeypatch.setenv(paths.BUILD_ENV, "456")
    assert paths.game_build(game) == "456"
    assert paths.game_build(game, "789") == "789"
    with pytest.raises(ValueError, match="Invalid game build"):
        paths.game_build(game, "12 34")
    # An explicit build that contradicts Steam wins, with a warning.
    steam = install(linux_home, "Deadstick", build="27120041")
    assert paths.game_build(steam, "1") == "1"
    assert "Steam records build 27120041" in capsys.readouterr().err


def test_extract_fails_before_reading_bundles_without_build(linux_home, tmp_path):
    game = install(tmp_path / "Copy", "Deadstick", manifest=False)
    with pytest.raises(ValueError, match="Cannot determine the Deadstick build"):
        extract.extract(game, tmp_path / "cache")
    with pytest.raises(ValueError, match="Cannot determine the Deadstick build"):
        load_or_extract(game, tmp_path / "cache", 4)


def test_cache_key_tracks_build_and_inputs(linux_home):
    game = install(linux_home, "Deadstick")
    manifest = linux_home / "steamapps/appmanifest_4242.acf"
    first = cache_key(game, 4)
    assert (
        first == cache_key(game / "Deadstick_Data", 4) == cache_key(game, 4, "27120041")
    )
    assert first != cache_key(game, 8)
    assert first != cache_key(game, 4, "27120042")
    manifest.write_text(manifest.read_text().replace("27120041", "27120099"))
    assert cache_key(game, 4) != first
    assert cache_key(game, 4) == cache_key(game, 4, "27120099")


def test_cache_key_changes_with_unitypy_version(linux_home, monkeypatch):
    game = install(linux_home, "Deadstick")
    before = cache_key(game, 4)
    monkeypatch.setattr(
        "bleakrock_charts.game.installation.version", lambda name: "0.0-test"
    )
    assert cache_key(game, 4) != before


def test_load_or_extract_passes_build_and_reuses_cache(
    linux_home, tmp_path, monkeypatch
):
    game = install(linux_home, "Deadstick")
    calls = []

    def fake_extract(game_dir, staging, step, build=None):
        calls.append((Path(game_dir), step, build))
        staging.mkdir(parents=True)
        (staging / "data.json").write_text(json.dumps({"build": build}))

    monkeypatch.setattr(extract, "extract", fake_extract)
    root = tmp_path / "cache"
    cache = load_or_extract(game, root, 4)
    assert json.loads((cache / "data.json").read_text()) == {"build": "27120041"}
    assert load_or_extract(game, root, 4) == cache
    assert calls == [(game, 4, "27120041")]
    other = load_or_extract(game, root, 4, build="5")
    assert other != cache and calls[-1][2] == "5"
