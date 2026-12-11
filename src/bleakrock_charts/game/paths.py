"""Locate a Steam installation, its build, or an explicitly selected Unity data directory."""

import os
import re
import sys
from pathlib import Path

TITLE = "Deadstick - Bush Pilot Simulator Demo"
# Overrides the Steam app manifest, e.g. for a copied or non-Steam installation.
BUILD_ENV = "BLEAKROCK_GAME_BUILD"
_ESCAPES = {"n": "\n", "t": "\t", "\\": "\\", '"': '"'}


def parse_keyvalues(text):
    """Parse Valve KeyValues text (libraryfolders.vdf, appmanifest_*.acf) to nested dicts."""
    root = {}
    stack = [root]
    key = None
    for token in re.finditer(r'"((?:[^"\\]|\\.)*)"|([{}])|//[^\n]*|\S', text):
        quoted, brace = token.group(1), token.group(2)
        if brace == "{":
            if key is None:
                raise ValueError("KeyValues block without a key")
            stack[-1][key] = child = {}
            stack.append(child)
            key = None
        elif brace == "}":
            if len(stack) == 1 or key is not None:
                raise ValueError("Unbalanced KeyValues block")
            stack.pop()
        elif quoted is not None:
            value = re.sub(r"\\(.)", lambda m: _ESCAPES.get(m[1], m[0]), quoted)
            if key is None:
                key = value
            else:
                stack[-1][key] = value
                key = None
        elif not token.group().startswith("//"):
            raise ValueError(f"Unexpected KeyValues text {token.group()!r}")
    if len(stack) != 1 or key is not None:
        raise ValueError("Incomplete KeyValues document")
    return root


def _read_keyvalues(path):
    try:
        return parse_keyvalues(path.read_text(encoding="utf-8", errors="replace"))
    except (OSError, ValueError):
        return {}


def _child(mapping, name):
    """Case-insensitive KeyValues lookup."""
    for key, value in mapping.items():
        if key.casefold() == name.casefold():
            return value
    return None


def steam_roots():
    roots = []
    if sys.platform == "win32":
        import winreg

        try:
            with winreg.OpenKey(
                winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam"
            ) as key:
                roots.append(Path(winreg.QueryValueEx(key, "SteamPath")[0]))
        except OSError:
            pass
        roots.append(
            Path(os.environ.get("ProgramFiles(x86)", "C:/Program Files (x86)"))
            / "Steam"
        )
    else:
        home = Path.home()
        roots.extend(
            [
                home / ".local/share/Steam",
                home / ".steam/steam",
                home / ".var/app/com.valvesoftware.Steam/.local/share/Steam",
                home / "Library/Application Support/Steam",
            ]
        )
    return roots


def library_folders(vdf):
    """Library paths from a libraryfolders.vdf in the modern or legacy layout.

    Modern files nest each library as ``"0" { "path" "..." }``. Legacy files map
    numeric keys straight to a path. Other keys (e.g. ContentStatsID) are ignored.
    """
    document = _read_keyvalues(vdf)
    folders = _child(document, "libraryfolders")
    if not isinstance(folders, dict):
        folders = document  # Tolerate a fragment without the root block.
    paths = []
    for key, value in folders.items():
        if not key.isdigit():
            continue
        if isinstance(value, dict):
            value = _child(value, "path")
        if isinstance(value, str) and value:
            paths.append(Path(value))
    return paths


def steam_libraries():
    libraries = []
    for root in steam_roots():
        for lib in [
            root,
            *library_folders(root / "steamapps/libraryfolders.vdf"),
            *library_folders(root / "config/libraryfolders.vdf"),
        ]:
            if lib not in libraries:
                libraries.append(lib)
    return libraries


def app_manifests(steamapps):
    """Yield (path, AppState) for each readable appmanifest in a steamapps folder."""
    try:
        files = sorted(Path(steamapps).glob("appmanifest_*.acf"))
    except OSError:
        return
    for file in files:
        state = _child(_read_keyvalues(file), "AppState")
        if isinstance(state, dict) and isinstance(_child(state, "installdir"), str):
            yield file, state


def _is_title(state):
    return any(
        str(_child(state, field) or "").casefold() == TITLE.casefold()
        for field in ("name", "installdir")
    )


def find_game():
    libraries = steam_libraries()
    for lib in libraries:
        for _, state in app_manifests(lib / "steamapps"):
            install = lib / "steamapps/common" / _child(state, "installdir")
            if _is_title(state) and install.is_dir():
                return install
    for lib in libraries:
        install = lib / "steamapps/common" / TITLE
        if install.is_dir():
            return install
    raise ValueError(
        "Deadstick was not found in Steam. Pass --game followed by the installation folder."
    )


def _same(a, b):
    try:
        return os.path.samefile(a, b)
    except OSError:
        return False


def steam_manifest(game):
    """Find the appmanifest whose installdir is this installation, or None.

    Checks the steamapps folder above ``common`` first, then every Steam library,
    so a symlinked or junctioned install still resolves to its manifest.
    """
    game = unity_data_directory(game).parent
    searched = []
    if game.parent.name.casefold() == "common":
        searched.append(game.parent.parent)
    searched.extend(lib / "steamapps" for lib in steam_libraries())
    for steamapps in searched:
        for file, state in app_manifests(steamapps):
            if _same(steamapps / "common" / _child(state, "installdir"), game):
                return file, state
    return None


def steam_build(game):
    """The Steam build id recorded for this installation, or None."""
    found = steam_manifest(game)
    if found:
        build = _child(found[1], "buildid")
        if isinstance(build, str) and build.isdigit() and build != "0":
            return build
    return None


def check_build(build):
    build = str(build).strip()
    if not re.fullmatch(r"[A-Za-z0-9._-]{1,64}", build):
        raise ValueError(f"Invalid game build identifier: {build!r}")
    return build


def game_build(game, build=None):
    """Explicit build, then $BLEAKROCK_GAME_BUILD, then the Steam app manifest."""
    explicit = build if build is not None else os.environ.get(BUILD_ENV) or None
    if explicit is not None:
        explicit = check_build(explicit)
        found = steam_build(game)
        if found and found != explicit:
            print(
                f"Warning: using game build {explicit} although Steam records build {found}",
                file=sys.stderr,
                flush=True,
            )
        return explicit
    found = steam_build(game)
    if found:
        return found
    raise ValueError(
        f"Cannot determine the Deadstick build of {unity_data_directory(game).parent}: "
        "no matching Steam appmanifest_*.acf was found. Pass --build with the Steam "
        f"build ID (Steam > Deadstick > Properties > Updates) or set {BUILD_ENV}."
    )


def unity_data_directory(game):
    """Accept either the installation directory or its Unity _Data child."""
    game = Path(game).resolve()
    candidates = (game,) if game.name.endswith("_Data") else sorted(game.glob("*_Data"))
    directories = [p for p in candidates if (p / "StreamingAssets" / "aa").is_dir()]
    if len(directories) != 1:
        raise ValueError(
            f"Expected one Deadstick Unity data directory in {game}, found {len(directories)}"
        )
    return directories[0]
