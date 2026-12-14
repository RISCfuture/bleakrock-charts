"""Generate the versioned static performance catalog and per-configuration tables."""

import argparse
import hashlib
import json
from dataclasses import asdict
from itertools import product
from pathlib import Path

import numpy as np
from scipy.optimize import brentq

from bleakrock_charts.game.aircraft import extract_airframe
from bleakrock_charts.game.paths import find_game, unity_data_directory

from .definitions import AIRCRAFT
from .model import Model, isa

VERSION = 1
# Maximum absolute midpoint error, including rounding of the stored samples.
TOLERANCES = dict(kt=0.1, rpm=20, throttle=1, mixture=0.25, lph=0.20, fpm=5)


def axes(spec):
    altitudes = set(spec.altitudes)
    for afr in {spec.climb_afr, spec.descent_afr, *(c.target_afr for c in spec.cruise)}:
        # Add the exact transition out of full rich to the regular grid.
        low, high = min(altitudes), max(altitudes)
        if isa(low)[1] > afr > isa(high)[1]:
            altitudes.add(round(brentq(lambda ft: isa(ft)[1] - afr, low, high)))
    return np.array(sorted(altitudes)), np.array(spec.weights)


def compact(values):
    """Fields are constant, altitude-only, or flattened altitude-major grids."""
    if np.all(values == values[0, 0]):
        return values[0, 0].item()
    if np.all(values == values[:, :1]):
        return values[:, 0].tolist()
    return values.ravel().tolist()


def verified_grid(model, a, w, areas, errors):
    samples = model.solve(a, w, areas)
    direct = model.solve((a[1:] + a[:-1]) / 2, (w[1:] + w[:-1]) / 2, areas)
    for phase, fields in samples.items():
        for key, x in fields.items():
            x = np.rint(x).astype(int) if key in ("rpm", "fpm") else x.round(2)
            mid = (x[:, 1:, 1:] + x[:, 1:, :-1] + x[:, :-1, 1:] + x[:, :-1, :-1]) / 4
            error = float(np.max(np.abs(mid - direct[phase][key])))
            if not np.isfinite(error) or error > TOLERANCES[key]:
                raise ValueError(
                    f"{phase} {key} interpolation error {error:g} exceeds tolerance"
                )
            errors[key] = max(errors.get(key, 0), error)
            fields[key] = x
    return samples


def generate_aircraft(spec, frame, files):
    a, w = axes(spec)
    areas = list(dict.fromkeys(frame.wheels.values()))
    tables = {}
    errors = {}
    for prop, flags in product(frame.props, product((0, 1), repeat=len(frame.wings))):
        mods = [key for key, on in zip(frame.wings, flags, strict=True) if on]
        samples = verified_grid(Model(spec, frame, prop, mods), a, w, areas, errors)
        for wheels, area in frame.wheels.items():
            key = "-".join([prop, wheels, *map(str, flags)])
            phases = {
                phase: {
                    field: compact(values[areas.index(area)])
                    for field, values in data.items()
                }
                for phase, data in samples.items()
            }
            content = (
                json.dumps(
                    {"v": VERSION, "phases": phases},
                    separators=(",", ":"),
                    allow_nan=False,
                )
                + "\n"
            )
            digest = hashlib.sha256(content.encode()).hexdigest()[:16]
            files[digest] = content
            tables[key] = digest
    print(
        spec.label,
        len(tables),
        "configurations. Maximum midpoint errors:",
        {k: round(v, 4) for k, v in errors.items()},
    )
    return dict(
        id=spec.id,
        name=spec.label,
        build=spec.build,
        usableFuelLitres=frame.usable_fuel_litres,
        verticalAfr=dict(climb=spec.climb_afr, descent=spec.descent_afr),
        options=frame.options,
        profiles=[asdict(c) for c in spec.cruise],
        altitudes=a.tolist(),
        weights=w.tolist(),
        defaults=dict(
            power=spec.default_power,
            weight=spec.default_weight,
            altitude=spec.default_altitude,
        ),
        tables=tables,
    )


def generate(data, output, aircraft=AIRCRAFT):
    files = {}
    catalog = dict(
        v=VERSION,
        clock=6,
        aircraft=[
            generate_aircraft(spec, extract_airframe(data, spec), files)
            for spec in aircraft
        ],
    )
    output.mkdir(parents=True, exist_ok=True)
    for digest, content in files.items():
        (output / f"{digest}.json").write_text(content, encoding="utf-8", newline="\n")
    (output / "catalog.json").write_text(
        json.dumps(catalog, indent=2) + "\n", encoding="utf-8", newline="\n"
    )
    print(f"{len(files)} distinct tables in {output}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--game", type=Path)
    parser.add_argument("--output", type=Path, default=Path("site/map/performance"))
    args = parser.parse_args()
    generate(unity_data_directory(args.game or find_game()), args.output)


if __name__ == "__main__":
    main()
