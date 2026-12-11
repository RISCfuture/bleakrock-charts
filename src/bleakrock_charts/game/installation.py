"""Steam installation discovery and versioned extraction caches."""

import hashlib
import tempfile
from importlib.metadata import version
from pathlib import Path

from bleakrock_charts.game.paths import game_build, steam_build, unity_data_directory

CACHE_FORMAT = 4
# Modules whose code determines data.json, terrain.npz or island.png. radios.py
# is applied after loading a cache, so it does not change cached output.
SOURCES = ("extract.py", "bundle_io.py", "map_maxima.py", "paths.py")


def cache_key(game, step, build=None):
    data = unity_data_directory(game)
    if build is None:
        build = steam_build(game) or ""
    h = hashlib.sha256(
        f"{CACHE_FORMAT}/{step}/build={build}/UnityPy={version('UnityPy')}".encode()
    )
    for name in SOURCES:
        h.update(Path(__file__).with_name(name).read_bytes())
    aa = data / "StreamingAssets/aa"
    for p in [
        aa / "catalog.json",
        data / "resources.assets",
        *sorted(aa.glob("StandaloneWindows64/*.bundle")),
    ]:
        stat = p.stat()
        h.update(f"{p.name}/{stat.st_size}/{stat.st_mtime_ns}".encode())
    return h.hexdigest()[:18]


def load_or_extract(game, root, step, build=None):
    """Return a cache directory for this installation, extracting it if needed.

    ``build`` overrides the Steam manifest (see paths.game_build).
    """
    build = game_build(game, build)
    key = cache_key(game, step, build)
    root.mkdir(parents=True, exist_ok=True)
    cache = root / key
    if not (cache / "data.json").is_file():
        from bleakrock_charts.game.extract import extract

        with tempfile.TemporaryDirectory(
            prefix="building-", dir=root, ignore_cleanup_errors=True
        ) as temp:
            staging = Path(temp) / "cache"
            extract(game, staging, step, build=build)
            try:
                staging.rename(cache)
            except OSError:
                if not (cache / "data.json").is_file():
                    raise
    return cache
