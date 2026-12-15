"""Assemble the Bleakrock terminal book, linked airport index and procedure catalog."""

from reportlab.lib.utils import simpleSplit
from reportlab.pdfgen.canvas import Canvas

from bleakrock_charts.branding import credit_document
from bleakrock_charts.edition import ChartEdition
from bleakrock_charts.terminal.msa import (
    REFERENCE_BUFFER_NM,
    REFERENCE_RADIUS_NM,
    evaluate_msa,
)
from bleakrock_charts.terminal.plates.airport_page import (
    CONTINUATION,
    airport_pages,
    draw_airport_page,
)
from bleakrock_charts.terminal.plates.approach_page import draw_approach
from bleakrock_charts.terminal.plates.map import Plan, xy
from bleakrock_charts.terminal.plates.odp_page import draw_departure, msa_reference
from bleakrock_charts.terminal.plates.type import (
    BOLD,
    REGULAR,
    H,
    L,
    R,
    W,
    footer,
    vis_text,
)

WIDTH = R - L


def text(c, x, y, s, size=8, font=REGULAR, align="left"):
    c.setFillGray(0)
    c.setFont(font, size)
    {"left": c.drawString, "center": c.drawCentredString, "right": c.drawRightString}[
        align
    ](x, y, str(s))


def rule(c, y):
    c.setStrokeGray(0)
    c.setLineWidth(0.6)
    c.line(L, y, R, y)


def wrap(c, s, x, y, w, size=8, font=REGULAR, leading=None):
    leading = leading or size + 1.7
    for line in simpleSplit(
        s.replace("; hold", ". Hold").replace(";", ","), font, size, w
    ):
        text(c, x, y, line, size, font)
        y -= leading
    return y


def ht(v):
    return f"{round(v):,}"


def selected(a, field):
    if any(r["surface"] == "Paved" for r in field["runways"]):
        return "Paved runway"
    services = [
        f["kind"]
        for f in field["facilities"]
        if f["enabled_stock"] and f["kind"] not in ("Runway", "Obstacles")
    ]
    if services:
        return "Stock " + ", ".join(services).lower()
    kinds = [s["kind"] for s in field["structures"] if s.get("built_stock")]
    if a["kind"] == "Minor" and "hangar" in kinds:
        return "Regional gravel field with permanent hangar facilities"
    if "hangar" in kinds and "fuel installation" in kinds:
        return "Gravel strip with permanent hangar and fuel infrastructure"
    return None


def name_departures(catalog):
    # Each airport gets a separate book section. Graphic DP names must also be
    # distinct across the island when two departure paths end at the same aid.
    terminations = set()
    codes = set()
    for e in catalog:
        for p in e["deps"]:
            if p["format"] != "graphic":
                p["title"] = (
                    "VISUAL CLIMB OVER AIRPORT"
                    if p["kind"] == "vcoa"
                    else "OBSTACLE DEPARTURE"
                )
                continue
            join = p["join"]
            source = e["a"] if join["ident"] in terminations else join
            name, prefix = source["name"].upper(), source["ident"].upper()
            code = f"{prefix}1.{join['ident']}"
            if code in codes:
                raise ValueError(
                    f"Assign a distinct geographic name for graphic departure {p['id']}"
                )
            terminations.add(join["ident"])
            codes.add(code)
            p.update(title=f"{name} 1 DEPARTURE", computer_code=code)


def assign_chart_series(catalog):
    def size_order(entry):
        airport, runways = entry["a"], entry["g"]["runways"]
        return (
            {"Major": 0, "Minor": 1}.get(airport["kind"], 2),
            -sum(r["surface"] == "Paved" for r in runways),
            -max((r["length_m"] for r in runways), default=0),
            airport["name"],
        )

    charted = sorted((e for e in catalog if e["apps"]), key=size_order)
    for rank, entry in enumerate(charted, 1):
        series = entry["chart_series"] = 10 * rank
        for family, offset in (("VOR", 3), ("NDB", 6)):
            approaches = (p for p in entry["apps"] if p["facility"]["family"] == family)
            for number, procedure in enumerate(approaches, 1):
                procedure["index"] = f"{series + offset}-{number}"
        for i, procedure in enumerate(entry["graphics"]):
            procedure["index"] = f"{series}-3" + (chr(64 + i) if i else "")


def build_book(file, data, ground, terrain, apps, deps):
    sites = sorted(
        (a for a in data["airports"] if a["name"] in ground["airports"]),
        key=lambda a: a["name"],
    )
    catalog = []
    centers = {}
    page_num = 2
    for a in sites:
        n = a["name"]
        g = ground["airports"][n]
        why = selected(a, g)
        aa = [p for p in apps["procedures"] if p["airport"] == n and why]
        surveyed = [
            e["tdz_pavement_max_ft"]
            for e in g["ends"]
            if e.get("tdz_pavement_max_ft") is not None
            and e.get("tdz_pavement_coverage", 0) > 0.9
        ]
        elevations = [
            p["minima"]["mda_ft"] - p["minima"]["hat_ft"] for p in aa if p["circling"]
        ]
        field_ft = max(elevations or [a["elevation_m"] / 0.3048, *surveyed])
        a = {**a, "elevation_m": field_ft * 0.3048}
        dd = [p for p in deps["procedures"] if p["airport"] == n and aa]
        graphic = [p for p in dd if p["format"] == "graphic"]
        entry = {
            "a": a,
            "g": g,
            "why": why,
            "apps": aa,
            "deps": dd,
            "graphics": graphic,
        }
        catalog.append(entry)
    name_departures(catalog)
    assign_chart_series(catalog)
    for e in catalog:
        pages = (
            airport_pages(
                e["a"], e["g"], e["apps"], e["deps"], e["why"], deps["runways"]
            )
            if e["apps"]
            else []
        )
        e.update(rows=pages, page=page_num if e["apps"] else None)
        e["diagram_indices"] = [
            f"{e['chart_series']}-9" + (chr(64 + i) if i else "")
            for i in range(len(pages))
        ]
        page_num += len(pages) + len(e["apps"]) + len(e["graphics"])
    c = Canvas(str(file), pagesize=(W, H), pageCompression=1)
    # Every heading and footer in the book prints this edition.
    edition = c.chart_edition = data.get("edition") or ChartEdition(
        None, None, str(data["build"])
    )
    c.setTitle("Bleakrock • Airport diagrams and terminal procedures")
    credit_document(c, edition)
    c.bookmarkPage("index")
    c.addOutlineEntry("Airport index", "index", 0)
    # Index lettering uses the plate faces and stays 0.25 in inside the trim.
    text(c, L, 570, "BLEAKROCK", 26, BOLD)
    text(c, L, 551, "Airport diagrams & terminal procedures", 14)
    rule(c, 542)
    text(c, L, 528, "AIRPORT INDEX", 8, BOLD)
    text(c, R, 528, "DEADSTICK   •   " + edition.line(), 6.6, REGULAR, "right")
    charted = [e for e in catalog if e["apps"]]
    terrain.chart_airports = [(e["a"], bool(e["apps"])) for e in catalog]
    terrain.rivers = data.get("rivers", [])
    columns = [L, L + 64, L + 92, L + 194, L + 245, R - 54, R - 19]
    for x, heading in zip(
        columns,
        ["AIRPORT", "ID", "APPROACH CHART", "MDA  ft", "VIS  SM", "DEP", "PAGE"],
    ):
        text(c, x, 511, heading, 6, BOLD)
    pitch = min(24, 330 / max(1, sum(len(e["apps"]) for e in charted)))
    y = 494
    for e in charted:
        first_y = y
        for i, proc in enumerate(e["apps"]):
            if i == 0:
                text(c, columns[0], y, e["a"]["name"], 9, BOLD)
                text(c, columns[1], y, e["a"]["ident"], 8)
                text(c, columns[5] + 3, y, len(e["deps"]), 8)
                text(c, R - 2, y, e["page"], 8.5, BOLD, "right")
            text(c, columns[2], y, f"{proc['index']}  {proc['title']}", 7.5)
            text(c, columns[3], y, ht(proc["minima"]["mda_ft"]), 8)
            text(c, columns[4], y, vis_text(proc["minima"]["visibility_sm"]), 8)
            y -= pitch
        c.setStrokeGray(0.82)
        c.setLineWidth(0.35)
        bottom = y + pitch - 5
        c.line(L, bottom, R, bottom)
        c.linkRect(
            "", e["a"]["name"], (L, bottom, R, first_y + 9), relative=0, thickness=0
        )
    if y > 260:
        plan_height = min(228, y - 168)
        rect = (L, 157, WIDTH, plan_height)
        overview = Plan(c, rect, [xy(e["a"]) for e in catalog], terrain)
        # All symbols first, so each label can keep clear of, and nearer
        # to its own than, every airport symbol (Morton and Jones are 7 pt
        # apart at this scale).
        for e in charted:
            overview.symbol(xy(e["a"]), "airport")
        for e in charted:
            spot = overview.page(xy(e["a"]))
            overview.label(
                spot, [e["a"]["name"].upper(), e["a"]["ident"]], size=6.8, owner=spot
            )
        overview.peaks = []
        overview.finish()
    rule(c, 146)
    y = wrap(
        c,
        "Select an airport to open its diagram. Text departures and take-off minima follow the runway data. Graphic departures and approaches follow the diagram.",
        L,
        132,
        WIDTH,
        8.4,
    )
    y = wrap(
        c,
        "Approaches are Category A. A visual climb requires its published ceiling, visibility and visual contact. Grid courses use the simulator compass. Distances are nautical miles unless marked.",
        L,
        y - 7,
        WIDTH,
        8.4,
    )
    wrap(
        c,
        "Relief comes from the game's surveyed terrain. Spot and obstruction elevations are feet MSL. Terrain hatching marks areas without a detailed elevation mesh.",
        L,
        y - 7,
        WIDTH,
        8.4,
    )
    footer(c, 1)
    c.showPage()
    for e in charted:
        a, g, aa, dd = e["a"], e["g"], e["apps"], e["deps"]
        page = e["page"]
        c.bookmarkPage(a["name"])
        c.addOutlineEntry(a["name"] + "  " + a["ident"], a["name"], 0, closed=True)
        for ix, rows in enumerate(e["rows"]):
            idx = e["diagram_indices"][ix]
            key = a["name"] + idx
            c.bookmarkPage(key)
            c.addOutlineEntry(
                idx + (" " + CONTINUATION.capitalize() if ix else " Airport diagram"),
                key,
                1,
            )
            draw_airport_page(c, a, g, idx, page, rows)
            c.showPage()
            page += 1
        for p in e["graphics"] + aa:
            key = a["name"] + p["index"]
            c.bookmarkPage(key)
            c.addOutlineEntry(p["index"] + " " + p["title"], key, 1)
            is_departure = p in e["graphics"]
            if is_departure:
                station, reference = msa_reference(a)
                ident, family = reference.rsplit(" ", 1)
            else:
                facility = p["facility"]
                station, ident, family = (
                    xy(facility),
                    facility["ident"],
                    facility["family"],
                )
            key = (tuple(station), ident, family)
            if key not in centers:
                centers[key] = (
                    evaluate_msa(terrain, station, ident, family),
                    evaluate_msa(
                        terrain,
                        station,
                        ident,
                        family,
                        radius_nm=REFERENCE_RADIUS_NM,
                        buffer_nm=REFERENCE_BUFFER_NM,
                    ),
                )
            p["msa"], p["reference_msa"] = centers[key]
            msa = p["msa"]
            if is_departure:
                visual = next(
                    (
                        option
                        for option in dd
                        if option["kind"] == "vcoa" and p["runway"] in option["runways"]
                    ),
                    None,
                )
                draw_departure(c, a, g, p, page, terrain, msa, vcoa=visual)
            else:
                draw_approach(c, a, g, p, page, terrain, msa)
            c.showPage()
            page += 1
    c.save()
    return catalog
