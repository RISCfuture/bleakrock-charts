"""Airport diagram and briefing sheets, in 396 × 612 PDF points.

The user-supplied Introduction to Jeppesen Navigation Charts, PDF pp. 71–75
and the annotated airport diagram on p. 124, guide the order of these bands.
All numerics and routing text come from the simulator chart generation inputs.
"""

import re
from collections import defaultdict
from dataclasses import dataclass
from fractions import Fraction

from reportlab.lib.utils import simpleSplit
from reportlab.pdfbase.pdfmetrics import stringWidth

from bleakrock_charts.terminal.plates.diagram import draw_ground
from bleakrock_charts.terminal.plates.type import (
    BOLD,
    REGULAR,
    feet,
    footer,
    header,
    ink,
    mhz,
    radio_frequency,
)

L, R, TOP, BOTTOM = 14, 382, 573, 22
WIDTH = R - L
BAND = 13.5


def _vis(value):
    n = Fraction(float(value)).limit_denominator(16)
    whole, rest = divmod(n.numerator, n.denominator)
    return (
        (f"{whole} " if whole else "") + f"{rest}/{n.denominator}"
        if rest
        else str(whole)
    )


def _units(text):
    """Keep units next to each value on printed IFR instructions."""
    text = re.sub(r"([\d,]+) ft\b(?!/)", r"\1′", str(text))
    return text.replace(" ft/NM", "′/NM").replace("°G", "°")


def _wrap(text, font, size, width):
    lines = []
    for paragraph in text.split("\n"):
        lines.extend(simpleSplit(paragraph, font, size, width) or [""])
    return lines


def _band(c, x, top, w, title):
    c.setStrokeGray(0.15)
    c.setLineWidth(0.75)
    c.setFillGray(0.94)
    c.rect(x, top - BAND, w, BAND, stroke=1, fill=1)
    ink(c, x + w / 2, top - 9.3, title, 7.4, BOLD, "center")
    return top - BAND


@dataclass
class Table:
    title: str
    widths: tuple
    headings: tuple
    rows: list
    size: float = 7.3

    def row_geometry(self, values, head=False):
        size = 6.2 if head else self.size
        lines = [
            _wrap(str(v), BOLD if head or i == 0 else REGULAR, size, w - 7)
            for i, (v, w) in enumerate(zip(values, self.widths))
        ]
        lead = size + 1.8
        return lines, (max(map(len, lines)) * lead) + 5

    @property
    def height(self):
        return (
            BAND
            + self.row_geometry(self.headings, True)[1]
            + sum(self.row_geometry(r)[1] for r in self.rows)
        )

    def draw(self, c, x, top):
        y = _band(c, x, top, sum(self.widths), self.title)
        for i, row in enumerate([self.headings, *self.rows]):
            head = i == 0
            lines, h = self.row_geometry(row, head)
            size = 6.2 if head else self.size
            left = x
            for col, w in enumerate(self.widths):
                font = BOLD if head or col == 0 else REGULAR
                c.setLineWidth(0.40)
                c.setStrokeGray(0.22)
                c.rect(left, y - h, w, h)
                # Text stays centered vertically, including wrapped column heads.
                block = lines[col]
                for j, line in enumerate(block):
                    py = (
                        y
                        - h / 2
                        + (len(block) - 1) * (size + 1.8) / 2
                        - size * 0.33
                        - j * (size + 1.8)
                    )
                    if stringWidth(line, font, size) > w - 4:
                        raise ValueError(f"Airport table cell overflows: {line!r}")
                    ink(c, left + w / 2, py, line, size, font, "center")
                left += w
            y -= h
        return y


@dataclass
class TextBlock:
    title: str
    body: str

    def lines(self):
        return _wrap(_units(self.body), REGULAR, 7.7, WIDTH - 13)

    @property
    def height(self):
        return 13.2 + 9.6 * len(self.lines()) + 3

    def draw(self, c, y):
        c.setStrokeGray(0.4)
        c.setLineWidth(0.4)
        c.line(L, y, R, y)
        ink(c, L + 4, y - 9.2, self.title, 7.8, BOLD)
        for line in self.lines():
            y -= 9.6
            ink(c, L + 7, y - 8.4, line, 7.7, REGULAR)
        return y - 16.2


def _runway_table(g):
    rows = []
    for r in sorted(g["runways"], key=lambda r: r["pair"]):
        dimensions = f"{feet(r['length_m'] / 0.3048)} × {feet(r['width_m'] / 0.3048)}"
        for end in sorted(r["ends"], key=lambda e: e["ident"]):
            lighting = []
            if r.get("edge_lights_stock"):
                lighting.append("RL")
            if end.get("approach_light_fixtures"):
                lighting.append("ALS")
            p = end.get("papi") or {}
            glide, crossing = "—", "—"
            if p:
                sides = {b["side"] for b in p["banks"]}
                angle = f"{p['nominal_angle_deg']:g}°"
                # Jeppesen's L and R suffixes identify a one-sided PAPI.
                glide = (
                    f"PAPI (both sides, {angle})"
                    if sides == {"L", "R"}
                    else f"PAPI-{next(iter(sides))} ({angle})"
                )
                tch = p.get("pavement_tch_ft", p.get("nominal_tch_ft"))
                if tch is not None:
                    crossing = feet(tch)
            # Older cached extracts may have no approach-light inventory.
            lights = "   ".join(lighting) or (
                "Unlighted" if "approach_light_fixtures" in end and not p else "—"
            )
            rows.append(
                (end["ident"], r["surface"], dimensions, lights, glide, crossing)
            )
    return Table(
        "ADDITIONAL RUNWAY INFORMATION",
        (30, 48, 80, 86, 92, 32),
        (
            "RWY",
            "Surface",
            "Length × width",
            "Runway / approach lights",
            "Visual glide slope",
            "TCH",
        ),
        rows,
    )


def _odp_rows(rw, p):
    """One table row per ODP takeoff minimums option (8260.46K §2-1-3).

    The standard 200 ft/NM gradient is never charted as a requirement
    (8260.46K §2-1-5.h(3)(a)); such a runway reads "Standard".
    """
    grad = p["gradient_ft_nm"]
    options = p.get("takeoff_options") or [
        {
            "kind": "standard",
            "gradient_ft_nm": grad if grad > 200 else None,
            "until_ft": p["gradient_until_ft"],
        }
    ]
    rows = []
    for o in options:
        climb = (
            f"\n{o['gradient_ft_nm']}′/NM\nto {feet(o['until_ft'])}"
            if o["gradient_ft_nm"]
            else ""
        )
        if o["kind"] == "ceiling":
            vis = _vis(o["visibility_sm"])
            rows.append((f"{rw}  ODP{climb}", feet(o["ceiling_ft"]), vis, vis))
        elif o["kind"] == "der":
            crossing = f"\nCross DER {o['der_crossing_ft']}′\nabove DER elev"
            rows.append((f"{rw}  ODP{crossing}{climb}", "—", "1", "1/2"))
        else:
            label = f"{rw}  ODP" + (climb or "\nStandard")
            rows.append((label, "—", "1", "1/2"))
    return rows


def _minima(g, apps, deps):
    takeoffs = []
    for p in deps:
        rw = "/".join(sorted(p["runways"]))
        if p["kind"] == "vcoa":
            v = p["vcoa"]
            takeoffs.append(
                (
                    rw + "  VCOA",
                    feet(v["ceiling_agl_ft"]),
                    _vis(v["visibility_sm"]),
                    _vis(v["visibility_sm"]),
                )
            )
        else:
            takeoffs.extend(_odp_rows(rw, p))
    covered = {r for p in deps for r in p["runways"]}
    missing = "/".join(
        sorted(e["ident"] for e in g["ends"] if e["ident"] not in covered)
    )
    if missing:
        takeoffs.append((missing, "NA", "NA", "NA"))
    takeoff = Table(
        "TAKE-OFF MINIMUMS",
        (73, 51, 47, 47),
        ("RWY / type", "Ceiling\nft AGL", "1–2 eng\nvis SM", ">2 eng\nvis SM"),
        takeoffs,
    )
    alternates = []
    for p in apps:
        m = p["minima"]
        # 8260.3G ¶3-4-1.d and 8260.19K ¶8-6-12.b(4): no numeric alternate
        # minimums when neither value exceeds 800-2; the entry is "Standard".
        alternates.append(
            (
                p["title"],
                "Standard"
                if m.get("alternate_standard")
                else f"{feet(m['alternate_ceiling_ft'])} – {_vis(m['alternate_visibility_sm'])}",
            )
        )
    alternate = Table(
        "FOR FILING AS ALTERNATE",
        (76, 74),
        ("CAT A\nprocedure", "Ceiling AGL\nVis SM"),
        alternates,
    )
    return takeoff, alternate


def _nearby_notes(deps):
    by_end = defaultdict(list)
    for p in deps:
        for s in p.get("obstacle_notes", []):
            match = re.match(r"Rwy (\S+) (.*)", s, re.IGNORECASE)
            ident, body = (match.group(1), match.group(2)) if match else ("", s)
            if body in by_end[ident]:
                continue
            by_end[ident].append(body)
    for ident, notes in sorted(by_end.items()):
        # 8260.46K §2-1-3.a(3): low, close-in and takeoff minimums obstacle
        # notes stay separate, each in its prescribed wording.
        yield TextBlock(f"RWY {ident}   TAKEOFF OBSTACLE NOTES", "\n".join(notes))


def _takeoff_text(deps):
    """Takeoff minimums in the 8260.46K §2-1-3 wording, per runway."""
    rows = {}
    for p in deps:
        rows.update(p.get("takeoff_minimums") or {})
    if rows:
        yield TextBlock(
            "TAKE-OFF MINIMUMS",
            "\n".join(f"RWY {rw}: {text}" for rw, text in sorted(rows.items())),
        )


def _routing_notes(a, g, apps, deps):
    yield from _takeoff_text(deps)
    for p in deps:
        rw = "/".join(sorted(p["runways"]))
        if p["format"] == "graphic":
            body = (
                f"Fly the departure on chart {p['index']}."
                if p.get("index")
                else "See the graphic departure chart."
            )
        else:
            body = " ".join(p["instructions"]).replace(
                "then proceed direct", "then direct"
            )
            nav = p["join"]
            freq = radio_frequency(nav["frequency"], nav["family"]) + (
                " kHz" if nav["family"] == "NDB" else " MHz"
            )
            body += f"  {nav['ident']} {nav['family']} {freq}."
        yield TextBlock(f"RWY {rw}   {p['title']}", body)
    yield from _nearby_notes(deps)


def airport_pages(a, g, apps, deps, eligible=None, run_status=None):
    """Return measured page descriptors; the same descriptors drive rendering."""
    rw = _runway_table(g)
    takeoff, alt = _minima(g, apps, deps)
    remarks = []
    if apps:
        if g.get("weather_station_stock"):
            remarks.append("Current local QNH required. See airport METAR.")
        if any(p.get("alternate_monitoring") for p in apps):
            remarks.append("Requires facility monitoring and communications.")
        if all(not p.get("minima", {}).get("night", True) for p in apps):
            remarks.insert(0, "Day only.")
    fixed_note = " ".join(remarks)
    footheight = 9 * len(_wrap(fixed_note, REGULAR, 6.9, 142)) + 5 if fixed_note else 0
    comm_height = 23
    available = (
        TOP
        - comm_height
        - BOTTOM
        - rw.height
        - max(takeoff.height, alt.height + footheight)
    )
    minplan = 230 if len(g["runways"]) > 1 else 215
    notes = list(_routing_notes(a, g, apps, deps))
    first = []
    while (
        notes
        and sum(b.height for b in first) + notes[0].height + BAND + minplan + 8
        <= available
    ):
        first.append(notes.pop(0))
    if notes and sum(b.height for b in first + notes) <= TOP - BOTTOM - BAND - 6:
        notes = first + notes
        first = []
    continuation = 10 if notes else 0
    plan_h = (
        available
        - sum(b.height for b in first)
        - (BAND + 5 if first else 1)
        - continuation
    )
    if plan_h < minplan - 1:
        raise ValueError(
            f"Core airport bands leave only {plan_h:.1f} pt at {a['name']}"
        )
    result = [
        {
            "first": True,
            "rw": rw,
            "takeoff": takeoff,
            "alternate": alt,
            "remarks": fixed_note,
            "continuation": bool(notes),
            "plan_h": plan_h,
            "blocks": first,
        }
    ]
    while notes:
        room = TOP - BOTTOM - BAND - 6
        blocks = []
        while notes and notes[0].height <= room:
            item = notes.pop(0)
            blocks.append(item)
            room -= item.height
        if not blocks:
            raise ValueError("Airport briefing paragraph exceeds a page")
        result.append({"first": False, "blocks": blocks})
    return result


def _radio_band(c, a, top):
    """The airport communications band carries the field's usable voice frequency."""
    c.setStrokeGray(0.12)
    c.setLineWidth(0.52)
    c.rect(L, top - 23, WIDTH, 23)
    if a.get("unicom_mhz"):
        ink(c, L + WIDTH / 2, top - 8, "UNICOM", 6.7, REGULAR, "center")
        ink(c, L + WIDTH / 2, top - 19, mhz(a["unicom_mhz"]), 9.4, BOLD, "center")
    else:
        ink(
            c,
            L + WIDTH / 2,
            top - 14,
            "No published communications frequency",
            7.1,
            REGULAR,
            "center",
        )
    return top - 23


def draw_airport_page(c, a, g, index, page, chunk):
    c.saveState()
    first = chunk["first"]
    header(c, a, index, "AIRPORT" if first else "AIRPORT BRIEFING")
    ink(c, L + 70, 583, "Apt Elev " + feet(a["elevation_m"] / 0.3048), 8.1, BOLD)
    if first:
        y = _radio_band(c, a, TOP)
        h = chunk["plan_h"]
        draw_ground(c, (L, y - h, WIDTH, h), a, g)
        c.setStrokeGray(0.16)
        c.setLineWidth(0.75)
        c.rect(L, y - h, WIDTH, h)
        y = chunk["rw"].draw(c, L, y - h)
        left = chunk["takeoff"].draw(c, L, y)
        right = chunk["alternate"].draw(c, L + 218, y)
        if chunk["remarks"]:
            lines = _wrap(chunk["remarks"], REGULAR, 6.9, 142)
            height = 9 * len(lines) + 5
            c.setStrokeGray(0.3)
            c.setLineWidth(0.4)
            c.rect(L + 218, right - height, 150, height)
            for line in lines:
                ink(c, L + 222, right - 8, line, 6.9, REGULAR)
                right -= 9
            right -= 5
        y = min(left, right)
        if chunk["continuation"]:
            ink(
                c,
                R - 2,
                y - 8,
                f"DEPARTURE ROUTING AND OBSTACLE NOTES ON {index}A",
                6.4,
                BOLD,
                "right",
            )
            y -= 10
    else:
        y = TOP
    if chunk["blocks"]:
        y = _band(c, L, y, WIDTH, "OBSTACLE DEPARTURE PROCEDURES & TAKE-OFF NOTES")
        for block in chunk["blocks"]:
            y = block.draw(c, y)
    if y < BOTTOM - 1:
        raise ValueError(f"Airport briefing overflows at {a['name']}, {index}: {y:.1f}")
    footer(c, page)
    c.restoreState()
