import numpy as np
import pytest

from bleakrock_charts.terminal.approach import NM, hold_bounds

DIMS = {  # 8260.3G Table 16-6-1: A-L, L-M, M-G, L-I, M-E
    4: (4.5, 4.3, 5.6, 3.5, 5.3),
    5: (4.9, 4.5, 6.1, 3.8, 5.7),
    6: (5.6, 4.8, 6.5, 4.2, 6.4),
    8: (6.5, 6.8, 9.3, 4.9, 7.7),
    9: (7.0, 7.0, 9.7, 5.3, 8.3),
    10: (7.6, 7.3, 10.4, 5.7, 8.9),
    12: (8.7, 7.8, 11.7, 6.5, 10.2),
}


def _length(pattern):
    al, lm, mg, _, _ = DIMS[pattern]
    return al + lm + mg


def _area_length(cap, climb, distance=0):
    shape = hold_bounds(np.zeros(2), 90, "right", distance, cap, climb=climb)
    xs = [x for x, _ in shape.exterior.coords]
    return (max(xs) - min(xs)) / NM


@pytest.mark.parametrize(
    ("cap", "level", "climb"),
    [
        (4000, 4, 4),  # 175 and 200 KIAS both give pattern 4 here
        (6000, 4, 5),  # 200 KIAS climb pattern
        (8000, 4, 8),  # above 6000 ft the 230 KIAS pattern applies
        (10000, 4, 9),
        (14000, 6, 10),
    ],
)
def test_climb_in_hold_uses_increased_airspeed_patterns(cap, level, climb):
    # ¶16-7-2.a: 200 KIAS pattern through 6000 ft, 230 KIAS above, for holds
    # restricted to 175 KIAS. The buffered extent grows by exactly the
    # template length difference between the two pattern numbers.
    grown = _area_length(cap, True) - _area_length(cap, False)
    assert grown == pytest.approx(_length(climb) - _length(level), abs=0.05)


def test_level_hold_size_is_unchanged():
    assert _area_length(8000, False) == pytest.approx(
        _area_length(6000, False), abs=1e-6
    )
    assert _area_length(8000, True) > _area_length(6000, True)


def test_departure_climb_hold_requests_climb_pattern(monkeypatch):
    from bleakrock_charts.terminal import approach, departure

    seen = []
    real = approach.hold_bounds

    def spy(*args, **kwargs):
        seen.append(kwargs.get("climb", False))
        return real(*args, **kwargs)

    monkeypatch.setattr(approach, "hold_bounds", spy)

    class Terrain:
        def peak(self, shape):
            return None

    station = {"x": 0.0, "z": 0.0, "ident": "XX", "family": "VOR"}
    assert departure._climb_hold(Terrain(), station, 90, 9000, 3000, 0) is None
    assert seen and all(seen)
