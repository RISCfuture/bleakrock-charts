"""Printed marginal panels, legends, coordinate keys and facility indexes."""

from reportlab.pdfbase.pdfmetrics import stringWidth

from bleakrock_charts.cartography.drawing import (
    BLUE,
    BROWN,
    GRAY,
    INK,
    MAGENTA,
    WHITE,
    airport_symbol,
    fill,
    landmark_symbol,
    line,
    ndb_symbol,
    stroke,
    text,
    vor_symbol,
)
from bleakrock_charts.cartography.ifr_symbols import (
    BLACK,
    LF_BAND,
    LF_WIDTH,
    VICTOR_WIDTH,
    makeup_arrow,
)
from bleakrock_charts.cartography.sectional_airways import legend_sample
from bleakrock_charts.cartography.terrain import TINTS
from bleakrock_charts.enroute.network import FT, NM
from bleakrock_charts.frequencies import mhz


def margin(c, mp, data, kind, fiction, features, scale, high_spot=None):
    from bleakrock_charts.cartography.aviation_symbols import (
        draw_vfr_airport,
        draw_vfr_field_and_radios,
    )
    from bleakrock_charts.cartography.sheets import locator, longest_runway

    vfr = kind == "vfr"
    theme = BLUE if vfr else "#254763"
    L, R = 16, mp.left - 18
    y = mp.top + 14

    def caption(s):
        nonlocal y
        y -= 12
        line(c, L, y + 9, R, y + 9, theme, 1)
        text(c, L, y - 4, s.upper(), 9.6, theme, "Helvetica-Bold")
        y -= 16

    def para(s, size=8.25, ink=INK):
        nonlocal y
        words = s.split()
        row = ""
        for w in words:
            cand = (row + " " + w).strip()
            if row and stringWidth(cand, "Helvetica", size) > R - L - 3:
                text(c, L, y, row, size, ink)
                y -= size + 2.1
                row = w
            else:
                row = cand
        if row:
            text(c, L, y, row, size, ink)
            y -= size + 3.5

    def sym(name, draw):
        nonlocal y
        draw(L + 14, y + 2)
        text(c, L + 33, y - 1, name, 8.6)
        y -= 17

    fill(c, theme)
    c.rect(L, y - 3, R - L, 4, fill=1, stroke=0)
    y -= 20
    text(c, L, y, "DEADSTICK   /   BUSH PILOT SIMULATOR", 8.8, theme, "Helvetica-Bold")
    y -= 41
    text(c, L - 1, y, "BLEAKROCK", 38, INK, "Helvetica-Bold")
    y -= 20
    text(
        c,
        L,
        y,
        "Sectional Aeronautical Chart" if vfr else "Low Altitude Enroute Chart",
        17,
        theme,
        "Helvetica",
    )
    y -= 16
    caption("Scale and orientation")
    y -= 7
    text(c, L, y, "1 : {:,}".format(scale), 18, INK, "Helvetica-Bold")
    text(c, R, y + 3, "AT FULL PRINT SIZE", 7, GRAY, align="right")
    y -= 26
    unit = NM * mp.scale
    for i in range(10):
        fill(c, INK if i % 2 == 0 else WHITE)
        stroke(c, INK, 0.55)
        c.rect(L + i * unit, y, unit, 3.2, fill=1, stroke=1)
    for i in (0, 2, 4, 6, 8, 10):
        text(c, L + i * unit, y + 6, str(i), 7, INK, align="center" if i else "left")
    text(c, L + 10 * unit + 6, y, "NM", 7.5, INK, "Helvetica-Bold")
    y -= 16
    para("Grid north • Edge ticks 1 NM • Elevations in feet MSL")
    caption("Aeronautical symbols" if vfr else "Radio facilities")
    if vfr:
        by_name = {s["name"]: s for s in data["airports"]}
        for name, description in (
            ("Morton", "Hard-surface runway with fuel"),
            ("Boyce", "Soft field with fuel"),
            ("Jones", "Soft field"),
        ):
            if name in by_name:
                sym(description, lambda x, y: draw_vfr_airport(c, x, y, by_name[name]))
        if "Morton" in by_name:
            sym(
                "Airport with co-located VOR and NDB",
                lambda x, y: draw_vfr_field_and_radios(
                    c, x, y, by_name["Morton"], mp.scale
                ),
            )
    else:
        sample = {"kind": "Major", "runways": [{"heading": 42, "surface": "Paved"}]}
        if any(a.get("published_approach") for a in data["airports"]):
            sym(
                "Airfield with a published approach",
                lambda x, y: airport_symbol(
                    c, x, y, {**sample, "published_approach": True}, kind
                ),
            )
        sym(
            "Airfield without a published approach",
            lambda x, y: airport_symbol(c, x, y, sample, kind),
        )
    has_dme = any(s.get("dme_available") for s in data["airports"])
    sym(
        ("VOR/DME" if has_dme else "VOR") + "   •   MHz",
        lambda x, y: vor_symbol(c, x, y, BLUE if vfr else INK, dme=has_dme),
    )
    sym(
        "Nondirectional beacon   •   kHz",
        lambda x, y: ndb_symbol(c, x, y, MAGENTA if vfr else BROWN),
    )
    if fiction and vfr:
        sym("Victor airway  •  VOR to VOR", lambda x, y: legend_sample(c, x, y))
    if vfr:

        def tower(x, y):
            line(c, x - 2.8, y - 2, x, y + 3, "#44586b", 0.7)
            line(c, x, y + 3, x + 2.8, y - 2, "#44586b", 0.7)

        sym("Mast above 200 ft AGL  •  top MSL (AGL)", tower)
        sym("Lighthouse", lambda x, y: landmark_symbol(c, x, y, "Lighthouse"))
        sym("Fire lookout tower", lambda x, y: landmark_symbol(c, x, y, "Fire tower"))
        para(
            "Airport labels show elevation, lights, runway length (hundreds of feet) and UNICOM. *L marks lights operating at night or in fog."
        )
    else:
        para(
            "Airport labels show elevation and runway length (hundreds of feet). Underlined station frequencies carry identification only."
        )
    if vfr:
        caption("Elevation tints  /  feet MSL")
        w = (R - L) / len(TINTS)
        for i, (level, color) in enumerate(TINTS):
            fill(c, color)
            c.rect(L + i * w, y - 2, w, 11, stroke=0, fill=1)
            text(c, L + i * w + 1, y - 13, f"{level:,}", 6.8, INK)
        y -= 30
        para("Contour interval 500 ft where surveyed.")
        if high_spot:
            height = high_spot["elevation_ft"]
            x, z = high_spot["x"] / NM, high_spot["z"] / NM
            text(c, L, y, "HIGHEST MEASURED TERRAIN", 8, INK, "Helvetica-Bold")
            text(
                c,
                R,
                y,
                f"{height:,} FT MSL",
                8.5,
                INK,
                "Helvetica-BoldOblique",
                "right",
            )
            y -= 12
            para(
                f"Grid {abs(x):.2f} NM {'E' if x >= 0 else 'W'}, {abs(z):.2f} NM {'N' if z >= 0 else 'S'}.",
                8.1,
            )
    if fiction and vfr:
        caption("Class E airspace")
        c.saveState()
        c.setDash(4, 2.4)
        line(c, L + 4, y + 2, L + 27, y + 2, "#ac316e", 1.25)
        c.restoreState()
        text(c, L + 33, y, "Class E from the surface", 8.6)
        y -= 16
        for color, title in (
            ("#b2568c", "Class E from 700 ft AGL"),
            ("#578ab0", "Class E from 1,200 ft AGL"),
        ):
            for i in range(9):
                c.saveState()
                fill(c, color)
                c.setFillAlpha(0.65 * (1 - i / 9))
                c.rect(L + 4, y - 2 + i * 0.9, 23, 0.95, fill=1, stroke=0)
                c.restoreState()
            text(c, L + 33, y, title, 8.6)
            y -= 16
        para("Feathering points toward the lower floor.")
    if fiction and not vfr:
        caption("Airways and fixes")
        sym(
            "Victor airway  •  outbound VOR radial",
            lambda x, y: line(c, x - 11, y, x + 11, y, BLACK, VICTOR_WIDTH),
        )
        sym(
            "Colored airway  •  bearing toward NDB",
            lambda x, y: line(c, x - 11, y, x + 11, y, LF_BAND, LF_WIDTH),
        )
        sym(
            "First DME fix from station",
            lambda x, y: makeup_arrow(c, x + 5, y, 1, 0, {"dme": True}, False),
        )
        sym(
            "Subsequent fix  •  DME from station",
            lambda x, y: makeup_arrow(
                c, x + 10, y + 4, 1, 0, {"dme": True, "nm": 39}, True
            ),
        )
        para(
            "MEA and *MOCA appear above the route ID in feet MSL. Boxed NM span stations. Plain NM span fixes."
        )
        para(
            "Opposing bars mark an altitude change. An X flag marks a crossing or turning minimum. Restricted transfers are listed in the airway register."
        )
    facilities = sorted(
        (a for a in data["airports"] if a["kind"] != "Isolated"),
        key=lambda a: a["name"],
    )
    caption("Airfield index" if vfr else "Station index")
    headings = (
        ["AIRFIELD", "ELEV FT", "RWY FT", "GRID"]
        if vfr
        else ["STATION", "ID", "VHF MHz", "NDB", "GRID"]
    )
    xs = [L, L + 144, L + 207, R] if vfr else [L, L + 102, L + 164, L + 207, R]
    for i, (x, s) in enumerate(zip(xs, headings)):
        text(c, x, y, s, 7, theme, "Helvetica-Bold", "left" if i == 0 else "right")
    y -= 5
    line(c, L, y, R, y, "#98a5a6", 0.55)
    row_step = 11.7 if vfr else 10.2
    for j, a in enumerate(facilities):
        y -= row_step
        rw = longest_runway(a)
        cols = (
            [
                a["name"],
                f"{a['elevation_m'] * FT:,.0f}",
                f"{rw['length_m'] * FT:,.0f}" if rw else "—",
            ]
            if vfr
            else [
                a["name"],
                a["ident"],
                mhz(a["vor"]) if a["vor"] else "—",
                str(a["ndb"] or "—"),
            ]
        )
        cols.append(locator(mp, a["x"], a["z"]))
        if j % 2 == 1:
            fill(c, "#f3f4ef")
            c.rect(L, y - 2, R - L, row_step - 0.1, stroke=0, fill=1)
        for i, (x, s) in enumerate(zip(xs, cols)):
            text(
                c,
                x,
                y,
                s,
                8.4,
                INK,
                "Helvetica-Bold" if i == 0 and a["kind"] == "Major" else "Helvetica",
                "left" if i == 0 else "right",
            )
    y -= 12
    if vfr and features:
        caption("Geographic name index")
        col_w = (R - L) / 2
        shown = sorted(features, key=lambda f: f["name"])
        count = (len(shown) + 1) // 2
        for j, f in enumerate(shown):
            xx = L + (j // count) * col_w
            yy = y - (j % count) * 12
            s = f["name"]
            size = min(
                8.25, 8.25 * (col_w - 23) / max(1, stringWidth(s, "Helvetica", 8.25))
            )
            text(c, xx, yy, s, size)
            text(
                c,
                xx + col_w - 6,
                yy,
                locator(mp, f["x"], f["z"]),
                7.4,
                GRAY,
                align="right",
            )
        y -= count * 12 + 4
    if fiction:
        y -= 5
        para(
            "Class E areas are fictional."
            if vfr
            else "Airways and minimum altitudes are fictional.",
            8,
            GRAY,
        )
    line(c, L, mp.bottom + 9, R, mp.bottom + 9, theme, 1)
    text(
        c,
        L,
        mp.bottom - 4,
        "BLEAKROCK     /     " + ("SECTIONAL" if vfr else "LOW ENROUTE"),
        8,
        theme,
        "Helvetica-Bold",
    )
    text(c, R, mp.bottom - 4, "SIMULATION ONLY", 8, theme, align="right")
    if y < mp.bottom + 15:
        raise ValueError(
            f"Marginal content exceeds the {kind.upper()} sheet height by {mp.bottom + 15 - y:.0f} points."
        )
