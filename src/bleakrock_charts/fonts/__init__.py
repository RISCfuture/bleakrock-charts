"""Register the fonts shipped with the chart generator."""

from importlib.resources import files

from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont


def register_faces(*names):
    fonts = files(__package__)
    for name in names:
        with fonts.joinpath(name + ".ttf").open("rb") as stream:
            pdfmetrics.registerFont(TTFont(name, stream))
