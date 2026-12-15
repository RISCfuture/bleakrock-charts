"use strict";

// A live feed may be missing a channel without invalidating the rest. Never
// synthesize cloud detail from regional parameters or treat missing as clear.
function readGrid(data) {
  if (!data) return null;
  const {width, height, baseM, topM, threshold} = data;
  if (![width,height].every(v => Number.isInteger(v) && v > 0 && v <= 512) ||
      ![baseM, topM, threshold].every(Number.isFinite) || topM <= baseM ||
      threshold < 0 || threshold > 1) return null;
  try {
    const channel = b64 => {
      if (typeof b64 !== "string" || b64.length > 350000) throw new Error("Invalid image");
      const bytes = atob(b64);
      if (bytes.length !== width*height) throw new Error("Wrong dimensions");
      const out = new Uint8Array(bytes.length);
      for (let i = 0; i < out.length; i++) out[i] = bytes.charCodeAt(i);
      return out;
    };
    return {width,height,baseM,topM,threshold,cloud:channel(data.cloud),rain:channel(data.rain)};
  } catch { return null; }
}

function gridPixel(grid, point) {
  if (!grid) return null;
  const x = Math.floor((point.x / 256000 + .5) * grid.width);
  const y = Math.floor((point.z / 256000 + .5) * grid.height);
  if (x < 0 || x >= grid.width || y < 0 || y >= grid.height) return null;
  const index = y * grid.width + x;
  return {cloud:grid.cloud[index]/255, rain:grid.rain[index]/255};
}

function liveWeather(raw, position, saved) {
  if (raw?.v !== 1 || !Number.isFinite(raw.elapsed) || raw.elapsed < 0 ||
      !Array.isArray(raw.regions)) return null;
  const minutes = Math.floor(raw.elapsed * 1440);
  const wx = Object.assign(Object.create(SavedWeather.prototype), {
    live:true, elapsed:raw.elapsed, time:SavedWeather.clock(minutes), position,
    local:new Map(), stations:new Map(), regions:[], outlook:new Map(), briefings:new Map(),
    grid:readGrid(raw.grid), turbulence:raw.turbulence,
    strikes:Array.isArray(raw.strikes) ? raw.strikes.filter(s =>
      [s.x,s.z,s.ageSeconds].every(Number.isFinite) && s.ageSeconds >= 0 && s.ageSeconds <= 120) : [],
    scripted:raw.scripted && [raw.scripted.east,raw.scripted.north].every(Number.isFinite) ? raw.scripted : null
  });
  wx.isScripted = Boolean(raw.isScripted);
  for (const [name] of SavedWeather.areas) {
    const r = raw.regions.find(item => item?.name === name);
    const fallback = saved?.local.get(name);
    if (!r || ![r.x,r.z,r.baseC,r.kt].every(Number.isFinite) || r.kt < 0 || r.kt > 200 ||
        r.baseC < -80 || r.baseC > 65) return null;
    const {x,y,z,baseC,kt,cloud} = r;
    wx.regions.push({x,y,z,baseC,kt});
    wx.outlook.set(name,r);
    const region = {baseC,dewC:r.dewC,humidity:r.humidity,visibility:SavedWeather.visibility(cloud?.AerosolDensity),
      precipitation:SavedWeather.precipitation(cloud?.RainIntensity,baseC),
      thunderstorms:SavedWeather.thunderstorms(cloud)};
    for (const key of Object.keys(region)) {
      if (region[key] == null && fallback?.[key] != null) {
        region[key] = fallback[key];
        wx.mixed = true;
      }
    }
    region.cover = cloud?.sky;
    region.lightningFrequency = cloud?.LightingFrequency;
    wx.local.set(name,region);
  }
  for (const item of raw.airports || []) {
    if (!item?.name) continue;
    wx.stations.set(item.name,item);
    wx.briefings.set(item.name,SavedWeather.briefing(item,minutes));
  }
  // Older Connect snapshots only carry sky classes at reporting stations.
  // Aggregate those by region before dropping observations from future hours.
  for (const [name, w, e, s, n] of SavedWeather.areas) {
    const stations = [...wx.stations.values()].filter(p => p.x > w && p.x < e && p.z > s && p.z < n);
    const representative = field => {
      const levels = stations.map(p => SKY_COVER.indexOf(p[field])).filter(i => i >= 0).sort((a,b) => a-b);
      return SKY_COVER[levels[Math.floor(levels.length / 2)]];
    };
    const region = wx.local.get(name);
    region.cover ??= representative("sky");
    region.nextCover = representative("nextSky");
  }
  return wx;
}

// Forecasts never feed the navlog or replace the selected aircraft snapshot.
// Use the two actual days of curves and their respective daily presets only.
function forecastWeather(source, hours) {
  if (!hours) return source;
  if (!source || source.scripted || source.isScripted || hours < 0 || hours > 24) return null;
  const elapsed = source.elapsed + hours/24;
  const day = elapsed % 1;
  const next = Math.floor(elapsed) > Math.floor(source.elapsed);
  const view = Object.assign(Object.create(SavedWeather.prototype),source,{
    elapsed,time:SavedWeather.clock(Math.floor(elapsed*1440)),hours,next,
    deck:source.grid && {baseM:source.grid.baseM,topM:source.grid.topM},
    grid:null,strikes:[],regions:[],local:new Map(),stations:new Map(),briefings:new Map()
  });
  const curve = keys => {
    try { return SavedWeather.temperature(keys,day); } catch { return null; }
  };
  for (const [i,[name]] of SavedWeather.areas.entries()) {
    const r = source.outlook.get(name);
    if (!r) return null;
    const baseC = curve(next ? r.nextTemperature : r.temperature);
    const cloud = next ? r.nextCloud : r.cloud;
    if (!Number.isFinite(baseC) || !cloud) return null;
    const kt = next ? r.nextKt : source.regions[i].kt;
    if (!Number.isFinite(kt)) view.noWind = true;
    view.regions.push({...source.regions[i], baseC,kt:kt ?? 0});
    const cover = cloud.sky ?? cloud._Metar ?? (next ? source.local.get(name)?.nextCover : source.local.get(name)?.cover);
    view.local.set(name,{baseC,cover,lightningFrequency:cloud.LightingFrequency,dewC:curve(next ? r.nextDew : r.dew),humidity:curve(next ? r.nextRh : r.rh),
      visibility:SavedWeather.visibility(cloud.AerosolDensity),
      precipitation:SavedWeather.precipitation(cloud.RainIntensity,baseC),
      thunderstorms:SavedWeather.thunderstorms(cloud)});
  }
  if (next) for (const [name,item] of source.stations) {
    if (item.nextSky) view.stations.set(name,{sky:item.nextSky});
  }
  return view;
}

function airportData(snapshot, saved) {
  const costs = new Map(saved?.costs);
  const services = new Map(saved?.services);
  for (const [name,record] of Object.entries(snapshot?.airports || {})) {
    if (!record || typeof record.discovered !== "boolean") continue;
    const old = costs.get(name);
    const flags = Array.isArray(record.services) ? record.services : services.get(name)?.services;
    services.set(name,{discovered:record.discovered,services:flags,live:true});
    costs.set(name,{
      landing:Number.isFinite(record.landing) ? record.landing : old?.landing,
      fuel:flags && !flags.includes("fuel") ? null : Number.isFinite(record.fuel) ? record.fuel : old?.fuel
    });
  }
  return {services,costs};
}

// Use the same AWC cutoffs for combined categories and single readings.
function categoryForLimits(ceilingFt, visibilityM) {
  const mi = visibilityM / 1609.344;
  if (ceilingFt < 500 || mi < 1) return "LIFR";
  if (ceilingFt < 1000 || mi < 3) return "IFR";
  return ceilingFt <= 3000 || mi <= 5 ? "MVFR" : "VFR";
}

// Only broken and overcast define a ceiling.
// No green/VFR reports on the basis of visibility alone.
function flightCategory(wx, fieldFt) {
  if (!["CLR","FEW","SCT","BKN","OVC"].includes(wx.sky)) return null;
  const deck = ["BKN","OVC"].includes(wx.sky);
  if (deck && !Number.isFinite(wx.baseM)) return null;
  const ft = deck ? Math.max(0,wx.baseM/.3048 - fieldFt) : Infinity;
  const category = Number.isFinite(wx.visibility) ? categoryForLimits(ft, wx.visibility) : null;
  return {ft,category};
}

function preferredRunway(wx) {
  if (!wx || wx.calm || !wx.runways.length) return null;
  const best = [...wx.runways].sort((a,b) => b.head - a.head)[0];
  return best.head >= .5 ? best : null;
}

// Pressure is standard in this game. Invert the ISA density curve using the
// same atmosphere and lapse rate as the simulator's performance tables.
function densityAltitude(ft, tempC) {
  const ratio = (1 - 6.8753498e-6 * ft) ** 5.2561 * 288.15 / (273.15 + tempC);
  return (1 - ratio ** (1 / 4.2561)) / 6.8753498e-6;
}

function groundAt(terrain, {x,z}) {
  if (!terrain) return null;
  const {west,south,width,height,step} = terrain.meta;
  const i = Math.floor((x-west)/step), j = Math.floor((z-south)/step);
  if (i<0 || i>=width || j<0 || j>=height) return null;
  const v = terrain.cells[j*width+i];
  return v & 0x8000 ? null : v;
}

const SKY_COVER = ["CLR","FEW","SCT","BKN","OVC"];

// Only relative guidance. These are the World2 deck and roll-off settings
// read from the stock demo. Use the actual volume/coefficients when available.
const STOCK_DECK = {baseM:2000, topM:7000};
const STOCK_WIND = {windSpeedRollOff:4, heightRollOff:120, blendWindMaxHeight:2000, maxGustPeakFrac:.6, fixedStep:.01};
function icingDeck(wx) {
  return wx.grid || wx.deck || STOCK_DECK;
}

function hasCover(wx) {
  return [...wx.local.values()].some(r => SKY_COVER.includes(r.cover));
}

function iceRisk(wx, p) {
  // Current game icing is binary, determined by the cloud texture. Forecasts
  // have no texture. Use regional cloud extent to rank encounter likelihood.
  if (wx.grid) {
    const pixel = gridPixel(wx.grid,p);
    return pixel ? (pixel.cloud > wx.grid.threshold ? 4 : 0) : null;
  }
  const index = SKY_COVER.indexOf(wx.regionAt(p)?.cover);
  return index < 0 ? null : index;
}

function thunderRisk(region) {
  // LightningController rolls against this value every time its random
  // timer fires. These bands are relative activity, never hourly probabilities.
  const rate = region?.lightningFrequency;
  if (Number.isFinite(rate)) return rate <= 0 ? 0 : rate <= 5 ? 1 : rate < 25 ? 2 : 3;
  if (!region?.thunderstorms) return null;
  if (region.thunderstorms === "No") return 0;
  if (region.thunderstorms === "Possible") return 1;
  return region.precipitation?.startsWith("Heavy") ? 3 : 2;
}

function turbulenceStrength(weather, point, ft, terrain) {
  const cfg = weather?.turbulence || STOCK_WIND, ground = groundAt(terrain,point);
  if (!cfg || ground == null || ft < ground || weather.noWind) return null;
  const h = (ft-ground) * .3048;
  const speed = weather.scripted ? Math.hypot(weather.scripted.east, weather.scripted.north) :
    weather.blend(point.x,405+ft*.3048,point.z).kt;
  const s = speed / 1.943844 * (1-cfg.fixedStep) *
    (.85 + .15 * Math.min(1,h/Math.max(.1,cfg.blendWindMaxHeight)));
  const f = Math.min(1,h/Math.max(.1,s/Math.max(.1,cfg.windSpeedRollOff)*Math.max(.1,cfg.heightRollOff)));
  // Relative energy of wind perturbations in the surface layer. No claim
  // of calibrated EDR or a forecast of individual turbulence events.
  const amplitude = s*(.92+.08*f)*cfg.maxGustPeakFrac*(1-f);
  return Number.isFinite(amplitude) ? amplitude * amplitude : null;
}
