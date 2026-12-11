"""Chart capabilities that the installed cockpit can actually tune."""


def apply_receiver_data(data):
    for site in data["airports"]:
        if not site.get("vor"):
            continue
        raw = site.get("vor_kind")
        # In this build DME.Start enumerates AirportVOR; DME.UpdateVOR
        # checks tuned frequency and horizon, with no VORType filter.
        site["dme_available"] = raw == "VOR/DME" or (
            str(data.get("build")) == "27120041"
            and raw == "VOR"
            and site.get("vor_x") is not None
            and site.get("vor_z") is not None
        )
        site["charted_vor_kind"] = "VOR/DME" if site["dme_available"] else raw or "VOR"
