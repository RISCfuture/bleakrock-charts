"""Verified geographic labels from World2 search areas and airport descriptions."""

import math

import numpy as np
from PIL import Image, ImageDraw
from scipy.ndimage import distance_transform_edt
from shapely.geometry import LineString, Point

# A search area identifies the neighborhood of a named feature. Its transform
# origin may be kilometres away from the feature. Use the actual world-space
# spline outlines and the charted land/water surface to choose a label anchor.
FEATURES = (
    ("Greyhound Lake", "water"),
    ("Mount Lewis", "terrain"),
    ("The Drowned Inlet", "water"),
    ("Mount Beeton", "terrain"),
    ("Longmile Island", "island"),
    ("Skylark Plains", "terrain"),
    ("Devils Lake", "water"),
    ("Whitecrest Peaks", "terrain"),
    ("Sharktooth Isle", "island"),
    ("Cape of Skingle", "terrain"),
    ("Wishbone Fjord", "water"),
    ("The Old Mare", "terrain"),
    ("Painters Lake", "water"),
    ("Gold Summit", "terrain"),
    ("Flint Marsh", "terrain"),
    ("Hammerhead Island", "island"),
    ("Foolscap Glacier", "terrain"),
    ("Butcher's Peak", "terrain"),
    ("Pining Point", "terrain"),
    ("Wretched Crag", "terrain"),
    ("off the coast of Barter Bay", "water"),
    ("off the coast of Elliot's Bay", "water"),
)

# Each reference names the river and ties it directly to a specific airfield.
# Other river names in the localization table lack a verified in-world location.
RIVERS = (
    ("River Stray", "AIRPORT_WHISKEY", "Scott's strip runs parallel to the river."),
    ("Caraway River", "AIRPORT_OSCAR", "Rickman sits on the river."),
    ("Westwater River", "AIRPORT_VICTOR", "Calthorpe overlooks the river."),
)


def _river_labels(data):
    sites = {site["id"]: site for site in data.get("airports", [])}
    rivers = [LineString(line) for line in data.get("rivers", []) if len(line) >= 2]
    for name, airport_id, evidence in RIVERS:
        if airport_id not in sites or not rivers:
            continue
        site = sites[airport_id]
        field = Point(site["x"], site["z"])
        line = min(rivers, key=field.distance)
        if line.distance(field) > 1500:
            continue
        nearest = line.project(field)
        # Take a nearby part of the identified river with room for the label.
        positions = np.clip(
            [nearest - 2300, nearest, nearest + 2300],
            0.16 * line.length,
            0.84 * line.length,
        )

        def clearance(s, river=line):
            p = river.interpolate(s)
            return min(math.hypot(p.x - a["x"], p.y - a["z"]) for a in sites.values())

        anchor = max(positions, key=clearance)
        p = line.interpolate(anchor)
        left = line.interpolate(max(0, anchor - 850))
        right = line.interpolate(min(line.length, anchor + 850))
        angle = _upright_angle(right.x - left.x, right.y - left.y)
        yield {
            "name": name,
            "x": round(p.x, 1),
            "z": round(p.y, 1),
            "kind": "water",
            "angle": angle,
            "source": "game",
            "reference": f"World2 river spline; English AIRPORT_DESCRIPTIONS/{airport_id}. {evidence}",
        }


def _upright_angle(dx, dz):
    angle = (math.degrees(math.atan2(dz, dx)) + 90) % 180 - 90
    return round(angle / 5) * 5


def _surface_mask(data, elevation, bitmap, x, z):
    t = data["terrain"]
    wet = np.zeros(x.shape, dtype=bool)
    if bitmap is not None and "basemap_bounds" in t:
        bx0, bz0, bx1, bz1 = t["basemap_bounds"]
        h, w = bitmap.shape[:2]
        col = np.floor(w * (x - bx0) / (bx1 - bx0)).astype(int)
        row = np.floor(h * (bz1 - z) / (bz1 - bz0)).astype(int)
        color = bitmap[row.clip(0, h - 1), col.clip(0, w - 1)].astype(np.int16)
        r, g, b = np.moveaxis(color, -1, 0)
        wet = (b >= g - 12) & (b > r + 20)
    if elevation is not None:
        row = np.rint((z - t["z0"]) / t["spacing"]).astype(int)
        col = np.rint((x - t["x0"]) / t["spacing"]).astype(int)
        h, w = elevation.shape
        inside = (row >= 0) & (row < h) & (col >= 0) & (col < w)
        a = elevation[row.clip(0, h - 1), col.clip(0, w - 1)]
        valid = inside & np.isfinite(a)
        wet[valid] = a[valid] <= 0
    return wet


def _area_label(data, place, kind, elevation, bitmap):
    x0, z0, x1, z1 = place["bbox"]
    spacing = max(x1 - x0, z1 - z0) / 95
    w, h = math.ceil((x1 - x0) / spacing) + 3, math.ceil((z1 - z0) / spacing) + 3
    x0 -= spacing
    z0 -= spacing
    grid_z, grid_x = np.indices((h, w))
    x, z = x0 + grid_x * spacing, z0 + grid_z * spacing
    image = Image.new("L", (w, h))
    draw = ImageDraw.Draw(image)
    for ring in place["outlines"]:
        coords = [((a - x0) / spacing, (b - z0) / spacing) for a, b in ring]
        if len(coords) >= 3:
            draw.polygon(coords, fill=255)
    inside = np.asarray(image) > 0
    wet = _surface_mask(data, elevation, bitmap, x, z)
    # Typeset a cape or point over the adjoining water where its own search
    # area includes both surfaces. The label remains inside the source polygon.
    coastal_name = place["name"] in ("Cape of Skingle", "Pining Point")
    feature = inside & (wet if kind == "water" or coastal_name else ~wet)
    if coastal_name and not feature.any():
        feature = inside & ~wet
    if not feature.any():
        return None
    distance = distance_transform_edt(feature)
    radius = max(w, h) * 0.43
    centrality = np.exp(
        -((grid_x - (w - 1) / 2) ** 2 + (grid_z - (h - 1) / 2) ** 2) / (2 * radius**2)
    )
    # A label rests on the appropriate surface, inside its named polygon, and
    # clear of the shoreline. A peak-area label does not identify a surveyed summit.
    score = (distance / distance.max() + 0.45) * centrality
    rz, cx = np.unravel_index(np.argmax(np.where(feature, score, 0)), feature.shape)
    angle = 0
    if kind in ("water", "island") or place["name"] in (
        "Whitecrest Peaks",
        "Skylark Plains",
        "Foolscap Glacier",
    ):
        points = np.column_stack((x[feature], z[feature]))
        if len(points) >= 3:
            values, vectors = np.linalg.eigh(np.cov(points.T))
            if values[1] > 1.7 * values[0]:
                angle = int(np.clip(_upright_angle(*vectors[:, 1]), -55, 55))
    name = place["name"]
    return {
        "name": name.removeprefix("off the coast of "),
        "x": round(float(x[rz, cx]), 1),
        "z": round(float(z[rz, cx]), 1),
        "kind": kind,
        "angle": angle,
        "source": "game",
        "reference": f"World2 LocateArea spline and English place name “{name}”.",
    }


def names_for_chart(data, elevation, basemap):
    """Return selected geographic labels. Angles are counterclockwise from east."""
    places = {p["name"]: p for p in data.get("places", [])}
    bitmap = None
    if basemap is not None:
        bitmap = np.asarray(
            basemap.convert("RGB").resize((1024, 1024), Image.Resampling.BOX)
        )
    labels = list(_river_labels(data))
    for name, kind in FEATURES:
        place = places.get(name)
        if place and place.get("bbox") and place.get("outlines"):
            label = _area_label(data, place, kind, elevation, bitmap)
            if label:
                labels.append(label)
    return labels


# Localized settlement name or an explicit characterization as a town/village
# in AIRPORT_DESCRIPTIONS. Penance has a dock property and a village description.
TOWN_IDS = {
    "AIRPORT_ISOLATED_2",
    "AIRPORT_ISOLATED_20",
    "AIRPORT_ISOLATED_25",
    "AIRPORT_ISOLATED_45",
    "AIRPORT_ISOLATED_59",
    "AIRPORT_ISOLATED_99",
}


def settlement_sites(data):
    return [
        s
        for s in data.get("airports", [])
        if s.get("id") in TOWN_IDS
        and s.get("kind") == "Isolated"
        and s.get("chart_role") != "mission"
    ]


def cultural_sites(data):
    """A spaced selection of identifiable, permanent sites from the game registry."""
    priorities = (
        "South Vista Quarry",
        "Landfall Docks",
        "Foolscap Monitoring Station",
        "Fogsall Bend Mines",
        "Sprucelands Mill",
        "Whitecrest Ruins",
        "Walton Slipway",
        "Knob Valley Farm",
        "Breakleg Mine",
        "Coppen Field Station",
        "Littleneck Fishery",
        "Westpeak Mine",
        "Ravencrest Farm",
        "Foolscap Ice Co.",
        "Wishbone Overlook Mine",
        "Mossy Ridge Farmstead",
        "Lazaret Borehole",
        "First Catch Fishery",
        "Shoulder Ranch",
        "Chillpoint Facility",
        "Duffill Ranch",
        "Fireweed Plains Farm",
        "Graybank Industrial",
        "Westerly Farm",
        "Corkscrew Corral",
    )
    sites = {
        s["scene_name"]: s
        for s in data.get("airports", [])
        if s.get("kind") == "Isolated"
        and s.get("chart_role") != "mission"
        and s.get("property") not in ("Misc", "Cabin", "Campsite", "Arctic Camp")
    }
    occupied = [(s["x"], s["z"]) for s in settlement_sites(data)]
    selected = []
    for name in priorities:
        site = sites.get(name)
        if site is None:
            continue
        position = site["x"], site["z"]
        if all(math.dist(position, other) >= 7000 for other in occupied):
            selected.append(site)
            occupied.append(position)
    return selected
