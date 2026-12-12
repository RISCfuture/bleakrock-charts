"""Checkpoint inventory, registration and isolated simulator-terrain cases."""

from collections import Counter
from io import BytesIO

import numpy as np
import pytest
from reportlab.pdfgen.canvas import Canvas

from bleakrock_charts.cartography.checkpoints import checkpoints
from bleakrock_charts.cartography.drawing import Labels
from bleakrock_charts.cartography.sheets import Map
from bleakrock_charts.reporting import definitions, eligible, resolve
from tools import atlas_routes, map_features


def scenario():
    def field(ident, x):
        return dict(
            ident=ident,
            name=ident,
            x=x,
            z=0,
            elevation_m=20,
            runways=[{"length_m": 900, "surface": "Gravel"}],
        )

    site = dict(
        name="Three Corners",
        ident="3CR",
        id="AIRPORT_ISOLATED_0",
        kind="Isolated",
        chart_role="cultural",
        property="Settlement",
        runways=[],
        x=0,
        z=5556,
    )
    data = dict(
        terrain=dict(x0=-10000, z0=-10000, spacing=50),
        airports=[field("AA", 0), field("BB", 6000), site],
    )
    return (
        data,
        np.zeros((700, 700)),
        dict(site="3CR", serves={"AA": "North", "BB": "Northwest"}),
    )


def test_curated_inventory():
    specs = definitions()
    n = Counter(code for spec in specs for code in spec["serves"])
    assert max(n.values()) <= 3
    assert all(row["airport"] not in row["serves"] for row in specs if "airport" in row)
    assert set(next(s["serves"] for s in specs if s.get("site") == "3CR")) == {
        "MTN",
        "BC",
    }


def test_shared_checkpoint_sheet_and_atlas():
    data, elev, spec = scenario()
    points = resolve(data, elev, [spec])
    (point,) = points
    assert point["ident"] == "VPTCR"
    first, second = point["airports"]
    assert (first["ident"], first["bearing"], first["nm"]) == ("AA", 0, 3)
    assert second["ident"] == "BB"
    mp = Map((-10000, -10000, 10000, 10000), 250000)
    labels = Labels(mp.frame, sectional=True)
    c = Canvas(BytesIO())
    checkpoints(c, mp, points, labels)
    labels.place(c)
    index = map_features.reporting_points({"reporting_points": points}, mp.bounds)
    assert len(index) == 1 and len(index[0]["hits"]) == 3
    assert index[0]["x"] == 0.5 and index[0]["y"] == 0.2222
    routes = atlas_routes.destinations({"groups": [], "reporting_points": index})
    assert [r.path for r in routes if r.path.startswith("vp/")] == ["vp/vptcr"]


def test_airport_has_no_vp_alias():
    d, e, _ = scenario()
    (p,) = resolve(d, e, [dict(airport="BB", serves={"AA": "east"})])
    assert (p["ident"], p["kind"]) == ("BB", "Airport")
    assert not any(
        r.path.startswith("vp/")
        for r in atlas_routes.destinations({"groups": [], "reporting_points": [p]})
    )


@pytest.mark.parametrize(
    "change", [dict(chart_role="mission"), dict(property="Misc"), dict(id="HIDDEN")]
)
def test_unreviewed_mission_targets_excluded(change):
    d, e, spec = scenario()
    d["airports"][-1].update(change)
    with pytest.raises(ValueError, match="ineligible"):
        resolve(d, e, [spec])


def test_terrain_limits_distance_and_duplicates():
    d, e, spec = scenario()
    for obstruction in (1500, np.nan):
        e[250, :] = obstruction
        with pytest.raises(ValueError, match="Terrain blocks|Unverified"):
            resolve(d, e, [spec])
    e.fill(0)
    with pytest.raises(ValueError, match="Duplicate"):
        resolve(d, e, [spec, spec])
    d["airports"][-1]["z"] = 18521
    with pytest.raises(ValueError, match="Invalid assignment"):
        resolve(d, e, [spec])
    d["airports"][-1]["z"] = 18520
    resolve(d, e, [dict(spec, serves={"AA": "north"})])
    field = d["airports"][0]
    field["runways"][0].update(length_m=609)
    assert not eligible(field)
    field["runways"][0].update(surface="Paved")
    assert eligible(field)


def test_fourth_point_rejected():
    d, e, spec = scenario()
    specs = []
    for i in range(4):
        ident = f"AA{chr(65 + i)}"
        d["airports"].append(dict(d["airports"][2], x=200 * i, ident=ident))
        specs.append(dict(spec, site=ident))
    with pytest.raises(ValueError, match="Invalid assignment"):
        resolve(d, e, specs)
