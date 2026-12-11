from io import BytesIO
from types import SimpleNamespace

import pymupdf
import pytest
from reportlab.pdfgen.canvas import Canvas

from bleakrock_charts.cartography.drawing import Labels
from bleakrock_charts.cartography.sectional_airways import (
    BAND_WIDTH,
    draw_victor_airways,
)


def test_sectional_routes_use_rose_edges_and_only_mark_course_defining_fixes():
    a = {"name": "Alpha", "x": 50, "z": 200}
    b = {"name": "Bravo", "x": 650, "z": 500}
    bend = {
        "name": "BENDS",
        "x": 350,
        "z": 200,
        "intersection": True,
        "makeups": [a, b],
    }
    step = {"name": "LEVEL", "x": 500, "z": 350, "intersection": True}
    legs = [
        {
            "family": "VOR",
            "name": "V11",
            "a": a,
            "b": b,
            "sequence": 1,
            "mileage_nm": 36,
        },
        {"family": "VOR", "name": "V16", "a": a, "b": bend, "radial_station": "Alpha"},
        {
            "family": "VOR",
            "name": "V16",
            "a": bend,
            "b": step,
            "radial_station": "Bravo",
        },
        {"family": "VOR", "name": "V16", "a": step, "b": b, "radial_station": "Bravo"},
        {"family": "NDB", "name": "A7", "a": a, "b": b},
    ]
    page_size = (720, 600)
    buf = BytesIO()
    c = Canvas(buf, pagesize=page_size)
    labels = Labels((0, 0, *page_size), sectional=True)
    draw_victor_airways(c, SimpleNamespace(point=lambda x, z: (x, z)), legs, labels)
    labels.place(c)
    c.showPage()
    c.save()
    with pymupdf.open(stream=buf.getvalue(), filetype="pdf") as doc:
        page = doc[0]
        words = page.get_text().split()
        assert words.count("V11") == 1 and words.count("V16") == 2
        assert {"036", "LEVEL", "A7"}.isdisjoint(words)
        assert {"36", "BENDS", "063°", "243°", "090°", "225°"} <= set(words)
        (band,) = [
            p for p in page.get_drawings() if p["width"] == pytest.approx(BAND_WIDTH)
        ]
        direct, first, last = band["items"]
        assert tuple(first[1]) == pytest.approx((107, 400))  # 57 pt beyond Alpha
        assert first[2] == last[1] == pymupdf.Point(350, 400)
        assert (last[2] - pymupdf.Point(650, 100)).norm() == pytest.approx(57)
        assert (direct[1] - pymupdf.Point(50, 400)).norm() == pytest.approx(57)
