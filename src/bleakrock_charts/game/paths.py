"""Locate a Steam installation or resolve an explicitly selected Unity data directory."""

import os
import re
import sys
from pathlib import Path

TITLE = "Deadstick - Bush Pilot Simulator Demo"


def find_game():
    steam_roots = []
    if sys.platform == "win32":
        import winreg

        try:
            with winreg.OpenKey(
                winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam"
            ) as key:
                steam_roots.append(Path(winreg.QueryValueEx(key, "SteamPath")[0]))
        except OSError:
            pass
        steam_roots.append(
            Path(os.environ.get("ProgramFiles(x86)", "C:/Program Files (x86)"))
            / "Steam"
        )
    else:
        steam_roots.extend(
            [
                Path.home() / ".local/share/Steam",
                Path.home() / ".steam/steam",
                Path.home() / "Library/Application Support/Steam",
            ]
        )
    for root in steam_roots:
        vdf = root / "steamapps/libraryfolders.vdf"
        libraries = [root]
        if vdf.is_file():
            libraries.extend(
                Path(p.replace("\\\\", "\\"))
                for p in re.findall(
                    r'"path"\s*"([^"]+)"',
                    vdf.read_text(encoding="utf-8", errors="replace"),
                )
            )
        for lib in libraries:
            install = lib / "steamapps/common" / TITLE
            if install.is_dir():
                return install
    raise ValueError(
        "Deadstick was not found in Steam. Pass --game followed by the installation folder."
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
