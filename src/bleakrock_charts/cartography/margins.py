"""Printed marginal panels, legends, coordinate keys and facility indexes."""

from reportlab.pdfbase.pdfmetrics import stringWidth

from bleakrock_charts.branding import ATLAS, copyright_link, draw_mark, update_link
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
    FIX_SIZE,
    MEDIUM,
    NDB_NORTH_ARROW,
    airway_sample,
    fix_triangle,
    flag_sample,
    leader_sample,
    makeup_arrow,
    mileage_sample,
    oroca_sample,
    screen_sample,
    tbar_sample,
)
from bleakrock_charts.cartography.sectional_airways import legend_sample
from bleakrock_charts.cartography.terrain import TINTS
from bleakrock_charts.edition import ChartEdition
from bleakrock_charts.enroute.network import FT, NM
from bleakrock_charts.frequencies import mhz


def chart_edition(data):
    """The sheet's edition; a preview edition of the data's build without one."""
    edition = data.get("edition")
    if edition is None:
        edition = ChartEdition.create(None, None, data.get("build", "UNKNOWN"))
    return edition


# Legend samples draw with the map's own symbol functions and constants.
LEGEND_OBSTRUCTION = {
    "top_elevation_m": 1432 * 0.3048,
    "height_above_base_m": 232 * 0.3048,
}
LEGEND_MEF = 13500


def _hard(site):
    from bleakrock_charts.cartography.aviation_symbols import _runway_shape

    return bool(_runway_shape(site)[0])


def legend_airports(airports):
    """One real field for each airport symbol class the map uses."""
    classes = (
        ("Hard-surface runway with fuel", True, True),
        ("Hard-surface runway, no fuel", True, False),
        ("Soft field with fuel", False, True),
        ("Soft field", False, False),
    )
    fields = [a for a in airports if a.get("kind") != "Isolated" and a.get("runways")]
    out = []
    for description, hard, fuel in classes:
        site = next(
            (
                a
                for a in sorted(fields, key=lambda a: a["name"])
                if _hard(a) == hard
                and bool(a.get("fuel_stock")) == fuel
                and not a.get("vor")
            ),
            None,
        ) or next(
            (
                a
                for a in fields
                if _hard(a) == hard and bool(a.get("fuel_stock")) == fuel
            ),
            None,
        )
        if site:
            out.append((description, site))
    return out


def legend_radio_site(airports):
    """A typical VOR/NDB field: the most common fuel state among them."""
    radio = [a for a in airports if a.get("vor") and a.get("ndb") and a.get("runways")]
    if not radio:
        return None
    unfuelled = [a for a in radio if not a.get("fuel_stock")]
    pool = unfuelled if len(unfuelled) * 2 >= len(radio) else radio
    return sorted(pool, key=lambda a: a["name"])[0]


def legend_rose(c, x, y, r=7.5):
    """Miniature of the sectional rose: ring, 30-degree ticks, zero spoke."""
    import math

    c.saveState()
    stroke(c, BLUE, 0.6)
    c.circle(x, y, r, stroke=1, fill=0)
    for deg in range(0, 360, 30):
        u, v = math.sin(math.radians(deg)), math.cos(math.radians(deg))
        line(c, x + (r - 2) * u, y + (r - 2) * v, x + r * u, y + r * v, BLUE, 0.6)
    line(c, x, y, x, y + r, BLUE, 0.6)
    c.restoreState()


def legend_fix(c, x, y):
    from bleakrock_charts.cartography.sectional_airways import _arrow

    _arrow(c, x - 3, y, -1, 0, 9)
    _arrow(c, x + 3, y, 0.8, 0.6, 9)


def margin(c, mp, data, kind, fiction, features, scale, high_spot=None):
    from bleakrock_charts.cartography.aviation_symbols import (
        FLOOR_700_TINT,
        FLOOR_1200_TINT,
        SURFACE_DASH,
        SURFACE_LINE,
        SURFACE_WIDTH,
        class_g_type,
        draw_vfr_airport,
        draw_vfr_field_and_radios,
        obstruction_rows,
        obstruction_symbol,
        vignette_strip,
    )
    from bleakrock_charts.cartography.sheets import locator, longest_runway
    from bleakrock_charts.cartography.topographic_labels import (
        cultural_symbol,
        draw_mef,
        mef_size,
        mine_symbol,
        spot_symbol,
        village_symbol,
    )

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
    draw_mark(c, L, y - 4, 32)
    text(c, L + 38, y, "BLEAKROCK", 33, INK, "Helvetica-Bold")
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
    y -= 17
    # Edition identity, one string so PDF text extraction reads it whole.
    text(c, L, y, chart_edition(data).line(), 9, INK, "Helvetica-Bold")
    y -= 10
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
    if vfr:
        para(
            "A 1:250,000 sheet: twice the scale of an FAA sectional (1:500,000), "
            "as on a Terminal Area Chart.",
            8,
            GRAY,
        )
    caption("Aeronautical symbols" if vfr else "Airports")
    if vfr:
        for description, site in legend_airports(data["airports"]):
            sym(description, lambda x, y, site=site: draw_vfr_airport(c, x, y, site))
        radio = legend_radio_site(data["airports"])
        if radio:
            sym(
                "Airport with co-located VOR and NDB",
                lambda x, y: draw_vfr_field_and_radios(c, x, y, radio, mp.scale),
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

        def data_block(x, y):
            text(c, x, y + 1.5, "Name", FIX_SIZE, BROWN, MEDIUM, "center")
            text(c, x, y - 5.5, "280 L 43s", FIX_SIZE, BROWN, MEDIUM, "center")

        sym("Name  •  elevation, lighting, runway", data_block)
        para(
            "Elevation in feet MSL. L: runway lights sunset to sunrise (the game also "
            "lights them in fog); -: no lighting. Longest runway in hundreds of feet "
            "(70 ft division point); s: soft surface."
        )
        sym("Leader to the symbol it labels", lambda x, y: leader_sample(c, x, y))
        caption("Radio facilities")
    has_dme = any(s.get("dme_available") for s in data["airports"])
    vor_type = "VOR-DME" if vfr else "VOR/DME"
    sym(
        (vor_type if has_dme else "VOR")
        + "   •   MHz"
        + ("   •   Ch" if vfr and has_dme else ""),
        lambda x, y: vor_symbol(
            c, x, y, BLUE if vfr else INK, 3.8 if vfr else 3.3, dme=has_dme, dot=vfr
        ),
    )
    sym(
        "Nondirectional beacon   •   kHz",
        lambda x, y: ndb_symbol(
            c,
            x,
            y - (0 if vfr else 3),
            MAGENTA if vfr else BROWN,
            north_arrow=0 if vfr else NDB_NORTH_ARROW * 0.75,
        ),
    )
    if vfr and any(s.get("vor") for s in data["airports"]):
        sym("Compass rose  •  game-grid north", lambda x, y: legend_rose(c, x, y))
    if fiction and vfr:
        sym("Victor airway  •  VOR to VOR", lambda x, y: legend_sample(c, x, y))
        sym(
            "Intersection  •  arrows to defining VORs", lambda x, y: legend_fix(c, x, y)
        )
    if vfr:

        def tower(x, y):
            obstruction_symbol(c, x - 4, y - 3)
            for (s, size, ink, font), dy in zip(
                obstruction_rows(LEGEND_OBSTRUCTION), (2.2, -4.6)
            ):
                text(c, x - 1, y + dy, s, size - 1.5, ink, font)

        sym("Obstruction above 200 ft AGL  •  top MSL (AGL)", tower)
        sym(
            "Marine light (lighthouse)",
            lambda x, y: landmark_symbol(c, x, y, "Lighthouse"),
        )
        sym(
            "Lookout tower  •  base elevation",
            lambda x, y: landmark_symbol(c, x, y, "Fire tower"),
        )

        def mef(x, y):
            w, _ = mef_size(LEGEND_MEF)
            draw_mef(c, x - w / 2, y - 7, LEGEND_MEF)

        y -= 6
        sym(f"Maximum elevation figure  •  {LEGEND_MEF:,} ft", mef)
        para(
            "One MEF per 10 NM grid square: highest terrain + 300 ft, or obstruction + 100 ft, "
            "rounded up to 100 ft. No MEF where terrain is unmeasured.",
            8,
        )
        y -= 3
        para(
            "Airport labels show elevation, lights, runway length (hundreds of feet) and UNICOM. "
            "L: runway lights sunset to sunrise (the game also lights them in fog)."
        )
    else:
        para(
            "Station boxes: frequency, identifier, DME channel, Morse code. Underlined "
            "frequencies carry identification only. (Y): Y-mode DME channel. North "
            "arrows point to game-grid north."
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
        if data.get("checkpoints"):
            from bleakrock_charts.cartography.checkpoints import caption as vp_caption
            from bleakrock_charts.cartography.checkpoints import flag

            y -= 8
            village_symbol(c, L + 10, y - 2)
            flag(c, L + 10, y, 4, 14)
            vp_caption(c, L + 50, y - 3, "VILLAGE", "VPXYZ")
            text(c, L + 83, y + 1, "VFR checkpoint and waypoint", 8.2)
            y -= 14
        for name, draw in (
            ("Spot elevation", lambda x, y: spot_symbol(c, x, y)),
            ("Highest measured terrain", lambda x, y: spot_symbol(c, x, y, True)),
            ("Village or town", lambda x, y: village_symbol(c, x, y)),
            ("Mine", lambda x, y: mine_symbol(c, x, y)),
            ("Other cultural site", lambda x, y: cultural_symbol(c, x, y)),
        ):
            draw(L + 14, y + 2.5)
            text(c, L + 33, y, name, 8.2)
            y -= 13
        y -= 3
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
        c.setDash(*SURFACE_DASH)
        line(c, L + 2, y + 2, L + 29, y + 2, SURFACE_LINE, SURFACE_WIDTH)
        c.restoreState()
        text(c, L + 33, y, "Class E from the surface", 8.6)
        y -= 21
        for color, title in (
            (FLOOR_700_TINT, "Class E from 700 ft AGL"),
            (FLOOR_1200_TINT, "Class E from 1,200 ft AGL"),
        ):
            vignette_strip(c, L + 2, y - 5, 27, color)
            text(c, L + 33, y, title, 8.6)
            y -= 21
        y += 4
        class_g_type(c, L + 15.5, y + 2)
        text(c, L + 33, y, "700 ft floor beside Class G", 8.6)
        y -= 16
        para("Feathering points toward the lower floor.")
    if fiction and not vfr:
        caption("Airways and fixes")
        sym(
            "Victor airway  •  outbound VOR radial",
            lambda x, y: airway_sample(c, x, y, True, "V12"),
        )
        sym(
            "Colored airway  •  bearing toward NDB",
            lambda x, y: airway_sample(c, x, y, False, "A7"),
        )
        sym("Total NM between stations", lambda x, y: mileage_sample(c, x, y))
        sym(
            "Fix  •  non-compulsory reporting point", lambda x, y: fix_triangle(c, x, y)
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
        sym("MEA or MOCA change", lambda x, y: tbar_sample(c, x, y))
        sym("MCA or MTA at a fix or NAVAID", lambda x, y: flag_sample(c, x, y))
        para(
            "MEA and *MOCA appear above the route ID in feet MSL. Boxed NM span "
            "stations. Plain NM span fixes."
        )
        para(
            "MCA: route, altitude, direction of flight (V11 8700N). MTA: inbound "
            "route and direction to outbound route and direction, altitude "
            "(V11 S to V15 NE 9600). Directions are grid. Restricted transfers "
            "are listed in the airway register."
        )
        caption("Airspace")
        sym(
            "Open: controlled airspace (Class E)",
            lambda x, y: screen_sample(c, x, y, False),
        )
        sym(
            "Shaded brown: uncontrolled (Class G)",
            lambda x, y: screen_sample(c, x, y, True),
        )
        para(
            "Class E begins at 700 ft AGL in terminal areas and 1,200 ft AGL "
            "within 4 NM of an airway. Class G extends to 18,000 ft MSL where the "
            "sheet is shaded. Class A from 18,000 ft MSL."
        )
        y -= 4
        sym(
            "Off-route obstruction clearance altitude",
            lambda x, y: oroca_sample(c, x, y),
        )
        para(
            "OROCA 12,500 ft: highest terrain + 300 ft or obstruction within 4 NM "
            "of the 10 NM grid square, + 2,000 ft, rounded up to 100 ft. Not "
            "assessed for radio reception. None where terrain is unmeasured.",
            8,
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
            "Class E areas and Victor airways are fictional."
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
    credit_y = mp.bottom - 16
    copyright_link(c, L, credit_y, "Helvetica", 8, chart_edition(data))
    url_x = R - stringWidth(ATLAS, "Helvetica", 7.5)
    text(c, url_x - 4, credit_y, "Updates", 7.5, INK, "Helvetica-Bold", "right")
    update_link(c, url_x, credit_y, "Helvetica", 7.5)
    if y < mp.bottom + 15:
        raise ValueError(
            f"Marginal content exceeds the {kind.upper()} sheet height by {mp.bottom + 15 - y:.0f} points."
        )
