"""Reviewed visual checkpoints. Screening is for landmark selection in Deadstick only."""

import json
import math
import re
from collections import Counter
from importlib.resources import files

import numpy as np

NM = 1852
PERMANENT = {
    "Settlement",
    "Dock",
    "Mine",
    "Farm",
    "Outpost",
    "Campsite",
    "Arctic Camp",
    "Cabin",
}


def eligible(site):
    return any(r["surface"] == "Paved" or r["length_m"] >= 800 for r in site["runways"])


def offset(a, b):
    dx, dz = b["x"] - a["x"], b["z"] - a["z"]
    return math.hypot(dx, dz) / NM, math.degrees(math.atan2(dx, dz)) % 360


def profile(field, point, terrain, maxima):
    """Sample a 0.3 NM wide swath of native maxima at display-grid spacing.

    A broad ridge rising more than 750 ft above field level near the
    circuit, plus 300 ft/NM beyond 2 NM, requires a different landmark.
    This editorial screen supplies no flight altitude or obstacle clearance.
    """
    step = terrain["spacing"]
    origin = np.array([field["x"], field["z"]])
    delta = np.array([point["x"], point["z"]]) - origin
    length = np.linalg.norm(delta)
    along = np.linspace(0, length, 1 + math.ceil(length / step))
    across = np.linspace(-0.15 * NM, 0.15 * NM, 1 + math.ceil(0.3 * NM / step))
    u = delta / length
    sample = (
        origin
        - [terrain["x0"], terrain["z0"]]
        + along[:, None, None] * u
        + across[None, :, None] * [-u[1], u[0]]
    )
    col, row = np.floor(sample / step).astype(int).T
    inside = (col >= 0) & (row >= 0) & (col < maxima.shape[1]) & (row < maxima.shape[0])
    heights = np.full(row.shape, np.nan)
    heights[inside] = maxima[row[inside], col[inside]]
    excess = (
        (heights - field["elevation_m"]) / 0.3048
        - 750
        - 300 * np.maximum(0, along / NM - 2)
    )
    if (excess > 0).any():
        raise ValueError(
            f"Terrain blocks {field['ident']} to {point['ident']} by {np.nanmax(excess):.0f} ft"
        )
    return bool(np.isfinite(heights).all())


def definitions():
    return json.loads(
        files("bleakrock_charts.data")
        .joinpath("reporting-points.json")
        .read_text(encoding="utf-8")
    )


def _resolve(spec, data, fields, maxima):
    if sum(k in spec for k in ("airport", "site", "landmark", "summit", "bend")) != 1:
        raise ValueError("Expected a single checkpoint source")
    if "airport" in spec:
        source = fields[spec["airport"]]
        return source, "Airport", source["ident"], source["name"]
    if "site" in spec:
        candidates = [
            s
            for s in data["airports"]
            if s["ident"] == spec["site"]
            and s["kind"] == "Isolated"
            and not s["runways"]
            and s["chart_role"] == "cultural"
            and s["property"] in PERMANENT
            and re.fullmatch(r"AIRPORT_ISOLATED_\d+", s["id"])
        ]
        if len(candidates) != 1:
            raise ValueError(f"Missing or ineligible permanent site {spec['site']}")
        site = candidates[0]
        return (
            site,
            site["property"],
            "VP" + {"3CR": "TCR"}.get(site["ident"], site["ident"]),
            site["name"],
        )
    if "landmark" in spec:
        (source,) = (
            p
            for p in data["landmarks"]
            if p["name"] == spec["landmark"]
            and p["kind"] in ("Lighthouse", "Fire tower")
        )
        kind = source["kind"]
    elif "bend" in spec:
        x, z = spec["bend"]
        if not any(
            math.hypot(x - a, z - b) < 1 for river in data["rivers"] for a, b in river
        ):
            raise ValueError("River checkpoint is no longer on its spline")
        source, kind = {"x": x, "z": z}, "River bend"
    else:
        x, z = spec["summit"]
        t = data["terrain"]
        i, j = [round((v - t[k]) / t["spacing"]) for v, k in [(x, "x0"), (z, "z0")]]
        summit = maxima[j - 1 : j + 1, i - 1 : i + 1].max()
        if (
            not np.isfinite(summit)
            or summit != maxima[j - 50 : j + 51, i - 50 : i + 51].max()
        ):
            raise ValueError("Checkpoint is no longer a local summit")
        source, kind = {"x": x, "z": z}, "Summit"
    return source, kind, spec["ident"], spec["name"]


def resolve(data, maxima, specs=None):
    if maxima is None:
        raise ValueError("Reporting points need native terrain maxima")
    fields = {s["ident"]: s for s in data["airports"] if s["runways"]}
    counts = Counter()
    points = []
    seen = set()
    positions = set()
    for spec in definitions() if specs is None else specs:
        source, kind, ident, name = _resolve(spec, data, fields, maxima)
        if kind != "Airport" and (
            not re.fullmatch("VP[A-Z]{3}", ident) or ident in fields
        ):
            raise ValueError(f"Invalid reporting point {ident}")
        xy = (source["x"], source["z"])
        if ident in seen or xy in positions or not spec["serves"]:
            raise ValueError(f"Duplicate or unassigned checkpoint {ident}")
        positions.add(xy)
        seen.add(ident)
        point = dict(ident=ident, name=name, kind=kind, x=xy[0], z=xy[1], airports=[])
        for code, reason in spec["serves"].items():
            field = fields[code]
            counts[code] += 1
            nm, bearing = offset(field, point)
            if (
                not eligible(field)
                or not 0 < nm <= 10
                or counts[code] > 3
                or not reason
            ):
                raise ValueError(f"Invalid assignment {code} to {ident}")
            detailed = profile(field, point, data["terrain"], maxima)
            # Only these two water features were reviewed on the coarse game map.
            if not detailed and (code, ident) not in {
                ("SPK", "VPSBD"),
                ("RKM", "VPSTL"),
            }:
                raise ValueError(f"Unverified terrain for {code} to {ident}")
            point["airports"].append(
                dict(
                    ident=code,
                    bearing=round(bearing) % 360,
                    nm=round(nm, 1),
                    detailed=detailed,
                    reason=reason,
                )
            )
        points.append(point)
    return points
