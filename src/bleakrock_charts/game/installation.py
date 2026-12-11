"""Steam installation discovery and versioned extraction caches."""

import hashlib
import tempfile
from pathlib import Path

from bleakrock_charts.game.paths import unity_data_directory

CACHE_FORMAT = 3


def cache_key(game, step):
    data = unity_data_directory(game)
    h = hashlib.sha256(f"{CACHE_FORMAT}/{step}".encode())
    for name in ("extract.py", "bundle_io.py", "map_maxima.py"):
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


def load_or_extract(game, root, step):
    key = cache_key(game, step)
    root.mkdir(parents=True, exist_ok=True)
    cache = root / key
    if not (cache / "data.json").is_file():
        from bleakrock_charts.game.extract import extract

        with tempfile.TemporaryDirectory(prefix="building-", dir=root) as temp:
            staging = Path(temp) / "cache"
            extract(game, staging, step)
            try:
                staging.rename(cache)
            except OSError:
                if not (cache / "data.json").is_file():
                    raise
    return cache
