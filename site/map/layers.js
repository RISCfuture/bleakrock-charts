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

const WEATHER_ICONS = {drizzle:"cloud-drizzle", rain:"droplet", snow:"snowflake", thunder:"zap"};

function precip(region) {
  if (!region?.precipitation || region.precipitation === "None") return null;
  const [intensity, type] = region.precipitation.split(" ");
  const thunder = region.thunderstorms === "Yes";
  const symbols = [WEATHER_ICONS[type]];
  if (thunder) symbols.unshift(WEATHER_ICONS.thunder);
  return {color: RAIN_COLORS[intensity], symbols,
    text: region.precipitation + (thunder ? " · Thunder" : "")};
}

// Draw the same symbols in the map pattern and the profile's shallow rain band.
function precipSymbols(parent, symbols, cx, cy, size) {
  const start = cx - symbols.length * size / 2;
  symbols.forEach((name, i) => profileSvg("use", {
    href: "#i-" + name, x: start + size * i, y: cy - size / 2, width: size, height: size,
    class: "precip-symbol"
  }, parent));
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

function profileBands(svg, sections, box, x, vis, rain, gridRain = false, thunder = false) {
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
      label(value, y + (rain || gridRain ? 25 : 13) + (thunder ? 9 : 0), region.visibility < 5000);
    }
    // A strip, not a cloud column. The save has no vertical precipitation bounds.
    if (wet) {
      const rect = profileSvg("rect", {x: left, y, width, height: 10, fill: wet.color, class: "profile-precip"}, svg);
      title(rect, wet.text);
      if (width >= wet.symbols.length * 11) precipSymbols(svg, wet.symbols, left + width / 2, y + 5, 11);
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
    return wet && {symbols: wet.symbols, title: wet.text, color: wet.color};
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
      if (this.lastZoom !== map.getZoom() || $("wx-airports").value || $("wx-wind").checked) this.draw();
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
    $("profile-options").onchange = () => this.update();
    const placements = [];
    for (const button of $("profile-options").querySelectorAll("[popovertarget]")) {
      const menu = button.popoverTargetElement;
      const place = () => {
        if (!menu.matches(":popover-open")) return;
        const box = button.getBoundingClientRect();
        const down = innerHeight - box.bottom, up = box.top;
        const above = down < menu.scrollHeight + 14 && up > down;
        menu.style.maxHeight = Math.max(60, (above ? up : down) - 14) + "px";
        menu.style.left = Math.max(6, Math.min(box.left, innerWidth - menu.offsetWidth - 6)) + "px";
        menu.style.top = (above ? box.top - menu.offsetHeight - 5 : box.bottom + 5) + "px";
      };
      menu.addEventListener("toggle", place);
      window.addEventListener("resize", place);
      $("fpl-profile").addEventListener("scroll", place);
      placements.push(place);
    }
    this.menuResize = new ResizeObserver(() => placements.forEach(place => place()));
    this.menuResize.observe($("fpl-panel"));
    $("wx-remove").onclick = () => { flightPanel.setWeather(null); $("wx-upload").focus(); };
    $("wx-reset").onclick = () => {
      $("wx-options").reset();
      this.manualAltitude = false;
      $("outlook-time").value = 0;
      this.pausedOptions = {};
      this.update();
    };
    $("overlay-level").oninput = () => {
      this.manualAltitude = true;
      this.draw();
    };
    $("level-auto").onclick = () => {
      this.manualAltitude = false;
      this.draw();
    };
    $("outlook-time").oninput = () => this.update();
    $("outlook-now").onclick = () => {
      $("outlook-time").value = 0;
      this.update();
    };
    $("wx-options").onsubmit = e => e.preventDefault();
    $("wx-options").onchange = event => {
      delete this.pausedOptions[event.target.id];
      if (event.target.id === "wx-field" && ["terrain","turbulence"].includes(event.target.value)) profilePanel.failed = false;
      this.update();
    };
    $("wx-opacity").oninput = () => this.draw();
    document.addEventListener("pointerdown", event => {
      if (!$("wx-panel").hidden && !event.target.closest("#wx-panel, #wx, .wx-slider, dialog, #atlas-tip")) {
        this.toggle(false);
        if (event.target.closest("#map")) {
          this.dismissed = true;
          setTimeout(() => { this.dismissed = false; }, 400);
        }
      }
    });
    document.addEventListener("keydown", event => {
      if (event.key !== "Escape" || document.querySelector("dialog[open], :popover-open")) return;
      if (!$("wx-panel").hidden || ruler?.active) {
        event.preventDefault();
        event.stopImmediatePropagation();
        if (ruler?.active) $("ruler-close").click();
        else $("wx-close").click();
      }
    }, true);
  }

  update() {
    updateServices();
    const save = flightPanel.saved, current = flightPanel.weather;
    const source = current && (current.live || !current.scripted) ? current : null;
    const slider = $("outlook-time");
    // Station labels, strikes, terrain, satellite and aircraft are observations
    // or static data. Only gridded model products justify a forecast control.
    const field = $("wx-field").value;
    const model = ["visibility","humidity","temp","spread","ice","thunder","turbulence"].includes(field)
      || $("wx-rain").checked || $("wx-wind").checked || this.pausedOptions?.["wx-wind"]
      || (plan.tab === "profile" && ["vis","rain","wind","freeze","ice","thunder","turbulence"]
        .some(id => $("wx-profile-"+id).checked || this.pausedOptions?.["wx-profile-"+id]));
    const available = !model ? 0 : forecastWeather(source,24) ? 24 : source && forecastWeather(source,1) ?
      Math.floor((1 - (source.elapsed % 1))*24 - .000001) : 0;
    $("outlook-row").hidden = !available;
    slider.max = available;
    if (!available) slider.value = 0;
    this.weather = forecastWeather(source,slider.valueAsNumber) || source;
    const wx = this.weather;
    if (!wx?.hours) slider.value = 0;
    $("outlook-end").textContent = "+" + available + " h";
    $("outlook-clock").textContent = wx ? (wx.next ? "Tomorrow " : "") + wx.time + (wx.hours ? " · +" + wx.hours + " h" : "") : "";
    slider.setAttribute("aria-valuetext", $("outlook-clock").textContent);
    $("outlook-now").disabled = !wx?.hours;
    const has = key => wx && [...wx.local.values()].some(r => r[key] != null);
    const vis = has("visibility"), rain = wx?.grid || has("precipitation"), rh = has("humidity");
    const wind = wx && !wx.noWind, grid = wx?.grid;
    const sky = wx && [...wx.stations.values()].some(s => s.sky);
    $("wx-status").textContent = current ? weatherLabel(current) : "Weather";
    $("wx-upload").textContent = save ? "Replace .dsg" : "Upload .dsg";
    $("wx-remove").hidden = !save;
    $("wx-note").textContent = current && !wx ? "Weather layers are unavailable during scripted missions." : "";
    $("wx-source-help").dataset.help = !current ? "Connect to Deadstick or upload a save for weather and airport services." :
      current.mixed ? "Saved regional data fills gaps in live weather." :
      current.live ? "Live weather takes priority over an uploaded save. Times use the game clock." :
      "The save provides regional weather. Connect for satellite imagery and lightning.";
    // Temporarily suspend observations that have no matching forecast.
    // Restore them when returning to Now, unless a different layer was picked.
    if (!this.pausedOptions || !source || this.lastSource !== !!source.live) this.pausedOptions = {};
    this.lastSource = !!source?.live;
    const enable = (id, allowed) => {
      const item = $(id);
      item.disabled = !allowed;
      if (!allowed) {
        if (wx?.hours && item.checked) this.pausedOptions[id] = true;
        item.checked = false;
      } else if (this.pausedOptions[id]) {
        item.checked = true;
        delete this.pausedOptions[id];
      }
    };
    const options = (id, availability) => {
      const select = $(id);
      for (const option of select.options) {
        if (option.value in availability) option.disabled = !availability[option.value];
      }
      if (select.selectedOptions[0]?.disabled) {
        if (wx?.hours) this.pausedOptions[id] = select.value;
        select.value = "";
      } else if (!select.value && this.pausedOptions[id] && availability[this.pausedOptions[id]]) {
        select.value = this.pausedOptions[id];
        delete this.pausedOptions[id];
      }
      select.disabled = ![...select.options].some(o => o.value && !o.disabled);
    };
    const ice = grid || wx && hasCover(wx);
    const thunder = has("thunderstorms") || has("lightningFrequency");
    options("wx-field", {visibility:vis, humidity:rh, temp:wx, ice:ice || source?.grid,
      cloud:grid, spread:has("dewC"), turbulence:wx, thunder});
    const hasPrices = field => [...flightPanel.airportData.costs.values()].some(c => c?.[field] != null);
    options("wx-airports", {visibility:vis, present:has("precipitation"), fuel:hasPrices("fuel"), landing:hasPrices("landing"),
      wind, density:wx, temp:wx, category:sky && vis, ceiling:sky});
    enable("wx-rain", rain);
    enable("wx-wind", wind);
    enable("wx-strikes", wx?.live && !wx.hours);
    enable("wx-profile-vis", vis);
    enable("wx-profile-rain", rain);
    enable("wx-profile-cloud", grid);
    enable("wx-profile-ice", ice);
    enable("wx-profile-freeze", wx);
    enable("wx-profile-wind", wind);
    enable("wx-profile-thunder", thunder);
    enable("wx-profile-turbulence", wind);
    $("profile-sources").hidden = !!wx;
    $("profile-upload").textContent = $("wx-upload").textContent;
    $("shading-help").dataset.help = this.shadingHelp($("wx-field").value);
    $("wx-buffer-row").hidden = $("wx-field").value !== "terrain";
    $("wx-opacity-row").hidden = !$("wx-field").value && !$("wx-rain").checked;
    $("level-row").hidden = !["terrain","ice","temp","turbulence"].includes($("wx-field").value) && !$("wx-wind").checked;
    this.draw();
    this.updateProfile();
  }

  shadingHelp(field) {
    if (field === "ice" && this.weather) {
      const {baseM,topM} = icingDeck(this.weather);
      const feet = m => intFormat.format(Math.round(m/.3048));
      const deck = feet(baseM) + "–" + feet(topM) + " ft MSL.";
      return this.weather.grid ? "Icing follows the live cloud layer at " + deck :
        "Forecast likelihood uses regional cloud cover and an assumed layer at " + deck;
    }
    return ({
      cloud: "Visible imagery by day and infrared by night use the game’s cloud texture.",
      thunder: "Warmer colors indicate greater relative lightning activity in the region.",
      turbulence: "Relative strength near the surface, estimated from wind and surveyed terrain only.",
      temp: "Air temperature at the altitude selected on the map.",
      humidity: "Regional humidity comes directly from the game. Some saves report zero across the island.",
      spread: "The difference between temperature and dew point at the regional reference elevation.",
      visibility: "Regional visibility is capped at 10 km.",
      terrain: "Terrain only. The level follows aircraft altitude when connected and cruise altitude otherwise."
    })[field] || "Choose a single field to shade the chart. Use the map sliders to adjust time or altitude where available.";
  }

  updateProfile() {
    for (const button of $("profile-options").querySelectorAll("[popovertarget]")) {
      const count = button.popoverTargetElement.querySelectorAll("input:enabled:checked").length;
      button.dataset.count = count || "";
    }
    this.profileVis = $("wx-profile-vis").checked;
    this.profileRain = $("wx-profile-rain").checked;
    if (plan.tab === "profile" && profilePanel.route) profilePanel.draw();
  }

  setAircraft(sample) {
    const next = sample ? Math.round(sample.feet / 50) * 50 : null;
    if (next === this.aircraftAltitude) return;
    this.aircraftAltitude = next;
    if (this.manualAltitude || $("wx-field").value !== "terrain") return;
    const now = performance.now();
    if (sample && now - this.lastTerrain < 1000) return;
    this.lastTerrain = now;
    this.draw();
  }

  syncFlight() {
    if (!this.manualAltitude && !$("level-row").hidden && this.altitude !== flightPanel.settings?.altitude) this.draw();
  }

  key(name, entries = [], symbol) {
    const row = element("div");
    if (symbol) row.append(icon(symbol));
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
    const level = $("overlay-level");
    const live = field === "terrain" && Number.isFinite(this.aircraftAltitude);
    this.altitude = this.manualAltitude ? level.valueAsNumber : live ? this.aircraftAltitude : flightPanel.settings?.altitude;
    if (!Number.isFinite(this.altitude) && field !== "terrain") this.altitude = level.valueAsNumber;
    if (Number.isFinite(this.altitude)) level.value = this.altitude;
    this.altitudeSource = this.manualAltitude ? "Selected" : live ? "Aircraft" : "FPL cruise";
    const altitude = Number.isFinite(this.altitude) ? intFormat.format(this.altitude) : "—";
    $("level-readout").textContent = altitude;
    level.setAttribute("aria-valuetext", altitude + " ft MSL");
    const reset = live ? "Aircraft" : "FPL";
    $("level-auto").querySelector("span").textContent = reset;
    $("level-auto").title = live ? "Use aircraft altitude" : "Use FPL cruise altitude";
    $("level-auto").setAttribute("aria-label", $("level-auto").title);
    $("level-auto").disabled = !this.manualAltitude;
    if (field === "terrain") {
      if (Number.isFinite(this.altitude)) {
        this.hazards(this.altitude, Number($("wx-buffer").value), alpha);
      } else {
        this.key("FPL cruise altitude unavailable");
      }
    }
    if (this.weather) {
      const regional = rain && !this.weather.grid;
      if (regional || field === "visibility" || field === "humidity") this.regions(field, regional, alpha);
      drawAtmosphere(this, field, alpha);
      drawLightning(this);
      if ($("wx-wind").checked) {
        if (!profilePanel.terrain && !profilePanel.loading && !profilePanel.failed) profilePanel.load();
        drawWind(this);
      }
    }
    if ($("wx-runways").checked) this.centerlines();
    if (airportMode) this.badges(airportMode);
    moving?.showRangeKey();
    const key = $("map-key");
    const snapshot = this.weather && (rain || field && field !== "terrain" || $("wx-wind").checked ||
      $("wx-strikes").checked || airportMode && !["landing","fuel"].includes(airportMode));
    $("toggle-key").querySelector("span").textContent = snapshot && $("outlook-row").hidden ? "Legend · " + weatherLabel(this.weather) : "Legend";
    $("layer-key").hidden = !key.childElementCount;
    $("wx").classList.toggle("enabled", !!key.childElementCount || !!$("wx-options").querySelector("input:checked:enabled"));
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
      const tint = ["humidity","visibility"].includes(field) && fieldColor(field, region[field]);
      if (tint) {
        const clear = field === "visibility" && region.visibility >= 10000;
        profileSvg("rect", {...rect, fill: tint, opacity: opacity * (clear ? .25 : .88)}, svg);
        if (field === "humidity") humidity.add(Math.round(region.humidity));
      }
      const wet = rain && precip(region);
      if (!wet) continue;
      wetCount++;
      const size = wet.symbols.length > 1 ? 48 : 33;
      const pattern = profileSvg("pattern", {id: "wet-" + wetCount, patternUnits: "userSpaceOnUse", width: size, height: size}, defs);
      profileSvg("rect", {width: size, height: size, fill: wet.color, opacity: tint ? .37 : .74}, pattern);
      precipSymbols(pattern, wet.symbols, size / 2, size / 2, 16);
      profileSvg("rect", {...rect, fill: "url(#wet-" + wetCount + ")", opacity: Math.min(1, opacity * 1.3)}, svg);
    }
    L.svgOverlay(svg, bounds, {pane: "chartShading", interactive: false}).addTo(this.overlay);
    if (field === "visibility") this.key("Visibility · km", VIS_BINS.map(([,c,t]) => [c,t]));
    if (field === "humidity") {
      if (humidity.size === 1) this.key("Relative humidity · " + [...humidity][0] + "% across all reporting regions");
      else this.key("Humidity · %", RH_BINS.map(([,c,t]) => [c,t]));
    }
    if (rain) this.rainKey(wetCount > 0);
  }

  rainKey(wet) {
    if (!wet) return this.key("No reported precipitation");
    this.key("Precipitation", Object.entries(RAIN_COLORS).map(([label, c]) => [c, label]));
    const row = element("div");
    for (const [name, symbol] of Object.entries(WEATHER_ICONS)) {
      const entry = element("span");
      entry.append(icon(symbol), name[0].toUpperCase() + name.slice(1));
      row.append(entry);
    }
    $("map-key").append(row);
  }

  badges(mode) {
    const labels = [];
    for (const entry of this.airports) {
      const a = entry.group.airport;
      const point = navPoint(a);
      const item = stationBadge(mode, this.weather?.regionAt(point), flightPanel.airportData.costs.get(a.name)) ||
        weatherBadge(mode,this.weather,point);
      if (item) labels.push({entry, item});
    }
    const title = {visibility: "Airport visibility", fuel: "Fuel · $/L", landing: "Listed landing fee", present: "Present weather"};
    if (mode === "present") {
      if (!$("wx-rain").checked) this.rainKey(labels.length > 0);
    }
    else if (mode === "category") this.key(BADGE_NAMES.category,Object.entries(CATEGORY_COLORS).map(([k,c])=>[c,k]));
    else this.key(title[mode] || BADGE_NAMES[mode]);
    if (!labels.length && mode !== "present") this.notes.push("No matching airport reports.");
    // Retain the lowest visibility and cheapest fuel when labels would overlap.
    const score = ({entry: {group: {airport: a}}}) => mode === "visibility" ?
      this.weather.regionAt(navPoint(a)).visibility : flightPanel.airportData.costs.get(a.name)?.[mode] ?? 0;
    if (mode !== "present") labels.sort((a,b) => score(a) - score(b));
    const occupied = [];
    for (const {entry, item} of labels) {
      const a = entry.group.airport;
      const p = map.latLngToContainerPoint(entry.position);
      const width = map.getSize().x;
      if (p.x < 0 || p.x > width || p.y < 0 || p.y > map.getSize().y) continue;
      const offset = [51, -51].find(d => p.x + d >= 45 && p.x + d <= width - 45 &&
        !occupied.some(q => Math.abs(q.x - p.x - d) < 91 && Math.abs(q.y - p.y) < 24));
      if (!offset) continue;
      const left = offset < 0;
      occupied.push({x: p.x + offset, y: p.y});
      const node = element("span", undefined, "wx-label");
      node.append(element("small", a.ident));
      if (item.symbols) node.append(...item.symbols.map(icon));
      else node.append(item.text);
      node.style.backgroundColor = item.color;
      if (["#edac00","#dc8c09"].includes(item.color)) node.style.color = "#102546";
      if (left) node.style.transform = "translateX(-100%)";
      const badgeIcon = L.divIcon({html: node, iconSize: [0,0], iconAnchor: [left ? 8 : -8, 11], className: "wx-marker"});
      // The printed chart has transparent hit targets at nearby facilities.
      // Place visible labels above them, below the draggable ruler points.
      const marker = L.marker(entry.position, {icon:badgeIcon, title: a.name + " · " + item.title,
        zIndexOffset: 800, keyboard: false});
      marker.on("click", () => {
        if (ruler.active) return;
        this.toggle(false);
        // When the entire chart fits, maxBounds can prevent Leaflet from
        // panning a tall airport card into view. Reuse search's close-up.
        if (map.getSize().x < 680 || map.getZoom() <= map.getBoundsZoom(bounds)) navigate(entry, a);
        else openFacility(entry, a);
        if (!["fuel","landing"].includes(mode)) $("airport-tab-weather").click();
      });
      marker.addTo(this.overlay);
    }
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
    this.key(this.altitudeSource + " · " + intFormat.format(altitude) + " ft MSL",
      [["#ee0f20","At or above"],["#ffd000","Within " + intFormat.format(caution) + " ft below"]]);
    this.key("Hatching · No survey");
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
  }

  profile(svg, box, x, legs) {
    this.spans = this.weather && (this.profileVis || this.profileRain) ? this.weather.sections(legs) : [];
    const gridRain = this.profileRain && Boolean(this.weather?.grid);
    profileBands(svg, this.spans, box, x, this.profileVis, this.profileRain && !gridRain, gridRain, $("wx-profile-thunder").checked);
    this.profileReadout();
  }

  profileReadout(nm) {
    const node = $("profile-weather");
    if (flightPanel.weather?.scripted && !flightPanel.weather.live) {
      node.hidden = false;
      node.textContent = "Weather layers unavailable during scripted missions.";
      return;
    }
    node.hidden = !this.weather || nm == null;
    if (node.hidden) {
      node.replaceChildren();
      return;
    }
    const labels = [];
    const p = ProfileTerrain.position(profilePanel.legs, nm);
    const ft = profilePanel.profile && profileHeight(profilePanel.profile.path,nm);
    const pixel = gridPixel(this.weather.grid,p);
    if (pixel && $("wx-profile-cloud").checked) {
      const feet = m => intFormat.format(Math.round(m/.3048));
      labels.push(pixel.cloud > 0 ? feet(this.weather.grid.baseM)+"–"+feet(this.weather.grid.topM)+" ft MSL" : "No cloud");
    }
    if (Number.isFinite(ft)) {
      if ($("wx-profile-wind").checked) {
        const {east,north} = this.weather.at(p,ft);
        const knots = Math.round(Math.hypot(east,north));
        labels.push(knots ? NavData.pad3((Math.atan2(-east,-north)*180/Math.PI+360)%360) + "° / " + knots + " kt" : "Calm");
      }
      if ($("wx-profile-ice").checked) {
        const {baseM,topM} = icingDeck(this.weather);
        const risk = iceRisk(this.weather,p);
        if (risk > 0 && ft*.3048 > baseM && ft*.3048 < topM)
          labels.push(this.weather.grid ? "In icing zone" : "Icing · "+["","Low","Low–medium","Elevated","High"][risk]);
      }
      if ($("wx-profile-turbulence").checked) {
        const strength = turbulenceStrength(this.weather,p,ft,profilePanel.terrain);
        if (strength != null) labels.push("Turbulence · " + (strength <= 0 ? "None" :
          strength < 1 ? "Low" : strength < 4 ? "Moderate" : strength < 16 ? "Elevated" : "High"));
      }
    }
    const region = this.weather.regionAt(p);
    if (pixel && this.profileRain) {
      const level = PRECIP_SCALE.filter(([start]) => pixel.rain >= start).length;
      labels.push(pixel.rain > .2 ? "Precipitation · " + level + "/5" : "No precipitation");
    }
    if ($("wx-profile-thunder").checked) {
      const risk = thunderRisk(region);
      if (risk != null) labels.push("Thunderstorms · " + (risk ? THUNDER_SCALE[risk-1][2] : "None"));
    }
    if (this.profileVis) labels.push(shortVisibility(region?.visibility) || "Visibility unavailable");
    if (this.profileRain && !this.weather.grid) labels.push(precip(region)?.text ||
      (region?.precipitation === "None" ? "No precipitation" : "Precipitation unavailable"));
    node.hidden = !labels.length;
    node.textContent = labels.join("   ·   ");
  }
}
