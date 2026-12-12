"use strict";

// Resolve assets once, independently of pushState, including project and fork paths.
const atlasRoot = new URL(".", document.currentScript.src).href;

class AtlasRoutes {
  constructor(entries, worldBounds, atlas) {
    this.bounds = worldBounds;
    this.atlas = atlas;
    this.locations = new Map();
    this.plates = new Map();
    for (const entry of entries) {
      const {airport, navaids} = entry.group;
      for (const facility of [airport, ...navaids].filter(Boolean)) {
        const path = this.facilityPath(facility);
        const slug = facility.name.toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-|-$/g, "");
        const target = {entry, facility};
        this.locations.set(path, target);
        this.locations.set(path.split("/")[0] + "/" + slug, target);
      }
      for (const plate of airport?.plates || []) {
        this.plates.set(plate.index.toLowerCase(), {entry, facility: airport, plate});
      }
    }
  }

  facilityPath(facility) {
    const type = !facility.type ? "airport" : facility.type === "NDB" ? "ndb" : "vor";
    return type + "/" + facility.ident.toLowerCase();
  }

  plateURL(plate, chart) {
    const path = "plate/" + plate.index.toLowerCase();
    const url = new URL(path + "/", atlasRoot);
    if (chart === "ifr") url.searchParams.set("chart", "ifr");
    return {viewer: url, pdf: new URL(path + ".pdf", atlasRoot)};
  }

  url(chart, facility, plate) {
    if (plate) return this.plateURL(plate, chart).viewer;
    if (!facility) return new URL(chart + "/", atlasRoot);
    const url = new URL(this.facilityPath(facility) + "/", atlasRoot);
    if (chart === "ifr") url.searchParams.set("chart", "ifr");
    return url;
  }

  // Simulator X increases eastward. Image rows increase southward, opposite Z.
  viewURL(chart, map) {
    const url = this.url(chart);
    const [west, south, east, north] = this.bounds;
    const {width, height, maxZoom} = this.atlas;
    const {x, y} = map.project(map.getCenter(), maxZoom);
    url.searchParams.set("x", Math.round(west + x / width * (east - west)));
    url.searchParams.set("z", Math.round(north - y / height * (north - south)));
    url.searchParams.set("zoom", map.getZoom());
    return url;
  }

  readView(params) {
    const keys = ["x", "z", "zoom"];
    if (!keys.every(k => params.get(k)?.trim() && Number.isFinite(Number(params.get(k))))) return null;
    const [x, z, zoom] = keys.map(k => Number(params.get(k)));
    const [west, south, east, north] = this.bounds;
    const u = (x - west) / (east - west);
    const v = (north - z) / (north - south);
    if (u < -.081 || u > 1.081 || v < -.081 || v > 1.081) return null;
    return {u, v, zoom};
  }

  read() {
    const url = new URL(location.href);
    const path = url.pathname.slice(new URL(atlasRoot).pathname.length)
      .replace(/index\.html$/, "").replace(/\/$/, "").toLowerCase();
    const params = url.searchParams;
    const chart = path === "ifr" || params.get("chart")?.toLowerCase() === "ifr" ? "ifr" : "vfr";
    let target = path.startsWith("plate/") ? this.plates.get(path.slice(6)) : this.locations.get(path);
    if (!path || path === "ifr" || path === "vfr") {
      const airport = params.get("airport")?.toLowerCase();
      const plate = this.plates.get(params.get("plate")?.toLowerCase());
      target = this.locations.get("airport/" + airport);
      if (plate && (!airport || target?.facility === plate.facility)) target = plate;
      for (const type of ["vor", "ndb"]) {
        const ident = params.get(type)?.toLowerCase();
        if (ident) target = this.locations.get(type + "/" + ident) || target;
      }
    }
    return {chart, ...target, view: target ? null : this.readView(params)};
  }
}
