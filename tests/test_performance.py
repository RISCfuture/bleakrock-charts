"""The distributed tables are usable without Unity assets or a simulator save."""

import hashlib
import json
from itertools import product

import numpy as np
import pytest

from bleakrock_charts.performance.definitions import STEED
from bleakrock_charts.performance.generate import axes, compact
from bleakrock_charts.performance.model import curve, isa, mixture
from tools.build_site import SITE, read_index

ROOT = SITE / "performance"


@pytest.fixture(scope="module")
def steed():
    catalog = json.loads((ROOT / "catalog.json").read_text())
    assert catalog["v"] == 1 and catalog["clock"] == 6
    return next(a for a in catalog["aircraft"] if a["id"] == STEED.id)


def lookup(ac, key, mode, altitude=5000, weight=640):
    table = json.loads((ROOT / (ac["tables"][key] + ".json")).read_text())
    i, j = ac["altitudes"].index(altitude), ac["weights"].index(weight)

    def value(field):
        if not isinstance(field, list):
            return field
        return (
            field[i]
            if len(field) == len(ac["altitudes"])
            else field[i * len(ac["weights"]) + j]
        )

    return {name: value(field) for name, field in table["phases"][mode].items()}


def test_catalog_and_assets(steed):
    assert steed["build"] == str(read_index()["game_build"])
    assert steed["usableFuelLitres"] == pytest.approx(2 * 78.192749)
    assert steed["verticalAfr"] == {
        "climb": STEED.climb_afr,
        "descent": STEED.descent_afr,
    }
    targets = {p["id"]: p["rpm"] for p in steed["profiles"]}
    assert targets == {"economy": 2000, "normal": 2300, "power": 2550}
    a, w = axes(STEED)
    assert steed["weights"] == w.tolist() and steed["altitudes"] == a.tolist()
    assert [o["default"] for o in steed["options"]] == ["A", "13A", False, False, False]
    assert steed["defaults"] == {"altitude": 5000, "power": "normal", "weight": 640}
    dimensions = [
        [c["id"] for c in option["choices"] if not c.get("disabled")]
        if "choices" in option
        else ["0", "1"]
        for option in steed["options"]
    ]
    assert dimensions[:2] == [
        list("ABCDF"),
        ["13A", "13B", "16", "19", "22", "24", "26"],
    ]
    assert {"-".join(key) for key in product(*dimensions)} == steed["tables"].keys()
    for digest in set(steed["tables"].values()):
        content = (ROOT / (digest + ".json")).read_bytes()
        assert hashlib.sha256(content).hexdigest()[:16] == digest
        table = json.loads(content)
        assert table["v"] == 1
        assert set(table["phases"]) == {
            "climb",
            "descent",
            "economy",
            "normal",
            "power",
        }
        for mode, fields in table["phases"].items():
            if mode in targets:
                assert fields["rpm"] == targets[mode]
            assert set(fields) == {"kt", "rpm", "lph", "fpm", "throttle", "mixture"}
            for col in fields.values():
                assert np.size(col) in (1, len(a), len(a) * len(w))
                assert np.isfinite(col).all()
            assert np.min(fields["kt"]) > 0 and np.min(fields["lph"]) > 0
            assert np.max(fields["throttle"]) <= 100 and np.min(fields["throttle"]) >= 0
            assert np.min(fields["mixture"]) > 0 and np.max(fields["mixture"]) <= 100
            if mode == "climb":
                assert np.min(fields["fpm"]) > 0
            else:
                assert fields["fpm"] == (-500 if mode == "descent" else 0)


def test_equipment_effects(steed):
    def speed(key):
        return lookup(steed, key, "normal")["kt"]

    assert len({speed(f"{p}-13A-0-0-0") for p in "ABCDF"}) == 5
    assert speed("A-13A-0-0-0") == speed("A-13B-0-0-0")
    tyres = [speed(f"A-{w}-0-0-0") for w in ("13A", "16", "19", "22", "24", "26")]
    assert all(x > y for x, y in zip(tyres, tyres[1:]))
    assert (
        len({speed("A-13A-" + "-".join(bits)) for bits in product("01", repeat=3)}) == 8
    )
    assert (
        lookup(steed, "B-13A-0-0-0", "climb")["fpm"]
        > lookup(steed, "A-13A-0-0-0", "climb")["fpm"]
    )


@pytest.mark.parametrize(
    "ft,lb,phase,kt,rpm,fpm,lph",
    [
        (0, 500, "climb", 62, 2496, 1727, 45.75),
        (5000, 640, "economy", 84.41, 2000, 0, 19.02),
        (5000, 640, "normal", 97.19, 2300, 0, 26.10),
        (5000, 640, "power", 107.81, 2550, 0, 36.12),
        (5000, 640, "climb", 62, 2510, 1425, 41.61),
        (5000, 640, "descent", 75, 1291, -500, 13.19),
        (18000, 816, "normal", 106.40, 2300, 0, 14.94),
        (18000, 816, "descent", 75, 1194, -500, 7.11),
    ],
)
def test_against_independent_scalar_solver(steed, ft, lb, phase, kt, rpm, fpm, lph):
    # Baselines from the feasibility study's Brent solver, using ISA temperature
    # and the same target mixture and power schedules as the vectorized generator.
    row = lookup(steed, "A-13A-0-0-0", phase, ft, lb)
    assert row["kt"] == pytest.approx(kt, abs=0.02)
    assert row["rpm"] == pytest.approx(rpm, abs=1)
    assert row["fpm"] == pytest.approx(fpm, abs=1)
    assert row["lph"] == pytest.approx(lph, abs=0.02)
    flow = (
        0.018333333
        * row["rpm"]
        * max(0.65, row["throttle"] / 100)
        * (row["mixture"] / 100) ** 0.3
    )
    assert flow == pytest.approx(row["lph"], abs=0.025)


def test_curve_tangents_mixture_and_compression():
    f = curve(
        {
            "m_Curve": [
                dict(weightedMode=0, time=0, value=0, inSlope=0, outSlope=1),
                dict(weightedMode=0, time=1, value=1, inSlope=0, outSlope=2),
            ]
        }
    )
    np.testing.assert_allclose(f([-1, 0.5, 2]), [0, 0.625, 1])
    assert mixture(isa(0)[1], 12.8)[0] == 1
    assert mixture(isa(5000)[1], 13.5)[0] == pytest.approx(0.59844, abs=1e-5)
    assert compact(np.array([[1, 1], [1, 1]])) == 1
    assert compact(np.array([[1, 1], [2, 2]])) == [1, 2]
    assert compact(np.array([[1, 2], [3, 4]])) == [1, 2, 3, 4]
