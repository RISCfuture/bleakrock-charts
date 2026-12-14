"""Model assumptions and UI metadata kept separate from extracted aircraft data."""

from dataclasses import dataclass


@dataclass(frozen=True)
class Cruise:
    id: str
    label: str
    rpm: int
    target_afr: float
    description: str


@dataclass(frozen=True)
class Aircraft:
    id: str
    label: str
    prefab: str
    build: str
    engine_sha256: str
    torque_offset: int
    rpm_offset: int
    climb_kt: float
    climb_afr: float
    descent_kt: float
    descent_afr: float
    sink_fpm: float
    cruise: tuple[Cruise, ...]
    default_power: str
    default_weight: int
    default_altitude: int
    altitudes: tuple[int, ...]
    weights: tuple[int, ...]
    incidence_deg: float
    tail_drag_area: float


STEED = Aircraft(
    id="steed-stol",
    label="Steed STOL",
    prefab="SteedSTOL",
    build="27120041",
    # DSEngine's two 11-sample lookup arrays in this exact managed assembly.
    engine_sha256="36e00ffa91eff6fd3a4f5c5e951ecb50433af76c865841fb51b0b0a10cd205ac",
    torque_offset=1764832,
    rpm_offset=1764892,
    climb_kt=62,
    climb_afr=12.8,
    descent_kt=75,
    descent_afr=13.5,
    sink_fpm=500,
    cruise=(
        Cruise(
            "economy",
            "Economy",
            2000,
            14.5,
            "Uses the least fuel per mile.",
        ),
        Cruise(
            "normal",
            "Normal",
            2300,
            13.5,
            "Balances cruise speed and fuel use for everyday flying.",
        ),
        Cruise(
            "power",
            "Power",
            2550,
            12.8,
            "Gives the fastest cruise and the highest fuel burn.",
        ),
    ),
    default_power="normal",
    default_weight=640,
    default_altitude=5000,
    # Extra sample for the fine propeller's economy curve near 18,000 ft.
    altitudes=(*range(0, 18000, 1000), 17500, 18000),
    weights=tuple(range(500, 816, 20)) + (816,),
    incidence_deg=1.85,
    tail_drag_area=4.0 * 0.006,
)

AIRCRAFT = (STEED,)
