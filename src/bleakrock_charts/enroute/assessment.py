"""Terrain and radio evaluation for fictional, conventional Bleakrock routes."""

import math
from collections import defaultdict

import numpy as np
from shapely import affinity, intersects_xy
from shapely.geometry import MultiPoint
from shapely.ops import unary_union

NM = 1852.0
FT = 3.280839895013123
ALLOWANCE_FT = 300  # Scenario cap for unsurveyed above-ground obstacles and vegetation.
LOW_CEILING = 18000
VOR_PRIMARY_SPLAY = math.tan(math.radians(4.5))
VOR_OUTER_SPLAY = math.tan(math.radians(6.7))
TAN_30 = math.tan(math.radians(30))
# The straight Victor corridor is never narrower than these half-widths.
VICTOR_MIN_PRIMARY, VICTOR_MIN_OUTER = 2, 3


def victor_widths(distance_nm):
    """Primary and outer half-widths from the tracking VOR or common changeover."""
    return np.maximum(VICTOR_MIN_PRIMARY, distance_nm * VOR_PRIMARY_SPLAY), np.maximum(
        VICTOR_MIN_OUTER, distance_nm * VOR_OUTER_SPLAY
    )


def victor_clearance(lateral, primary, outer):
    secondary = 1000 + 500 * np.clip((outer - lateral) / (outer - primary), 0, 1)
    return np.where(lateral <= primary, 2000, secondary)


def _up(value):
    return math.ceil(value / 100) * 100


class AssessmentGrid:
    """Pool closed native cell maxima. Keep every cell that may intersect a boundary."""

    def __init__(self, source, metadata, towers):
        step = metadata["spacing"]
        block = max(1, round(128 / step))
        # Terrain tiles have 2^n native intervals on both axes. Each peak at a
        # southwest node includes all four cell boundaries; outer nodes add no cells.
        values = np.asarray(source)[:-1, :-1]
        rows, cols = values.shape
        if rows % block or cols % block:
            block = 1
        self.spacing = step * block
        self.margin = self.spacing / math.sqrt(2)
        self.x0, self.z0 = metadata["x0"], metadata["z0"]
        self.ground = (
            values.reshape(rows // block, block, cols // block, block)
            .max(axis=(1, 3))
            .astype(float)
            * FT
        )
        # Only extend a submerged surveyed edge at the outside limit of the
        # actual 8 x 8 terrain universe. Gaps inside the island remain unknown.
        bounds = metadata.get("basemap_bounds")
        tile_width = metadata.get("native_tile_width_m")
        self.native_bounds = (
            self.x0,
            self.z0,
            self.x0 + cols * step,
            self.z0 + rows * step,
        )
        if (
            bounds
            and tile_width
            and metadata.get("mover_slots") == 64
            and math.isclose(bounds[2] - bounds[0], 8 * tile_width)
            and math.isclose(bounds[3] - bounds[1], 8 * tile_width)
        ):
            pad = math.floor(12 * NM / self.spacing)
            west = (
                pad
                if math.isclose(self.x0, bounds[0]) and np.all(values[:, 0] < 0)
                else 0
            )
            south = (
                pad
                if math.isclose(self.z0, bounds[1]) and np.all(values[0, :] < 0)
                else 0
            )
            self.ground = np.pad(
                self.ground, ((south, 0), (west, 0)), constant_values=0
            )
            self.x0 -= west * self.spacing
            self.z0 -= south * self.spacing
        supplement = metadata.get("map_maxima", {})
        self.coarse = np.zeros(self.ground.shape, dtype=bool)
        if supplement and bounds:
            self._extend_from_map(supplement, bounds)
        self.obstacles = np.maximum(0, self.ground) + ALLOWANCE_FT
        self.obstacles[self.coarse] += supplement.get("allowance_ft", 0)
        for tower in towers:
            top = tower.get("top_elevation_m")
            if top is None:
                continue
            ix, iz = self.indices(tower["x"], tower["z"])
            if 0 <= iz < self.ground.shape[0] and 0 <= ix < self.ground.shape[1]:
                self.obstacles[iz, ix] = max(self.obstacles[iz, ix], top * FT)

    def _extend_from_map(self, supplement, bounds):
        s = self.spacing
        rows, cols = self.ground.shape
        west = max(0, math.ceil((self.x0 - bounds[0]) / s))
        south = max(0, math.ceil((self.z0 - bounds[1]) / s))
        nx = max(cols, math.ceil((bounds[2] - self.x0) / s))
        nz = max(rows, math.ceil((bounds[3] - self.z0) / s))
        self.ground = np.pad(
            self.ground, ((south, nz - rows), (west, nx - cols)), constant_values=np.nan
        )
        self.x0 -= west * s
        self.z0 -= south * s
        highest = np.full_like(self.ground, -np.inf)
        covered = np.zeros_like(self.ground)
        for x, z, ex, ez, ground in supplement["cells"]:
            x, z, ex, ez = (
                max(x, bounds[0]),
                max(z, bounds[1]),
                min(ex, bounds[2]),
                min(ez, bounds[3]),
            )
            if x >= ex or z >= ez:
                continue
            a, b = self.indices(x, z)
            c, d = math.ceil((ex - self.x0) / s), math.ceil((ez - self.z0) / s)
            xx = self.x0 + np.arange(a, c) * s
            zz = self.z0 + np.arange(b, d) * s
            areas = (np.minimum(zz + s, ez) - np.maximum(zz, z))[:, None] * (
                np.minimum(xx + s, ex) - np.maximum(xx, x)
            )
            covered[b:d, a:c] += areas
            np.maximum(highest[b:d, a:c], ground, out=highest[b:d, a:c])
        self.coarse = ~np.isfinite(self.ground) & (covered >= s * s * (1 - 1e-8))
        self.ground[self.coarse] = highest[self.coarse]

    def indices(self, x, z):
        return math.floor((x - self.x0) / self.spacing), math.floor(
            (z - self.z0) / self.spacing
        )

    def window(self, bounds):
        xmin, zmin, xmax, zmax = bounds
        rows, cols = self.ground.shape
        if (
            xmin < self.x0
            or zmin < self.z0
            or xmax > self.x0 + cols * self.spacing
            or zmax > self.z0 + rows * self.spacing
        ):
            return None
        ix, iz = self.indices(xmin, zmin)
        ex, ez = self.indices(xmax, zmax)
        xs = np.arange(ix, min(ex + 1, cols))
        zs = np.arange(iz, min(ez + 1, rows))
        cut = np.s_[iz : iz + len(zs), ix : ix + len(xs)]
        return (
            self.x0 + (xs + 0.5) * self.spacing,
            self.z0 + (zs[:, None] + 0.5) * self.spacing,
            self.ground[cut],
            self.obstacles[cut],
            self.coarse[cut],
        )

    def shape_altitude(self, polygon, clearance):
        window = self.window(polygon.bounds)
        if window is None:
            return None
        x, z, _, obstacles, _ = window
        selected = obstacles[intersects_xy(polygon.buffer(self.margin), x, z)]
        if not selected.size or not np.all(np.isfinite(selected)):
            return None
        return _up(selected.max() + clearance)


def _backward_climb(required, miles):
    """Integrate the 100 / 120 / 150 ft per NM TERPS bands backward from each obstacle."""
    remaining = np.maximum(miles, 0).copy()
    altitude = required.copy()
    for lower, rate in ((10000, 100), (5000, 120), (0, 150)):
        used = np.minimum(remaining, np.maximum(0, altitude - lower) / rate)
        altitude -= used * rate
        remaining -= used
    return _up(altitude.max())


def _profile(leg, grid):
    a, b = leg["a"], leg["b"]
    ax, az, bx, bz = a["x"], a["z"], b["x"], b["z"]
    victor = leg["family"] == "VOR"
    primary, outer = victor_widths(leg["nm"] / 2) if victor else (4.34, 8.68)
    r = outer * NM + (grid.margin if victor else 0)
    bounds = (min(ax, bx) - r, min(az, bz) - r, max(ax, bx) + r, max(az, bz) + r)
    window = grid.window(bounds)
    if window is None:
        return None
    x, z, ground, obstacles, coarse = window
    length = leg["nm"] * NM
    ux, uz = (bx - ax) / length, (bz - az) / length
    along = (x - ax) * ux + (z - az) * uz
    projection = np.clip(along, 0, length)
    # Each 128 m analysis square contributes its entire maximum. Using the
    # lower distance bound includes squares straddling either corridor edge.
    lateral = (
        np.maximum(
            0,
            np.hypot(x - ax - projection * ux, z - az - projection * uz) - grid.margin,
        )
        / NM
    )
    if victor:
        distance = np.minimum(projection, length - projection) / NM
        primary, outer = victor_widths(
            np.minimum(leg["nm"] / 2, distance + grid.margin / NM)
        )
    inside = lateral <= outer
    if not np.all(np.isfinite(obstacles[inside])):
        return None
    d = lateral[inside]
    t = projection[inside] / NM
    if victor:
        roc = victor_clearance(d, primary[inside], outer[inside])
    else:
        stat_miles = np.maximum(0, d - primary) * NM / 1609.344
        secondary = 1000 + np.select(
            [stat_miles <= 1, stat_miles <= 2, stat_miles <= 3, stat_miles <= 4],
            [500, 400, 300, 200],
            default=100,
        )
        # Facility to midpoint leg distances include cell extent. Above 25 NM
        # the LF secondary clearance is a fixed 1,500 ft in mountainous terrain.
        away = np.minimum(t, leg["nm"] - t) + grid.margin / NM
        secondary = np.where(away > 25, 1500, secondary)
        roc = np.where(d <= primary, 2000, secondary)
    required = obstacles[inside] + roc
    # Delayed fix recognition: place each terrain cell one half-diagonal closer
    # to the adverse 2 NM station displacement when computing available climb.
    offset = 2 + grid.margin / NM
    return {
        "moca": _up(required.max()),
        "uses_coarse": bool(coarse[inside].any()),
        "uses_ocean": bounds[0] < grid.native_bounds[0]
        or bounds[1] < grid.native_bounds[1],
        "terrain": _up(max(0, float(ground[inside].max()))),
        "crossing_a": _backward_climb(required, t - offset),
        "crossing_b": _backward_climb(required, leg["nm"] - t - offset),
    }


def _radio(leg, msl_ft, ocean_m, *, full_radial=False):
    """Require signal across assigned halves, or from one VOR to its dogleg fix."""
    distance = leg["nm"] if full_radial else leg["nm"] / 2
    # Retain at least the original signal-check margin, including for cross radials.
    primary = max(4, distance * VOR_PRIMARY_SPLAY) if leg["family"] == "VOR" else 4.34
    lateral_nm = math.hypot(distance, primary)
    stations = (leg["a"],) if full_radial else (leg["a"], leg["b"])
    for station in stations:
        if not station["radio_position_verified"]:
            return None
        tx_ft = station["radio_elevation_m"] * FT
        slant = math.hypot(lateral_nm, (msl_ft - tx_ft) / FT / NM)
        if leg["family"] == "NDB":
            limit = station.get("ndb_range_nm")
            if limit is None:
                return None
        else:
            # Use the smaller of the two horizon implementations (the other
            # game receiver clamps world heights to the positive ocean value).
            tx_world = max(0, tx_ft + ocean_m * FT)
            rx_world = max(0, msl_ft + ocean_m * FT)
            limit = 1.23 * (math.sqrt(tx_world) + math.sqrt(rx_world))
        if slant >= limit:
            return False
    return True


def _unit(a, b):
    dx, dz = b["x"] - a["x"], b["z"] - a["z"]
    norm = math.hypot(dx, dz)
    return dx / norm, dz / norm


def _turn_polygon(
    fix,
    incoming,
    outgoing,
    delta,
    arc_radius,
    index_offset,
    outgoing_width,
    advance=2,
    corridor_width=None,
):
    """Sweep two adverse overhead-index arcs, add both 30-degree reconnects.

    The reconnect lines converge on the outbound course at 30 degrees. They
    first reach the full-size ``outgoing_width``. If ``corridor_width`` is
    narrower (the island-scale Victor corridor), each line continues at the
    same angle until it meets that width, so the overshoot band between the
    two boundaries stays inside the assessed turn area.
    """
    x, z = fix["x"], fix["z"]
    ix, iz = incoming
    ox, oz = outgoing
    angle = math.atan2(ix, iz)
    turn_side = 1 if delta > 0 else -1
    right = np.array([iz, -ix])
    outbound_right = np.array([oz, -ox])
    outbound = np.array(outgoing)
    points = []
    for side in (-1, 1):
        index = advance * np.array(incoming) + side * index_offset * right
        center = index + turn_side * arc_radius * right
        for heading in np.linspace(
            angle, angle + delta, max(3, math.ceil(abs(math.degrees(delta)) / 2) + 1)
        ):
            point = center - turn_side * arc_radius * np.array(
                [math.cos(heading), -math.sin(heading)]
            )
            points.append(point)
    # For each side, find the downstream-most point where a line angled
    # toward the centerline at 30 degrees can regain the normal route width.
    points_array = np.array(points)
    along = points_array @ outbound
    cross = points_array @ outbound_right
    widths = [outgoing_width]
    if corridor_width is not None and corridor_width < outgoing_width:
        widths.append(corridor_width)
    for width in widths:
        for side in (-1, 1):
            excess = side * cross - width
            protrudes = excess > 0
            if protrudes.any():
                reach = np.max((along + excess / TAN_30)[protrudes])
                points.append(reach * outbound + side * width * outbound_right)
    coordinates = [(x + point[0] * NM, z + point[1] * NM) for point in points]
    # 2-degree arc chords miss <0.002 NM at 8 NM radius; a 0.01 NM buffer
    # covers that chord sagitta and sub-metre coordinate rounding.
    return MultiPoint(coordinates).convex_hull.buffer(0.01 * NM)


def radial_intersection(a, bearing_a, b, bearing_b):
    """Intersect forward game-grid radial rays in world metres."""

    def unit(deg):
        angle = math.radians(deg)
        return np.array([math.sin(angle), math.cos(angle)])

    u, v = unit(bearing_a), unit(bearing_b)
    matrix = np.column_stack((u, -v))
    if abs(np.linalg.det(matrix)) < 1e-6:
        return None
    t, s = np.linalg.solve(matrix, [b["x"] - a["x"], b["z"] - a["z"]])
    if min(t, s) <= 0:
        return None
    return np.array([a["x"], a["z"]]) + t * u


def _intersection_turn(grid, fix, previous, following, delta, base, envelopes=None):
    def bearing(station):
        ux, uz = _unit(station, fix)
        return math.degrees(math.atan2(ux, uz))

    entry = bearing(previous)
    origins = fix["_corners"]
    origin = np.array([fix["x"], fix["z"]])

    def envelope(radius, width, corridor, secondary):
        # Sweep the two extreme inbound courses and the nominal course.
        # Translate their hull over every corner of the fix-displacement area.
        shapes = []
        for offset in (-4.5, 0, 4.5):
            rad = math.radians(entry + offset)
            shapes.append(
                _turn_polygon(
                    fix,
                    (math.sin(rad), math.cos(rad)),
                    _unit(fix, following),
                    delta - math.radians(offset),
                    radius,
                    0,
                    width,
                    advance=0,
                    corridor_width=corridor,
                )
            )
        template = unary_union(shapes).convex_hull
        shifted = [affinity.translate(template, *(o - origin)) for o in origins]
        # Small arc interpolation margin. The secondary index may lie 2 NM
        # beyond a primary index, including along the crossing radial.
        return unary_union(shifted).convex_hull.buffer(
            (0.1 + (2 if secondary else 0)) * NM
        )

    for low in [True, False] if base < 10000 else [False]:
        inner_shape = envelope(2 if low else 6, 4, VICTOR_MIN_PRIMARY, False)
        outer_shape = envelope(4 if low else 8, 6, VICTOR_MIN_OUTER, True)
        inner = grid.shape_altitude(inner_shape, 2000)
        outer = grid.shape_altitude(outer_shape, 1500)
        if inner is None or outer is None:
            return None
        if not low or max(inner, outer) < 10000:
            if envelopes is not None:
                envelopes.extend([(inner_shape, 2000), (outer_shape, 1500)])
            return max(inner, outer)


def _turn_check(
    grid,
    previous,
    fix,
    following,
    prior_mea,
    next_mea,
    outbound_family,
    *,
    envelopes=None,
):
    u = _unit(previous, fix)
    v = _unit(fix, following)
    delta = (math.atan2(v[0], v[1]) - math.atan2(u[0], u[1]) + math.pi) % (
        2 * math.pi
    ) - math.pi
    angle = round(abs(math.degrees(delta)), 1)
    if not prior_mea or not next_mea:
        return angle, None, None, "NE: adjacent MEA unavailable"
    base = max(prior_mea, next_mea)
    if angle < 1:
        return angle, None, None, "NO HIGHER MTA"
    if fix.get("intersection"):
        value = _intersection_turn(
            grid, fix, previous, following, delta, base, envelopes
        )
        if value is None or value >= LOW_CEILING:
            return angle, None, None, "NE: intersection turn lacks a low minimum"
        return (
            angle,
            value if value > base else None,
            value,
            "MTA" if value > base else "NO HIGHER MTA",
        )
    victor = outbound_family == "VOR"
    primary, outer = (4, 6) if victor else (4.34, 8.68)
    # Victor turns reconnect at full size, then taper at the same 30 degrees
    # into the narrower island corridor. NDB turn and leg widths already match.
    narrow_primary = VICTOR_MIN_PRIMARY if victor else None
    narrow_outer = VICTOR_MIN_OUTER if victor else None
    for low in [True, False] if base < 10000 else [False]:
        protected = _turn_polygon(
            fix,
            u,
            v,
            delta,
            2 if low else 6,
            2,
            primary,
            corridor_width=narrow_primary,
        )
        secondary = _turn_polygon(
            fix,
            u,
            v,
            delta,
            4 if low else 8,
            4,
            outer,
            corridor_width=narrow_outer,
        )
        inner = grid.shape_altitude(protected, 2000)
        outer_alt = grid.shape_altitude(secondary, 1500)
        if inner is None or outer_alt is None:
            return angle, None, None, "NE: turn extends beyond elevation coverage"
        value = max(inner, outer_alt)
        if low and value >= 10000:
            continue
        if value >= LOW_CEILING:
            return angle, None, None, "NE: turning altitude reaches Class A"
        return (
            (angle, None, value, "NO HIGHER MTA")
            if value <= base
            else (angle, value, value, "MTA")
        )


def assess_movements(legs, grid):
    by_fix = defaultdict(list)
    for leg in legs:
        leg["turns"] = []
        leg["mca_evaluations"] = []
        by_fix[leg["a"]["name"]].append((leg, "a", "b"))
        by_fix[leg["b"]["name"]].append((leg, "b", "a"))
    for incident in by_fix.values():
        for outbound, key, opposite in incident:
            fix = outbound[key]
            for inbound, other_key, previous_key in incident:
                if inbound is outbound:
                    continue
                # A VOR and NDB at a shared airport are distinct if the
                # instrument components are appreciably separated.
                apart = math.hypot(
                    fix["x"] - inbound[other_key]["x"],
                    fix["z"] - inbound[other_key]["z"],
                )
                prior_mea = inbound["mea_ft"] if apart <= 100 else None
                out_mea = outbound["mea_ft"]

                deg, mta, turn_floor, reason = _turn_check(
                    grid,
                    inbound[previous_key],
                    fix,
                    outbound[opposite],
                    prior_mea,
                    out_mea,
                    outbound["family"],
                )
                move = {
                    "at": fix["name"],
                    "from_route": inbound["name"],
                    "from": inbound[previous_key]["name"],
                    "to_route": outbound["name"],
                    "to": outbound[opposite]["name"],
                    "turn_deg": deg,
                    "available_below_18000": not reason.startswith("NE"),
                }
                outbound["turns"].append(
                    {
                        **move,
                        "mta_ft": mta,
                        "turn_obstacle_floor_ft": turn_floor,
                        "status": reason,
                    }
                )
                mca = None
                if reason.startswith("NE"):
                    status = reason
                else:
                    # Enter the outgoing segment with adequate clearance for
                    # the climb. Without a published MTA the crossing also
                    # carries the turn floor. A published MTA is the turn
                    # restriction, so the MCA is charted only above it.
                    needed = outbound["_crossing_" + key]
                    if mta is None:
                        needed = max(needed, turn_floor or 0)
                    mca = (
                        needed
                        if out_mea > prior_mea
                        and needed > prior_mea
                        and (mta is None or needed > mta)
                        else None
                    )
                    status = "MCA" if mca is not None else "NO HIGHER MCA"
                outbound["mca_evaluations"].append(
                    {**move, "mca_ft": mca, "status": status}
                )
            for tag, records in [
                ("mta", outbound["turns"]),
                ("mca", outbound["mca_evaluations"]),
            ]:
                at = [m for m in records if m["at"] == fix["name"]]
                vals = [m[tag + "_ft"] for m in at if m[tag + "_ft"] is not None]
                outbound[tag + "_at_" + key + "_ft"] = max(vals, default=None)
                outbound[tag + "_at_" + key + "_status"] = (
                    "NE"
                    if any(m["status"].startswith("NE") for m in at)
                    else ("REQUIRED" if vals else "NONE")
                )


def evaluate_routes(
    legs, heights, data, basemap=None, *, native_peaks=False, grid=None
):
    """Populate conventional leg minima, then evaluate every joined direction."""
    meta = data["terrain"]
    if grid is None:
        grid = AssessmentGrid(heights, meta, data.get("towers", []))
    for leg in legs:
        leg.update(
            mea_ft=None,
            moca_ft=None,
            mra_ft=None,
            terrain_ft=None,
            turns=[],
            mca_evaluations=[],
            radio_status="NOT EVALUATED",
            mra_status="N/A: on-station fix, no intersecting radial",
            terrain_basis="native maxima" if native_peaks else "sampled DEM only",
        )
        result = _profile(leg, grid)
        if result is None:
            leg["status"] = "NE: incomplete numeric terrain footprint"
            continue
        leg["terrain_ft"] = result["terrain"]
        if native_peaks and result["uses_ocean"]:
            leg["terrain_basis"] = "native maxima plus verified exterior ocean"
        if native_peaks and result["uses_coarse"]:
            leg["terrain_basis"] += (
                f" with registered game map maxima (+{meta['map_maxima']['allowance_ft']} ft)"
            )
        if not native_peaks:
            leg["status"] = "NE: sampled grid does not bound native peaks"
            continue
        if result["moca"] >= LOW_CEILING:
            leg["status"] = "NE: obstruction minimum reaches Class A"
            continue
        leg["moca_ft"] = result["moca"]
        leg["_crossing_a"], leg["_crossing_b"] = (
            result["crossing_a"],
            result["crossing_b"],
        )
        for candidate in range(result["moca"], LOW_CEILING, 100):
            check = _radio(leg, candidate, meta["ocean_world_y_m"])
            if check is None:
                leg["radio_status"] = "missing serialized station data"
                break
            if check:
                leg["radio_status"] = "continuous modeled signal through midpoint COP"
                leg["mea_ft"] = candidate
                break
        if leg["mea_ft"] is None:
            if leg["radio_status"] == "NOT EVALUATED":
                leg["radio_status"] = "no continuous signal below Class A"
            leg["status"] = "MOCA ONLY: " + leg["radio_status"]
        else:
            leg["status"] = "ESTABLISHED (simulator)"
    assess_movements(legs, grid)


def corridor_terrain(leg, heights, terrain):
    """Return the highest sampled terrain in the legacy four-mile capsule."""
    a, b = leg["a"], leg["b"]
    ax, az = a["x"], a["z"]
    dx, dz = b["x"] - ax, b["z"] - az
    length_squared = dx * dx + dz * dz
    radius = 4 * NM
    x0, z0, step = terrain["x0"], terrain["z0"], terrain["spacing"]
    rows, cols = heights.shape
    xmin, xmax = sorted((ax, b["x"]))
    zmin, zmax = sorted((az, b["z"]))
    left = math.floor((xmin - radius - x0) / step)
    right = math.ceil((xmax + radius - x0) / step)
    bottom = math.floor((zmin - radius - z0) / step)
    top = math.ceil((zmax + radius - z0) / step)
    if left < 0 or bottom < 0 or right >= cols or top >= rows:
        return None
    x = x0 + np.arange(left, right + 1) * step - ax
    peak = None
    for row in range(bottom, top + 1, 96):
        end = min(row + 96, top + 1)
        z = z0 + np.arange(row, end)[:, None] * step - az
        along = (
            np.clip((x * dx + z * dz) / length_squared, 0, 1) if length_squared else 0
        )
        inside = np.hypot(x - along * dx, z - along * dz) <= radius
        samples = heights[row:end, left : right + 1][inside]
        if samples.size:
            if not np.all(np.isfinite(samples)):
                return None
            peak = (
                float(samples.max())
                if peak is None
                else max(peak, float(samples.max()))
            )
    return _up(max(0, peak) * FT) if peak is not None else None
