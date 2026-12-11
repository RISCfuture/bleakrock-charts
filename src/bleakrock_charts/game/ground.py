"""Terminal chart geometry from the installed World2 scene. Horizontal units are metres.

Runway ends follow the oriented Runway reference object and its game-displayed
designators. Elevations use the game's ocean as datum.
"""

import itertools
import json
import math
import re
from collections import defaultdict
from pathlib import Path

import numpy as np
import shapely
import UnityPy
from scipy.spatial import ConvexHull, QhullError
from UnityPy.helpers.MeshHelper import MeshHandler

from bleakrock_charts.game.bundle_io import Bundle
from bleakrock_charts.game.extract import (
    Scene,
    _airport_table,
    _asset,
    _bundle,
    _components,
    _first,
    _one,
    _runway,
    _translations,
    _world_scene,
)
from bleakrock_charts.game.paths import game_build, unity_data_directory

FT_PER_M = 1 / 0.3048
UPGRADE_NAMES = (
    "Runway",
    "Obstacles",
    "Fuel",
    "Hangar",
    "Maintenance",
    "Cell tower",
    "Medical",
    "Empty",
    "Company",
    "Sensor",
)


def runway_record(scene, ptr, sea):
    r = _runway(scene, ptr)
    _, m = scene.object(scene.get(ptr))
    angle = math.degrees(math.atan2(m[0, 2], m[2, 2])) % 360
    # Runway.GetRunwayHeadings rounds to an integer and truncates the tens.
    heading_number = (round(angle) // 10) % 36
    ids = [heading_number or 36, (heading_number + 18) % 36 or 36]
    pair = "/".join(f"{n:02}" for n in sorted(ids))
    endpoints = [m[:3, 3] + k * m[:3, 2] for k in (-0.5, 0.5)]
    ends = []
    for i, ident in enumerate(ids):
        a, b = endpoints[i], endpoints[1 - i]
        ends.append(
            {
                "ident": f"{ident:02}",
                "x": round(a[0], 3),
                "z": round(a[2], 3),
                "elevation_ft": round((a[1] - sea) * FT_PER_M, 3),
                "course": round((angle + 180 * i) % 360, 5),
                "runway": pair,
                "der_x": round(b[0], 3),
                "der_z": round(b[2], 3),
                "der_elevation_ft": round((b[1] - sea) * FT_PER_M, 3),
                "length_m": r["length_m"],
                "width_m": r["width_m"],
                "surface": r["surface"],
            }
        )
    return dict(
        **r, pair=pair, ends=ends, elevation_source="Runway reference transform"
    )


def _design_tables(data):
    core = _asset(_bundle(data / "StreamingAssets" / "aa", "core_assets_*.bundle"))
    records = _airport_table(core)["Airports"]
    return {r["SceneName"]: r for r in records}, _translations(data)


def _upgrades(scene, airport, design):
    gates = {}
    table = {
        v["Upgrade"]: v
        for k, v in design.items()
        if k.endswith("Upgrade") and isinstance(v, dict) and "Upgrade" in v
    }
    facilities = []
    for ptr in airport["UpgradableFacilities"]:
        if not ptr["m_PathID"]:
            continue
        u = scene.get(ptr)
        typ = u["UpgradeType"]
        rule = table.get(typ, {})
        allowed = bool(rule.get("CanUnlock", u["UnlockableAtThisAirport"]))
        enabled = bool(u["Unlocked"])
        item = {
            "kind": UPGRADE_NAMES[typ],
            "enabled_stock": enabled and allowed,
            "available_upgrade": allowed,
            "story_unlock": bool(rule.get("StoryUnlock", False)),
        }
        for field in ("UpgradeObjects", "PreUpgradeObjects"):
            for t in u.get(field, []):
                if t["m_PathID"]:
                    gates[t["m_PathID"]] = bool(u["UnlockableAtThisAirport"]) and (
                        enabled if field == "UpgradeObjects" else not enabled
                    )
        facilities.append(item)
    return facilities, gates


def _scene_context(game):
    data = unity_data_directory(game)
    bundle = _bundle(data / "StreamingAssets" / "aa", "scenes_scenes_*.bundle")
    scene = Scene(_world_scene(bundle))
    world = _one(scene.asset, "worldAirports", "worldRivers", "ocean")
    sea = scene.matrix(scene.transform(scene.get(world["ocean"])))[1, 3]
    return data, bundle, scene, world, sea


def _inventory(scene, world, sea, records, terms):
    airports = {}
    sources = {}
    for ptr in world["worldAirports"]:
        airport = scene.get(ptr)
        if not any(r["m_PathID"] for r in airport["Runways"]):
            continue
        scene_name, _ = scene.object(airport)
        design = records[scene_name]
        name = terms.get(design["Name"], scene_name)
        rwys = [
            runway_record(scene, r, sea) for r in airport["Runways"] if r["m_PathID"]
        ]
        facilities, gates = _upgrades(scene, airport, design)
        airports[name] = {
            "name": name,
            "scene_name": scene_name,
            "runways": rwys,
            "ends": [end for r in rwys for end in r["ends"]],
            "facilities": facilities,
            "surfaces": [],
            "structures": [],
            "parking": [],
            "visual_aids": [],
        }
        sources[name] = airport, gates
    return airports, sources


class MeshLibrary:
    """Resolve external mesh and resource references by member name in the installed build."""

    def __init__(self, data, bundle, scene):
        self.data = data
        self.scene = scene
        self.bundles = {name: bundle for name in bundle.members}
        self.assets = {}
        self.meshes = {}
        self.hulls = {}
        self.indexed = False

    def owner(self, member):
        if member not in self.bundles and not self.indexed:
            for path in (self.data / "StreamingAssets" / "aa").rglob("*.bundle"):
                b = Bundle(path)
                self.bundles.update((n, b) for n in b.members)
            self.indexed = True
        if member not in self.bundles:
            raise ValueError(f"No installed bundle contains {member}")
        return self.bundles[member]

    def mesh(self, ptr):
        key = ptr["m_FileID"], ptr["m_PathID"]
        if key in self.meshes:
            return self.meshes[key]
        asset = self.scene.asset
        if key[0]:
            if not 0 < key[0] <= len(asset.externals):
                raise ValueError(f"Mesh refers to missing external file #{key[0]}")
            member = Path(asset.externals[key[0] - 1].path).name
            if member not in self.assets:
                system_path = self.data / "Resources" / member
                if system_path.is_file():
                    self.assets[member] = _first(
                        UnityPy.load(str(system_path)).files.values(),
                        f"No serialized file in {system_path}",
                    )
                else:
                    self.assets[member] = self.owner(member).serialized(member)
            asset = self.assets[member]
        mesh = asset.objects[key[1]].read()
        stream = mesh.m_StreamData
        if stream and stream.path:
            chunk = Path(stream.path).name
            mesh.m_VertexData.m_DataSize = self.owner(chunk).read(
                chunk, stream.offset, stream.size
            )
            stream.path = ""
        handler = MeshHandler(mesh)
        handler.process()
        verts = np.asarray(handler.m_Vertices, dtype=float)
        triangles = np.asarray(
            list(itertools.chain.from_iterable(handler.get_triangles())), dtype=int
        )
        self.meshes[key] = verts, triangles
        return self.meshes[key]

    def shell(self, ptr):
        key = ptr["m_FileID"], ptr["m_PathID"]
        if key not in self.hulls:
            v, _ = self.mesh(ptr)
            try:
                self.hulls[key] = v[ConvexHull(v).vertices]
            except QhullError:  # Flat sheets also carry building roofs and awnings.
                self.hulls[key] = v
            self.meshes.pop(key, None)
        return self.hulls[key]


def _pavement_vertical(runways, meshes, sea):
    """Clip the first 3,000 ft to the projected runway and physical pavement triangles."""
    for r in runways:
        for end in r["ends"]:
            theta = math.radians(end["course"])
            along = np.array([math.sin(theta), math.cos(theta)])
            halfwidth = end["width_m"] / 2 * np.array([along[1], -along[0]])
            start = np.array([end["x"], end["z"]])
            length = min(914.4, end["length_m"])
            finish = start + length * along
            zone = shapely.Polygon(
                [
                    start - halfwidth,
                    start + halfwidth,
                    finish + halfwidth,
                    finish - halfwidth,
                ]
            )
            anchor = shapely.Point(start)
            covered = []
            highest = -math.inf
            nearest = None
            for tris, polys in meshes:
                if not len(polys):
                    continue
                distances = shapely.distance(polys, anchor)
                idx = int(distances.argmin())
                tri = tris[idx]
                delta = tri[1:] - tri[0]
                sample = np.asarray(shapely.shortest_line(anchor, polys[idx]).coords)[
                    -1
                ]
                height = (sample - tri[0, [0, 2]]) @ np.linalg.solve(
                    delta[:, [0, 2]], delta[:, 1]
                ) + tri[0, 1]
                candidate = (float(distances[idx]), float(height), *sample)
                if nearest is None or candidate[0] < nearest[0]:
                    nearest = candidate
                hits = shapely.intersects(polys, zone)
                for tri, g in zip(tris[hits], shapely.intersection(polys[hits], zone)):
                    if g.geom_type != "Polygon" or g.area < 0.0001:
                        continue
                    covered.append(g)
                    delta = tri[1:] - tri[0]
                    slope = np.linalg.solve(delta[:, [0, 2]], delta[:, 1])
                    elevations = (
                        np.asarray(g.exterior.coords) - tri[0, [0, 2]]
                    ) @ slope + tri[0, 1]
                    highest = max(highest, float(elevations.max()))
            if nearest and nearest[0] <= max(15.0, end["width_m"] / 2):
                distance, height, sx, sz = nearest
                end.update(
                    pavement_threshold_ft=round((height - sea) * FT_PER_M, 2),
                    pavement_threshold_distance_m=round(distance, 2),
                    pavement_sample_x=round(sx, 2),
                    pavement_sample_z=round(sz, 2),
                )
                if end.get("papi"):
                    end["papi"]["pavement_tch_ft"] = round(
                        end["papi"]["nominal_tch_ft"]
                        + end["elevation_ft"]
                        - end["pavement_threshold_ft"],
                        2,
                    )
            if covered:
                coverage = shapely.union_all(covered).area / zone.area
                end.update(
                    tdz_pavement_coverage=round(coverage, 4),
                    tdz_pavement_max_ft=round((highest - sea) * FT_PER_M, 2),
                    tdz_length_m=round(length, 2),
                )
        for e, b in zip(r["ends"], reversed(r["ends"])):
            if "pavement_threshold_ft" in b:
                e["der_pavement_ft"] = b["pavement_threshold_ft"]
                e["der_pavement_distance_m"] = b["pavement_threshold_distance_m"]


def _surface_geometry(scene, lib, airport, runways, sea):
    records = []
    meshes = []
    for ref in airport["runwayColliders"]:
        if not ref["m_PathID"]:
            continue
        component = scene.get(ref)
        name, m = scene.object(component)
        if not component.get("m_Mesh", {}).get("m_PathID") or re.search(
            "patch|edge|blend|skirt|^plane\\(", name, re.IGNORECASE
        ):
            continue
        vertices, triangles = lib.mesh(component["m_Mesh"])
        world = vertices @ m[:3, :3].T + m[:3, 3]
        polys = shapely.polygons(world[:, [0, 2]][triangles])
        keep = shapely.area(polys) > 0.002
        nonzero = polys[keep]
        meshes.append((world[triangles[keep]], nonzero))
        geom = shapely.union_all(nonzero, grid_size=0.02).simplify(0.12)
        for shell in shapely.get_parts(geom):
            if shell.geom_type != "Polygon" or shell.area < 1:
                continue
            records.append(
                {
                    "name": name.split("(Clone)")[0],
                    "kind": "taxiway" if "taxi" in name.lower() else "movement surface",
                    "polygon": np.asarray(shell.exterior.coords).round(2).tolist(),
                    "holes": [
                        np.asarray(ring.coords).round(2).tolist()
                        for ring in shell.interiors
                        if shapely.Polygon(ring).area > 0.5
                    ],
                }
            )
    _pavement_vertical(runways, meshes, sea)
    return records


_BUILDING = re.compile(
    r"hangar|house|office|warehouse|hut|building|shelter|barn|chapel|hotel|shed|tank|tower|mast|fuelpump|tree|boulder|rock|silo|mill|lodge|crane|antenna|windsock|floodlight|postlamp|watertank",
    re.IGNORECASE,
)
_IGNORED = re.compile(
    r"(^|_)(lod[_ ]?0*[1-9]|impostor|shadow)(_|$)|decal|dressing|stencil|collision|collider|highlight|camera|deadzone|trigger|particle",
    re.IGNORECASE,
)


def _nearby_structures(scene, lib, root, gates, sea, landmark=None):
    """Use physical mesh vertices. Place conservative convex footprints around each instance."""
    groups = defaultdict(list)

    def visit(ref, parent, active, owner, branch):
        t = scene.get(ref)
        g = scene.get(t["m_GameObject"])
        name = g["m_Name"]
        if _IGNORED.search(name) and "dressing" not in name.lower():
            return
        if name in (
            "Runways",
            "SpawnPoints",
            "RunwayColliderParent",
            "CargoColliderParent",
            "Runway_Art",
            "MissionAreas",
            "CargoRuns",
            "WWLF_Lockdown",
            "ConstructionZone",
        ):
            return
        active = active and gates.get(ref["m_PathID"], g["m_IsActive"])
        if name in (
            "Airport_Buildings",
            "UnlockableBuildings",
            "Obstacle",
            "Ground",
            "Infrastructure",
            "Airport_Dressing",
            "BriefingHut",
            "StaticBuildings",
            "Company_Props",
        ):
            branch = name
        if owner is None and (
            parent == "Airport_Buildings"
            or (
                branch
                and _BUILDING.search(name)
                and name
                not in (
                    "Airport_Buildings",
                    "StaticBuildings",
                    "UnlockableBuildings",
                    "Cell Tower",
                    "PlayerHangar",
                )
            )
        ):
            owner = ref["m_PathID"], name
        if owner is None and branch == "Obstacle" and parent == "Obstacle":
            owner = ref["m_PathID"], name
        if landmark:
            owner = root["m_PathID"], landmark
        if owner:
            meshptr = None
            visible = False
            for component in g["m_Component"][1:]:
                obj = scene.asset.objects[component["component"]["m_PathID"]]
                if obj.type.name == "MeshFilter":
                    meshptr = obj.read_typetree()["m_Mesh"]
                elif obj.type.name == "MeshRenderer":
                    visible = bool(obj.read_typetree()["m_Enabled"])
            if visible and meshptr and meshptr["m_PathID"]:
                local = lib.shell(meshptr)
                if len(local):
                    mat = scene.matrix(ref)
                    groups[(owner, bool(active))].append(
                        local @ mat[:3, :3].T + mat[:3, 3]
                    )
        for child in t["m_Children"]:
            visit(child, name, active, owner, branch)

    visit(root, "", True, None, "")
    records = []
    for ((_, name), stock), blocks in groups.items():
        verts = np.vstack(blocks)
        footprint = shapely.MultiPoint(verts[:, [0, 2]]).convex_hull
        if footprint.geom_type != "Polygon" or footprint.area < 0.4:
            continue
        top, base = verts[:, 1].max(), verts[:, 1].min()
        if top - base < 1.6:
            continue
        p = footprint.centroid
        kind = next(
            (
                kind
                for key, kind in (
                    ("mast", "mast"),
                    ("cell", "mast"),
                    ("tower", "tower"),
                    ("hangar", "hangar"),
                    ("fuel", "fuel installation"),
                    ("tank", "tank"),
                    ("wind", "windsock"),
                    ("light", "light"),
                    ("tree", "tree"),
                    ("rock", "rock"),
                    ("boulder", "rock"),
                )
                if key in name.lower()
            ),
            "structure",
        )
        records.append(
            {
                "name": name,
                "kind": kind,
                "x": round(p.x, 2),
                "z": round(p.y, 2),
                "built_stock": stock,
                "top_ft": round((top - sea) * FT_PER_M, 2),
                "base_ft": round((base - sea) * FT_PER_M, 2),
                "polygon": np.asarray(footprint.exterior.coords).round(2).tolist(),
            }
        )
    return records


def _papi_lamp(scene, field, papi, mat, sea):
    position = mat[:3, 3]
    inbound = math.degrees(math.atan2(-mat[0, 0], -mat[2, 0])) % 360
    # The lamp bank lies crosswise. At intersecting runways its physical
    # aim identifies the served runway more reliably than the nearest threshold.
    candidates = [
        e for e in field["ends"] if abs((inbound - e["course"] + 180) % 360 - 180) < 25
    ]
    if not candidates:
        return
    end = min(
        candidates, key=lambda e: math.hypot(e["x"] - position[0], e["z"] - position[2])
    )
    aim = position.copy()
    if papi["oppositePapi"]["m_PathID"]:
        opposite = scene.matrix(scene.transform(scene.get(papi["oppositePapi"])))[:3, 3]
        aim = (position + opposite) / 2
        if papi["touchdownPosition"]["m_PathID"]:
            right = scene.matrix(papi["touchdownPosition"])[:3, 0]
            left = -right / np.linalg.norm(right)
            aim[[0, 2]] += 50 * left[[0, 2]]
    rad = math.radians(end["course"])
    offset = np.array([position[0] - end["x"], position[2] - end["z"]])
    side = "R" if offset @ np.array([math.cos(rad), -math.sin(rad)]) > 0 else "L"
    d = math.hypot(aim[0] - end["x"], aim[2] - end["z"])
    crossing = (
        aim[1] - sea + math.tan(math.radians(papi["degreeRange"])) * d
    ) * FT_PER_M - end["elevation_ft"]
    field["visual_aids"].append(
        {
            "kind": "PAPI lamp",
            "x": round(position[0], 2),
            "z": round(position[2], 2),
            "elevation_ft": round((position[1] - sea) * FT_PER_M, 2),
            "switch_angle_deg": round(papi["degreeRange"], 2),
            "near_end": end["ident"],
            "bank_side": side,
            "aim_x": round(aim[0], 3),
            "aim_z": round(aim[2], 3),
            "aim_elevation_ft": round((aim[1] - sea) * FT_PER_M, 3),
            "crossing_height_ft": round(crossing, 2),
            "inward_axis": round(inbound, 2),
        }
    )


def _papi_paths(field):
    for end in field["ends"]:
        lamps = [v for v in field["visual_aids"] if v["near_end"] == end["ident"]]
        banks = []
        for side in ("L", "R"):
            units = sorted(
                [v for v in lamps if v["bank_side"] == side],
                key=lambda v: v["switch_angle_deg"],
            )
            if len(units) != 4:
                continue
            values = [u["switch_angle_deg"] for u in units]
            crossings = sorted(u["crossing_height_ft"] for u in units)
            banks.append(
                {
                    "side": side,
                    "nominal_angle_deg": round((values[1] + values[2]) / 2, 3),
                    "on_path_angle_range_deg": values[1:3],
                    "on_path_crossing_range_ft": crossings[1:3],
                    "nominal_tch_ft": round((crossings[1] + crossings[2]) / 2, 2),
                    "aim_x": round(sum(v["aim_x"] for v in units) / 4, 2),
                    "aim_z": round(sum(v["aim_z"] for v in units) / 4, 2),
                }
            )
        if banks:
            end["papi"] = {
                "banks": banks,
                "nominal_angle_deg": float(
                    np.mean([b["nominal_angle_deg"] for b in banks])
                ),
                "nominal_tch_ft": round(
                    float(np.mean([b["nominal_tch_ft"] for b in banks])), 2
                ),
            }


def _runway_lights(scene, airports, sources):
    owners = {a["m_GameObject"]["m_PathID"]: name for name, (a, _) in sources.items()}

    def owner(goid):
        if goid not in owners:
            go = scene.asset.objects[goid].read_typetree()
            tr = scene.get(scene.transform(go))
            father = tr["m_Father"]
            owners[goid] = (
                owner(scene.get(father)["m_GameObject"]["m_PathID"])
                if go["m_IsActive"] and father["m_PathID"]
                else None
            )
        return owners[goid]

    matched = defaultdict(list)
    approaches = defaultdict(list)
    for o in _components(scene.asset, "bulbs", "lights", "isNight", "isFoggy"):
        c = o.read_typetree()
        if not c["m_Enabled"] or not (c["bulbs"] or c["lights"]):
            continue
        go = scene.get(c["m_GameObject"])
        if not go["m_IsActive"] or not go["m_Name"].startswith(
            ("RunwayLight_Edge", "ApproachLight")
        ):
            continue
        site = owner(c["m_GameObject"]["m_PathID"])
        if not site:
            continue
        v = scene.matrix(scene.transform(go))[[0, 2], 3]
        if go["m_Name"].startswith("ApproachLight"):
            ends = airports[site]["ends"]
            end = min(ends, key=lambda e: math.hypot(v[0] - e["x"], v[1] - e["z"]))
            theta = math.radians(end["course"])
            delta = v - [end["x"], end["z"]]
            along = float(delta @ [math.sin(theta), math.cos(theta)])
            cross = float(delta @ [math.cos(theta), -math.sin(theta)])
            if -1200 <= along <= 35 and abs(cross) <= max(65, end["width_m"]):
                approaches[site, end["ident"]].append(
                    {
                        "x": round(v[0], 3),
                        "z": round(v[1], 3),
                        "along_m": round(along, 3),
                        "cross_m": round(cross, 3),
                    }
                )
            continue
        scores = []
        for i, r in enumerate(airports[site]["runways"]):
            a, b = r["ends"]
            p = np.array([a["x"], a["z"]])
            d = np.array([b["x"] - a["x"], b["z"] - a["z"]])
            length = np.linalg.norm(d)
            d /= length
            cross = (v - p) @ np.array([d[1], -d[0]])
            along = (v - p) @ d
            if abs(cross) > r["width_m"] / 2 + 27 or along < -35 or along > length + 35:
                continue
            if abs(cross) < r["width_m"] * 0.22:
                continue
            distance = abs(abs(cross) - r["width_m"] / 2) + max(
                0, -along, along - length
            )
            scores.append((distance, i, along / length, "R" if cross >= 0 else "L"))
        scores.sort()
        if scores and (len(scores) == 1 or scores[1][0] - scores[0][0] >= 2):
            _, i, pos, side = scores[0]
            matched[site, i].append((pos, side))
    for name, a in airports.items():
        for i, r in enumerate(a["runways"]):
            lamps = matched[name, i]
            counts = {}
            for side in ("L", "R"):
                coords = [p for p, s in lamps if s == side]
                counts[side] = {
                    "units": len(coords),
                    "span_fraction": round(max(coords) - min(coords), 3)
                    if coords
                    else 0,
                }
            # Multiple units distributed along both edges distinguish an installed
            # edge-light system from a few crossing-runway lights at an intersection.
            lit = all(
                v["units"] >= 3 and v["span_fraction"] > 0.45 for v in counts.values()
            )
            r["edge_lights_stock"] = lit
            r["edge_light_coverage"] = counts
            for e in r["ends"]:
                e["edge_lights_stock"] = lit
                # Only enabled light fixtures in an active airport hierarchy qualify.
                # The authored arrays are short and carry no standard ALS designation.
                e["approach_light_fixtures"] = sorted(
                    approaches[name, e["ident"]],
                    key=lambda f: (f["along_m"], f["cross_m"]),
                )


def _attach_points(scene, lib, world, airports, sources, sea):
    papi_by_go = {
        c["m_GameObject"]["m_PathID"]: c
        for obj in _components(
            scene.asset, "degreeRange", "touchdownPosition", "oppositePapi"
        )
        if (c := obj.read_typetree())["m_Enabled"] and c["lights"]
    }
    go_airports = {a["m_GameObject"]["m_PathID"]: n for n, (a, g) in sources.items()}
    for goid, papi in papi_by_go.items():
        go = scene.get(papi["m_GameObject"])
        tr = scene.transform(go)
        mat = scene.matrix(tr)
        while go["m_IsActive"] and goid not in go_airports:
            father = scene.get(tr)["m_Father"]
            if not father["m_PathID"]:
                break
            tr = father
            goid = scene.get(tr)["m_GameObject"]["m_PathID"]
            go = scene.asset.objects[goid].read_typetree()
        if goid in go_airports and go["m_IsActive"]:
            field = airports[go_airports[goid]]
            _papi_lamp(scene, field, papi, mat, sea)

    obstacles = []
    for name, (a, gates) in sources.items():
        entry = airports[name]
        _papi_paths(entry)
        entry["surfaces"] = _surface_geometry(scene, lib, a, entry["runways"], sea)
        entry["structures"] = _nearby_structures(
            scene, lib, scene.transform(scene.get(a["m_GameObject"])), gates, sea
        )
        obstacles.extend(dict(airport=name, **s) for s in entry["structures"])
        for r in a["AircraftSpawnPoints"]:
            if r["m_PathID"]:
                nm, m = scene.object(scene.get(r))
                entry["parking"].append(
                    {
                        "name": nm,
                        "kind": "aircraft spawn",
                        "x": round(m[0, 3], 2),
                        "z": round(m[2, 3], 2),
                    }
                )
        weather = a.get("WeatherStation", {})
        entry["weather_station_stock"] = False
        if weather.get("m_PathID"):
            station = scene.get(weather)
            go = scene.get(station["m_GameObject"])
            active = bool(station["m_Enabled"])
            while active:
                active = bool(go["m_IsActive"])
                father = scene.get(scene.transform(go))["m_Father"]
                if not father["m_PathID"]:
                    break
                go = scene.get(scene.get(father)["m_GameObject"])
            entry["weather_station_stock"] = active
        entry["radios"] = []
        for key, kind in (("AirportVOR", "VOR"), ("AirportNDB", "NDB")):
            if a[key]["m_PathID"]:
                radio = scene.get(a[key])
                raw = radio["Freq"]["FrequencyRaw"]
                if raw and radio["m_Enabled"]:
                    _, m = scene.object(radio)
                    entry["radios"].append(
                        {
                            "kind": ("VOR", "VOR/DME", "LOC", "LOC/GS")[
                                radio["VORType"]
                            ]
                            if kind == "VOR"
                            else kind,
                            "frequency": float(
                                f"{raw:06d}"[:3] + "." + f"{raw:06d}"[4:]
                            )
                            if kind == "VOR"
                            else raw,
                            "x": round(m[0, 3], 2),
                            "z": round(m[2, 3], 2),
                            "elevation_ft": round((m[1, 3] - sea) * FT_PER_M, 2),
                        }
                    )
        for key, kind in (
            ("FuelPumps", "Fuel"),
            ("Hangar", "Hangar"),
            ("maintenanceFacility", "Maintenance"),
            ("medicalCenter", "Medical"),
        ):
            points = a[key] if isinstance(a[key], list) else [a[key]]
            found = next((u for u in entry["facilities"] if u["kind"] == kind), None)
            if found:
                found["points"] = []
                for ptr in points:
                    if ptr["m_PathID"]:
                        nm, m = scene.object(scene.get(ptr))
                        found["points"].append(
                            {"name": nm, "x": round(m[0, 3], 2), "z": round(m[2, 3], 2)}
                        )
                if not found["points"]:
                    found["enabled_stock"] = False
    for ref in world["landmarks"]:
        feature = scene.get(ref)
        name, _ = scene.object(feature)
        recs = _nearby_structures(
            scene,
            lib,
            scene.transform(scene.get(feature["m_GameObject"])),
            {},
            sea,
            landmark=name,
        )
        obstacles.extend(dict(**r, source="landmark") for r in recs)
    return obstacles


# Envelope check against native 4 m sample maxima. It needs the full-resolution
# terrain, so the survey does not repeat it; it applies only to the measured build.
ENVELOPE_VERIFICATION = {
    "build": "27120041",
    "native_land_cells": 27751,
    "zero_instance_land_cells": 3247,
    "largest_native_underestimate_m": 15.94,
    "median_native_error_m": -0.4,
    "note": "Compared against native 4 m sample maxima on 36 tiles. The 30 m allowance is a simulator planning assumption outside the measured overlap.",
}


def _envelope_verification(build):
    if str(build) == ENVELOPE_VERIFICATION["build"]:
        return dict(ENVELOPE_VERIFICATION)
    return {
        "build": str(build),
        "verified": False,
        "measured_build": ENVELOPE_VERIFICATION["build"],
        "note": f"The vegetation envelope was compared with native terrain only in build {ENVELOPE_VERIFICATION['build']}. Its 30 m allowance is unverified for this build.",
    }


def _terrain_envelope(scene, world, bundle, sea, build):
    """Decode the complete vegetation renderer's terrain-cell vertical extents.

    InstanceChunk offsets are relative to MacroBlockCPU, which is relative
    to its Terrain position. The bake keeps ground extents in empty chunks.
    """
    from UnityPy.streams import EndianBinaryReader

    candidates = []
    for member in bundle.members:
        if not member.endswith(".sharedAssets"):
            continue
        asset = bundle.serialized(member)
        for obj in _components(
            asset, "serialisedChunksGrass", "serialisedMacros", "serialisedTerrains"
        ):
            candidates.append((member, obj))
    selected = [p for p in candidates if p[1].peek_name() == "SouthIslandSpatial"]
    if len(selected) != 1:
        return None
    member, obj = selected[0]
    # Deserialize from a contiguous slice. The implicit file-like reader would
    # otherwise decompress the same bundle block for each tiny type-tree field.
    buf = bundle.read(member, obj.byte_start, obj.byte_size)
    obj.reader = EndianBinaryReader(buf, endian="<")
    obj.byte_start = 0
    record = obj.read_typetree()
    macros = record["serialisedMacros"]
    chunks = record["serialisedChunksGrass"]
    nm, nc = math.isqrt(len(macros)), math.isqrt(len(chunks))
    if nm * nm != len(macros) or nc * nc != len(chunks) or nc % nm:
        raise ValueError("Vegetation bounds do not form a regular square grid")
    divisions = nc // nm
    macro_size = float(macros[0]["worldSize"]["x"])
    if any(
        not math.isclose(m["worldSize"][axis], macro_size)
        for m in macros
        for axis in ("x", "z")
    ):
        raise ValueError("Vegetation macroblock width varies across terrain")
    spacing = macro_size / divisions
    mover = scene.get(world["terrainMover"])
    slots = mover["terrains"]
    nt = math.isqrt(len(slots))
    if nt * nt != len(slots):
        raise ValueError("Unrecognized terrain mover layout")
    tile_width = nc * spacing / nt
    origins = []
    for i, r in enumerate(slots):
        if r["m_PathID"]:
            _, m = scene.object(scene.get(r))
            origins.append(m[:3, 3] - [i // nt * tile_width, 0, i % nt * tile_width])
    if not origins or not np.allclose(origins, origins[0]):
        raise ValueError("Terrain and vegetation grid origins disagree")
    x0, base, z0 = origins[0]
    macro_y = np.array([r["worldCornerOffset"]["y"] for r in macros]).reshape(nm, nm)
    local = np.array([r["yPos"] + r["height"] for r in chunks]).reshape(nc, nc)
    maxima = (
        local + macro_y.repeat(divisions, axis=0).repeat(divisions, axis=1) + base - sea
    )
    return {
        "x0": x0,
        "z0": z0,
        "spacing_m": spacing,
        "maximum_m": maxima.round(3).tolist(),
        "allowance_m": 30,
        "method": "Vegetation renderer vertical extent. Terrain origin + macroblock offset + grass-chunk yPos + height, referenced to game ocean. Includes zero-instance chunks. Row zero south.",
        "verification": _envelope_verification(build),
    }


def extract_ground(game, build=None):
    """Survey airport geometry and obstructions. ``build`` overrides the Steam manifest."""
    build = game_build(game, build)
    data, bundle, scene, world, sea = _scene_context(game)
    airports, sources = _inventory(scene, world, sea, *_design_tables(data))
    lib = MeshLibrary(data, bundle, scene)
    _runway_lights(scene, airports, sources)
    obstacles = _attach_points(scene, lib, world, airports, sources, sea)
    return {
        "build": build,
        "terrain_envelope": _terrain_envelope(scene, world, bundle, sea, build),
        "airports": airports,
        "obstacles": obstacles,
        "obstacle_method": "Transformed mesh vertices, conservative convex footprints. Includes selected airport structures and world landmarks. Stock flag describes a fresh game; vegetation and dynamic scenery incomplete.",
    }


def run(args):
    result = extract_ground(args.game, getattr(args, "build", None))
    args.out.parent.mkdir(parents=True, exist_ok=True)
    from tempfile import NamedTemporaryFile

    with NamedTemporaryFile(
        mode="w", encoding="utf-8", dir=args.out.parent, delete=False
    ) as handle:
        tmp = Path(handle.name)
        try:
            json.dump(result, handle, separators=(",", ":"))
        except BaseException:
            handle.close()
            tmp.unlink(missing_ok=True)
            raise
    try:
        tmp.replace(args.out)
    finally:
        tmp.unlink(missing_ok=True)
