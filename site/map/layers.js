"use strict";

// Colors denote the simulator's regional values, never calibrated radar returns.
const VIS_BINS = [
  [1000, "#902377", "<1"], [3000, "#cb3046", "1–<3"], [5000, "#dc8c09", "3–<5"],
  [10000, "#1571b0", "5–<10"], [Infinity, "#19806e", "≥10"]
];
const RAIN_COLORS = {Light: "#168343", Moderate: "#edac00", Heavy: "#d42338"};
const RH_BINS = [[25,"#c98b38","<25"], [50,"#eac868","25–<50"], [75,"#53b2ad","50–<75"], [101,"#2e71b4","≥75"]];

function shortVisibility(metres) {
  if (!Number.isFinite(metres)) return "";
  if (metres === 10000) return "≥10 km";
  if (metres === 9999) return "≈10 km";
  return metres < 1000 ? metres + " m" : metres / 1000 + " km";
}

function fieldColor(field, value) {
  return Number.isFinite(value) ?
    (field === "humidity" ? RH_BINS : VIS_BINS).find(bin => value < bin[0])?.[1] : null;
}

function precip(region) {
  if (!region?.precipitation || region.precipitation === "None") return null;
  const [intensity, type] = region.precipitation.split(" ");
  const thunder = region.thunderstorms === "Yes";
  const symbol = {snow: "❄", rain: "●", drizzle: "⁝"}[type];
  return {color: RAIN_COLORS[intensity], glyph: (thunder ? "ϟ " : "") + symbol,
    text: region.precipitation + (thunder ? " · Thunder" : "")};
}

function runwayAxis(runway, sign) {
  const angle = runway.course_deg * Math.PI / 180;
  const dx = sign * Math.sin(angle), dz = sign * Math.cos(angle);
  const [x, z] = runway.center_m;
  return (m, lateral = 0) => ({
    x: x + dx * (runway.length_m / 2 + m) + dz * lateral,
    z: z + dz * (runway.length_m / 2 + m) - dx * lateral
  });
}

function mapPoint({x, z}) {
  const {u, v} = nav.normalized(x, z);
  return coordinate(u, v);
}

// At overview zoom retain peaks even when multiple survey cells share a
// pixel. Exclude unsurveyed cells entirely, including the map-color fallback.
function hazardPixels(terrain, stride, altitude, caution) {
  const {width, height} = terrain.meta;
  const cols = width / stride, rows = height / stride;
  const result = new Uint8Array(cols * rows);
  for (let j = 0; j < height; j++) {
    const row = (rows - 1 - Math.floor(j / stride)) * cols;
    for (let i = 0; i < width; i++) {
      const ft = terrain.cells[j * width + i];
      if (ft & 0x8000) continue;
      const idx = row + Math.floor(i / stride);
      const level = ft >= altitude ? 3 : ft >= altitude - caution ? 2 : 1;
      if (level > result[idx]) result[idx] = level;
    }
  }
  return result;
}

function hazardImage(terrain, stride, altitude, caution) {
  const labels = hazardPixels(terrain, stride, altitude, caution);
  const canvas = element("canvas");
  canvas.width = terrain.meta.width / stride;
  canvas.height = terrain.meta.height / stride;
  const ctx = canvas.getContext("2d"), image = ctx.createImageData(canvas.width, canvas.height);
  const colors = [[78,85,97,170], [0,0,0,0], [255,208,0,255], [238,15,32,255]];
  for (let i = 0; i < labels.length; i++) {
    const col = i % canvas.width, row = Math.floor(i / canvas.width);
    if (!labels[i] && (col + row) % 12 > 2) continue;
    image.data.set(colors[labels[i]], i * 4);
  }
  ctx.putImageData(image, 0, 0);
  return canvas.toDataURL();
}

function profileBands(svg, sections, box, x, vis, rain) {
  const {y, height} = box;
  let lastShortLabel = -Infinity;
  for (const {start, end, region} of sections) {
    const left = x(start), width = x(end) - left;
    const fill = vis && fieldColor("visibility", region.visibility);
    const wet = rain && precip(region);
    const title = (node, text) => profileSvg("title", {}, node, text);
    const label = (v, at, priority = false) => {
      const cx = left + width / 2, need = 5.9 * v.length + 2;
      if (width < need) {
        if (!priority || cx - lastShortLabel < need || cx - need/2 < box.x ||
            cx + need/2 > box.x + box.width) return;
        at += 13;
        lastShortLabel = cx;
      }
      profileSvg("text", {x: cx, y: at, "text-anchor": "middle", class: "region-text"}, svg, v);
    };
    if (fill) {
      const rect = profileSvg("rect", {x: left, y, width, height, fill, opacity: region.visibility >= 10000 ? .09 : .32,
        class: "profile-vis"}, svg);
      const value = shortVisibility(region.visibility);
      title(rect, value);
      label(value, y + (rain ? 25 : 13), region.visibility < 5000);
    }
    // A strip, not a cloud column. The save has no vertical precipitation bounds.
    if (wet) {
      const rect = profileSvg("rect", {x: left, y, width, height: 10, fill: wet.color, class: "profile-precip"}, svg);
      title(rect, wet.text);
      label(wet.glyph, y + 9);
    }
  }
}

function stationBadge(mode, region, costs) {
  if (mode === "visibility" && Number.isFinite(region?.visibility)) {
    const text = shortVisibility(region.visibility);
    return {text, title: text, color: fieldColor(mode, region.visibility)};
  }
  if (mode === "present") {
    const wet = precip(region);
    return wet && {text: wet.glyph, title: wet.text, color: wet.color};
  }
  if (mode === "fuel" && Number.isFinite(costs?.fuel)) {
    const text = "$" + costs.fuel.toFixed(2);
    return {text, title: text + " per litre", color: "#116457"};
  }
  if (mode === "landing" && Number.isFinite(costs?.landing)) {
    const text = "$" + costs.landing;
    return {text, title: text + " listed landing fee", color: "#26395a"};
  }
}

class AtlasLayers {
  constructor() {
    this.overlay = L.layerGroup().addTo(map);
    const pane = map.createPane("chartShading");
    pane.style.zIndex = 320;
    pane.style.pointerEvents = "none";
    this.airports = entries.filter(e => e.group.airport);
    this.bind();
    this.update();
    this.lastZoom = map.getZoom();
    map.on("moveend", () => {
      if (this.lastZoom !== map.getZoom() || $("wx-airports").value) this.draw();
      this.lastZoom = map.getZoom();
    });
  }

  toggle(open) {
    $("wx-panel").hidden = !open;
    $("wx").setAttribute("aria-expanded", String(open));
    if (open) {
      ruler?.stop();
      $("wx-close").focus({preventScroll: true});
    }
  }

  bind() {
    const key = $("toggle-key");
    key.setAttribute("aria-expanded", String(map.getSize().x > 900 && map.getSize().y > 520));
    key.onclick = () => key.setAttribute("aria-expanded", String(key.getAttribute("aria-expanded") !== "true"));
    $("wx").disabled = false;
    $("wx").onclick = () => this.toggle($("wx-panel").hidden);
    $("wx-close").onclick = () => { this.toggle(false); $("wx").focus(); };
    $("wx-upload").onclick = flightPanel.openWeather;
    $("profile-upload").onclick = flightPanel.openWeather;
    $("profile-options").onchange = () => this.updateProfile();
    $("wx-remove").onclick = () => { flightPanel.setWeather(null); $("wx-upload").focus(); };
    $("wx-reset").onclick = () => { $("wx-options").reset(); this.update(); };
    $("wx-options").onsubmit = e => e.preventDefault();
    $("wx-options").onchange = event => {
      if (event.target.id === "wx-field" && event.target.value === "terrain") profilePanel.failed = false;
      this.update();
    };
    $("wx-opacity").oninput = () => this.draw();
    document.addEventListener("pointerdown", event => {
      if (!$("wx-panel").hidden && !event.target.closest("#wx-panel, #wx, dialog")) {
        this.toggle(false);
        if (event.target.closest("#map")) {
          this.dismissed = true;
          setTimeout(() => { this.dismissed = false; }, 400);
        }
      }
    });
    document.addEventListener("keydown", event => {
      if (event.key !== "Escape" || document.querySelector("dialog[open]")) return;
      if (!$("wx-panel").hidden || ruler?.active) {
        event.preventDefault();
        event.stopImmediatePropagation();
        if (ruler?.active) $("ruler-close").click();
        else $("wx-close").click();
      }
    }, true);
  }

  // Keep a single local save for flight, weather badges and the two chart layers.
  update() {
    const save = flightPanel.weather;
    this.weather = save && !save.scripted ? save : null;
    const wx = this.weather;
    const has = key => wx && [...wx.local.values()].some(r => r[key] != null);
    const vis = has("visibility"), rain = has("precipitation"), rh = has("humidity");
    $("wx-status").textContent = save ? "Saved " + save.time : "Career save";
    $("wx-upload").textContent = save ? "Replace .dsg" : "Upload .dsg";
    $("wx-remove").hidden = !save;
    $("wx-note").textContent = !save ? "Upload a save for regional weather and airport prices." :
      save.scripted ? "Weather layers are unavailable during scripted missions." :
      "Regional conditions at save time. Precipitation shows intensity only.";
    const enable = (id, allowed) => {
      const item = $(id);
      item.disabled = !allowed;
      if (!allowed) item.checked = false;
    };
    const options = (id, availability) => {
      const select = $(id);
      for (const option of select.options) {
        if (option.value in availability) option.disabled = !availability[option.value];
      }
      if (select.selectedOptions[0]?.disabled) select.value = "";
      select.disabled = ![...select.options].some(o => o.value && !o.disabled);
    };
    options("wx-field", {visibility: vis, humidity: rh});
    const hasPrices = field => save && [...save.costs.values()].some(c => c?.[field] != null);
    options("wx-airports", {visibility: vis, present: rain, fuel: hasPrices("fuel"), landing: hasPrices("landing")});
    enable("wx-rain", rain);
    enable("wx-profile-vis", vis);
    enable("wx-profile-rain", rain);
    $("profile-upload").hidden = !!wx;
    $("profile-upload").textContent = $("wx-upload").textContent;
    $("wx-buffer-row").hidden = $("wx-field").value !== "terrain";
    $("wx-opacity-row").hidden = !$("wx-field").value && !$("wx-rain").checked;
    this.draw();
    this.updateProfile();
  }

  updateProfile() {
    this.profileVis = $("wx-profile-vis").checked;
    this.profileRain = $("wx-profile-rain").checked;
    if (plan.tab === "profile" && profilePanel.route) profilePanel.draw();
  }

  syncFlight() {
    if ($("wx-field").value === "terrain" && this.altitude !== flightPanel.settings?.altitude) this.draw();
  }

  key(name, entries = []) {
    const row = element("div");
    row.append(element("strong", name));
    for (const [color, text] of entries) {
      const item = element("span");
      if (color) {
        const icon = element("i");
        icon.style.background = color;
        item.append(icon);
      }
      item.append(text);
      row.append(item);
    }
    $("map-key").append(row);
  }

  draw() {
    this.overlay.clearLayers();
    $("map-key").replaceChildren();
    this.notes = [];
    const field = $("wx-field").value, rain = $("wx-rain").checked;
    const airportMode = $("wx-airports").value;
    const alpha = $("wx-opacity").valueAsNumber / 100;
    if (field === "terrain") {
      this.altitude = flightPanel.settings?.altitude;
      if (Number.isFinite(this.altitude)) {
        this.hazards(this.altitude, Number($("wx-buffer").value), alpha);
      } else {
        this.key("FPL cruise altitude unavailable");
      }
    }
    if (this.weather && (rain || field === "visibility" || field === "humidity")) this.regions(field, rain, alpha);
    if ($("wx-runways").checked) this.centerlines();
    if (airportMode) this.badges(airportMode);
    const key = $("map-key");
    const snapshot = rain || field === "visibility" || field === "humidity" || airportMode;
    $("toggle-key").textContent = snapshot ? "Legend · " + flightPanel.weather.time : "Legend";
    $("layer-key").hidden = !key.childElementCount;
    $("wx").classList.toggle("enabled", !!key.childElementCount);
    $("wx-feedback").textContent = this.notes.join(" ");
  }

  regions(field, rain, opacity) {
    const size = map.project(bounds.getNorthEast(), map.getZoom()).subtract(map.project(bounds.getSouthWest(), map.getZoom()));
    const w = size.x, h = -size.y;
    const svg = profileSvg("svg", {viewBox: "0 0 " + w + " " + h, preserveAspectRatio: "none",
      class: "weather-regions", "aria-hidden": true});
    const defs = profileSvg("defs", {}, svg);
    const humidity = new Set();
    let wetCount = 0;
    for (const [name, west, east, south, north] of SavedWeather.areas) {
      const region = this.weather.local.get(name);
      if (!region) continue;
      const a = nav.normalized(west, north), b = nav.normalized(east, south);
      const rect = {x: a.u*w, y: a.v*h, width: (b.u-a.u)*w, height: (b.v-a.v)*h, "data-area": name};
      const tint = fieldColor(field, region[field]);
      if (tint) {
        const clear = field === "visibility" && region.visibility >= 10000;
        profileSvg("rect", {...rect, fill: tint, opacity: opacity * (clear ? .25 : .88)}, svg);
        if (field === "humidity") humidity.add(Math.round(region.humidity));
      }
      const wet = rain && precip(region);
      if (!wet) continue;
      wetCount++;
      const pattern = profileSvg("pattern", {id: "wet-" + wetCount, patternUnits: "userSpaceOnUse", width: 33, height: 33}, defs);
      profileSvg("rect", {width: 33, height: 33, fill: wet.color, opacity: tint ? .37 : .74}, pattern);
      profileSvg("text", {x: 16, y: 22, "text-anchor": "middle", "font-size": 16,
        fill: "#071f35", "font-weight": 700}, pattern, wet.glyph);
      profileSvg("rect", {...rect, fill: "url(#wet-" + wetCount + ")", opacity: Math.min(1, opacity * 1.3)}, svg);
    }
    L.svgOverlay(svg, bounds, {pane: "chartShading", interactive: false}).addTo(this.overlay);
    if (field === "visibility") this.key("Visibility · km", VIS_BINS.map(([,c,t]) => [c,t]));
    if (field === "humidity") {
      if (humidity.size === 1) this.key("Saved relative humidity · " + [...humidity][0] + "% across all reporting regions");
      else this.key("Humidity · %", RH_BINS.map(([,c,t]) => [c,t]));
    }
    if (rain) this.rainKey(wetCount > 0);
  }

  rainKey(wet) {
    if (!wet) return this.key("No reported precipitation");
    this.key("Precipitation", Object.entries(RAIN_COLORS).map(([label, c]) => [c, label]));
    this.key("⁝ Drizzle   ·   ● Rain   ·   ❄ Snow   ·   ϟ Thunder");
  }

  badges(mode) {
    const labels = [];
    for (const entry of this.airports) {
      const a = entry.group.airport;
      const point = navPoint(a);
      const item = stationBadge(mode, this.weather?.regionAt(point), flightPanel.weather.costs.get(a.name));
      if (item) labels.push({entry, item});
    }
    const title = {visibility: "Airport visibility", fuel: "Fuel · $/L", landing: "Listed landing fee", present: "Present weather"};
    if (mode === "present") {
      if (!$("wx-rain").checked) this.rainKey(labels.length > 0);
    }
    else this.key(title[mode]);
    // Retain the lowest visibility and cheapest fuel when labels would overlap.
    const score = ({entry: {group: {airport: a}}}) => mode === "visibility" ?
      this.weather.regionAt(navPoint(a)).visibility : flightPanel.weather.costs.get(a.name)?.[mode] ?? 0;
    if (mode !== "present") labels.sort((a,b) => score(a) - score(b));
    const occupied = [];
    let hidden = 0;
    for (const {entry, item} of labels) {
      const a = entry.group.airport;
      const p = map.latLngToContainerPoint(entry.position);
      const width = map.getSize().x;
      if (p.x < 0 || p.x > width || p.y < 0 || p.y > map.getSize().y) continue;
      const offset = [51, -51].find(d => p.x + d >= 45 && p.x + d <= width - 45 &&
        !occupied.some(q => Math.abs(q.x - p.x - d) < 91 && Math.abs(q.y - p.y) < 24));
      if (!offset) { hidden++; continue; }
      const left = offset < 0;
      occupied.push({x: p.x + offset, y: p.y});
      const node = element("span", undefined, "wx-label");
      node.append(element("small", a.ident), item.text);
      node.style.backgroundColor = item.color;
      if (["#edac00","#dc8c09"].includes(item.color)) node.style.color = "#102546";
      if (left) node.style.transform = "translateX(-100%)";
      const icon = L.divIcon({html: node, iconSize: [0,0], iconAnchor: [left ? 8 : -8, 11], className: "wx-marker"});
      // The printed chart has transparent hit targets at nearby facilities.
      // Place visible labels above them, below the draggable ruler points.
      const marker = L.marker(entry.position, {icon, title: a.name + " · " + item.title,
        zIndexOffset: 800, keyboard: false});
      marker.on("click", () => {
        if (ruler.active) return;
        this.toggle(false);
        // When the entire chart fits, maxBounds can prevent Leaflet from
        // panning a tall airport card into view. Reuse search's close-up.
        if (map.getSize().x < 680 || map.getZoom() <= map.getBoundsZoom(bounds)) navigate(entry, a);
        else openFacility(entry, a);
        if (mode === "visibility" || mode === "present") $("airport-tab-weather").click();
      });
      marker.addTo(this.overlay);
    }
    if (hidden) this.notes.push("Zoom in to separate airport labels.");
  }

  hazards(altitude, caution, opacity) {
    if (!profilePanel.terrain) {
      if (profilePanel.failed) {
        this.notes.push("Terrain unavailable. Switch shading off and back on to retry.");
        this.key("Terrain unavailable");
      } else {
        this.key("Loading terrain…");
        if (!profilePanel.loading) profilePanel.load();
      }
      return;
    }
    const terrain = profilePanel.terrain;
    const {west, south, width, height, step} = terrain.meta;
    const sw = mapPoint({x: west, z: south});
    const ne = mapPoint({x: west + width * step, z: south + height * step});
    const pixels = map.project(ne).x - map.project(sw).x;
    const stride = Math.min(32, 2 ** Math.max(0, Math.ceil(Math.log2(width / pixels))));
    const id = [stride, altitude, caution].join("/");
    if (id !== this.hazardId) {
      this.raster = hazardImage(terrain, stride, altitude, caution);
      this.hazardId = id;
    }
    L.imageOverlay(this.raster, L.latLngBounds(sw, ne), {
      className: "wx-raster", pane: "chartShading", opacity, interactive: false
    }).addTo(this.overlay);
    this.key("FPL cruise · " + intFormat.format(altitude) + " ft MSL",
      [["#ee0f20","At or above"],["#ffd000","Within " + intFormat.format(caution) + " ft below"]]);
    this.key("Hatching · No survey", [[null, "Terrain only"]]);
  }

  centerlines() {
    const lines = [], ticks = [];
    const scale = map.project(coordinate(1, 0)).x / (nav.bounds.east - nav.bounds.west) * NM_M;
    const side = NM_M * Math.min(.22, 4 / scale);
    const drawn = [];
    for (const {group: {airport: a}} of this.airports) {
      for (const r of a.runways) {
        if (!r.center_m || !r.length_m) continue;
        r.ends.split("/").forEach((end, i) => {
          const pos = runwayAxis(r, i ? 1 : -1);
          lines.push([mapPoint(pos(0)), mapPoint(pos(5 * NM_M))]);
          for (let j = 1; j <= 5; j++) {
            ticks.push([mapPoint(pos(j * NM_M, -side)), mapPoint(pos(j * NM_M, side))]);
          }
          const at = mapPoint(pos((5 + 11 / scale) * NM_M)), p = map.project(at);
          if (scale < 7 || drawn.some(q => q.distanceTo(p) < 18)) return;
          drawn.push(p);
          const icon = L.divIcon({className: "runway-number", iconSize: [20,16], html: end});
          L.marker(at, {icon, interactive: false, keyboard: false}).addTo(this.overlay);
        });
      }
    }
    const style = {interactive: false, color: "#152952", weight: 1.3, className: "centerline"};
    L.polyline(lines, style).addTo(this.overlay);
    L.polyline(ticks, style).addTo(this.overlay);
    this.key("Runways · 5 NM extensions", [[null, "1 NM ticks"]]);
  }

  profile(svg, box, x, legs) {
    this.spans = this.weather && (this.profileVis || this.profileRain) ? this.weather.sections(legs) : [];
    profileBands(svg, this.spans, box, x, this.profileVis, this.profileRain);
    this.profileReadout();
  }

  profileReadout(nm) {
    const node = $("profile-weather");
    if (flightPanel.weather?.scripted) {
      node.hidden = false;
      node.textContent = "Weather layers unavailable during scripted missions.";
      return;
    }
    node.hidden = !this.weather || !(this.profileVis || this.profileRain);
    if (node.hidden) return;
    const labels = ["Saved " + this.weather.time];
    if (nm == null) {
      if (this.profileVis) labels.push("Shading · Visibility");
      if (this.profileRain) labels.push("Precipitation");
    } else {
      const region = this.weather.regionAt(ProfileTerrain.position(profilePanel.legs, nm));
      if (this.profileVis) labels.push(shortVisibility(region?.visibility) || "Visibility unavailable");
      if (this.profileRain) labels.push(precip(region)?.text ||
        (region?.precipitation === "None" ? "No precipitation" : "Precipitation unavailable"));
    }
    node.textContent = labels.join("   ·   ");
    if (nm == null && this.profileRain) {
      for (const [name,color] of Object.entries(RAIN_COLORS)) {
        const item = element("span"), icon = element("i");
        icon.style.background = color;
        item.append(icon, name);
        node.append(item);
      }
    }
  }
}
