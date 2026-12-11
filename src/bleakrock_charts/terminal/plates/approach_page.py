"""Briefing strip, geographic profile and landing minimums for the terminal IAPs."""

import itertools
import math
import re
from decimal import ROUND_HALF_UP, Decimal
from fractions import Fraction

from reportlab.pdfbase.pdfmetrics import stringWidth

from bleakrock_charts.terminal.fix_names import radio_text
from bleakrock_charts.terminal.plates.msa_symbols import draw_briefing_msa
from bleakrock_charts.terminal.plates.type import (
    BOLD,
    BOTTOM,
    ITALIC,
    REGULAR,
    TOP,
    L,
    R,
    feet,
    footer,
    header,
    ink,
    mhz,
    radio_frequency,
    vis_text,
)

LEFT, RIGHT = L, R
WIDTH = RIGHT - LEFT
# Jeppesen prints the United States transition altitude in the briefing strip
# (legend p. 77 item 8). The departure plates print the same value.
TRANS_ALT = "Trans alt: 18000′"
# Category A speeds of the published timing tables (terminal/ndb.py).
GROUND_SPEEDS = (60, 75, 90)
# TERPS maximum circling speeds (8260.3G Table 2-2-2), Jeppesen legend p. 83.
CATEGORY_KNOTS = {"A": 90, "B": 120, "C": 140, "D": 165}
FT_PER_NM = 6076.12


def course(bearing):
    return f"{round(bearing) % 360 or 360:03d}°"


def visibility(value):
    return vis_text(Fraction(str(value)))


def tenths(number):
    return str(Decimal(str(number)).quantize(Decimal("0.1"), rounding=ROUND_HALF_UP))


def rule(c, x1, y1, x2, y2, width=0.55):
    c.setStrokeGray(0)
    c.setLineWidth(width)
    c.line(x1, y1, x2, y2)


def mixed(c, x, y, spans, width, size=7.4, leading=8.6):
    """Line-wrap an inline bold label and its regular-weight instructions."""
    pen = x
    for text, font in spans:
        space = stringWidth(" ", font, size)
        for word in text.split():
            w = stringWidth(word, font, size)
            if pen > x and pen + w > x + width:
                y -= leading
                pen = x
            ink(c, pen, y, word, size, font)
            pen += w + space
    return y


def note(c, x, y, text, width):
    return mixed(c, x, y, [(text, REGULAR)], width, 7, 8.2)


def centered_spans(c, cx, y, parts, max_width):
    """Keep the smaller parenthetical height on the main reading's baseline."""
    total = sum(stringWidth(s, face, size) for s, face, size in parts)
    scale = min(1, max_width / total)
    x = cx - total * scale / 2
    for s, face, size in parts:
        ink(c, x, y, s, size * scale, face)
        x += stringWidth(s, face, size) * scale


def fix_text(fix, ident):
    label = fix["label"]
    return f"{label} {ident}" if re.fullmatch(r"D\d+(?:\.\d+)?", label) else label


def profile_fix_label(c, fix, ident, role, x, y):
    ink(c, x, y, fix_text(fix, ident), 8.1, BOLD, "center")
    role = "IF/IAF" if role == "IAF/IF" else role
    if fix.get("name"):
        ink(c, x, y - 7.3, radio_text(fix), 6.4, REGULAR, "center")
        radial = fix.get("definition", {}).get("radial_deg")
        if radial is not None:
            role += f"  R-{radial:03d}"
        ink(c, x, y - 14.1, role, 5.7, REGULAR, "center")
        return y - 16.3
    ink(c, x, y - 8, role, 6.1, REGULAR, "center")
    return y - 10


def profile_fix_mark(c, x, y, role):
    """Maltese cross at a nonprecision FAF and M at its missed approach point."""
    if role not in ("FAF", "MAP"):
        return
    c.saveState()
    c.translate(x, y)
    c.setFillGray(1)
    c.rect(-3.7, -3.0, 7.4, 6.5, stroke=0, fill=1)
    if role == "MAP":
        ink(c, 0, -2.3, "M", 7.4, BOLD, "center")
    else:
        c.setFillGray(0)
        c.rotate(45)
        for _ in range(4):
            wedge = c.beginPath()
            wedge.moveTo(0, 0)
            wedge.lineTo(3.15, 1.02)
            wedge.lineTo(2.7, 0)
            wedge.lineTo(3.15, -1.02)
            wedge.close()
            c.drawPath(wedge, stroke=0, fill=1)
            c.rotate(90)
    c.restoreState()


def landing_end(g, p):
    return next((e for e in g.get("ends", ()) if e["ident"] == p.get("runway")), None)


def reference_elevation(p, end):
    m = p["minima"]
    if m.get("hat_ft") is not None:
        # The design stores HAA for a circling row and HAT above TDZE for straight-in.
        return m["mda_ft"] - m["hat_ft"]
    if end:
        if end.get("tdze_ft") is not None:
            return end["tdze_ft"]
        if end.get("tdz_pavement_coverage", 0) >= 0.85:
            return end.get("tdz_pavement_max_ft")
    return None


def chart_missed(p):
    """Missed approach text in Jeppesen form: "direct EDE NDB", "MTN VOR/DME".

    Jeppesen names a navaid by its identifier and type in the missed approach
    text (El Monte VOR-A: "to PDZ VOR"); the frequency is on the plan view.
    """
    text = p["missed"]["text"].replace("; hold", ". Hold")
    text = re.sub(r"([\d,]+) ft\b", lambda m: feet(int(m[1].replace(",", ""))), text)
    text = re.sub(r"(?:[A-Z][a-z]+ )+NDB,? ([A-Z0-9]{2,3}) [\d.]+ kHz", r"\1 NDB", text)
    text = re.sub(r"(?:[A-Z][a-z]+ )+(VOR/DME|VOR) ([A-Z0-9]{2,3})\b", r"\2 \1", text)
    return re.sub(r"([A-Z0-9]+) R-(\d{3}) / ([\d.]+) DME", r"D\3 \1 R-\2", text)


def procedure_notes(g, p):
    """Numbered briefing-strip notes (Jeppesen legend p. 77 item 9)."""
    fac = p["facility"]
    hold = p["missed"]["hold"]
    notes = [
        "Current local QNH required."
        if g.get("weather_station_stock")
        else "Local QNH required."
    ]
    if not p["minima"].get("night"):
        notes.append(
            "Circling NA at night." if p["circling"] else "Procedure NA at night."
        )
    if hold["family"] == "VOR" and fac["family"] == "NDB":
        notes.append(
            f"{hold['facility']} VOR/DME ({mhz(hold['frequency'])}) required for missed approach."
        )
    remote = p.get("remote_faf")
    if remote:
        start = remote["ident"]
        if remote.get("fix") and remote["fix"] != remote["ident"]:
            start = f"{remote['fix']} ({remote['ident']})"
        if p.get("timed_map"):
            notes.append(
                f"At the final crossing of {start} ({radio_frequency(remote['frequency'], 'NDB')} kHz), start timing. Track {course(p['course_deg'])} outbound."
            )
        else:
            notes.append(
                f"Cross {start} ({radio_frequency(remote['frequency'], 'NDB')} kHz) inbound on final, then tune and identify {fac['ident']} ({radio_frequency(fac['frequency'], 'NDB')} kHz)."
            )
    return notes


def numbered(notes):
    return "  ".join(f"{i}. {text}" for i, text in enumerate(notes, 1))


def fix_column(p, faf, elev):
    """Briefing-strip altitude column: FAF crossing or, without one, the PT minimum.

    Jeppesen legend p. 77 item 3 and Aspen VOR/DME-C: a procedure without a
    final approach fix shows "Minimum Alt" with the fix or maneuver it applies to.
    Returns (heading lines, altitude, height or None).
    """
    ident = p["facility"]["ident"]
    if faf:
        altitude = faf["altitude_ft"]
        keys = [fix_text(faf, ident)]
    elif p.get("procedure_turn"):
        altitude = p["procedure_turn"]["altitude_ft"]
        keys = ["Minimum Alt", "Procedure Turn"]
    else:
        return ["Final Apch Fix"], None, None
    height = altitude - elev if elev is not None else None
    return keys, altitude, height


def brief(c, a, g, p, msa):
    fac = p["facility"]
    elev = reference_elevation(p, landing_end(g, p))
    faf = next((f for f in p["fixes"] if f["role"] == "FAF"), None)
    comms = []
    if a.get("unicom_mhz"):
        comms.append(("UNICOM", mhz(a["unicom_mhz"])))
    top = TOP
    if comms:
        bottom = top - 19
        for i, (label, freq) in enumerate(comms):
            x = LEFT + WIDTH * i / len(comms)
            w = WIDTH / len(comms)
            rule(c, x, bottom, x, top)
            ink(c, x + w / 2, top - 7, label, 6.1, REGULAR, "center")
            ink(c, x + w / 2, bottom + 2.5, freq, 9.4, BOLD, "center")
        rule(c, RIGHT, bottom, RIGHT, top)
        rule(c, LEFT, bottom, RIGHT, bottom)
        top = bottom
    multi_msa = isinstance(msa, dict) and len(msa.get("sectors", ())) > 1
    end = RIGHT - (69 if multi_msa else 56)
    y = top - 26
    # The primary aid's type, identifier and frequency are read vertically.
    rule(c, LEFT, y, LEFT, top)
    radio_x = LEFT + 26.5
    ink(c, radio_x, top - 7.1, fac["family"], 6.7, REGULAR, "center")
    ink(c, radio_x, top - 14.9, fac["ident"], 7.7, BOLD, "center")
    ink(
        c,
        radio_x,
        y + 1.5,
        radio_frequency(fac["frequency"], fac["family"]),
        10.5,
        BOLD,
        "center",
    )
    keys, fix_alt, fix_height = fix_column(p, faf, elev)
    columns = [
        (50, ["Final Apch Crs"], course(p["course_deg"]), None),
        (81, keys, feet(fix_alt) if fix_alt is not None else "No FAF", fix_height),
        (70, ["MDA(H)"], "Refer to Minimums", None),
        (
            end - LEFT - 254,
            ["Apt Elev" if p["circling"] else "TDZE"],
            feet(elev) if elev is not None else "N/E",
            None,
        ),
    ]
    x = LEFT + 53
    for w, key, value, height in columns:
        rule(c, x, y, x, top)
        if len(key) == 1:
            ink(c, x + w / 2, top - 9, key[0], 6.9, REGULAR, "center")
        else:
            for i, line in enumerate(key):
                ink(c, x + w / 2, top - 6.9 - 6.6 * i, line, 6.2, REGULAR, "center")
        if height is not None:
            centered_spans(
                c,
                x + w / 2,
                y + (2.6 if len(key) > 1 else 4),
                [
                    (value, BOLD, 10.9 if len(key) == 1 else 9.6),
                    (f" ({feet(height)})", ITALIC, 7.8 if len(key) == 1 else 7.0),
                ],
                w - 4,
            )
        else:
            size = min(10.6, (w - 4) / stringWidth(value, BOLD, 1))
            font = ITALIC if value == "Refer to Minimums" else BOLD
            ink(
                c,
                x + w / 2,
                y + 4,
                value,
                min(size, 7.8) if font == ITALIC else size,
                font,
                "center",
            )
        x += w
    rule(c, LEFT, y, end, y)
    y = mixed(
        c,
        LEFT + 4,
        y - 9.4,
        [("MISSED APCH:", BOLD), (chart_missed(p), REGULAR)],
        end - LEFT - 8,
    )
    # Jeppesen legend p. 77 items 7-9: altimeter setting and transition
    # altitude on one ruled line, then the numbered procedure notes.
    y -= 3.4
    rule(c, LEFT, y, end, y)
    ink(c, LEFT + 4, y - 7.9, "Alt Set: QNH", 7, REGULAR)
    ink(c, end - 4, y - 7.9, TRANS_ALT, 7, REGULAR, "right")
    y -= 10.4
    rule(c, LEFT, y, end, y, 0.4)
    y = note(c, LEFT + 4, y - 8.2, numbered(procedure_notes(g, p)), end - LEFT - 8)
    bottom = y - 3.5
    rule(c, LEFT, bottom, LEFT, top)
    rule(c, end, bottom, end, top)
    rule(c, RIGHT, bottom, RIGHT, top)
    rule(c, LEFT, bottom, RIGHT, bottom)
    draw_briefing_msa(
        c,
        (end, bottom, RIGHT - end, top - bottom),
        msa,
        f"{fac['ident']} {fac['family']}",
    )
    return bottom


def arrow(c, x, y, dx, dy, size=4.1):
    length = math.hypot(dx, dy)
    ux, uy = dx / length, dy / length
    path = c.beginPath()
    path.moveTo(x, y)
    path.lineTo(x - size * ux - 1.65 * uy, y - size * uy + 1.65 * ux)
    path.lineTo(x - size * ux + 1.65 * uy, y - size * uy - 1.65 * ux)
    path.close()
    c.setFillGray(0)
    c.drawPath(path, stroke=0, fill=1)


def station_between(p, fixes):
    """Distance along final to an actual station lying on an interior leg."""
    fac = p["facility"]
    for i, (f, g) in enumerate(itertools.pairwise(fixes)):
        dx, dz = g["x"] - f["x"], g["z"] - f["z"]
        d2 = dx * dx + dz * dz
        if not d2:
            continue
        t = ((fac["x"] - f["x"]) * dx + (fac["z"] - f["z"]) * dz) / d2
        cross = math.hypot(f["x"] + t * dx - fac["x"], f["z"] + t * dz - fac["z"])
        if 0.02 < t < 0.98 and cross < 100:
            return i, t
    return None


def runway_projection(p, ends, amap):
    """Along-course interval of the landing runway, or the airport's runway footprint."""
    cr = math.radians(p["course_deg"])
    positions = []
    for end in ends:
        if not p["circling"] and end["ident"] != p.get("runway"):
            continue
        x, z = end.get("x"), end.get("z")
        if x is None or z is None:
            continue
        points = [(x, z)]
        if end.get("der_x") is not None and end.get("der_z") is not None:
            points.append((end["der_x"], end["der_z"]))
        elif end.get("length_m") and end.get("course") is not None:
            axis = math.radians(end["course"])
            points.append(
                (
                    x + end["length_m"] * math.sin(axis),
                    z + end["length_m"] * math.cos(axis),
                )
            )
        positions.extend(
            (x - amap["x"]) * math.sin(cr) + (z - amap["z"]) * math.cos(cr)
            for x, z in points
        )
    return (min(positions), max(positions)) if positions else None


def draw_runway_block(c, p, interval, map_x, scale, base, sign):
    if interval is None:
        return None
    left, right = sorted(map_x + sign * along * scale for along in interval)
    center = (left + right) / 2
    # A crossing runway seen end-on still needs a legible ground symbol. Keep
    # its measured center, with a minimum typographic width around that center.
    width = max(5.1, right - left)
    c.setFillGray(0)
    c.rect(center - width / 2, base - 2.6, width, 2.8, stroke=0, fill=1)
    return center


def runway_caption(c, p, end, center, base):
    """'Rwy 09 TDZE 984′' under the runway block of a straight-in profile."""
    spans = [("Rwy " + p["runway"], BOLD, 6.1)]
    elev = reference_elevation(p, end)
    if elev is not None:
        spans.append(("  TDZE " + feet(elev), REGULAR, 6.1))
    total = sum(stringWidth(t, f, z) for t, f, z in spans)
    x = max(LEFT + 1, min(RIGHT - 1 - total, center - total / 2))
    for text, font, size in spans:
        ink(c, x, base - 8.8, text, size, font)
        x += stringWidth(text, font, size)


def procedure_turn_profile(c, p, fixes, xs, ys, base, top, sign):
    pt = p["procedure_turn"]
    far, station = xs
    iaf = next(f for f in p["fixes"] if f["role"] == "IAF")
    minimum_y = ys[0]
    entry_alt = iaf["altitude_ft"]
    entry_y = minimum_y + (10 if entry_alt > pt["altitude_ft"] else 0)
    # The station is crossed at the entry minimum. Descent to the PT minimum
    # is available outbound, then the final descent begins established inbound.
    clear_station = station + 0.15 * (far - station)
    level_out = far + 0.32 * (station - far)
    rule(c, station, entry_y, clear_station, entry_y, 1.0)
    rule(c, clear_station, entry_y, level_out, minimum_y, 1.0)
    rule(c, level_out, minimum_y, far, minimum_y, 1.0)
    arrow(c, far + 0.16 * (station - far), minimum_y, -sign, 0, 5.3)
    ink(
        c,
        (clear_station + level_out) / 2,
        (entry_y + minimum_y) / 2 + 4,
        course(pt["outbound_deg"]),
        7.8,
        REGULAR,
        "center",
    )
    ink(c, far, top - 8, f"Procedure turn ({pt['side']})", 7.5, BOLD, "center")
    ink(
        c,
        far,
        top - 16.3,
        f"Within {pt['limit_nm']:g} NM of {p['facility']['ident']}",
        6.7,
        REGULAR,
        "center",
    )
    ink(
        c,
        far + 0.19 * (station - far),
        base + 4,
        f"Descend when established on {course(p['course_deg'])} inbound",
        6.7,
        REGULAR,
        "center",
    )
    ink(
        c,
        station - sign * 4,
        entry_y + 3,
        feet(entry_alt),
        7.7,
        REGULAR,
        "right" if sign > 0 else "left",
    )
    ink(
        c,
        far + 0.15 * (station - far),
        minimum_y + 3,
        feet(pt["altitude_ft"]),
        8.5,
        BOLD,
        "center",
    )


def station_stem(c, x, top, base):
    stem = c.beginPath()
    stem.moveTo(x - 1.8, top)
    stem.lineTo(x + 1.8, top)
    stem.lineTo(x, base)
    stem.close()
    c.setFillGray(0.32)
    c.drawPath(stem, stroke=0, fill=1)


def profile(c, p, bottom, top, ends=()):
    # Profile follows the course geographically, independent of runway direction.
    sign = 1 if p["course_deg"] % 360 < 180 else -1
    fac = p["facility"]
    pt = p.get("procedure_turn")
    start_roles = ("IAF/IF", "IF", "FAF", "SDF", "MAP", "PT LIMIT")
    fixes = [f for f in p["fixes"] if f["role"] in start_roles]
    legs = [
        leg
        for leg in p["legs"]
        if leg["kind"] == "intermediate" or leg["kind"].startswith("final")
    ]
    if not fixes or len(legs) + 1 != len(fixes):
        raise ValueError(f"Missing profile leg or fix for {p['airport']} {p['title']}")
    held_faf = bool(fixes[0]["role"] == "FAF" and p.get("if_hold"))
    entry_x = LEFT + 84 if sign == 1 else RIGHT - 84
    map_x = RIGHT - 44 if sign == 1 else LEFT + 44
    distance = [leg["distance_nm"] for leg in legs]
    # Preserve segment order but reserve enough space to print adjacent DME fixes.
    weights = [max(n, sum(distance) * 0.16) for n in distance]
    last, amap = fixes[-2:]
    last_m = math.hypot(last["x"] - amap["x"], last["z"] - amap["z"])
    interval = runway_projection(p, ends, amap)
    last_fraction = weights[-1] / sum(weights)
    if interval is not None and last_m > 0:
        # Reserve real distance beyond the MAP before distributing fix stations.
        # Particularly important at Oakden, where the first threshold is 2.5 NM on.
        room = (RIGHT - entry_x if sign > 0 else entry_x - LEFT) - 5
        required = 1 + max(0, interval[1]) * last_fraction / last_m
        map_x = entry_x + sign * min(abs(map_x - entry_x), room / required)
    xs = [entry_x]
    for w in weights:
        xs.append(xs[-1] + (map_x - entry_x) * w / sum(weights))
    base_y, fix_y = bottom + 12, top - 10
    alts = [f["altitude_ft"] for f in fixes]
    if held_faf:
        # With no intermediate leg the aircraft departs the holding pattern at
        # its own minimum, which can exceed the FAF crossing minimum.
        alts[0] = max(alts[0], p["if_hold"]["altitude_ft"])
    mda = p["minima"]["mda_ft"]
    low, high = base_y + 14, top - 38
    scale = (high - low) / max(max(alts) - mda, 100)
    ys = [low + (n - mda) * scale for n in alts]
    c.setDash([])
    rule(c, LEFT, top, RIGHT, top, 0.7)
    rule(c, LEFT, base_y, RIGHT, base_y, 0.65)
    traversal = station_between(p, fixes)
    if traversal:
        i, t = traversal
        sx = xs[i] * (1 - t) + xs[i + 1] * t
        station_stem(c, sx, fix_y - 11, base_y)
        ink(c, sx, fix_y, fac["ident"], 7.5, BOLD, "center")
        ink(c, sx, fix_y - 8, fac["family"], 6.0, REGULAR, "center")
    for f, x, y in zip(fixes, xs, ys):
        if f["role"] == "PT LIMIT":
            continue  # Maneuver limit has neither an electronic fix nor prescribed mileage inbound.
        role = (
            "IAF/FAF"
            if held_faf and f is fixes[0]
            else "IAF/MAP"
            if pt and f["role"] == "MAP"
            else f["role"]
        )
        start_y = profile_fix_label(c, f, fac["ident"], role, x, fix_y)
        station_passage = fac["family"] == "NDB" and (
            (f["role"] == "FAF" and p.get("remote_faf"))
            or (f["role"] == "MAP" and not p.get("timed_map"))
        )
        if station_passage:
            station_stem(c, x, start_y, base_y)
        else:
            c.setDash(2.4, 1.9)
            rule(c, x, start_y, x, base_y, 0.45)
            c.setDash([])
        rule(c, x, base_y, x, base_y - 2.8, 0.5)
    for i, (x, x2) in enumerate(itertools.pairwise(xs)):
        y, y2 = ys[i], ys[i + 1]
        elbow = x2 - sign * min(11, abs(x2 - x) * 0.16)
        rule(c, x, y, elbow, y2, 1.65)
        rule(c, elbow, y2, x2, y2, 1.65)
        frac = 0.31 if traversal and i == traversal[0] else 0.52
        midx = (1 - frac) * x + frac * elbow
        midy = (1 - frac) * y + frac * y2
        arrow(c, midx, midy, elbow - x, y2 - y, 5.6)
        if fixes[i]["role"] in ("FAF", "PT LIMIT"):
            ink(c, midx, midy + 4.7, course(p["course_deg"]), 8.2, BOLD, "center")
        if fixes[i]["role"] != "PT LIMIT":
            ink(
                c, (x + x2) / 2, base_y - 8, tenths(distance[i]), 7.3, REGULAR, "center"
            )
    initial = p.get("if_hold")
    for i, (f, x, y) in enumerate(zip(fixes, xs, ys)):
        if f["role"] == "PT LIMIT":
            continue  # The altitude belongs on the maneuver, not at a 5 NM fix.
        # Emphasize the FAF crossing altitude beneath its surveyed position.
        if (
            i == 0
            and initial
            and (not held_faf or f["altitude_ft"] == initial["altitude_ft"])
        ):
            continue  # Its crossing/holding minimum is shown under the holding segment.
        val = feet(f["altitude_ft"])
        side = sign if i == 0 else -sign
        align = "left" if side == 1 else "right"
        label_x = x + side * 2.4
        ink(
            c,
            label_x,
            y - 10,
            val,
            8.4,
            # Jeppesen legend p. 81 item 8: only the FAF altitude is bold.
            BOLD if f["role"] == "FAF" else REGULAR,
            align,
        )
    x, y = xs[0], ys[0]
    if initial:
        far = x - sign * 65
        rule(c, far, y, x, y, 1.45)
        ink(
            c,
            x - sign * 10.8,
            y + 3.2,
            course(initial["inbound_deg"] + 180),
            7.6,
            REGULAR,
            "center",
        )
        ink(
            c,
            far + sign * 10.8,
            y + 3.2,
            course(initial["inbound_deg"]),
            7.6,
            BOLD,
            "center",
        )
        rule(c, x - sign * 22, y + 6, x - sign * 31, y + 6, 0.7)
        arrow(c, x - sign * 31, y + 6, -sign, 0, 4.6)
        rule(c, x - sign * 43, y + 6, x - sign * 34, y + 6, 0.7)
        arrow(c, x - sign * 34, y + 6, sign, 0, 4.6)
        ink(
            c,
            far - sign * 1.5,
            y - 2.6,
            f"{initial['minutes']:g} Min",
            6.7,
            REGULAR,
            "right" if sign > 0 else "left",
        )
        ink(
            c, (far + x) / 2, y - 9.2, feet(initial["altitude_ft"]), 8.6, BOLD, "center"
        )
        ink(
            c,
            (far + x) / 2 - sign * 12,
            fix_y - 1,
            "MAX " + feet(initial["maximum_altitude_ft"]),
            6.3,
            REGULAR,
            "center",
        )
        ink(c, (far + x) / 2, y - 22, "Entry at or above", 6.5, REGULAR, "center")
        ink(
            c,
            (far + x) / 2,
            y - 31,
            feet(initial.get("entry_altitude_ft", initial["altitude_ft"])),
            8.5,
            BOLD,
            "center",
        )
    elif pt:
        procedure_turn_profile(c, p, fixes, xs, ys, base_y, top, sign)
    elif p.get("initial_arc"):
        iaf = next(f for f in p["fixes"] if f["role"] == "IAF")
        start = x - sign * 61
        start_y = profile_fix_label(c, iaf, fac["ident"], "IAF", start, fix_y)
        c.setDash(2.4, 1.9)
        rule(c, start, start_y, start, base_y, 0.45)
        c.setDash([])
        rule(c, start, y, x, y, 1.45)
        arrow(c, x - sign * 12, y, sign, 0, 5)
        ink(c, (x + start) / 2, y + 4.5, "DME Arc", 7.3, REGULAR, "center")
        ink(
            c,
            (x + start) / 2,
            base_y - 8,
            tenths(p["legs"][0]["distance_nm"]),
            7.3,
            REGULAR,
            "center",
        )
    # Continue the missed approach from the actual MAP independently of the
    # footprint of the airport's runways on the ground reference line.
    x, y = xs[-1], ys[-1]
    path = c.beginPath()
    path.moveTo(x, y)
    climb = p["missed"]["altitude_ft"] > mda
    if climb:
        path.curveTo(x + sign * 8, y, x + sign * 18, y + 7, x + sign * 28, y + 21)
    else:
        path.lineTo(x + sign * 28, y)
    c.setStrokeGray(0)
    c.setLineWidth(1.1)
    c.setDash(1.0, 1.9)
    c.drawPath(path)
    c.setDash([])
    arrow(
        c, x + sign * 30, y + (23.6 if climb else 0), sign * 10, 14 if climb else 0, 5.2
    )
    for f, fx, fy in zip(fixes, xs, ys):
        profile_fix_mark(c, fx, fy, f["role"])
    center = (
        draw_runway_block(
            c, p, interval, x, abs(xs[-1] - xs[-2]) / last_m, base_y, sign
        )
        if last_m > 0
        else None
    )
    # Jeppesen legend pp. 81-82: threshold crossing height beside the runway
    # end (item 17) and the touchdown zone (item 16) or airport elevation.
    end = next((e for e in ends if e["ident"] == p.get("runway")), None)
    tch = threshold_crossing_height(p)
    tch_text = "TCH " + feet(tch) if tch is not None else None
    if p["circling"]:
        elev = reference_elevation(p, None)
        if elev is not None:
            caption = "Apt " + feet(elev)
            margin = stringWidth(caption, REGULAR, 6.8) / 2 + 1
            label_x = x + sign * (margin + 2) if center is None else center
            if -margin - 20 < (label_x - x) * sign < margin + 2:
                label_x = x + sign * (margin + 2)
            ink(
                c,
                max(LEFT + margin, min(RIGHT - margin, label_x)),
                base_y + 2.5,
                caption,
                6.8,
                REGULAR,
                "center",
            )
        if tch_text:
            ink(
                c,
                x + sign * 5,
                base_y - 8.8,
                tch_text,
                6.5,
                REGULAR,
                "left" if sign > 0 else "right",
            )
    else:
        if tch_text:
            ink(
                c,
                x + sign * 5,
                base_y + 3,
                tch_text,
                6.5,
                REGULAR,
                "left" if sign > 0 else "right",
            )
        runway_caption(c, p, end, center if center is not None else x, base_y)
    rule(c, LEFT, bottom, RIGHT, bottom)


MINIMA_BOTTOM = BOTTOM + 4
# Title, column heading, Category A row, then one row each for B, C and D.
MINIMA_ROWS = (10, 9, 12, 7.5, 7.5, 7.5)
MINIMA_TOP = MINIMA_BOTTOM + sum(MINIMA_ROWS)


def minima_categories(p):
    """Rows of the minimums box: (category, max kts, published?).

    Jeppesen lists each aircraft category on its own row (legend p. 83,
    El Monte VOR-A); categories the procedure does not serve read NA.
    """
    served = set(p["category"])
    return [(cat, CATEGORY_KNOTS[cat], cat in served) for cat in "ABCD"]


def minimums(c, p, end=None):
    m = p["minima"]
    circle = p["circling"]
    x1, x2 = LEFT + 33, LEFT + 75
    bottom = MINIMA_BOTTOM
    edges = [MINIMA_TOP]
    for h in MINIMA_ROWS:
        edges.append(edges[-1] - h)
    top, mid, head = edges[:3]
    c.setLineWidth(0.65)
    c.rect(LEFT, bottom, WIDTH, top - bottom)
    title = "CIRCLE-TO-LAND" if circle else "STRAIGHT-IN LANDING RWY " + p["runway"]
    ink(c, (LEFT + RIGHT) / 2, top - 7.6, title, 8.1, BOLD, "center")
    if circle:
        # The circling survey is expanded at MDA/TAS by terminal_approach.circle_min.
        d = c.beginPath()
        cx, cy = LEFT + 7.6, (top + mid) / 2
        d.moveTo(cx, cy + 4.3)
        d.lineTo(cx + 4.3, cy)
        d.lineTo(cx, cy - 4.3)
        d.lineTo(cx - 4.3, cy)
        d.close()
        c.setFillGray(0)
        c.drawPath(d, stroke=0, fill=1)
        ink(c, cx, cy - 1.9, "C", 5.4, BOLD, "center", "#ffffff")
    rule(c, LEFT, mid, RIGHT, mid)
    for x in (x1, x2) if circle else (x2,):
        rule(c, x, bottom, x, mid)
    cat_center = (LEFT + (x1 if circle else x2)) / 2
    ink(c, cat_center, mid - 6.8, "Cat", 6.9, REGULAR, "center")
    if circle:
        ink(c, (x1 + x2) / 2, mid - 6.8, "Max Kts", 6.9, REGULAR, "center")
    ink(
        c,
        (x2 + RIGHT) / 2,
        mid - 6.8,
        "With Local Altimeter Setting    MDA(H) – Visibility (SM)",
        7.0,
        REGULAR,
        "center",
    )
    elev = reference_elevation(p, end)
    height = f" ({feet(m['mda_ft'] - elev)})" if elev is not None else ""
    readings = [
        (feet(m["mda_ft"]), BOLD, 11.1),
        (height, ITALIC, 8.1),
        (" – ", REGULAR, 8.8),
        (visibility(m["visibility_sm"]), BOLD, 11.1),
    ]
    rows = minima_categories(p)
    row_edges = edges[2:]
    unserved = []
    for (cat, knots, served), upper, lower in zip(
        rows, row_edges[:-1], row_edges[1:], strict=True
    ):
        rule(c, LEFT, upper, RIGHT if served or not unserved else x2, upper)
        big = upper - lower > 10
        base = lower + (3.0 if big else 1.9)
        ink(c, cat_center, base, cat, 9.7 if big else 6.2, BOLD, "center")
        if circle:
            ink(
                c,
                (x1 + x2) / 2,
                base,
                knots,
                9.0 if big else 6.0,
                REGULAR,
                "center",
            )
        if served:
            centered_spans(c, (x2 + RIGHT) / 2, base - 0.4, readings, RIGHT - x2 - 8)
        else:
            unserved.append((upper, lower))
    if unserved:
        # One NA spans the consecutive categories the procedure does not serve.
        middle = (unserved[0][0] + unserved[-1][1]) / 2
        ink(c, (x2 + RIGHT) / 2, middle - 2.7, "NA", 7.8, REGULAR, "center")


def ground_speeds(p):
    timing = p.get("timed_map")
    if timing and timing.get("time_seconds"):
        return tuple(sorted(int(gs) for gs in timing["time_seconds"]))
    return GROUND_SPEEDS


def descent_rate(ground_speed_kt, angle_deg):
    """Feet per minute on a descent angle, as in the Jeppesen conversion table.

    GS (NM/h) x tan(angle) x 6076.12 ft/NM / 60 min/h, rounded to the nearest
    foot per minute: 70 kt on 3.10 deg gives 384 (legend p. 82).
    """
    return round(ground_speed_kt * math.tan(math.radians(angle_deg)) * FT_PER_NM / 60)


def charted_vda(p):
    """Descent angle charted for the procedure (see descent_notes)."""
    if p.get("straight_in_aligned", not p["circling"]):
        return p.get("vda_deg")
    return None


def threshold_crossing_height(p):
    if p.get("straight_in_aligned", not p["circling"]):
        return p.get("tch_ft")
    return None


def timing_fix_label(p):
    faf = next(f for f in p["fixes"] if f["role"] == "FAF")
    return fix_text(faf, p["facility"]["ident"])


def conversion_rows(p):
    """Rows of the descent/timing conversion table (Jeppesen legend p. 82).

    The ground-speed row heads a VDA row with descent rates and, for a timed
    missed approach point, the FAF-to-MAP distance with times.
    """
    speeds = ground_speeds(p)
    rows = []
    vda = charted_vda(p)
    if vda is not None:
        rows.append((f"VDA {vda:.2f}°", [str(descent_rate(gs, vda)) for gs in speeds]))
    timing = p.get("timed_map")
    if timing:
        distance = timing["distance_nm"]
        stored = {int(k): int(v) for k, v in (timing.get("time_seconds") or {}).items()}
        times = [stored.get(gs, round(3600 * distance / gs)) for gs in speeds]
        rows.append(
            (
                f"{timing_fix_label(p)} to MAP {tenths(distance)}",
                [f"{sec // 60}:{sec % 60:02d}" for sec in times],
            )
        )
    if rows:
        rows.insert(0, ("Gnd speed-Kts", [str(gs) for gs in speeds]))
    return rows


def map_text(p):
    """MAP definition for a procedure without a timed MAP."""
    map_fix = next(f for f in p["fixes"] if f["role"] == "MAP")
    label = fix_text(map_fix, p["facility"]["ident"])
    radial = re.search(r"R-\d{3}", map_fix["description"])
    if p["facility"]["family"] == "NDB":
        if map_fix.get("name"):
            label += f" ({map_fix.get('radio_label', p['facility']['ident'])})"
        label += " station passage"
    elif radial:
        label += " " + radial[0]
    return label


def lighting_text(p, end):
    """Lighting box lines (legend p. 82 item 5). No approach light credit."""
    if p["circling"] or end is None:
        return ["Lighting –", "Refer to", "Airport Chart"]
    lines = [f"Rwy {p['runway']}", "No ALS"]
    if end.get("papi"):
        lines.append("PAPI")
    return lines


def hold_fix_text(p):
    hold = p["missed"]["hold"]
    fix = hold["fix"]
    if re.fullmatch(r"D\d+(?:\.\d+)?", fix):
        return f"{fix} {hold['facility']}"
    return fix


TABLE_LABEL = 80
TABLE_RIGHT = LEFT + 172
LIGHT_RIGHT = TABLE_RIGHT + 48
ROW = 9


def first_missed(p):
    leg = next((leg for leg in p["legs"] if "missed" in leg["kind"]), None)
    s = p["missed"]["text"]
    turn = re.search(r"\b(left|right) turn\b", s, re.IGNORECASE)
    if turn:
        heading = re.search(r"heading (\d{3}°)", s, re.IGNORECASE)
        track = f"{turn[1].upper()} turn "
        return track + (
            f"hdg {heading[1]}" if heading else "direct " + p["missed"]["hold"]["fix"]
        )
    if p["facility"]["family"] == "NDB" and p["missed"]["hold"]["family"] == "VOR":
        radial = re.search(r"\bR-\d{3}\b", s)
        if radial:
            return f"on {p['missed']['hold']['facility']} {radial[0]}"
    return "on " + course(leg["course_deg"] if leg else p["course_deg"])


def descent_notes(p):
    """Profile descent-angle and TCH entries.

    8260.19K ¶8-6-11.o(1): a straight-in aligned course charts its formula
    2-6-1 angle and TCH, also when only circling minimums are published (the
    angle may then exceed the maximum). A course not aligned for straight-in
    charts no descent angle. Older data without the flag stored a circling
    angle for circling procedures.
    """
    notes = []
    if p.get("straight_in_aligned", not p["circling"]):
        if p.get("vda_deg") is not None:
            notes.append(f"Descent angle {p['vda_deg']:.2f}°")
        if p.get("tch_ft") is not None:
            notes.append("TCH " + feet(p["tch_ft"]))
    return notes


def conversion_height(p, rows):
    return max(22, ROW * (len(rows) + (0 if p.get("timed_map") else 1)) + 2)


def climb_icon(c, x, y, climb):
    """Missed approach 'up' icon (legend p. 82 item 6) with its lower left at x, y."""
    if climb:
        rule(c, x, y, x + 4, y, 0.95)
        rule(c, x + 4, y, x + 8.5, y + 7, 0.95)
        arrow(c, x + 9.5, y + 8.5, 1, 1.4, 4)
    else:
        rule(c, x, y + 4, x + 8.5, y + 4, 0.95)
        arrow(c, x + 9.5, y + 4, 1, 0, 4)


def hold_icon(c, x, y, right_turns=True):
    """A small racetrack for the missed approach holding fix icon."""
    c.saveState()
    c.setStrokeGray(0)
    c.setLineWidth(0.8)
    c.roundRect(x, y, 15, 6, 3, stroke=1, fill=0)
    arrow(c, x + 9, y + (6 if right_turns else 0), 1, 0, 3)
    arrow(c, x + 6, y + (0 if right_turns else 6), -1, 0, 3)
    c.restoreState()


def conversion_band(c, p, end, rows, bottom, top):
    """Conversion table, lighting box and missed approach icons (legend p. 82)."""
    rule(c, LEFT, bottom, LEFT, top)
    rule(c, RIGHT, bottom, RIGHT, top)
    rule(c, LEFT, top, RIGHT, top)
    rule(c, TABLE_RIGHT, bottom, TABLE_RIGHT, top)
    rule(c, LIGHT_RIGHT, bottom, LIGHT_RIGHT, top)
    y = top
    if rows:
        cells = len(rows[0][1])
        cell = (TABLE_RIGHT - LEFT - TABLE_LABEL) / cells
        for i, (label, values) in enumerate(rows):
            y -= ROW
            rule(c, LEFT, y, TABLE_RIGHT, y, 0.4)
            size = min(6.8, (TABLE_LABEL - 5) / stringWidth(label, REGULAR, 1))
            ink(c, LEFT + 3, y + 2.4, label, size, BOLD if i else REGULAR)
            for j, value in enumerate(values):
                x = LEFT + TABLE_LABEL + j * cell
                rule(c, x, y, x, y + ROW, 0.4)
                ink(
                    c,
                    x + cell / 2,
                    y + 2.4,
                    value,
                    6.9,
                    BOLD if i else REGULAR,
                    "center",
                )
    if not p.get("timed_map"):
        text = map_text(p)
        width = TABLE_RIGHT - LEFT - 6
        size = min(7.8, width / stringWidth("MAP at " + text, BOLD, 1))
        baseline = (bottom + y) / 2 - size * 0.33
        ink(c, LEFT + 3, baseline, "MAP at ", size, REGULAR)
        ink(
            c,
            LEFT + 3 + stringWidth("MAP at ", REGULAR, size),
            baseline,
            text,
            size,
            BOLD,
        )
    lines = lighting_text(p, end)
    middle = (bottom + top) / 2 + 2.9 * (len(lines) - 1) - 2
    for i, line in enumerate(lines):
        ink(
            c,
            (TABLE_RIGHT + LIGHT_RIGHT) / 2,
            middle - 6 * i,
            line,
            5.6,
            REGULAR,
            "center",
        )
    # Icons for the first missed approach actions and the holding fix.
    hold_x = RIGHT - 46
    rule(c, hold_x, bottom + 3, hold_x, top - 3, 0.4)
    climb = p["missed"]["altitude_ft"] > p["minima"]["mda_ft"]
    command = first_missed(p)
    spans = (
        [("on", REGULAR), (command[3:], BOLD)]
        if command.startswith("on ")
        else [(command, BOLD)]
    )
    spans = [(feet(p["missed"]["altitude_ft"]), BOLD), *spans]
    size = 9.2
    words = " ".join(t for t, _ in spans)
    room = hold_x - LIGHT_RIGHT - 22
    lines_needed = 1 if stringWidth(words, BOLD, size) <= room else 2
    size = min(size, 2 * room / stringWidth(words, BOLD, 1) * 0.95)
    first = (bottom + top) / 2 + (4.5 if lines_needed == 2 else 0) - size * 0.33
    climb_icon(c, LIGHT_RIGHT + 5, (bottom + top) / 2 - 4.5, climb)
    mixed(c, LIGHT_RIGHT + 19, first, spans, room, size, size + 1)
    hold = p["missed"]["hold"]
    hold_icon(
        c, hold_x + 15.5, (bottom + top) / 2 + 1.5, hold["turns"].lower() == "right"
    )
    label = hold_fix_text(p)
    ink(
        c,
        (hold_x + RIGHT) / 2,
        (bottom + top) / 2 - 7,
        label,
        min(7.6, 42 / stringWidth(label, BOLD, 1)),
        BOLD,
        "center",
    )
    rule(c, LEFT, bottom, RIGHT, bottom)


def draw_approach(c, a, g, p, page, terrain, msa, edition=None):
    from bleakrock_charts.terminal.plates.approach_plan import draw_plan

    c.saveState()
    header(c, a, p["index"], p["title"], edition)
    plan_top = brief(c, a, g, p, msa)
    end = landing_end(g, p)
    rows = conversion_rows(p)
    profile_bottom = MINIMA_TOP + conversion_height(p, rows)
    plan_bottom = profile_bottom + 95
    draw_plan(
        c, (LEFT, plan_bottom, WIDTH, plan_top - plan_bottom), p, a, g, terrain, msa
    )
    profile(c, p, profile_bottom, plan_bottom, g.get("ends", ()))
    conversion_band(c, p, end, rows, MINIMA_TOP, profile_bottom)
    minimums(c, p, end)
    footer(c, page, edition)
    c.restoreState()
