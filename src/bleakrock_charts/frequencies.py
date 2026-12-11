"""Radio frequency lettering shared by every chart."""


def mhz(value):
    """VHF voice and VOR frequencies without a trailing zero (122.8, 114.5, 109.55).

    FAA and Jeppesen charts print the 50 kHz digit only when it is needed and
    keep one decimal otherwise (118.0).
    """
    text = f"{float(value):.2f}"
    return text[:-1] if text.endswith("0") else text
