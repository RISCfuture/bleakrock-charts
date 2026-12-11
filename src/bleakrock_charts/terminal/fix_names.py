"""Assign simulator-owned five-letter names to published approach fixes."""

import hashlib
import re

from bleakrock_charts.data.catalog import AIRWAYS, TERMINAL

NAMED_ROLES = {"IAF", "IAF/IF", "IF/IAF", "IF", "FAF"}
DME = re.compile(r"\b([A-Z0-9]+) R-(\d{3}) / (\d+(?:\.\d+)?) DME\b")
NDB = re.compile(r"\bNDB ([A-Z0-9]+) ([\d.]+) kHz\b")


def _position(x, z):
    return round(x), round(z)


def _definition(fix, primary):
    desc = fix.get("description", "")
    match = DME.search(desc)
    if match:
        station, radial, dme = match.groups()
        return {
            "type": "VOR/DME",
            "station": station,
            "radial_deg": int(radial),
            "distance_nm": float(dme),
        }
    match = NDB.search(desc)
    if match:
        return {"type": "NDB", "station": match[1], "frequency_khz": float(match[2])}
    if _position(fix["x"], fix["z"]) == _position(primary["x"], primary["z"]):
        return {"type": primary["family"], "station": primary["ident"]}
    return {"type": "identified fix", "identification": desc}


def radio_text(fix):
    """Short electronic fix makeup, with the name printed separately."""
    d = fix.get("definition", {})
    if "distance_nm" in d:
        return f"D{d['distance_nm']:.1f} {d['station']}"
    if d.get("type") == "NDB":
        return d["station"] + " NDB"
    return fix.get("radio_label", "")


def _additional_name(key, used):
    """A stable pronounceable name for additional designs, including custom scenery."""
    consonants, vowels = "BDFGKLMNPRSTVZ", "AEIOU"
    endings = (
        "BAL",
        "DEN",
        "FEN",
        "GAR",
        "KEL",
        "LAR",
        "MER",
        "MIN",
        "NOR",
        "PAS",
        "REN",
        "SAL",
        "TOR",
        "VEL",
    )
    total = len(consonants) * len(vowels) * len(endings)
    start = int.from_bytes(
        hashlib.sha256(f"{key[0]},{key[1]}".encode()).digest()[:4], "big"
    )
    for i in range(total):
        prefix, ending = divmod((start + i) % total, len(endings))
        c, v = divmod(prefix, len(vowels))
        name = consonants[c] + vowels[v] + endings[ending]
        if name not in used:
            return name
    raise ValueError("The terminal fix name list is exhausted.")


def assign_fix_names(procedures, reserved_names=()):
    """Name one physical position once and retain its original identification.

    Mutates published procedure records, after design and before charting/JSON.
    Reapplying to previously named records preserves their labels and notes.
    """
    # The real beacon identifier remains operative at station-passage fixes.
    stations = {_position(p["facility"]["x"], p["facility"]["z"]) for p in procedures}
    stations.update(
        _position(f["x"], f["z"])
        for p in procedures
        for f in p["fixes"]
        if NDB.search(f.get("description", ""))
    )
    locations = {}
    for proc in procedures:
        for f in proc["fixes"]:
            if f["role"] not in NAMED_ROLES:
                continue
            pos = _position(f["x"], f["z"])
            if pos in stations:
                continue
            d = f.get("definition") or _definition(f, proc["facility"])
            preferred = f.get("name") or TERMINAL.fix_names.get(
                (d.get("station"), d.get("radial_deg"), d.get("distance_nm"))
            )
            if preferred or pos not in locations:
                locations[pos] = preferred
    used = {*AIRWAYS.fix_names, *reserved_names, *TERMINAL.fix_names.values()}
    claimed = set()
    for key in sorted(locations):
        name = locations[key]
        if name in claimed:
            locations[key] = None
        elif name:
            claimed.add(name)
    used.update(claimed)
    for key in sorted(locations):
        if not locations[key]:
            name = _additional_name(key, used)
            locations[key] = name
            used.add(name)
    for proc in procedures:
        refs = {}
        annotated = set()
        for f in proc["fixes"]:
            if f["role"] == "PT LIMIT":
                continue
            pos = _position(f["x"], f["z"])
            name = locations.get(pos)
            old = f.get("radio_label", f["label"])
            if name:
                definition = f.get("definition") or _definition(f, proc["facility"])
                first_publication = "radio_label" not in f
                f.update(label=name, name=name, radio_label=old, definition=definition)
                hold = None
                if f["role"] in ("IAF", "IAF/IF", "IF/IAF", "IF"):
                    hold = proc.get("if_hold")
                elif f["role"] == "MAHF":
                    hold = proc["missed"]["hold"]
                if hold and hold["fix"] in (old, name):
                    hold.update(fix=name, radio_label=old, definition=definition)
                if first_publication:
                    match = DME.search(f.get("description", ""))
                    if match and match[0] not in annotated:
                        source = match[0]
                        annotated.add(source)
                        named = f"{name} ({source})"
                        proc["notes"] = [
                            n.replace(source, named) for n in proc.get("notes", ())
                        ]
                        proc["missed"]["text"] = proc["missed"]["text"].replace(
                            source, named
                        )
            refs[pos] = f["label"]
        for leg in proc["legs"]:
            for field, point in (
                ("from_fix", leg["points"][0]),
                ("to_fix", leg["points"][-1]),
            ):
                name = refs.get(_position(*point))
                if name:
                    leg[field] = name
        by_role = {f["role"]: f for f in proc["fixes"]}
        if proc.get("remote_faf"):
            proc["remote_faf"]["fix"] = by_role["FAF"]["label"]
        if proc.get("timed_map"):
            proc["timed_map"]["from_fix"] = by_role["FAF"]["label"]
        if proc.get("initial_arc"):
            proc["initial_arc"].update(
                from_fix=by_role["IAF"]["label"], to_fix=by_role["IF"]["label"]
            )
        proc["missed"].update(
            from_fix=by_role["MAP"]["label"], to_fix=by_role["MAHF"]["label"]
        )
