"""To-scale conventional graphic obstacle departures for the Bleakrock terminal book."""

import math
import re

import numpy as np
from reportlab.lib.colors import HexColor, white
from reportlab.lib.utils import simpleSplit
from reportlab.pdfbase.pdfmetrics import stringWidth
from shapely.geometry import LineString, Point, box

from bleakrock_charts.terminal.msa import evaluate_msa
from bleakrock_charts.terminal.plates.map import (
    NM,
    Plan,
    degree,
    direction,
    holding_points,
    xy,
)
from bleakrock_charts.terminal.plates.msa_symbols import draw_plan_msa
from bleakrock_charts.terminal.plates.plan_symbols import (
    close_plan,
    contour_key,
    fix_symbol,
    mark,
    plan_grid,
    station,
    station_plate,
)
from bleakrock_charts.terminal.plates.plan_symbols import (
    label as fix_label,
)
from bleakrock_charts.terminal.plates.type import (
    BOLD,
    ITALIC,
    REGULAR,
    L,
    R,
    W,
    feet,
    footer,
    header,
    ink,
    mhz,
)

ALTITUDE = "#274e90"
SPEED = "#a22266"
BLACK = "#151515"
GREY = "#646967"


def _whitebox(c, x, y, w, h):
    c.setFillColor(white)
    c.setStrokeColor(HexColor(BLACK))
    c.setLineWidth(0.55)
    c.rect(x, y, w, h, fill=1, stroke=1)


def _min_alt(c, x, y, n, size):
    label = feet(n)
    ink(c, x, y, label, size, BOLD, "center", ALTITUDE)
    half = stringWidth(label, BOLD, size) / 2
    c.setStrokeColor(HexColor(ALTITUDE))
    c.setLineWidth(0.8)
    c.line(x - half, y - 1, x + half, y - 1)


def _place(plan, anchor, size, offsets, track):
    x, y = anchor
    w, h = size
    left_edge, b, pw, ph = plan.rect
    options = []
    for rank, (dx, dy) in enumerate(offsets):
        xx = float(np.clip(x + dx, left_edge + 3, left_edge + pw - w - 3))
        yy = float(np.clip(y + dy, b + 3, b + ph - h - 3))
        bb = box(xx - 1, yy - 1, xx + w + 1, yy + h + 1)
        cost = (
            sum(bb.intersection(old).area for old in plan.used)
            + 4 * track.intersection(bb).length
        )
        options.append((cost, rank, xx, yy, bb))
    _, _, xx, yy, bb = min(options, key=lambda v: v[:2])
    plan.used.append(bb)
    return xx, yy


def _leader(c, anchor, x, y, w, h):
    c.setStrokeColor(HexColor(BLACK))
    c.setLineWidth(0.55)
    c.line(
        *anchor,
        float(np.clip(anchor[0], x, x + w)),
        float(np.clip(anchor[1], y, y + h)),
    )


def _screen(plan, a, g, runway):
    c = plan.c
    center = np.array(plan.page(xy(a)))
    strips = []
    for rw in g["runways"]:
        e = rw["ends"][0]
        p = np.array(plan.page(xy(e)))
        q = np.array(plan.page((e["der_x"], e["der_z"])))
        strips.append((p, q, any(r["ident"] == runway for r in rw["ends"])))
    radius = max(
        9.5, max(np.linalg.norm(t - center) for p, q, _ in strips for t in (p, q)) + 1.6
    )
    c.setFillGray(0.74)
    c.circle(*center, radius, fill=1, stroke=0)
    c.setLineCap(0)
    for p, q, active in strips:
        c.setStrokeGray(0.12)
        c.setLineWidth(2.35 if active else 1.85)
        c.line(*p, *q)
        c.setStrokeGray(1)
        c.setLineWidth(0.9 if active else 0.65)
        c.line(*p, *q)
    plan.used.append(box(*(center - radius), *(center + radius)))
    return center


def _station(plan, j, track):
    c = plan.c
    center = np.array(plan.page(xy(j)))
    station(c, center, j["family"] == "VOR", geographic=True)
    plan.used.extend([Point(center).buffer(8.5), track.buffer(0.7)])
    station_plate(plan, center, j)
    # A crossing restriction is tied to the station position, outside its tuning box.
    w = stringWidth(feet(j["altitude_ft"]), BOLD, 9) + 3
    x, y = _place(
        plan, center, (w, 12), [(10, -14), (-w - 10, -14), (12, 5), (-w - 12, 5)], track
    )
    _min_alt(c, x + w / 2, y + 2, j["altitude_ft"], 9)


def _turn(plan, p, track):
    # The altitude terminates the runway-course leg. No geographic fix is implied.
    c = plan.c
    at = np.asarray(plan.page(xy(p["waypoints"][1])))
    value = feet(p["initial_turn_altitude_ft"])
    word_width = stringWidth("At ", REGULAR, 7.4)
    box_width = word_width + stringWidth(value, BOLD, 9) + 8
    w = max(box_width, stringWidth(f"MAX {p['speed_limit_kt']} KT", BOLD, 8)) + 2
    x, y = _place(
        plan, at, (w, 24), [(8, -26), (-w - 8, 2), (9, 5), (-w - 8, -26)], track
    )
    left = x + (w - box_width) / 2
    leader_from_below = at[1] < y + 12
    bottom = y if leader_from_below else y + 11
    c.setStrokeGray(0.15)
    c.setFillGray(1)
    c.setLineWidth(0.55)
    c.roundRect(left, bottom, box_width, 13, 2.2, fill=1)
    # Jeppesen's conventional heading-to-altitude callout has a pointed leader
    # from the white box to the start of the curved turn (Beirut 10-3C).
    cx, cy = left + box_width / 2, bottom + 6.5
    if abs(at[0] - cx) / box_width > abs(at[1] - cy) / 13:
        edge = left if at[0] < cx else left + box_width
        one, two = (edge, cy - 1.7), (edge, cy + 1.7)
    else:
        edge = bottom if at[1] < cy else bottom + 13
        one, two = (cx - 2, edge), (cx + 2, edge)
    pin = c.beginPath()
    pin.moveTo(*one)
    pin.lineTo(*at)
    pin.lineTo(*two)
    c.drawPath(pin, fill=1, stroke=0)
    c.drawPath(pin, fill=0, stroke=1)
    ink(c, left + 4, bottom + 3.2, "At ", 7.4, REGULAR)
    ink(c, left + 4 + word_width, bottom + 3.1, value, 9, BOLD, color=ALTITUDE)
    if p.get("speed_limit_kt") and not any("dme_nm" in v for v in p["waypoints"]):
        mark(
            c,
            x + w / 2,
            y + (16 if leader_from_below else 1),
            f"MAX {p['speed_limit_kt']} KT",
            8,
            BOLD,
            "center",
            SPEED,
        )


def _onward(plan, join):
    c = plan.c
    a = np.array(plan.page(xy(join)))
    u = direction(join["course_deg"])
    left_edge, b, w, h = plan.rect
    hits = [
        (edge - coordinate) / component
        for edge, coordinate, component in (
            (left_edge + 1, a[0], u[0]),
            (left_edge + w - 1, a[0], u[0]),
            (b + 1, a[1], u[1]),
            (b + h - 1, a[1], u[1]),
        )
        if abs(component) > 1e-8 and (edge - coordinate) / component > 0
    ]
    length = min(hits)
    c.setStrokeColor(HexColor(GREY))
    c.setLineWidth(0.65)
    c.line(*a, *(a + u * length))
    angle = (math.degrees(math.atan2(u[1], u[0])) + 90) % 180 - 90
    left = np.array([-math.sin(math.radians(angle)), math.cos(math.radians(angle))])
    for dist, off, label, size, tag in (
        (0.53 * length, 0, join["airway"], 7.8, True),
        (0.31 * length, 2.5, degree(join["course_deg"]), 6.9, False),
        (length - 19, 3.8, "to " + join["toward"], 7, False),
    ):
        at = a + dist * u + off * left
        c.saveState()
        c.translate(*at)
        c.rotate(angle)
        if tag:
            width = stringWidth(label, BOLD, size) + 5
            c.setFillColor(HexColor(GREY))
            c.rect(-width / 2, -4.2, width, 8.8, fill=1, stroke=0)
            ink(c, 0, -2.5, label, size, BOLD, "center", "#ffffff")
        else:
            ink(
                c,
                0,
                0,
                label,
                size,
                ITALIC if label.startswith("to") else REGULAR,
                "center",
                GREY,
            )
        c.restoreState()
        plan.used.append(box(at[0] - 6, at[1] - 7, at[0] + 6, at[1] + 7))


def msa_reference(a):
    for kind in ("vor", "ndb"):
        if a.get(kind + "_x") is not None and a.get(kind + "_z") is not None:
            return (a[kind + "_x"], a[kind + "_z"]), a["ident"] + " " + kind.upper()
    return xy(a), a["ident"] + " ARP"


def _msa(plan, a, track, value):
    origin, label = msa_reference(a)
    draw_plan_msa(plan, origin, label, value, track)


def _obstacles(plan, p, track):
    # Order 8260.46K §2-1-1.l(3): chart takeoff obstacle notes for graphic ODPs,
    # low, close-in and takeoff minimums obstacles as separate notes.
    notes = p.get("obstacle_notes", [])
    if not notes:
        return
    c = plan.c
    left_edge, b, _, _ = plan.rect
    width = 150
    lines = []
    for note in notes:
        lines += simpleSplit(note, REGULAR, 6.1, width - 7)
    height = 13 + 7 * len(lines)
    x, y = _place(
        plan,
        (left_edge + 2, b + 17),
        (width, height),
        [(0, 0), (0, 46), (10, 0), (32, 0)],
        track,
    )
    _whitebox(c, x, y, width, height)
    ink(c, x + 4, y + height - 8, "TAKEOFF OBSTACLE NOTES", 6.7, BOLD)
    for i, line in enumerate(lines):
        ink(c, x + 4, y + height - 16 - i * 7, line, 6.1)


def _map(c, a, g, p, terrain, rect, msa):
    points = [np.array(xy(w)) for w in p["waypoints"]]
    j = p["join"]
    ray = points[-1] + direction(j["course_deg"]) * 6.4 * NM
    hold = p.get("hold")
    racetrack = holding_points(j, hold) if hold else []
    plan = Plan(c, rect, [xy(a), *points, *racetrack, ray], terrain)
    plan_grid(plan)
    track = LineString([plan.page(q) for q in [*points, ray]])
    _msa(plan, a, track, msa)
    _onward(plan, j)
    center = _screen(plan, a, g, p["runway"])
    c.setStrokeColor(HexColor(BLACK))
    c.setFillColor(HexColor(BLACK))
    plan.line(points, 1.65, arrow=True)
    if hold:
        plan.line(racetrack, 1.25, arrow=True)
    for fix in p["waypoints"]:
        if "dme_nm" not in fix:
            continue
        at = np.array(plan.page(xy(fix)))
        fix_symbol(c, at)
        fix_label(
            plan,
            at,
            [
                (f"D{fix['dme_nm']:g} {fix['facility']}", BOLD, 8),
                (f"R-{fix['radial_deg']:03d}", REGULAR, 6.5),
                (f"MAX {p['speed_limit_kt']} KT", REGULAR, 7),
            ],
        )
    _station(
        plan,
        {**j, "altitude_ft": p["waypoints"][-1].get("altitude_ft", j["altitude_ft"])},
        track,
    )
    _turn(plan, p, track)
    label = a["name"].upper() + "  RWY " + p["runway"]
    lw = stringWidth(label, BOLD, 7.8)
    x, y = _place(
        plan,
        center,
        (lw + 3, 11),
        [(9, 7), (-lw - 11, 6), (8, -17), (-lw - 9, -17)],
        track,
    )
    ink(c, x + 1, y + 1, label, 7.8, BOLD)
    launch = degree(p["course_deg"])
    sz = stringWidth(launch, BOLD, 7.7)
    at = (np.array(plan.page(points[0])) + plan.page(points[1])) / 2
    x, y = _place(
        plan, at, (sz + 3, 10), [(7, -5), (-sz - 7, 1), (3, -14), (-sz - 6, -13)], track
    )
    ink(c, x + 1, y + 1, launch, 7.7, BOLD)
    a0 = np.array(plan.page(points[-2]))
    delta = np.array(plan.page(points[-1])) - a0
    u = delta / np.linalg.norm(delta)
    angle = (math.degrees(math.atan2(u[1], u[0])) + 90) % 180 - 90
    offset = (
        np.array([-math.sin(math.radians(angle)), math.cos(math.radians(angle))]) * 4.2
    )
    c.saveState()
    c.translate(*(a0 + 0.55 * delta + offset))
    c.rotate(angle)
    ink(c, 0, 0, "Direct " + j["ident"], 8.2, BOLD, "center")
    c.restoreState()
    loc = p["design"].get("controlling_cell")
    if loc and p["design"]["terrain_gradient_ft_nm"] > 200:
        x0, y0 = plan.page(xy(loc))
        c.setFillColor(HexColor(GREY))
        c.circle(x0, y0, 1, fill=1, stroke=0)
        x, y = _place(plan, (x0, y0), (22, 9), [(3, 2), (3, -10), (-24, 2)], track)
        ink(c, x, y + 1, feet(loc["top_ft"]), 6.8, ITALIC, color=GREY)
    _obstacles(plan, p, track)
    contour_key(plan)
    close_plan(plan)


def _brief(c, a, p):
    # SKOWL 2 places communications, airport elevation and navigation requirements
    # in one ruled row. The tuned frequency belongs to the station on the plan.
    x = L
    comm = a.get("unicom_mhz")
    columns = ([("UNICOM", mhz(comm), 83)] if comm else []) + [
        ("Apt Elev", feet(a["elevation_m"] / 0.3048), 56)
    ]
    for label, value, w in columns:
        c.setStrokeGray(0.12)
        c.setLineWidth(0.6)
        c.rect(x, 551, w, 26)
        ink(c, x + w / 2, 567, label, 7, REGULAR, "center")
        ink(c, x + w / 2, 555.4, value, 9.9, BOLD, "center")
        x += w
    c.rect(x, 551, R - x, 26)
    ink(c, x + 6, 566, "Trans alt: 18000′", 7.8)
    equipment = {"VOR": "VOR", "NDB": "ADF"}[p["join"]["family"]]
    if p["design"].get("origin_facility"):
        equipment = "VOR/DME" + (" and ADF" if equipment == "ADF" else "")
    ink(c, x + 6, 555.5, equipment + " required.", 7.8)


def minimums_text(p, vcoa=None):
    """Takeoff minimums in the 8260.46K §2-1-3 form, VCOA option included."""
    stored = p.get("takeoff_minimums", {}).get(p["runway"])
    if stored:
        return f"RWY {p['runway']}: {stored}"
    grad = p["gradient_ft_nm"]
    phrase = "STANDARD"
    if grad > 200:
        phrase += f" WITH MINIMUM CLIMB OF {grad} FT/NM TO {p['gradient_until_ft']}"
    if vcoa:
        v = vcoa["vcoa"]
        phrase += f", OR {v['ceiling_agl_ft']}-{v['visibility_sm']} FOR VCOA"
    return f"RWY {p['runway']}: {phrase}."


def minimums_lines(p, vcoa=None):
    return simpleSplit(minimums_text(p, vcoa), REGULAR, 7.6, R - L)


def _gradient(c, p, y, vcoa):
    grad = p["gradient_ft_nm"]
    ink(c, L, y, "TAKE-OFF MINIMUMS", 7.7, BOLD)
    lines = minimums_lines(p, vcoa)
    for i, line in enumerate(lines):
        ink(c, L, y - 10 - 9.5 * i, line, 7.6)
    y -= 9.5 * (len(lines) - 1)
    top = y - 14
    if grad <= 200:
        return top
    speeds = (75, 100, 150, 200, 250, 300)
    xs = [L, *np.linspace(L + 93, R, len(speeds) + 1)]
    c.setStrokeGray(0.12)
    c.setLineWidth(0.5)
    for yy in (top, top - 12, top - 24):
        c.line(L, yy, R, yy)
    for x in xs:
        c.line(x, top, x, top - 24)
    ink(c, L + 4, top - 9, "Gnd speed-KT", 7.6)
    ink(c, L + 4, top - 21, f"{grad} FT/NM", 7.6)
    for x1, x2, k in zip(xs[1:-1], xs[2:], speeds):
        ink(c, (x1 + x2) / 2, top - 9, k, 7.8, REGULAR, "center")
        ink(
            c,
            (x1 + x2) / 2,
            top - 21,
            math.floor(k * grad / 60 + 0.5),
            7.8,
            REGULAR,
            "center",
        )
    return top - 24


def route_lines(p, vcoa=None):
    # The computed route is authoritative, including any DME turn or climb in hold.
    # The separate performance panel already gives the gradient and its upper limit.
    # 8260.46K §2-1-3.e(3)(b): VCOA instructions belong in the route description.
    narrative = f"TAKEOFF RWY {p['runway']}: " + " ".join(p["instructions"])
    if vcoa and p["runway"] in vcoa.get("runways", [p["runway"]]):
        narrative += "  " + " ".join(vcoa["instructions"])
    narrative = re.sub(
        r"Maintain at least [0-9,]+ ft/NM to [0-9,]+ ft MSL\.\s*", "", narrative
    )
    narrative = re.sub(
        r"([\d,]+) ft MSL", lambda m: feet(int(m[1].replace(",", ""))), narrative
    )
    narrative = (
        narrative.replace("°G", "°")
        .replace("right and proceed", "RIGHT")
        .replace("left and proceed", "LEFT")
    )
    return simpleSplit(narrative, REGULAR, 8.2, R - L - 10)


def _route(c, lines, y):
    h = 15 + 10 * len(lines)
    c.setStrokeGray(0.08)
    c.setLineWidth(0.7)
    c.rect(L, y - h, R - L, h)
    c.line(L, y - 12, R, y - 12)
    ink(c, W / 2, y - 9, "INITIAL CLIMB", 8.4, BOLD, "center")
    for i, s in enumerate(lines):
        ink(c, L + 5, y - 22 - 10 * i, s, 8.2, REGULAR)


def draw_departure(c, a, g, p, page, terrain, msa=None, vcoa=None):
    """Render one accepted runway procedure and its geographic MSA."""
    c.saveState()
    header(c, a, p["index"], "")
    c.setFillColor(HexColor(BLACK))
    c.rect(R - 20, 579, 20, 10, fill=1, stroke=0)
    ink(c, R - 10, 581.3, "DP", 7.5, BOLD, "center", "#ffffff")
    _brief(c, a, p)
    c.setFillColor(HexColor(BLACK))
    c.rect(W / 2 - 25, 538, 50, 10, fill=1, stroke=0)
    ink(c, W / 2, 540, "OBSTACLE", 7.8, BOLD, "center", "#ffffff")
    # The supplied SKOWL plate uses a condensed display line for the DP name.
    c.saveState()
    c.translate(W / 2, 524)
    c.scale(0.83, 1)
    ink(c, 0, 0, p["title"], 13.2, BOLD, "center")
    c.restoreState()
    if p.get("computer_code"):
        ink(c, W / 2, 512, "(" + p["computer_code"] + ")", 8.75, BOLD, "center")
    ink(c, W / 2, 501, "(RWY " + p["runway"] + ")", 9.5, BOLD, "center")
    c.setStrokeGray(0.12)
    c.setLineWidth(0.65)
    c.line(L, 551, L, 497)
    c.line(R, 551, R, 497)
    if msa is None and "msa" not in p:
        origin, reference = msa_reference(a)
        ident, family = reference.rsplit(" ", 1)
        msa = evaluate_msa(terrain, origin, ident, family)
    lines = route_lines(p, vcoa)
    base = (
        68
        + len(lines) * 10
        + (24 if p["gradient_ft_nm"] > 200 else 0)
        + 9.5 * (len(minimums_lines(p, vcoa)) - 1)
    )
    _map(c, a, g, p, terrain, (L, base, R - L, 497 - base), msa)
    y = _gradient(c, p, base - 11, vcoa)
    _route(c, lines, y - 6)
    footer(c, page)
    c.restoreState()
