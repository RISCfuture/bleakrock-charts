"""Read chart design inputs independently of the game survey and PDF renderer."""

import json
import math
import re
from dataclasses import dataclass
from importlib.resources import files
from pathlib import Path


def _read(path, resource):
    source = path if path is not None else files(__package__).joinpath(resource)
    return json.loads(source.read_text(encoding="utf-8-sig"))


def airport_remarks(name):
    """Chart Supplement entries shared by the atlas and airport plans."""
    return _read(None, "airport_remarks.json").get(name, [])


def _fields(value, where, required, optional=()):
    """Check a JSON object's keys so a misspelled option fails instead of vanishing."""
    if not isinstance(value, dict):
        raise ValueError(f"{where} must be a JSON object")
    missing = [k for k in required if k not in value]
    unknown = sorted(set(value) - set(required) - set(optional))
    if missing or unknown:
        problems = [f"missing {', '.join(missing)}"] if missing else []
        problems += [f"unknown {', '.join(unknown)}"] if unknown else []
        raise ValueError(f"{where}: {'; '.join(problems)}")
    return value


def _list(value, where):
    if not isinstance(value, list):
        raise ValueError(f"{where} must be a JSON list")
    return value


def _text(value, where):
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{where} must be a non-empty string: {value!r}")
    return value


def _stations(stations):
    if (
        not isinstance(stations, list)
        or len(stations) < 2
        or any(not isinstance(s, str) or not s.strip() for s in stations)
        or len(set(stations)) != len(stations)
    ):
        raise ValueError(
            f"Expected an ordered sequence of two or more different stations: {stations}"
        )
    return tuple(stations)


def _radial(value):
    if type(value) is not int or not 0 <= value < 360:
        raise ValueError(
            f"Expected a grid radial in whole degrees from 0 to 359: {value}"
        )
    return value


def _fix_name(value):
    if not isinstance(value, str) or not re.fullmatch(r"[A-Z]{5}", value):
        raise ValueError(f"Expected a five-letter fix name: {value}")
    return value


def _distance(value):
    if type(value) not in (int, float) or not math.isfinite(value) or value <= 0:
        raise ValueError(f"Expected a positive distance in nautical miles: {value}")
    return value


@dataclass(frozen=True)
class StationRoute:
    ident: str
    title: str
    family: str
    alignments: tuple[tuple[str, ...], ...]


@dataclass(frozen=True)
class AltitudeChangeFix:
    name: str
    cross_station: str
    cross_radial_deg: int


@dataclass(frozen=True)
class IntersectionRoute:
    ident: str
    title: str
    stations: tuple[str, str]
    radials_deg: tuple[int, int]
    fix: str
    altitude_change_fix: AltitudeChangeFix | None


@dataclass(frozen=True)
class AirwayNetwork:
    station_routes: tuple[StationRoute, ...]
    intersection_routes: tuple[IntersectionRoute, ...]

    @property
    def fix_names(self):
        return {
            name
            for route in self.intersection_routes
            for name in (
                route.fix,
                route.altitude_change_fix.name if route.altitude_change_fix else None,
            )
            if name is not None
        }


def load_airways(path: Path | None = None) -> AirwayNetwork:
    """Load preferred routes, alternatives in priority order and off-route radials."""
    data = _fields(
        _read(path, "airways.json"),
        "airways.json",
        ("station_routes", "intersection_routes"),
    )
    station_routes = []
    for i, route in enumerate(_list(data["station_routes"], "station_routes")):
        where = f"station_routes[{i}]"
        _fields(route, where, ("id", "title", "family", "alignments"))
        _text(route["id"], f"{where}.id")
        _text(route["title"], f"{where}.title")
        if (
            route["family"] not in ("VOR", "NDB")
            or not isinstance(route["alignments"], list)
            or not route["alignments"]
        ):
            raise ValueError(
                f"{route['id']} needs a VOR or NDB family and at least one alignment"
            )
        station_routes.append(
            StationRoute(
                route["id"],
                route["title"],
                route["family"],
                tuple(_stations(alignment) for alignment in route["alignments"]),
            )
        )
    intersection_routes = []
    for i, route in enumerate(
        _list(data["intersection_routes"], "intersection_routes")
    ):
        where = f"intersection_routes[{i}]"
        _fields(
            route,
            where,
            ("id", "title", "stations", "radials_deg", "fix"),
            ("altitude_change_fix",),
        )
        _text(route["id"], f"{where}.id")
        _text(route["title"], f"{where}.title")
        stations = _stations(route["stations"])
        radials = tuple(
            _radial(radial)
            for radial in _list(route["radials_deg"], f"{where}.radials_deg")
        )
        if len(stations) != 2 or len(radials) != 2:
            raise ValueError(
                f"{route['id']} needs two stations and two defining radials"
            )
        extra = route.get("altitude_change_fix")
        optional_fix = None
        if extra is not None:
            acf = f"{route['id']} altitude_change_fix"
            _fields(extra, acf, ("name", "cross_station", "cross_radial_deg"))
            cross = _text(extra["cross_station"], f"{acf}.cross_station")
            if cross == stations[1]:
                raise ValueError(
                    f"{acf} needs a cross station other than {stations[1]}, "
                    "whose radial it crosses"
                )
            optional_fix = AltitudeChangeFix(
                _fix_name(extra["name"]),
                cross,
                _radial(extra["cross_radial_deg"]),
            )
        intersection_routes.append(
            IntersectionRoute(
                route["id"],
                route["title"],
                stations,
                radials,
                _fix_name(route["fix"]),
                optional_fix,
            )
        )
    ids = [r.ident for r in (*station_routes, *intersection_routes)]
    if len(set(ids)) != len(ids):
        raise ValueError("Airway identifiers must be unique")
    return AirwayNetwork(tuple(station_routes), tuple(intersection_routes))


@dataclass(frozen=True)
class ApproachSearch:
    segment_lengths_nm: tuple[tuple[float, float], ...]
    radial_sweep_segment_lengths_nm: tuple[tuple[float, float], ...]
    default_map_advance_nm: tuple[float, ...]
    map_advance_nm_by_airport: dict[str, tuple[float, ...]]

    def advances(self, airport, radial_sweep):
        if radial_sweep:
            return self.default_map_advance_nm
        return self.map_advance_nm_by_airport.get(airport, self.default_map_advance_nm)


@dataclass(frozen=True)
class TerminalRules:
    fix_names: dict[tuple[str, int, float], str]
    msa_sector_boundaries_deg: dict[str, tuple[int, ...]]
    approach_search: ApproachSearch


def _segments(pairs):
    if not pairs or any(len(pair) != 2 for pair in pairs):
        raise ValueError(
            "Each approach search needs pairs of final and intermediate lengths"
        )
    return tuple(
        (_distance(final), _distance(intermediate)) for final, intermediate in pairs
    )


def _advances(values):
    if not values:
        raise ValueError("Each approach search needs at least one MAP advance")
    return tuple(_distance(value) for value in values)


def load_terminal(path: Path | None = None) -> TerminalRules:
    """Index published names, sector boundaries and VOR approach search dimensions."""
    data = _fields(
        _read(path, "terminal.json"),
        "terminal.json",
        ("fixes", "msa_sector_boundaries_deg", "approach_search"),
    )
    fixes = {}
    for i, row in enumerate(_list(data["fixes"], "fixes")):
        _fields(row, f"fixes[{i}]", ("name", "station", "radial_deg", "distance_nm"))
        key = (
            _text(row["station"], f"fixes[{i}].station"),
            _radial(row["radial_deg"]),
            _distance(row["distance_nm"]),
        )
        name = _fix_name(row["name"])
        if key in fixes or name in fixes.values():
            raise ValueError(f"Duplicate terminal fix name or radio definition: {name}")
        fixes[key] = name
    sectors = {}
    msa = data["msa_sector_boundaries_deg"]
    if not isinstance(msa, dict):
        raise ValueError("msa_sector_boundaries_deg must be a JSON object")
    for station, values in msa.items():
        bounds = tuple(_radial(v) for v in _list(values, f"MSA sectors for {station}"))
        if (
            len(bounds) < 2
            or list(bounds) != sorted(set(bounds))
            or any((b - a) % 360 < 90 for a, b in zip(bounds, bounds[1:] + bounds[:1]))
        ):
            raise ValueError(
                f"{station} needs ordered MSA sector boundaries at least 90 degrees apart"
            )
        sectors[station] = bounds
    search = _fields(
        data["approach_search"],
        "approach_search",
        (
            "segment_lengths_nm",
            "radial_sweep_segment_lengths_nm",
            "default_map_advance_nm",
            "map_advance_nm_by_airport",
        ),
    )
    if not isinstance(search["map_advance_nm_by_airport"], dict):
        raise ValueError("approach_search.map_advance_nm_by_airport must be an object")
    return TerminalRules(
        fixes,
        sectors,
        ApproachSearch(
            _segments(search["segment_lengths_nm"]),
            _segments(search["radial_sweep_segment_lengths_nm"]),
            _advances(search["default_map_advance_nm"]),
            {
                station: _advances(values)
                for station, values in search["map_advance_nm_by_airport"].items()
            },
        ),
    )


AIRWAYS = load_airways()
TERMINAL = load_terminal()
