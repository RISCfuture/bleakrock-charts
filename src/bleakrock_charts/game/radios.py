"""Chart capabilities that the installed cockpit can actually tune."""

import warnings

# Cockpit DME behaviour confirmed in a build's game code. "any_vor": DME.Start
# enumerates AirportVOR and DME.UpdateVOR checks only the tuned frequency and
# horizon, with no VORType filter, so plain VOR stations also give DME.
DME_BEHAVIOUR = {"27120041": "any_vor"}


class UnverifiedBuildWarning(UserWarning):
    """The game build's receiver behaviour has not been checked."""


def apply_receiver_data(data):
    build = str(data.get("build"))
    any_vor = DME_BEHAVIOUR.get(build) == "any_vor"
    unverified = []
    for site in data["airports"]:
        if not site.get("vor"):
            continue
        raw = site.get("vor_kind")
        positioned = site.get("vor_x") is not None and site.get("vor_z") is not None
        plain = raw == "VOR" and positioned
        site["dme_available"] = raw == "VOR/DME" or (any_vor and plain)
        site["charted_vor_kind"] = "VOR/DME" if site["dme_available"] else raw or "VOR"
        if plain and build not in DME_BEHAVIOUR:
            unverified.append(site.get("name", "?"))
    if unverified:
        warnings.warn(
            f"Game build {build} has no verified cockpit DME behaviour. Charting DME "
            f"only at VOR/DME stations; {len(unverified)} plain VOR station(s) "
            f"({', '.join(unverified)}) are charted without DME. Check DME.UpdateVOR "
            "for this build and add it to DME_BEHAVIOUR in game/radios.py.",
            UnverifiedBuildWarning,
            stacklevel=2,
        )
    return data
