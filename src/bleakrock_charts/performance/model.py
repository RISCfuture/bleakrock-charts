"""Vectorized, reduced-order steady flight model. All times here use physics seconds
except for fuel flow, which is reported per *game clock* hour.
"""

import numpy as np
from scipy.interpolate import CubicHermiteSpline

KNOT = 1852 / 3600
FPM = 60 / 0.3048


def curve(record):
    """Unity's clamped unweighted Hermite curves can have separate in/out slopes."""
    pts = record["m_Curve"]
    if any(k["weightedMode"] for k in pts):
        raise ValueError("Weighted Unity curve needs a different interpolator")
    x, y, left, right = map(
        np.array,
        zip(*[(k["time"], k["value"], k["inSlope"], k["outSlope"]) for k in pts]),
    )
    spline = CubicHermiteSpline(x, y, right)
    # Correct the endpoint tangent of each interval without changing its starting slope.
    change = left[1:] - right[1:]
    spline.c[0] += change / np.diff(x) ** 2
    spline.c[1] -= change / np.diff(x)
    return lambda t: spline(np.clip(t, x[0], x[-1]))


def isa(ft):
    """ISA troposphere and the Steed air filter's separate intake correction."""

    def pressure(h):
        return 101325 * (1 - 6.8753498e-6 * h) ** 5.2561

    c = 15 - 0.0019812 * ft
    rho = pressure(ft) / (287.058 * (c + 273.15))
    intake = pressure(ft - 120 * c) / (287.1 * (c + 273.15))
    return rho, intake * 0.00524 * 0.5 * 0.9 / 0.00022


def mixture(rich_afr, target):
    fraction = np.minimum(1, (rich_afr / target) ** (1 / 0.3))
    efficiency = np.exp(-(((rich_afr / fraction**0.3 - 12.8) / 5) ** 2))
    return fraction, efficiency


def _root(fn, low, high):
    """Bisection of many increasing crossings in parallel, with a checked bracket."""
    if np.any(fn(low) > 0) or np.any(fn(high) < 0):
        raise ValueError(f"Unbracketed operating point in [{low}, {high}]")
    for _ in range(23):
        x = (low + high) * 0.5
        less = fn(x) < 0
        low, high = np.where(less, x, low), np.where(less, high, x)
    return (low + high) * 0.5


class Model:
    """One prop/wing combination. Solve all wheel, altitude and mass samples together."""

    def __init__(self, spec, frame, prop, mods):
        self.spec = spec
        self.frame = frame
        p = frame.props[prop]
        self.d = 2 * p["Radius"] * p["UsableRadiusPercentage"]
        self.ct = curve(p["ThrustTable"])
        self.cq = curve(p["TorqueTable"])
        # Tabulate the pre-stall lift inverse once. Drag is evaluated at the same angle.
        self.angles = np.linspace(-5, 15, 4001)

        def wing(key, strength):
            y = curve(frame.foil[key])(self.angles)
            if mods:
                delta = np.array(
                    [curve(frame.wings[m][key + "Delta"])(self.angles) for m in mods]
                )
                y += delta.sum(axis=0) * np.clip(
                    1 - strength * np.abs(delta).sum(axis=0), 0.75, 1
                )
            return y

        self.cl = wing("CL", 0.02)
        self.cd = wing("CD", 0.2)
        if np.any(np.diff(self.cl) <= 0):
            raise ValueError("Lift curve cannot be inverted on this interval")

    def solve(self, ft, mass, wheel_area):
        """Return phase -> field -> samples, axes [wheel, altitude, mass]."""
        spec, frame = self.spec, self.frame
        ft = np.asarray(ft)[None, :, None]
        force = np.asarray(mass)[None, None, :] * 9.81
        rho, rich = isa(ft)
        body = frame.drag * (frame.frontal_area + np.asarray(wheel_area)[:, None, None])
        shape = np.broadcast_shapes(force.shape, ft.shape, body.shape)

        def airframe(v):
            q = 0.5 * rho * v * v
            cl = force / (frame.area * q)
            alpha = np.interp(cl, self.cl, self.angles)
            axial = v * np.cos(np.deg2rad(alpha - spec.incidence_deg))
            drag = q * (
                body
                + frame.area * np.interp(cl, self.cl, self.cd)
                + spec.tail_drag_area
            )
            return axial, drag

        def engine(rpm, throttle, eff):
            nominal = np.interp(rpm, frame.rpm, frame.torque)
            demand = (27000 + 74325 * throttle**0.3) / 101325
            return eff * (
                nominal * demand * 1.35582 - 0.00017 * (1 - throttle) * rpm * rpm
            )

        # Deadstick uses a fixed density for the propeller and local density on the wings.
        def load(rpm, axial):
            return (
                self.cq(60 * axial / (rpm * self.d))
                * 1.225
                * (rpm / 60) ** 2
                * self.d**5
            )

        def thrust(rpm, axial):
            return (
                self.ct(60 * axial / (rpm * self.d))
                * 1.225
                * (rpm / 60) ** 2
                * self.d**4
            )

        def excess_thrust(v, rpm):
            axial, drag = airframe(v)
            return thrust(rpm, axial) - drag

        def throttle_for(rpm, axial, eff):
            torque = load(rpm, axial)
            return _root(lambda t: engine(rpm, t, eff) - torque, 0, 1)

        def sample(v, n, t, m, rate):
            if np.any(force / (0.5 * rho * v * v * frame.area) > self.cl[-1]):
                raise ValueError("Flight outside modeled lift range")
            flow = 0.018333333 * n * np.maximum(0.65, t) * m**0.3
            return {
                k: np.broadcast_to(x, shape)
                for k, x in dict(
                    kt=v / KNOT,
                    rpm=n,
                    throttle=t * 100,
                    mixture=m * 100,
                    lph=flow,
                    fpm=rate,
                ).items()
            }

        result = {}
        v = spec.climb_kt * KNOT
        m, eff = mixture(rich, spec.climb_afr)
        axial, drag = airframe(v)
        n = _root(lambda rpm: load(rpm, axial) - engine(rpm, 1, eff), 1000, 3200)
        excess = thrust(n, axial) - drag
        if np.any(excess <= 0):
            raise ValueError("Climb unavailable")
        result["climb"] = sample(v, n, 1, m, excess * v / force * FPM)

        # Invert the propeller for the required thrust, then find the throttle
        # that balances its torque on the powered branch.
        v = spec.descent_kt * KNOT
        m, eff = mixture(rich, spec.descent_afr)
        axial, drag = airframe(v)
        required = drag - spec.sink_fpm / FPM * force / v
        n = _root(lambda rpm: thrust(rpm, axial) - required, 1050, 2400)
        thr = throttle_for(n, axial, eff)
        result["descent"] = sample(v, n, thr, m, -spec.sink_fpm)

        # Each cruise target fixes the propeller speed. Solve level flight
        # first, then the throttle required to sustain that RPM and fuel flow.
        for profile in spec.cruise:
            m, eff = mixture(rich, profile.target_afr)
            n = profile.rpm
            v = _root(lambda speed: -excess_thrust(speed, n), 30, 85)
            axial, _ = airframe(v)
            thr = throttle_for(n, axial, eff)
            result[profile.id] = sample(v, n, thr, m, 0)
        return result
