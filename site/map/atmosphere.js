"use strict";

// These are palettes for the game's dimensionless channels, not dBZ values
// or METAR sky classes. A return is active only above the game's 0.2 cutoff.
const PRECIP_SCALE = [
  [.2,"#16a98c","Weak"], [.4,"#168343",""], [.55,"#f2cd14",""],
  [.7,"#ff7400",""], [.85,"#ca1837","Strong"]
];
const ICE_SCALE = [[1,"#91d7f3","Low"],[2,"#349edb",""],[3,"#1653bc",""],[4,"#482e9e","High"]];
const THUNDER_SCALE = [[1,"#f9d139","Possible"],[2,"#ef7a16","Elevated"],[3,"#c11e44","High"]];
const TURBULENCE_SCALE = [[0,"#fde494","Low"],[1,"#ec9e39",""],[4,"#d45525",""],[16,"#9c2452","High"]];
const IR_SCALE = [
  [-85,"#8c163f"],[-75,"#e73822"],[-65,"#ffad14"],[-55,"#f8ec25"],
  [-50,"#34c972"],[-45,"#22d9e7"],[-35,"#2477e5"],[-34.9,"#fafcff"],[0,"#8e99a6"],[25,"#404854"]
];
const TEMP_SCALE = [
  [-30,"#673ba2"], [-20,"#3458c4"], [-10,"#218fc7"], [0,"#3ed3c3"],
  [10,"#e3dc5a"], [20,"#f48b22"], [30,"#c1224b"]
];
const SPREAD_SCALE = [[0,"#7127ad"], [2,"#2561b2"], [5,"#149a96"], [10,"#d6a639"]];
function rainColor(value) {
  return value > .2 ? PRECIP_SCALE.findLast(([start]) => value >= start)[1] : "transparent";
}

function turbulenceColor(strength) {
  return strength > 0 ? TURBULENCE_SCALE.findLast(([min]) => strength >= min)[1] : null;
}

function satelliteDay(weather) {
  const day = weather.elapsed % 1;
  return day >= .2395 && day < .74;
}

// Simulate the two satellite products from the actual cloud texture. Texture
// density sets translucency. Daylight gives the illuminated edge relief.
// At night use the game lapse rate at the deck top for IR enhancement.
function satellitePixel(weather, p, amount) {
  const {grid} = weather;
  const day = weather.elapsed % 1;
  if (!satelliteDay(weather)) {
    // Thin clouds transmit part of the warmer background. Mix radiances
    // before enhancing cold tops, since the game has just one cloud height.
    const airK = 273.15 + weather.blend(p.x,405 + grid.topM,p.z).baseC;
    const topK = airK - grid.topM / .3048 * .003;
    const transmit = Math.exp(-5.5*amount);
    const brightness = (transmit * airK**4 + (1-transmit) * topK**4) ** .25;
    return weatherTint(IR_SCALE, brightness - 273.15);
  }
  const dx = Math.cos(Math.PI * (day-.2395)/(.74-.2395)) * 750;
  const light = gridPixel(grid,{x:p.x+dx,z:p.z-550})?.cloud ?? amount;
  const shadow = gridPixel(grid,{x:p.x-dx,z:p.z+550})?.cloud ?? amount;
  const luminance = Math.max(110,Math.min(255,172+105*Math.sqrt(amount)+160*(shadow-light)));
  const channel = extra => Math.min(255,Math.round(luminance+extra)).toString(16).padStart(2,"0");
  return "#" + channel(0)+channel(5)+channel(12);
}

function weatherTint(scale, value) {
  if (!Number.isFinite(value)) return null;
  const [start, color] = scale.findLast(([start]) => value >= start) || scale[0];
  if (start >= value || start === scale.at(-1)[0]) return color;
  const [end, next] = scale.find(([start]) => value < start);
  const t = (value - start) / (end - start);
  const a = parseInt(color.slice(1), 16), b = parseInt(next.slice(1), 16);
  let rgb = 0;
  for (const shift of [16, 8, 0]) {
    rgb |= Math.round(((a >> shift) & 255) * (1-t) + ((b >> shift) & 255) * t) << shift;
  }
  return "#" + rgb.toString(16).padStart(6, "0");
}

// Each raster is anchored on the simulator grid rather than the current
// viewport. Canvas rows run north to south, unlike the raw texture and DEM.
function atmospherePixels(weather, field, ft, terrain, bounds) {
  const {grid} = weather;
  const step = field === "temp" ? 1000 : field === "turbulence" ? 256 : 500;
  const west = Math.floor(bounds.west / step) * step, north = Math.ceil(bounds.north / step) * step;
  const width = Math.ceil((bounds.east - west) / step), height = Math.ceil((north - bounds.south) / step);
  const pixels = new Uint8ClampedArray(4 * width * height);
  const extent = {west,north,south:north - height * step,east:west + width * step};
  let painted = false;
  for (let j = 0; j < height; j++) {
    const z = north - (j+.5)*step;
    for (let i = 0; i < width; i++) {
      const x = west + (i+.5)*step;
      const p = {x,z};
      let tint, opacity = 255;
      if (field === "temp") {
        const {baseC} = weather.blend(x,405 + ft*.3048,z);
        tint = weatherTint(TEMP_SCALE, baseC - 3 * ft / 1000);
      } else if (field === "spread") {
        // The game reports both values at regional reference elevation.
        // It supplies no altitude adjustment for the dew point.
        const area = weather.regionAt(p);
        if (!Number.isFinite(area?.dewC) || !Number.isFinite(area.baseC)) continue;
        tint = weatherTint(SPREAD_SCALE, area.baseC - area.dewC);
      } else if (field === "turbulence") {
        if (!weather.regionAt(p)) continue;
        tint = turbulenceColor(turbulenceStrength(weather,p,ft,terrain));
      } else if (field === "thunder") {
        tint = THUNDER_SCALE[thunderRisk(weather.regionAt(p))-1]?.[1];
      } else if (field === "ice") {
        const deck = icingDeck(weather);
        if (ft*.3048 <= deck.baseM || ft*.3048 >= deck.topM) continue;
        tint = ICE_SCALE[iceRisk(weather,p)-1]?.[1];
      } else {
        const sample = gridPixel(grid,p);
        if (!sample) continue;
        if (field === "cloud" && sample.cloud > 0) {
          tint = satellitePixel(weather,p,sample.cloud);
          opacity = Math.round(255 * (1 - Math.exp(-5.5*sample.cloud)));
        } else if (field === "precip-grid" && sample.rain > .2) tint = rainColor(sample.rain);
      }
      if (!tint) continue;
      const color = parseInt(tint.slice(1),16), k = 4*(j*width+i);
      pixels[k] = color >> 16;
      pixels[k+1] = (color >> 8) & 255;
      pixels[k+2] = color & 255;
      pixels[k+3] = opacity;
      painted = true;
    }
  }
  return {width,height,pixels,extent,painted};
}

// Reuse expensive surfaces across pan, zoom and opacity changes. Keep only
// the latest altitude per field and let old snapshots be garbage-collected.
const atmosphereCache = new WeakMap();

function atmosphereLayer(layers, field, opacity) {
  const {weather, altitude} = layers;
  const ft = ["temp","ice","turbulence"].includes(field) ? altitude : null;
  const terrain = field === "turbulence" ? profilePanel.terrain : null;
  let cache = atmosphereCache.get(weather);
  if (!cache) atmosphereCache.set(weather, cache = new Map());
  let entry = cache.get(field);
  if (!entry || entry.ft !== ft || entry.terrain !== terrain || entry.bounds !== nav.bounds) {
    const {width,height,pixels,extent,painted} = atmospherePixels(weather,field,ft,terrain,nav.bounds);
    entry = {bounds:nav.bounds,ft,terrain};
    if (painted) {
      const canvas = element("canvas");
      canvas.width = width;
      canvas.height = height;
      const ctx = canvas.getContext("2d"), image = ctx.createImageData(width,height);
      image.data.set(pixels);
      ctx.putImageData(image,0,0);
      entry.url = canvas.toDataURL();
      entry.extent = L.latLngBounds(mapPoint({x:extent.west,z:extent.south}), mapPoint({x:extent.east,z:extent.north}));
    }
    cache.set(field,entry);
  }
  if (!entry.url) return false;
  const pixelated = ["spread"].includes(field);
  L.imageOverlay(entry.url, entry.extent, {
    className: "wx-" + field + (pixelated ? " wx-raster" : "") +
      (field === "cloud" && !satelliteDay(weather) ? " infrared" : ""), pane:"chartShading", opacity, interactive:false
  }).addTo(layers.overlay);
  return true;
}

function drawAtmosphere(layers, field, alpha) {
  if (!layers.weather) return;
  const wx = layers.weather, {grid,noWind} = wx;
  const ft = layers.altitude, level = Number.isFinite(ft) ? ft.toLocaleString("en-US") + " ft MSL" : null;
  const key = (name, scale) => layers.key(name, scale.map(([step,tint,label = String(step)]) => [tint,label]));
  if (field === "cloud" && grid) {
    const day = satelliteDay(wx);
    if (!atmosphereLayer(layers,field,Math.min(1,alpha * 1.55))) layers.key("No clouds in the current grid");
    else if (day) layers.key("Satellite · Simulated visible", [["#b1b9c5","Thin"],["#ffffff","Dense"]]);
    else key("Satellite · Simulated IR · °C", IR_SCALE.filter(([t])=>[-75,-65,-55,-45,-35,0].includes(t)).reverse());
  } else if (field === "ice" && level) {
    if (grid || hasCover(wx)) {
      const painted = atmosphereLayer(layers,field,alpha);
      if (!painted) layers.key("No icing indicated · " + level);
      else if (grid) layers.key("Icing · " + level, [[ICE_SCALE.at(-1)[1],"In cloud"]]);
      else key("Icing likelihood · " + level, ICE_SCALE);
    } else layers.key("Icing forecast unavailable");
  } else if (field === "thunder") {
    if (atmosphereLayer(layers,field,alpha)) key("Thunderstorm potential", THUNDER_SCALE);
    else layers.key("No thunderstorms indicated");
  } else if (field === "temp" && level) {
    atmosphereLayer(layers,field,alpha);
    key("Temperature · °C · " + level, TEMP_SCALE);
  } else if (field === "spread") {
    atmosphereLayer(layers,field,alpha);
    key("Regional temperature − dew point · °C", SPREAD_SCALE);
  } else if (field === "turbulence" && level) {
    if (noWind) layers.key("Turbulence forecast unavailable");
    else if (!profilePanel.terrain) {
      layers.key(profilePanel.failed ? "Terrain unavailable" : "Loading terrain…");
      if (!profilePanel.loading && !profilePanel.failed) profilePanel.load();
    } else {
      if (atmosphereLayer(layers,field,alpha)) key("Turbulence · " + level, TURBULENCE_SCALE);
      else layers.key("No surface turbulence indicated · " + level);
    }
  }
  if (grid && $("wx-rain").checked) {
    if (atmosphereLayer(layers,"precip-grid",Math.min(1,alpha*1.3))) key("Precipitation",PRECIP_SCALE);
    else layers.key("No precipitation in the current grid");
  }
}
