"use strict";

// Resolve assets once, independently of pushState, including project and fork paths.
const atlasRoot = new URL(".", document.currentScript.src).href;

class AtlasRoutes {
  constructor(entries, worldBounds, atlas, nav) {
    this.bounds = worldBounds;
    this.atlas = atlas;
    this.nav = nav;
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
    for (const fix of nav.fixes) this.locations.set("fix/" + fix.ident.toLowerCase(), {fix});
    for (const fix of nav.visual) this.locations.set(this.facilityPath(fix), {fix});
  }

  facilityPath(facility) {
    if (facility.kind === "VP") return "vp/" + facility.ident.toLowerCase();
    if (facility.kind === "FIX") return "fix/" + facility.ident.toLowerCase();
    if (facility.kind === "PT") return "point";
    const type = !facility.type ? "airport" : facility.type === "NDB" ? "ndb" : "vor";
    return type + "/" + facility.ident.toLowerCase();
  }

  // The route rides along on every map address. Colons stay readable: ?route=APT:MTN+V11+APT:OKN
  withPlan(url, plan, tab, flight = null) {
    if (plan) url.searchParams.set("route", plan);
    if ((plan && tab) || tab === "flight") url.searchParams.set("fpl", tab);
    if (flight && (tab === "flight" || tab === "profile")) {
      const bytes = new TextEncoder().encode(JSON.stringify(flight));
      const encoded = btoa(String.fromCharCode(...bytes)).replaceAll("+", "-").replaceAll("/", "_").replace(/=+$/, "");
      url.searchParams.set("flight", encoded);
    }
    url.search = url.search.replace(/%3A/gi, ":");
    return url;
  }

  static decodeFlight(payload) {
    if (!payload || payload.length > 8192 || !/^[a-zA-Z0-9_-]+$/.test(payload)) return null;
    try {
      const bytes = Uint8Array.from(atob(payload.replaceAll("-", "+").replaceAll("_", "/")), c => c.charCodeAt(0));
      return JSON.parse(new TextDecoder("utf-8", {fatal: true}).decode(bytes));
    } catch {
      return null;
    }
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
    if (facility.kind === "PT") {
      url.searchParams.set("x", Math.round(facility.x));
      url.searchParams.set("z", Math.round(facility.z));
    }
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
    const plan = {route: params.get("route") || "", tab: params.get("fpl")?.toLowerCase(), flight: params.get("flight")};
    if (plan.flight !== null && plan.tab !== "profile") plan.tab = "flight";
    if (path === "point") {
      const x = Number(params.get("x")), z = Number(params.get("z"));
      if (params.get("x")?.trim() && params.get("z")?.trim() && this.nav.inside(x, z)) {
        target = {point: this.nav.pointAt(x, z)};
      }
    }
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
    return {chart, ...target, plan, view: target ? null : this.readView(params)};
  }
}
