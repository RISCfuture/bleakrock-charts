"use strict";

// Saved snapshots only. Keep the derived weather separate from shareable flight
// settings. No profile names, game objects or raw career data survive parsing.
class SavedWeather {
  // World2, build 27120041. MapRegion.CalculateCentroid averages polygon vertices.
  // Only the 11 land regions are in WeatherController.mapRegions. Source drift
  // depends on running time since the world loaded and is absent from saves.
  static centers = [
    ["Autumn", -44500, -44500], ["Wetlands", -44500, -10000],
    ["Valley", -44500, 15000], ["Glacial Coast", -44500, 44500],
    ["Snowy", 0, 52000], ["HardSlope", 0, 25000], ["WildFlower", 44500, -17500],
    ["HardSlope2", 44500, 15000], ["Bleak", 44500, 47000],
    ["Snowy Dense", 0, -12500], ["Tundra", 19500, -49500]
  ];

  static parse(text) {
    // Easy Save can emit bare nonfinite floats, including in unrelated ocean
    // curves. Preserve quoted strings and let validation reject missing inputs.
    const normalized = text.replace(/^\uFEFF/, "").replace(/"(?:[^"\\]|\\.)*"|-?\b(?:NaN|Infinity)\b/g,
      token => token.startsWith('"') ? token : "null");
    return new SavedWeather(JSON.parse(normalized));
  }

  static temperature(keys, time) {
    // Unity AnimationCurve with distinct outgoing and incoming tangents.
    if (!Array.isArray(keys) || keys.length < 2 || keys[0]?.time !== 0 || keys.at(-1)?.time !== 1 ||
        !keys.every((p, i) => p && [p.time, p.value, p.inTangent, p.outTangent].every(Number.isFinite) &&
          (!i || keys[i - 1].time < p.time))) throw new Error("Missing temperature curve");
    const j = keys.findIndex(point => point.time > time);
    const a = keys[j - 1], b = keys[j], length = b.time - a.time;
    const t = (time - a.time) / length, u = 1 - t;
    return u*u*((1 + 2*t)*a.value + t*length*a.outTangent) +
      t*t*((1 + 2*u)*b.value - u*length*b.inTangent);
  }

  static introWind(missions) {
    // World2 WeatherRailRoad. These are the controller's targets in m/s toward
    // the given grid bearing. The briefing's upcoming forecast is independent.
    const targets = [[0, 1], [45, 3], [90, 5], [90, 7], [90, 2], [90, 1]];
    if (!Array.isArray(missions)) throw new Error("Missing scripted wind");
    const active = missions.find(m => m.isMissionActive && !m.isMissionCompleted);
    const previous = missions.findLast(m => m.isMissionCompleted);
    const index = active ? active.introWeatherIndexStart : previous ? previous.introWeatherIndexEnd : 0;
    if (!Number.isInteger(index) || !targets[index]) throw new Error("Unknown scripted wind");
    const [degrees, speed] = targets[index], angle = degrees * Math.PI / 180;
    return {east: Math.sin(angle) * speed * 1.94384, north: Math.cos(angle) * speed * 1.94384};
  }

  constructor(save) {
    const record = key => save?.[key]?.value;
    const profile = record("SaveProfile");
    const elapsed = record("GameTime:GameTime")?.ElapsedTimeInternal;
    const scripted = record("WeatherRailRoad:WeatherController")?.weatherRailRoadActive;
    if (!profile || profile.NewGame || !Number.isFinite(elapsed) || elapsed < 0 ||
        typeof scripted !== "boolean") throw new Error("Incomplete career save");
    const {x, z} = profile.PlayerPosition || {};
    if (![x, z].every(Number.isFinite)) throw new Error("Missing position");
    this.position = {x, z};
    const day = elapsed % 1, mins = Math.floor(day * 1440);
    const pad = v => String(v).padStart(2, "0");
    this.time = pad(Math.floor(mins / 60)) + ":" + pad(mins % 60);
    if (scripted) this.scripted = SavedWeather.introWind(record("IntroStep7:Step7")?.introMissionTracker);
    this.regions = SavedWeather.centers.map(([name, x, z]) => {
      const data = record("MapRegion:" + name)?.regionalTemperatureData;
      const baseC = SavedWeather.temperature(data?.currentDayTimeTemperature?.keys, day);
      const speed = record("RegionalWindDatas:" + name)?.currentRegionWindSpeed;
      if (!(baseC >= -80 && baseC <= 65) || !Number.isFinite(speed) || speed < 0 || speed > 50) {
        throw new Error("Invalid regional weather");
      }
      return {x, z, baseC, kt: speed * 1.94384};
    });
  }

  blend(x, y, z) {
    let sum = 0, temperatures = 0, speeds = 0;
    for (const r of this.regions) {
      const weight = Math.max(0, 1 - Math.hypot(r.x - x, y, r.z - z) / 40000);
      sum += weight;
      temperatures += weight * r.baseC;
      speeds += weight * r.kt;
    }
    return sum ? {baseC: temperatures / sum, kt: speeds / sum} : {baseC: 10, kt: 0};
  }

  at({x, z}, altitude) {
    const y = 405 + altitude * .3048; // World2 sea level at Y = 405 m
    const {baseC, kt} = this.blend(x, y, z);
    if (this.scripted) return {baseC, ...this.scripted};
    if (!kt) return {baseC, east: 0, north: 0};

    // WindMasterController evaluates the temperature gradient at two scales,
    // then uses 360 - atan2(dx,dz). Unity normalizes very small vectors to zero.
    const temp = (dx, dz) => this.blend(x + dx, y, z + dz).baseC;
    const gradient = (dx, dz) => (temp(dx, dz) - temp(-dx, -dz)) / (2 * (dx + dz));
    const gx = .7 * gradient(10000, 0) + .3 * gradient(1500, 0);
    const gz = .7 * gradient(0, 10000) + .3 * gradient(0, 1500);
    const angle = Math.hypot(gx, gz) > 1e-5 ? -Math.atan2(gx, gz) : 0;
    return {baseC, east: kt * Math.sin(angle), north: kt * Math.cos(angle)};
  }

  // Flight and the cruise power dialog use the same reference as each other.
  reference(legs, altitude) {
    const half = (legs.at(-1)?.total || 0) / 2;
    const leg = legs.find(l => l.total >= half && l.nm > 0);
    const point = leg ? SavedWeather.point(leg, 1 - (leg.total - half) / leg.nm) : this.position;
    return this.at(point, altitude);
  }

  static point({from, to}, t) {
    return {x: from.x + (to.x - from.x) * t, z: from.z + (to.z - from.z) * t};
  }
}
