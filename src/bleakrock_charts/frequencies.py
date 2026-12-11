"""Radio frequency lettering shared by every chart."""


def mhz(value):
    """VHF voice and VOR frequencies without a trailing zero (122.8, 114.5, 109.55).

    FAA and Jeppesen charts print the 50 kHz digit only when it is needed and
    keep one decimal otherwise (118.0).
    """
    text = f"{float(value):.2f}"
    return text[:-1] if text.endswith("0") else text


def dme_channel(value):
    """DME/TACAN channel paired with a VOR frequency: "92" (X) or "74Y".

    ICAO Annex 10 Vol. I Table A and FAA Order JO 6050.32 pair each 50 kHz VHF
    navigation frequency with one channel. From 108.00 to 112.25 MHz the X
    channels run 17X–59X at 100 kHz steps and the 50 kHz frequencies take the Y
    channel of the same number. Channels 60–69 belong to frequencies outside
    the VHF navigation band, so 112.30–117.95 MHz resumes at 70X/70Y.
    Examples: 108.00 → 17X, 112.25 → 59Y, 112.30 → 70X, 114.50 → 92X,
    112.75 → 74Y, 117.95 → 126Y. X is the default mode and prints as a number
    alone ("Ch 92"); Y keeps its letter ("Ch 74(Y)" on the sectional).
    """
    khz = round(float(value) * 1000)
    if abs(float(value) * 1000 - khz) > 1e-3 or khz % 50:
        raise ValueError(f"{value} MHz is not on the 50 kHz VHF navigation raster.")
    if not 108000 <= khz <= 117950:
        raise ValueError(f"{value} MHz lies outside the 108.00–117.95 MHz VOR band.")
    steps = (khz - 108000) // 50
    number = 17 + steps // 2 if khz < 112300 else 70 + (khz - 112300) // 100
    return f"{number}{'Y' if steps % 2 else ''}"
