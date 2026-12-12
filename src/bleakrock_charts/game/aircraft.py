"""Extract only equipment connected to the selected aircraft prefab and its upgrade slots."""

import hashlib
import struct
from dataclasses import dataclass

from . import extract as ex
from .paths import game_build


@dataclass
class Airframe:
    area: float
    foil: dict
    drag: float
    frontal_area: float
    rpm: tuple
    torque: tuple
    props: dict
    wheels: dict
    wings: dict
    options: list
    usable_fuel_litres: float


def _components(scene, prefab, *fields):
    for obj in ex._components(scene.asset, *fields):
        record = obj.read_typetree()
        root = scene.get(record["m_GameObject"])
        while (p := scene.get(scene.transform(root))["m_Father"])["m_PathID"]:
            root = scene.get(scene.get(p)["m_GameObject"])
        if root["m_Name"] == prefab:
            yield record


def _engine(data, spec):
    assembly = (data / "Managed" / "Assembly-CSharp.dll").read_bytes()
    if hashlib.sha256(assembly).hexdigest() != spec.engine_sha256:
        raise ValueError(
            "Unrecognized engine assembly. Recheck the torque curves and engine model."
        )
    return tuple(
        struct.unpack_from("<11f", assembly, i)
        for i in (spec.rpm_offset, spec.torque_offset)
    )


def extract_airframe(data, spec):
    if str(game_build(data.parent)) != spec.build:
        raise ValueError(f"Aircraft definitions require Deadstick build {spec.build}")
    rpm, torque = _engine(data, spec)
    bundles = data / "StreamingAssets/aa"
    core = ex._asset(ex._bundle(bundles, "core_assets_*.bundle"))
    upgrades = next(
        t["Infos"]
        for o in ex._components(core, "TableName", "Infos")
        if (t := o.read_typetree())["TableName"] == "UpgradeItems"
    )
    available = {u["ID"] for u in upgrades}
    aircraft = next(
        t["Info"]
        for o in ex._components(core, "Info")
        if (t := o.read_typetree())["m_Name"] == "AircraftData"
    )
    if not any(info["aircraftName"] == spec.prefab for info in aircraft):
        raise ValueError(f"Missing aircraft {spec.prefab}")
    names = ex._translations(data)
    scene = ex.Scene(ex._asset(ex._bundle(bundles, spec.prefab.lower() + "*.bundle")))

    def components(*fields):
        return _components(scene, spec.prefab, *fields)

    def by_object(*fields):
        return {r["m_GameObject"]["m_PathID"]: r for r in components(*fields)}

    prop_curves = by_object("ThrustTable", "TorqueTable")
    wing_curves = by_object("CLDelta", "CDDelta")
    wheel_drag = by_object("WheelFrontalArea", "LocalParasiticDrag")
    (body,) = components("DragCoefficient", "FrontalArea")
    tanks = list(components("capacityLitres", "maxUsableLitres"))
    if not tanks or any(
        not 0 < t["maxUsableLitres"] <= t["capacityLitres"] for t in tanks
    ):
        raise ValueError("Invalid aircraft fuel capacity")
    (wing,) = [
        w
        for w in components("Aerofoil", "WingArea")
        if scene.object(w)[0] == "StarboardWing"
    ]
    props, wheels, wings = {}, {}, {}
    selects = {
        key: {"id": key, "label": label, "choices": []}
        for key, label in [("prop", "Propeller"), ("wheels", "Main wheels")]
    }
    switches = []
    for item in sorted(
        components("Slot", "ItemName", "Purchased"), key=lambda r: scene.object(r)[0]
    ):
        if not item["Slot"]["m_PathID"]:
            continue
        slot = scene.get(item["Slot"])
        name = scene.object(slot)[0]
        code = scene.object(item)[0]
        if name not in (
            "PropellerSlot",
            "MainWheelsSlot",
            "SlatsSlot",
            "WingDroopSlot",
            "VGSlot",
        ):
            continue
        label = names[item["ItemName"]["mTerm"]]
        active = code in available and scene.get(item["m_GameObject"])["m_IsActive"]
        stock = (
            slot["AttachedItem"]["m_PathID"] and scene.get(slot["AttachedItem"]) == item
        )
        enabled = [ref["m_PathID"] for ref in item.get("EnableGameObjects", [])]
        if name == "PropellerSlot":
            key = "prop"
            value = code.removeprefix("Propeller")
            if active:
                (props[value],) = [prop_curves[i] for i in enabled if i in prop_curves]
        elif name == "MainWheelsSlot":
            key = "wheels"
            value = code.removeprefix("MainWheels")
            if active:
                wheels[value] = sum(
                    wheel_drag[scene.get(item[side])["m_GameObject"]["m_PathID"]][
                        "WheelFrontalArea"
                    ]
                    for side in ("PortWheelController", "StarboardWheelController")
                )
        else:
            if active:
                (wings[code],) = [wing_curves[i] for i in enabled if i in wing_curves]
                switches.append({"id": code, "label": label, "default": bool(stock)})
            continue
        choice = {"id": value, "label": label}
        if not active:
            choice["disabled"] = True
        selects[key]["choices"].append(choice)
        if stock and active:
            selects[key]["default"] = value
    if any("default" not in option for option in selects.values()):
        raise ValueError("Missing stock propeller or wheels")
    return Airframe(
        2 * wing["WingArea"],
        scene.get(wing["Aerofoil"]),
        body["DragCoefficient"],
        body["FrontalArea"],
        rpm,
        torque,
        props,
        wheels,
        wings,
        [*selects.values(), *switches],
        sum(t["maxUsableLitres"] for t in tanks),
    )
