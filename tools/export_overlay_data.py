"""Register terminal plans and export the stock obstacle survey for the atlas.

python tools/export_overlay_data.py --ground path/to/ground.json \
    --book path/to/Bleakrock-Terminal-Charts.pdf

Use the full terminal survey (the ground.json with a build key) and the
reviewed PDF. The published file holds only coordinates, types and heights.
"""

import argparse
import hashlib
import json
import math
import re
from pathlib import Path

import pymupdf
from shapely.geometry import box

SITE = Path(__file__).resolve().parents[1] / "site/map"


def registration(page, field, arp):
    """Fit north-up grid metres to actual PDF points, measured from top left.

    diagram.draw_ground draws each runway as a quadrilateral in survey order,
    starting at the first end and returning on the opposite edge. Use the
    midpoints of the short edges, then check against the independent ARP.
    """
    drawings = page.get_drawings()
    (frame,) = [
        d["rect"]
        for d in drawings
        if d["type"] == "s"
        and d["items"][0][0] == "re"
        and d["rect"].width > page.rect.width * 0.85
        and d["rect"].height > 150
    ]
    (circle,) = [
        d["rect"]
        for d in drawings
        if d["items"][0][0] == "c"
        and abs(d["rect"].width - 6) < 0.01
        and abs(d["rect"].height - 6) < 0.01
        and frame.contains(d["rect"])
    ]
    runways = [
        d["items"]
        for d in drawings
        if d["fill"]
        and min(abs(d["fill"][0] - gray) for gray in (0.14, 0.48)) < 0.002
        and len(d["items"]) == 4
        and all(item[0] == "l" for item in d["items"])
        and frame.contains(d["rect"])
    ]
    controls = []
    for outline, runway in zip(runways, field["runways"], strict=True):
        for edge, end in zip((outline[3], outline[1]), runway["ends"], strict=True):
            point = (edge[1] + edge[2]) / 2
            controls.append((end["x"], end["z"], point.x, point.y))
    cx, cz, px, py = (sum(v) / len(v) for v in zip(*controls))
    scale = sum(
        (x - cx) * (u - px) - (z - cz) * (v - py) for x, z, u, v in controls
    ) / sum((x - cx) ** 2 + (z - cz) ** 2 for x, z, _, _ in controls)
    center = (circle.tl + circle.br) / 2
    controls.append((*arp, center.x, center.y))
    if scale <= 0 or any(
        math.hypot(px + scale * (x - cx) - u, py - scale * (z - cz) - v) > 0.1
        for x, z, u, v in controls
    ):
        raise ValueError(f"Runway or ARP registration error at {field['name']}")

    # Exclude the perimeter grid labels, compass rose and dual scale bars.
    # All margins are in PDF points, matching terminal/plates/diagram.py.
    left, t, r, b = (round(value, 2) for value in frame)
    polygon = [
        [left + 24, t + 10],
        [r - 10, t + 10],
        [r - 10, b - 4],
        [left + 140, b - 4],
        [left + 140, b - 28],
        [left + 4, b - 28],
        [left + 4, t + 40],
        [left + 24, t + 40],
    ]
    return {
        "size": [page.rect.width, page.rect.height],
        "center": [round(v, 5) for v in (cx, cz, px, py)],
        "scale": round(scale, 9),
        "mask": polygon,
    }


def procedure_plan(page, stations):
    """Fit the km graticule on a north-up plan, independently checking the
    1 NM scale ticks and the plotted centres of every station symbol.

    The plan renderer uses a single shaded terrain raster as its map frame.
    Text-only continuation sheets have no such frame.
    """
    images = page.get_image_info()
    if not images:
        return None
    (image,) = images
    frame = pymupdf.Rect(image["bbox"])
    left, top, right, bottom = frame
    # Leave the ruler and the grid annotations outside the active area.
    mask = box(left + 19, top + 1, right - 1, bottom - 8)
    xs, zs = [], []
    for block in page.get_text("dict", flags=0)["blocks"]:
        for line in block.get("lines", []):
            for span in line["spans"]:
                if not frame.contains(pymupdf.Rect(span["bbox"])):
                    continue
                u, v = span["origin"]
                if span["text"] == "GRID":
                    # Reserve the departure's 14 by 34 point north arrow.
                    mask = mask.difference(box(u - 2, v - 38, right, v + 3))
                match = re.fullmatch(r"([EWNS]?)([\d.]+) km", span["text"])
                if not match or abs(span["size"] - 4.8) > 0.01:
                    continue
                value = float(match[2]) * (-1000 if match[1] in ("W", "S") else 1000)
                # plan_symbols.plan_grid offsets labels from the grid by
                # 1.5 PDF points. Both axes can include a bare "0 km".
                if abs(v - bottom + 2.4) < 0.01:
                    xs.append((value, u - 1.5))
                else:
                    zs.append((value, v + 1.5))
    if len(xs) < 2 or not zs:
        raise ValueError("Missing procedure grid")
    cx, u = xs[0]
    cz, v = zs[0]
    scale = (xs[-1][1] - u) / (xs[-1][0] - cx)
    if (
        scale <= 0
        or any(abs(u + (x - cx) * scale - value) > 0.01 for x, value in xs)
        or any(abs(v - (z - cz) * scale - value) > 0.01 for z, value in zs)
    ):
        raise ValueError("Inconsistent procedure scale")

    ticks, centers = [], []
    for drawing in page.get_drawings():
        rect = drawing["rect"]
        if not frame.contains(rect):
            continue
        op = drawing["items"][0][0]
        if (
            op == "re"
            and drawing["type"] == "fs"
            and rect.width >= 25
            and rect.height >= 13
        ):
            # The contour key and boxed departure notes sit at the margins.
            lo, hi = (
                (left, rect.x1 + 1) if rect.x0 < left + 18 else (rect.x0 - 1, right)
            )
            mask = mask.difference(box(lo, rect.y0 - 1, hi, rect.y1 + 1))
        if (
            op == "l"
            and abs(rect.x0 - left) < 0.01
            and rect.height == 0
            and 1.5 < rect.width < 4
        ):
            ticks.append(rect.y0)
        if op == "c" and abs(rect.width - 16) < 0.01 and abs(rect.height - 16) < 0.01:
            centers.append((rect.tl + rect.br) / 2)
    ticks.sort()
    if len(ticks) < 4 or any(
        abs(b - a - 1852 * scale) > 0.01 for a, b in zip(ticks, ticks[1:])
    ):
        raise ValueError("Inconsistent 1 NM ruler")
    if not centers or any(
        min(
            math.hypot(p.x - u - (x - cx) * scale, p.y - v + (z - cz) * scale)
            for x, z in stations
        )
        > 0.05
        for p in centers
    ):
        raise ValueError("Station registration error")
    if mask.geom_type != "Polygon" or mask.interiors:
        raise ValueError("Review the procedure mask")
    return {
        "size": [page.rect.width, page.rect.height],
        "center": [cx, cz, round(u, 5), round(v, 5)],
        "scale": round(scale, 9),
        "mask": [
            [round(x, 2), round(y, 2)] for x, y in list(mask.exterior.coords)[:-1]
        ],
    }


def export(index, ground, book):
    if str(index["game_build"]) != str(ground["build"]):
        raise ValueError("The ground survey belongs to another game build")
    if (
        hashlib.sha256(book).hexdigest()
        != index["pdfs"]["Bleakrock-Terminal-Charts.pdf"]
    ):
        raise ValueError("The terminal book differs from the published atlas")
    west, south, east, north = index["world_bounds_m"]

    def location(group):
        return west + group["x"] * (east - west), north - group["y"] * (north - south)

    stations = [location(group) for group in index["groups"] if group.get("navaids")]
    diagrams, procedures = {}, {}
    with pymupdf.open(stream=book, filetype="pdf") as pdf:
        for group in index["groups"]:
            airport = group.get("airport")
            if not airport:
                continue
            for plate in airport["plates"]:
                page = pdf[plate["page"] - 1]
                if plate["title"] == "Airport diagram":
                    field = ground["airports"][airport["name"]]
                    diagrams[plate["index"]] = registration(
                        page, field, location(group)
                    )
                elif plan := procedure_plan(page, stations):
                    procedures[plate["index"]] = plan
    if not diagrams:
        raise ValueError("No airport diagrams found")
    # The profile represents surveyed stock structures by points. Exclude
    # natural relief, incomplete vegetation and small ground-level fixtures.
    obstacles = [
        {key: item[key] for key in ("kind", "x", "z", "top_ft", "base_ft")}
        for item in ground["obstacles"]
        if item["built_stock"]
        and item["kind"] not in {"tree", "rock", "windsock"}
        and item["top_ft"] - item["base_ft"] >= 20
    ]
    return {
        "build": str(ground["build"]),
        "edition": index["edition"],
        "diagrams": diagrams,
        "procedures": procedures,
        "obstacles": obstacles,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--ground", type=Path, required=True)
    parser.add_argument("--book", type=Path, required=True)
    parser.add_argument("--output", type=Path, default=SITE / "survey.json")
    args = parser.parse_args()
    index = json.loads((SITE / "features.json").read_text(encoding="utf-8"))
    ground = json.loads(args.ground.read_text(encoding="utf-8-sig"))
    data = export(index, ground, args.book.read_bytes())
    args.output.write_text(
        json.dumps(data, separators=(",", ":"), allow_nan=False) + "\n",
        encoding="utf-8",
    )
    print(
        f"{len(data['diagrams'])} airport plans, {len(data['procedures'])} procedure plans, "
        f"{len(data['obstacles'])} obstacles"
    )


if __name__ == "__main__":
    main()
