"""Extract Deadstick World2 chart inputs from the player's local installation."""

import json
import math
import re
import struct
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np
import UnityPy
from UnityPy.helpers.MeshHelper import MeshHandler

from bleakrock_charts.game.bundle_io import Bundle
from bleakrock_charts.game.map_maxima import combine_maps
from bleakrock_charts.game.paths import game_build, unity_data_directory

KINDS = ("Major", "Minor", "Strip", "Isolated")
SURFACES = ("Debug", "Paved", "Unpaved", "Gravel", "Terrain", "Snow", "Dirt")
LANDMARKS = ("Fire tower", "Lighthouse", "Satellite dish", "Obelisk")


def _bundle(root, pattern):
    files = list(root.rglob(pattern))
    if len(files) != 1:
        raise ValueError(f"Expected one {pattern} in {root}, found {len(files)}")
    return Bundle(files[0])


def _asset(bundle):
    names = [name for name in bundle.members if "." not in name]
    if len(names) != 1:
        raise ValueError(f"Unexpected UnityFS member layout in {bundle.path.name}")
    return bundle.serialized(names[0], whole=True)


def _world_scene(bundle):
    for name in bundle.members:
        if name.endswith(".sharedAssets"):
            manifest = bundle.serialized(name).assetbundle
            if manifest:
                for path, member in manifest.m_SceneHashes:
                    if Path(path).name.casefold() == "world2.unity":
                        return bundle.serialized(member, whole=True)
    raise ValueError("World2 is absent from the scene bundle's scene manifest")


def _components(asset, *required):
    # MonoBehaviour type trees carry the script's serialized field names. Use the
    # signature, as path IDs and per-build script hashes are not stable.
    types = {
        i
        for i, t in enumerate(asset.types)
        if t.class_id == 114
        and t.node
        and set(required).issubset(c.m_Name for c in t.node.m_Children)
    }
    return (o for o in asset.objects.values() if o.type_id in types)


def _map_generators(bundle):
    scenes = {}
    for name in bundle.members:
        if name.endswith(".sharedAssets"):
            manifest = bundle.serialized(name).assetbundle
            if manifest:
                for path, member in manifest.m_SceneHashes:
                    scenes[member] = Path(path).stem
    for member, name in scenes.items():
        asset = bundle.serialized(member)
        for obj in _components(asset, "MEF", "SpotHeights", "TerrainDimension"):
            gen = obj.read_typetree()
            if gen["MEF"] and gen["SpotHeights"]:
                yield name, gen


def _first(items, missing):
    """next() that reports a missing game object as a ValueError, not StopIteration."""
    item = next(iter(items), None)
    if item is None:
        raise ValueError(missing)
    return item


def _airport_table(core):
    return _first(
        (
            d
            for o in _components(core, "Airports", "TableName")
            if (d := o.read_typetree())["TableName"] == "Airports"
        ),
        "No Airports design table in core assets",
    )


def _external(asset, file_id, bundle, what):
    """Member name of an external serialized file that must be in ``bundle``."""
    if not 0 < file_id <= len(asset.externals):
        raise ValueError(f"{what} refers to missing external file #{file_id}")
    member = Path(asset.externals[file_id - 1].path).name
    if member not in bundle.members:
        raise ValueError(f"{what} is in {member}, absent from {bundle.path.name}")
    return member


def _one(asset, *signature):
    objs = list(_components(asset, *signature))
    if len(objs) != 1:
        raise ValueError(f"Expected one component with {signature}, found {len(objs)}")
    return objs[0].read_typetree()


def _vector(value):
    return np.array([value[k] for k in ("x", "y", "z")], dtype=float)


def _rotation(value):
    x, y, z, w = (value[k] for k in ("x", "y", "z", "w"))
    return np.array(
        [
            [1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)],
            [2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)],
            [2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)],
        ]
    )


class Scene:
    def __init__(self, asset):
        self.asset = asset
        self.transforms = {}

    def get(self, ref):
        if ref["m_FileID"] != 0:
            raise ValueError("Unexpected external scene component")
        return self.asset.objects[ref["m_PathID"]].read_typetree()

    def transform(self, game_object):
        return game_object["m_Component"][0]["component"]

    def matrix(self, ref):
        key = ref["m_PathID"]
        if key not in self.transforms:
            t = self.get(ref)
            local = np.eye(4)
            local[:3, :3] = _rotation(t["m_LocalRotation"]) * _vector(t["m_LocalScale"])
            local[:3, 3] = _vector(t["m_LocalPosition"])
            if t["m_Father"]["m_PathID"]:
                local = self.matrix(t["m_Father"]) @ local
            self.transforms[key] = local
        return self.transforms[key]

    def object(self, component):
        go = self.get(component["m_GameObject"])
        return go["m_Name"], self.matrix(self.transform(go))


def _translations(data):
    # Player assets omit the type tree for the I2 ScriptableObject. Recognize
    # aligned UTF-8 term records and read the first (English) translation.
    path = data / "resources.assets"
    resources = _first(
        UnityPy.load(str(path)).files.values(), f"No serialized file in {path}"
    )
    obj = _first(
        (
            o
            for o in resources.objects.values()
            if o.type.name == "MonoBehaviour" and o.peek_name() == "I2Languages"
        ),
        "No I2Languages localization table in resources.assets",
    )
    raw = obj.get_raw_data()
    terms = {}
    for match in re.finditer(
        rb"(?:AIRPORT/AIRPORT_|PLACE_NAMES/(?:REGION|AREA)/|UPGRADE/ITEM/)[A-Z0-9_]+",
        raw,
    ):
        key = match.group()
        if match.start() < 4 or struct.unpack_from("<I", raw, match.start() - 4)[
            0
        ] != len(key):
            continue
        pos = (match.end() + 3) & ~3
        _, description_length = struct.unpack_from("<II", raw, pos)
        pos = (pos + 8 + description_length + 3) & ~3
        if pos + 8 > len(raw):
            continue
        languages, length = struct.unpack_from("<II", raw, pos)
        if 0 < languages <= 100 and 0 < length <= 2048:
            terms[key.decode()] = raw[pos + 8 : pos + 8 + length].decode("utf-8")
    if not terms:
        raise ValueError("Could not read English place names from I2Languages")
    return terms


def _regions(core, terms):
    for obj in _components(core, "Info", "TableName"):
        row = obj.read_typetree()
        if row["TableName"] == "RegionLocality":
            return {
                r["Region"]: terms.get(
                    "PLACE_NAMES/REGION/" + r["_Region"],
                    r["_Region"].replace("_", " ").title(),
                )
                for r in row["Info"]
            }
    raise ValueError("No regional locality table in core assets")


def _runway(scene, ref):
    d = scene.get(ref)
    name, matrix = scene.object(d)
    forward = matrix[:3, 2]
    return dict(
        name=name,
        x=round(matrix[0, 3], 2),
        z=round(matrix[2, 3], 2),
        heading=round(math.degrees(math.atan2(forward[0], forward[2])) % 360, 3),
        width_m=round(np.linalg.norm(matrix[:3, 0]), 2),
        length_m=round(np.linalg.norm(forward), 2),
        surface=SURFACES[d["RunwaySurface"]],
    )


def _airports(scene, world, records, regions, terms, sea):
    airports = []
    lit = _stock_runway_lights(scene, world)
    for ref in world["worldAirports"]:
        d = scene.get(ref)
        name, m = scene.object(d)
        record = records[name]
        north = d["AirportRegion"]
        vor = scene.get(d["AirportVOR"]) if d["AirportVOR"]["m_PathID"] else {}
        ndb = scene.get(d["AirportNDB"]) if d["AirportNDB"]["m_PathID"] else {}
        raw = vor.get("Freq", {}).get("FrequencyRaw", 0)
        # AirportInfoFrequency.MHzFreqToString displays digits 0..2 and 4..5
        # of the six-digit raw value. Eg. 114050 appears as 114.50 in the game.
        freq = float(f"{raw:06d}"[:3] + "." + f"{raw:06d}"[4:]) if raw else None
        nav = {}
        for prefix, obj in (("vor", vor), ("ndb", ndb)):
            if obj and obj["Freq"]["FrequencyRaw"]:
                _, position = scene.object(obj)
                nav[prefix + "_x"], nav[prefix + "_z"] = position[0, 3], position[2, 3]
                nav[prefix + "_elevation_m"] = position[1, 3] - sea
        if ndb and ndb["Freq"]["FrequencyRaw"]:
            nav["ndb_range_nm"] = ndb["RangeNauticalMiles"]
        upgrades = [scene.get(r) for r in d["UpgradableFacilities"] if r["m_PathID"]]
        pumps = any(r["m_PathID"] for r in d["FuelPumps"])
        fuel = [u for u in upgrades if u["UpgradeType"] == 2]
        fuel_allowed = bool(record["FuelUpgrade"]["CanUnlock"])
        has_field = d["AirportType"] != 3
        role = (
            "airport"
            if has_field
            else ("mission" if record["_AirportProperty"] == "Misc" else "cultural")
        )
        airports.append(
            dict(
                name=terms.get(record["Name"], name),
                ident=record["MorseIdentifier"],
                scene_name=name,
                id=record["AirportID"],
                x=round(m[0, 3], 2),
                z=round(m[2, 3], 2),
                elevation_m=round(m[1, 3] - sea, 2),
                kind=KINDS[d["AirportType"]],
                region=regions.get(north, "Unassigned"),
                property=record["_AirportProperty"].replace("_", " "),
                chart_role=role,
                fuel_stock=bool(
                    pumps and fuel_allowed and any(u["Unlocked"] for u in fuel)
                ),
                fuel_upgrade=bool(pumps and fuel_allowed and fuel),
                runway_lighting=bool(lit.get(d["m_GameObject"]["m_PathID"])),
                runway_edge_lights_stock=lit.get(d["m_GameObject"]["m_PathID"], 0),
                unicom_mhz=122.8 if has_field else None,
                vor=freq,
                vor_kind=("VOR", "VOR/DME", "LOC", "LOC/GS")[vor["VORType"]]
                if freq
                else None,
                ndb=ndb.get("Freq", {}).get("FrequencyRaw", 0) or None,
                runways=[_runway(scene, r) for r in d["Runways"] if r["m_PathID"]],
                **nav,
            )
        )
    return sorted(airports, key=lambda a: (KINDS.index(a["kind"]), a["name"]))


def _stock_runway_lights(scene, world):
    """Count enabled runway-edge NightTimeLights beneath each airport, excluding taxi lights and PAPI."""
    airport_ids = {
        scene.get(r)["m_GameObject"]["m_PathID"] for r in world["worldAirports"]
    }
    owner_cache = {}
    totals = {}

    def owner(go_id):
        if go_id not in owner_cache:
            go = scene.asset.objects[go_id].read_typetree()
            parent = scene.get(scene.transform(go))["m_Father"]
            result = None
            if go["m_IsActive"]:
                if go_id in airport_ids:
                    result = go_id
                elif parent["m_PathID"]:
                    result = owner(scene.get(parent)["m_GameObject"]["m_PathID"])
            owner_cache[go_id] = result
        return owner_cache[go_id]

    for obj in _components(scene.asset, "bulbs", "lights", "isNight", "isFoggy"):
        component = obj.read_typetree()
        go = scene.get(component["m_GameObject"])
        if not (go["m_Name"].startswith("RunwayLight_Edge") and component["m_Enabled"]):
            continue
        if not (component["bulbs"] or component["lights"]):
            continue
        airport = owner(component["m_GameObject"]["m_PathID"])
        if airport is not None:
            totals[airport] = totals.get(airport, 0) + 1
    return totals


def _spline_lines(scene, container):
    _, matrix = scene.object(container)
    for spline in container.get("m_Splines") or [container["m_Spline"]]:
        knots = spline["m_Knots"]
        if len(knots) < 2:
            continue
        knots = knots + knots[:1] if spline["m_Closed"] else knots
        pts = []
        for first, last in zip(knots, knots[1:]):
            p = _vector(first["Position"])
            q = _vector(last["Position"])
            a = p + _rotation(first["Rotation"]["value"]) @ _vector(first["TangentOut"])
            b = q + _rotation(last["Rotation"]["value"]) @ _vector(last["TangentIn"])
            length = sum(
                np.linalg.norm(matrix[:3, :3] @ v) for v in (a - p, b - a, q - b)
            )
            t = np.linspace(0, 1, max(2, math.ceil(length / 100) + 1))[:, None]
            curve = (
                (1 - t) ** 3 * p
                + 3 * (1 - t) ** 2 * t * a
                + 3 * (1 - t) * t * t * b
                + t**3 * q
            )
            world = curve @ matrix[:3, :3].T + matrix[:3, 3]
            pts.extend(world[(1 if pts else 0) :, [0, 2]].round(2).tolist())
        yield pts


def _features(scene, world, terms):
    rivers = []
    for ref in world["worldRivers"]:
        spline = scene.get(scene.get(ref)["splineContainer"])
        rivers.extend(_spline_lines(scene, spline))
    landmarks, places, towers = [], [], []
    for source, output in (
        ("landmarks", landmarks),
        ("searchAreas", places),
        ("worldTowers", towers),
    ):
        for ref in world[source]:
            obj = scene.get(ref)
            name, m = scene.object(obj)
            x, z = m[0, 3], m[2, 3]
            extra = {}
            if source == "landmarks":
                kind = LANDMARKS[obj["landmarkType"]]
                label = name.replace("_", " ")
            elif source == "searchAreas":
                kind = "Search area"
                label = terms.get("PLACE_NAMES/AREA/" + obj["ID"])
                if not label:
                    continue
                if obj["Splines"]["m_PathID"]:
                    paths = list(_spline_lines(scene, scene.get(obj["Splines"])))
                    if paths:
                        pts = np.concatenate(paths)
                        lower, upper = pts.min(axis=0), pts.max(axis=0)
                        x, z = (lower + upper) / 2
                        extra = dict(
                            bbox=np.r_[lower, upper].round(2).tolist(),
                            outlines=paths,
                            water_based=bool(obj["WaterLocation"]),
                        )
            else:
                kind = label = "Cell tower"
            output.append(
                dict(name=label, kind=kind, x=round(x, 2), z=round(z, 2), **extra)
            )
    sectors = []
    for ref in world["worldAirspace"]:
        d = scene.get(ref)
        name, m = scene.object(d)
        sectors.append(
            dict(
                name=name,
                x=round(m[0, 3], 2),
                z=round(m[2, 3], 2),
                radius_nm=d.get("RadiusNauticalMiles"),
                base_ft=d["BaseFeet"],
                top_ft=d["TopFeet"],
                base_datum=("MSL", "AGL")[d["BaseDatum"]],
                top_datum=("MSL", "AGL")[d["TopDatum"]],
            )
        )
    return dict(
        rivers=rivers,
        landmarks=landmarks,
        places=places,
        towers=towers,
        native_airspace=sectors,
    )


def _water_assets(scene, bundle, sea):
    """Project authored stream surfaces. Keep pond level inputs distinct from surveyed shorelines."""
    mesh_layers = []
    pond_levels = []
    shared = {}

    def children(go):
        for child in scene.get(scene.transform(go))["m_Children"]:
            yield scene.get(scene.get(child)["m_GameObject"])

    for obj in _components(scene.asset, "_Radius", "_Closed", "_Subdivisions"):
        spline = obj.read_typetree()
        go = scene.get(spline["m_GameObject"])
        if "pond" not in go["m_Name"].casefold():
            continue
        x, y, z = scene.matrix(scene.transform(go))[:3, 3]
        pond_levels.append(
            dict(
                name=go["m_Name"],
                x=float(x),
                z=float(z),
                elevation_m=round(y - sea, 2),
                radius_m=round(spline["_Radius"], 2),
            )
        )
    streams = next(
        (
            o.read_typetree()
            for o in scene.asset.objects.values()
            if o.type.name == "GameObject" and o.peek_name() == "Streams"
        ),
        None,
    )
    if streams:
        for layer in children(streams):
            if layer["m_Name"] != "Meshes":
                continue
            for go in children(layer):
                matrix = scene.matrix(scene.transform(go))
                for comp in go["m_Component"]:
                    obj = scene.asset.objects[comp["component"]["m_PathID"]]
                    if obj.type.name != "MeshFilter":
                        continue
                    ptr = obj.read_typetree()["m_Mesh"]
                    asset = scene.asset
                    what = f"Stream mesh {go['m_Name']}"
                    if ptr["m_FileID"]:
                        name = _external(asset, ptr["m_FileID"], bundle, what)
                        if name not in shared:
                            shared[name] = bundle.serialized(name)
                        asset = shared[name]
                    if ptr["m_PathID"] not in asset.objects:
                        raise ValueError(f"{what} refers to a missing mesh object")
                    mesh = asset.objects[ptr["m_PathID"]].read()
                    stream = mesh.m_StreamData
                    if stream and stream.path:
                        mesh.m_VertexData.m_DataSize = bundle.read(
                            Path(stream.path).name, stream.offset, stream.size
                        )
                        stream.path = ""
                    handler = MeshHandler(mesh)
                    handler.process()
                    vertices = (
                        np.asarray(handler.m_Vertices) @ matrix[:3, :3].T
                        + matrix[:3, 3]
                    )
                    triangles = [
                        tri for submesh in handler.get_triangles() for tri in submesh
                    ]
                    mesh_layers.append(
                        dict(
                            name=go["m_Name"],
                            vertices=vertices[:, [0, 2]].round(2).tolist(),
                            triangles=triangles,
                        )
                    )
    return dict(water_meshes=mesh_layers, pond_inputs=pond_levels)


def _tower_extents(scene, world, bundle, towers, sea):
    """Conservative mast tops from transformed high-detail mesh bounding boxes."""
    assets, boxes = {}, {}
    for ref, record in zip(world["worldTowers"], towers):
        tower = scene.get(ref)
        go = scene.get(tower["m_GameObject"])
        root = scene.transform(go)
        base = float(scene.matrix(root)[1, 3] - sea)
        record["base_elevation_m"] = base
        unlock = tower.get("Unlockable", {})
        record["built_stock"] = (
            bool(scene.get(unlock)["Unlocked"]) if unlock.get("m_PathID") else True
        )
        stack = [root]
        highest = None
        while stack:
            transform_ref = stack.pop()
            t = scene.get(transform_ref)
            child = scene.get(t["m_GameObject"])
            stack.extend(t["m_Children"])
            if not re.search(r"_LOD0+$", child["m_Name"], re.I):
                continue
            for component in child["m_Component"]:
                obj = scene.asset.objects[component["component"]["m_PathID"]]
                if obj.type.name != "MeshFilter":
                    continue
                ptr = obj.read_typetree()["m_Mesh"]
                key = (ptr["m_FileID"], ptr["m_PathID"])
                if key not in boxes:
                    asset = scene.asset
                    if key[0]:
                        if not 0 < key[0] <= len(asset.externals):
                            raise ValueError(
                                f"Tower mesh {child['m_Name']} refers to missing "
                                f"external file #{key[0]}"
                            )
                        member = Path(asset.externals[key[0] - 1].path).name
                        if member not in bundle.members:
                            continue
                        if member not in assets:
                            assets[member] = bundle.serialized(member)
                        asset = assets[member]
                    b = asset.objects[key[1]].read_typetree()["m_LocalAABB"]
                    boxes[key] = (_vector(b["m_Center"]), _vector(b["m_Extent"]))
                center, extent = boxes[key]
                m = scene.matrix(transform_ref)
                top = m[1, :3] @ center + m[1, 3] + np.abs(m[1, :3]) @ extent - sea
                highest = top if highest is None else max(highest, top)
        if highest is not None:
            record["top_elevation_m"] = round(float(highest), 3)
            record["height_above_base_m"] = round(float(highest) - base, 3)


def _skip_field(raw, pos, node):
    """Follow the embedded type tree without expanding terrain/detail vectors into Python lists."""
    aligned = (node.m_MetaFlag or 0) & 0x4000
    if node.m_ByteSize >= 0:
        pos += node.m_ByteSize
    elif node.m_Children and node.m_Children[0].m_Type == "Array":
        array = node.m_Children[0]
        item = array.m_Children[1]
        (count,) = struct.unpack_from("<I", raw, pos)
        pos += 4
        if item.m_ByteSize >= 0:
            pos += count * item.m_ByteSize
        elif item.m_Type == "DetailPatch" and all(
            child.m_Children[0].m_Type == "Array" for child in item.m_Children
        ):
            # Unpainted tiles contain many empty detail layers.
            size = count * 4 * len(item.m_Children)
            if raw.count(b"\0", pos, pos + size) == size:
                pos += size
            else:
                for _ in range(count):
                    pos = _skip_field(raw, pos, item)
        else:
            for _ in range(count):
                pos = _skip_field(raw, pos, item)
        aligned |= (array.m_MetaFlag or 0) & 0x4000
    else:
        for child in node.m_Children:
            pos = _skip_field(raw, pos, child)
    return (pos + 3) & ~3 if aligned else pos


def _tile_heights(raw, node, step):
    pos = 0
    blocks = {}
    for field in node.m_Children:
        if field.m_Name != "m_Heightmap":
            pos = _skip_field(raw, pos, field)
            continue
        for child in field.m_Children:
            blocks[child.m_Name] = pos
            if (
                child.m_Name == "m_Heights"
                and child.m_Children[0].m_Children[1].m_Type != "SInt16"
            ):
                raise ValueError("Unsupported Unity terrain height encoding")
            pos = _skip_field(raw, pos, child)
        break
    (n,) = struct.unpack_from("<I", raw, blocks["m_Resolution"])
    sx, sy, sz = struct.unpack_from("<3f", raw, blocks["m_Scale"])
    (count,) = struct.unpack_from("<I", raw, blocks["m_Heights"])
    if n * n != count or (n - 1) % step:
        raise ValueError(
            f"Step {step} does not divide terrain grid with {n - 1} native intervals"
        )
    samples = np.frombuffer(
        raw, dtype="<i2", count=count, offset=blocks["m_Heights"] + 4
    ).reshape(n, n)
    heights = samples[::step, ::step].astype(np.float32)
    # Full scale is taken as 32767. Unity's native normalization (possibly
    # 1/32766) is unverified here; the difference is at most 31 ppm of height.
    heights *= sy / 32767
    peak_row, peak_col = np.unravel_index(samples.argmax(), samples.shape)
    peak = (
        int(peak_col),
        int(peak_row),
        float(samples[peak_row, peak_col]) * sy / 32767,
    )
    if step == 1:
        return heights, heights.copy(), sx, sz, peak
    # Each coarse cell covers a CLOSED native sample rectangle. Keep its
    # northern and eastern boundary vertices, including the terminal edges.
    indices = np.arange(0, n, step)
    row_max = np.maximum.reduceat(samples, indices, axis=0)
    np.maximum(row_max[:-1], samples[indices[1:]], out=row_max[:-1])
    cell_max = np.maximum.reduceat(row_max, indices, axis=1)
    np.maximum(cell_max[:, :-1], row_max[:, indices[1:]], out=cell_max[:, :-1])
    return heights, cell_max.astype(np.float32) * (sy / 32767), sx, sz, peak


def _terrain(scene, world, bundle, sea, step, tmp):
    shared = {}
    mover = scene.get(world["terrainMover"])
    tiles = []
    for ref in mover["terrains"]:
        if not ref["m_PathID"]:
            continue
        comp = scene.get(ref)
        _, matrix = scene.object(comp)
        if not np.allclose(matrix[:3, :3], np.eye(3)):
            raise ValueError(
                "Rotated or scaled Terrain requires a new grid interpretation"
            )
        ptr = comp["m_TerrainData"]
        if ptr["m_FileID"]:
            member = _external(scene.asset, ptr["m_FileID"], bundle, "TerrainData")
            if member not in shared:
                shared[member] = bundle.serialized(member)
            obj = shared[member].objects[ptr["m_PathID"]]
        else:
            member = scene.asset.name
            obj = scene.asset.objects[ptr["m_PathID"]]
        tiles.append((matrix[:3, 3], member, obj))
    if not tiles:
        raise ValueError("No terrain objects are registered with the active world")
    x0 = min(t[0][0] for t in tiles)
    z0 = min(t[0][2] for t in tiles)
    xmax = max(t[0][0] for t in tiles)
    zmax = max(t[0][2] for t in tiles)
    # The memory maps live in the caller's TemporaryDirectory. Release them on
    # every exit, or Windows cannot remove the files and masks the real error.
    result = maxima = region = None
    try:
        for i, ((x, y, z), member, obj) in enumerate(tiles):
            raw = bundle.read(member, obj.byte_start, obj.byte_size)
            heights, cell_max, sx, sz, peak = _tile_heights(
                raw, obj.serialized_type.node, step
            )
            del raw
            if not math.isclose(sx, sz):
                raise ValueError("Unsupported terrain with unequal x/z grid intervals")
            spacing = sx * step
            if result is None:
                size = heights.shape[0]
                span = (size - 1) * spacing
                shape = (
                    round((zmax - z0) / spacing) + size,
                    round((xmax - x0) / spacing) + size,
                )
                result = np.lib.format.open_memmap(
                    tmp / "mosaic.npy", mode="w+", shape=shape, dtype=np.float32
                )
                result.fill(np.nan)
                maxima = np.lib.format.open_memmap(
                    tmp / "maxima.npy", mode="w+", shape=shape, dtype=np.float32
                )
                maxima.fill(np.nan)
                metadata = dict(
                    x0=float(x0),
                    z0=float(z0),
                    spacing=spacing,
                    native_spacing_m=sx,
                    native_tile_width_m=span,
                    tile_count=len(tiles),
                    mover_slots=len(mover["terrains"]),
                    ocean_world_y_m=float(sea),
                )
            if spacing != metadata["spacing"] or heights.shape != (size, size):
                raise ValueError("Inconsistent tile dimensions or sample intervals")
            col, row = (x - x0) / spacing, (z - z0) / spacing
            if not math.isclose(col, round(col), abs_tol=0.001) or not math.isclose(
                row, round(row), abs_tol=0.001
            ):
                raise ValueError("Terrain tile falls off the common grid")
            col, row = round(col), round(row)
            heights += np.float32(y - sea)
            cell_max += np.float32(y - sea)
            result[row : row + size, col : col + size] = heights
            region = maxima[row : row + size, col : col + size]
            np.fmax(region, cell_max, out=region)
            region = None
            peak_height = float(peak[2] + y - sea)
            if peak_height > metadata.get("native_highest", {}).get(
                "elevation_m", -math.inf
            ):
                metadata["native_highest"] = dict(
                    x=float(x + peak[0] * sx),
                    z=float(z + peak[1] * sz),
                    elevation_m=peak_height,
                )
            if (i + 1) % 6 == 0:
                print(f"Read terrain tile {i + 1}/{len(tiles)}", flush=True)
        np.savez_compressed(tmp / "terrain.npz", elevation=result, max_elevation=maxima)
    finally:
        del result, maxima, region
    return metadata


def extract(game: Path, cache: Path, step: int = 4, build: str | None = None):
    """Build data.json, terrain.npz and north-up island.png. All X/Z distances are metres.

    ``build`` overrides the Steam app manifest's build id (see paths.game_build).
    """
    game, cache = Path(game).resolve(), Path(cache)
    if not isinstance(step, int) or step <= 0:
        raise ValueError("Terrain step must be a positive integer")
    data = unity_data_directory(game)
    build = game_build(game, build)
    cache.mkdir(parents=True, exist_ok=True)
    aa = data / "StreamingAssets" / "aa"
    print("Reading World2 scene manifest and objects", flush=True)
    bundle = _bundle(aa, "scenes_scenes_*.bundle")
    scene = Scene(_world_scene(bundle))
    world = _one(scene.asset, "worldAirports", "worldRivers", "ocean")
    sea = scene.matrix(scene.transform(scene.get(world["ocean"])))[1, 3]
    terms = _translations(data)
    core = _asset(_bundle(aa, "core_assets_*.bundle"))
    airport_table = _airport_table(core)
    records = {r["SceneName"]: r for r in airport_table["Airports"]}
    regions = _regions(core, terms)
    airports = _airports(scene, world, records, regions, terms, sea)
    del core
    mapgen = scene.get(world["mapGenerator"])
    planner = _one(
        _asset(_bundle(aa, "ui_assets_*.bundle")), "mapTiles", "mapSize", "origin"
    )
    payload = dict(
        build=build,
        scene="World2",
        airports=airports,
        **_features(scene, world, terms),
        **_water_assets(scene, bundle, sea),
    )
    _tower_extents(scene, world, bundle, payload["towers"], sea)
    with TemporaryDirectory(
        prefix="extract-", dir=cache, ignore_cleanup_errors=True
    ) as directory:
        tmp = Path(directory)
        terrain = _terrain(scene, world, bundle, sea, step, tmp)
        width = planner["mapTiles"] * terrain["native_tile_width_m"]
        cx, cz = planner["origin"]["x"], planner["origin"]["z"]
        terrain["basemap_bounds"] = [
            cx - width / 2,
            cz - width / 2,
            cx + width / 2,
            cz + width / 2,
        ]
        with np.load(tmp / "terrain.npz") as archive:
            terrain["map_maxima"] = combine_maps(
                _map_generators(bundle), terrain, archive["max_elevation"]
            )
        texref = mapgen["TerrainTexture"]
        if texref["m_FileID"]:
            raise ValueError("Unsupported external map texture")
        image = scene.asset.objects[texref["m_PathID"]].read().image.convert("RGB")
        image.save(tmp / "island.png", compress_level=3)
        payload["terrain"] = terrain
        (tmp / "data.json").write_text(
            json.dumps(payload, ensure_ascii=False, indent=1, allow_nan=False),
            encoding="utf-8",
        )
        for name in ("island.png", "terrain.npz", "data.json"):
            (tmp / name).replace(cache / name)
    return payload
