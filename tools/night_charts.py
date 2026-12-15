"""Night renderings for the atlas, derived from the published day PDFs in memory.

The generator writes each PDF ink operator on its own line. Re-ink those
operators *before* rasterizing, including label knockouts and fine strokes.
Relief is baked into RGB image objects, so it has its own per-chart palette.
"""

import re
from functools import cache

import pymupdf
from PIL import Image, ImageFilter

# Day RGB -> display RGB. Keep chart inks distinct from the UI theme.
VFR = {
    "252421": "f6f3df",  # topography
    "24221d": "f6f3df",
    "076390": "76d9ff",  # VOR / Victor
    "86395e": "ff9bdb",  # airport / NDB
    "9d629c": "edafff",  # visual checkpoint
    "337ca4": "91d8fa",
    "3986a7": "77caee",
    "55524a": "ffdfab",  # contours
    "4e6064": "819798",
    "8cbfd4": "183e55",
    "bb4c90": "a13b7d",  # Class E floor vignettes
    "467ca9": "3576a1",
    "b1d6eb": "0d2c43",  # translucent Victor band
    "fffef5": "0a1019",
    "fffdf2": "0a1019",
    "ffffff": "0a1019",
}
IFR = {
    "231f20": "f2f3ef",  # Victor airway
    "252421": "eff2f6",
    "236e37": "71efad",  # instrument airport
    "83603d": "ffc88e",  # other airport, LF/MF
    "687eab": "91a8c5",
    "c1bfc0": "93aac2",
    "cfc0b0": "dfc8b2",  # OROCA
    "e4dcd2": "281a10",  # Class G
    "ffffff": "0b111c",
    "fffef5": "0b111c",
}
# Black paper, white ink, deep blue water and stepped warm relief.
PLATE = {
    "151515": "ffffff",
    "181818": "ffffff",
    "ffffff": "000000",
    "fffef9": "000000",
    "fffcf0": "000000",
    "164b6c": "88caff",
    "274e90": "72caff",  # altitude
    "a22266": "ff81d7",  # speed
    "666b6d": "b9bdc2",
    "646967": "b9bdc2",
    "737777": "b0b4b7",
    "adbdc2": "456f8e",
    "b8664a": "ffb58b",
    "a94426": "ffc298",
}
# Sea level, then 1, 2, 3, 5, 7, 9 and 12 thousand feet.
RELIEF = {
    "deeac4": "102d27",
    "cfdfb0": "1b3c32",
    "fff6db": "343830",
    "f8eab9": "403c2c",
    "f3d58c": "50412a",
    "e4be9a": "584032",
    "f1b57f": "603b2b",
    "b68f40": "673332",
}
COAST = {
    "ffffff": "101925",
    "fcfdfc": "081320",
    "b8d3c3": "1f4640",
    "c7dcd0": "183b39",
    "d7e6dd": "112e30",
    "e8f0eb": "0e222a",
}
LF_AIRWAY = "ca9f7a"
PLATE_BASE = {
    "ffffff": "000000",
    "d4ebf6": "003263",
    "f9e7d8": "291910",
    "f5d5c1": "402619",
    "efc1a7": "542f1c",
    "e8ac90": "66391d",
    "da977b": "784425",
    "ca846c": "884b28",
    "bc6448": "a35a35",
    "f2f2f0": "151515",
    "e2e2df": "343434",
}
INKS = {"vfr": VFR, "ifr": IFR, "plate": PLATE | PLATE_BASE}
COLOR = re.compile(rb"^([.\d]+(?: [.\d]+ [.\d]+)?) (rg|RG|g|G)$", re.M)


def colors(table):
    return [(bytes.fromhex(day), bytes.fromhex(night)) for day, night in table.items()]


BANDS = colors(RELIEF)
LEVELS = colors(PLATE_BASE)


def sectional(r, g, b):
    # The terrain generator adds the same lighting offset to all channels.
    # Match chroma to recover altitude independently of the direction of light.
    if b > r + 6:
        shore = max(0, min(1, (219 - r) / 99))
        return (10 + 23 * shore, 29 + 47 * shore, 51 + 52 * shore)
    best = float("inf")
    for (red, green, blue), color in BANDS:
        light = (r + g + b - red - green - blue) / 3
        error = (
            (r - red - light) ** 2
            + (g - green - light) ** 2
            + (b - blue - light) ** 2
            + 0.05 * light**2
        )
        if error < best:
            best = error
            # Shadowed slopes retain relief. Dark contour strokes become
            # lighter than the land instead of disappearing into the shadows.
            shade = max(-12, min(6, light * 0.5)) + max(0, -light - 28) * 0.86
            result = tuple(max(0, min(255, c + shade)) for c in color)
    return result


@cache
def relief_filter(kind):
    def tint(r, g, b):
        pixel = r * 255, g * 255, b * 255
        if kind == "plate":

            def distance(pair):
                return sum((a - b) ** 2 for a, b in zip(pixel, pair[0]))

            color = min(LEVELS, key=distance)[1]
        else:
            color = sectional(*pixel)
        return tuple(c / 255 for c in color)

    return ImageFilter.Color3DLUT.generate(33, tint)


def night_image(image, kind):
    if kind == "ifr":
        # Each channel of the six discrete IFR coastal inks is unique.
        lut = list(range(256)) * 3
        for day, night in colors(COAST):
            for i, value in enumerate(day):
                lut[i * 256 + value] = night[i]
        return image.point(lut)
    return image.filter(relief_filter(kind))


def night_stream(data, kind):
    palette = INKS[kind]
    logo = False

    def ink(match):
        nonlocal logo
        values, op = match.groups()
        rgb = bytes(round(float(n) * 255) for n in values.split())
        if len(rgb) == 1:
            rgb *= 3
        day = rgb.hex()
        # Preserve the original colors of the six-path Folded Range mark.
        if day == "102747":
            logo = True
        if logo:
            if day == "48afdc":
                logo = False
            return match[0]
        if kind == "ifr" and day == "cfc0b0" and op == b"RG":
            night = bytes.fromhex(LF_AIRWAY)
        elif day in palette:
            night = bytes.fromhex(palette[day])
        elif kind == "vfr" and max(rgb) > 140 and min(rgb) < 240:
            night = bytes(round(c) for c in sectional(*rgb))
        else:
            night = bytes(255 - c for c in rgb)
        operator = b"RG" if op.isupper() else b"rg"
        return b" ".join(b"%.5f" % (c / 255) for c in night) + b" " + operator

    return COLOR.sub(ink, data)


def recolor(document, kind):
    """Change only a scratch document, never saved as a PDF."""
    seen = set()
    for page in document:
        for xref, *_ in page.get_images():
            if xref in seen:
                continue
            seen.add(xref)
            pix = pymupdf.Pixmap(document, xref)
            image = Image.frombytes("RGB", (pix.width, pix.height), pix.samples_mv)
            document.update_stream(xref, night_image(image, kind).tobytes())
        # Day-mode ink overprints darken the terrain. Use additive screening
        # at night to keep the same coast/airway and terrain/airspace detail.
        _, states = document.xref_get_key(page.xref, "Resources/ExtGState")
        if "/Multiply" in states:
            document.xref_set_key(
                page.xref, "Resources/ExtGState", states.replace("/Multiply", "/Screen")
            )
        paper = b"0 g 0 0 %.4f %.4f re f 1 g 1 G\n" % (
            page.rect.width,
            page.rect.height,
        )
        contents = page.get_contents()
        if contents:
            data = paper + night_stream(page.read_contents(), kind)
            page.set_contents(contents[0])
            document.update_stream(contents[0], data)
