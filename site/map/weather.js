"use strict";

// Saved snapshots only. Keep the derived weather separate from shareable flight
// settings. No profile names, game objects or raw career data survive parsing.
class SavedWeather {
  // World2, build 27120041. MapRegion.TestWorldPoint assigns each station by
  // extent (west, east, south, north). The wind solver blends the centroids.
  // Source drift since world load is absent from saves.
  static areas = [
    ["Autumn", -64000, -25000, -64000, -25000], ["Wetlands", -64000, -25000, -25000, 5000],
    ["Valley", -64000, -25000, 5000, 25000], ["Glacial Coast", -64000, -25000, 25000, 64000],
    ["Snowy", -25000, 25000, 40000, 64000], ["HardSlope", -25000, 25000, 10000, 40000],
    ["WildFlower", 25000, 64000, -35000, 0], ["HardSlope2", 25000, 64000, 0, 30000],
    ["Bleak", 25000, 64000, 30000, 64000], ["Snowy Dense", -25000, 25000, -35000, 10000],
    ["Tundra", -25000, 64000, -64000, -35000]
  ];
  static centers = SavedWeather.areas.map(([name, w, e, s, n]) => [name, (w + e) / 2, (s + n) / 2]);

  static parse(text, airports) {
    // Easy Save can emit bare nonfinite floats, including in unrelated ocean
    // curves. Preserve quoted strings and let validation reject missing inputs.
    const normalized = text.replace(/^\uFEFF/, "").replace(/"(?:[^"\\]|\\.)*"|-?\b(?:NaN|Infinity)\b/g,
      token => token.startsWith('"') ? token : "null");
    return new SavedWeather(JSON.parse(normalized), airports);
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

  static introWeather(missions, jobs, elapsed) {
    // World2 WeatherRailRoad. These are the controller's targets in m/s toward
    // the given grid bearing, aerosol density, rain intensity and lightning.
    const targets = [
      [0, 1, 0, 0, false], [45, 3, 0, 0, false], [90, 5, .3, 0, true],
      [90, 7, .7, 1, true], [90, 2, .2, .5, false], [90, 1, .2, 0, false]
    ];
    if (!Array.isArray(missions)) throw new Error("Missing scripted wind");
    const active = missions.find(m => m.isMissionActive && !m.isMissionCompleted);
    const previous = missions.findLast(m => m.isMissionCompleted);
    // During uninterrupted play, postponing the next job leaves the previous
    // target in effect. On reload the game can instead jump to its end preset.
    const next = active ?? missions.find(m => !m.isMissionCompleted);
    const job = next?.storyID && Array.isArray(jobs) &&
      jobs.find(j => j?.MissionDetails?.StoryID === next.storyID);
    const postponed = !active && job?.State === 1;
    const index = active ? active.introWeatherIndexStart :
      previous ? (postponed ? previous.introWeatherIndexStart : previous.introWeatherIndexEnd) : 0;
    if (!Number.isInteger(index) || !targets[index]) throw new Error("Unknown scripted wind");
    const target = targets[index];
    const prior = targets[previous?.introWeatherIndexStart] ?? target;
    // An active job blends over 100 real seconds (10 game minutes at 6×).
    // The game interpolates direction and speed separately, smooths cloud
    // values and switches the lightning flag at the beginning of the blend.
    const start = job?.Result?.StartTime;
    const t = active && job?.State === 3 && Number.isFinite(start) && start > 0 && start <= elapsed ?
      Math.min(1, (elapsed - start) * 144) : 1;
    const smooth = t * t * (3 - 2 * t);
    const blend = (i, factor) => prior[i] + (target[i] - prior[i]) * factor;
    const degrees = blend(0, t), speed = blend(1, t);
    const angle = degrees * Math.PI / 180;
    return {
      wind: {east: Math.sin(angle) * speed * 1.94384, north: Math.cos(angle) * speed * 1.94384},
      cloud: {AerosolDensity: blend(2, smooth), RainIntensity: blend(3, smooth), LightningEnabled: target[4]}
    };
  }

  static clock(minutes) {
    const pad = v => String(v).padStart(2, "0");
    return pad(Math.floor(minutes / 60) % 24) + ":" + pad(minutes % 60);
  }

  // The station stores fractional days with limited decimal precision. Its
  // issue and expiry boundaries are whole minutes, including at midnight.
  static briefing(station, now) {
    const start = station?.MetarIssuedTime, end = station?.LastValidTime;
    if (!Number.isFinite(start) || !Number.isFinite(end) || start < 0 || end <= start) return null;
    const issued = Math.round(start * 1440), expires = Math.round(end * 1440);
    if (issued > now || expires <= issued) return null;
    return {
      age: now - issued, expired: now >= expires, until: SavedWeather.clock(expires),
      tomorrow: Math.floor(expires / 1440) > Math.floor(now / 1440)
    };
  }

  // Retain the 10 km cap separately from values rounded up to code 9999.
  static visibility(density) {
    if (!Number.isFinite(density) || density < 0) return null;
    const metres = density <= .0001 ? 10000 : Math.max(100, 100 / density ** 3.912);
    if (metres >= 10000) return 10000;
    const step = metres < 500 ? 50 : metres <= 5000 ? 100 : 1000;
    return Math.min(9999, Math.round(metres / step) * step);
  }

  static precipitation(rain, c) {
    if (!Number.isFinite(rain) || rain < 0) return null;
    if (rain === 0) return "None";
    const type = c < 0 ? "Snow" : rain < .25 ? "Drizzle" : "Rain";
    const intensity = rain < .2 ? "Light" : rain > .5 ? "Heavy" : "Moderate";
    return intensity + " " + type.toLowerCase();
  }

  static thunderstorms(cloud) {
    // The briefing reports thunder with precipitation even when the effect
    // frequency is zero. Some dry presets also enable lightning.
    if (typeof cloud?.LightningEnabled !== "boolean") return null;
    if (!cloud.LightningEnabled) return "No";
    return Number.isFinite(cloud.RainIntensity) && cloud.RainIntensity > 0 ? "Yes" : "Possible";
  }

  static conditions(data, cloud, day, baseC) {
    // Older/partial saves may still support flight planning without every
    // station field. Keep missing optional measurements distinct from zero.
    let dewC = null;
    try {
      const value = SavedWeather.temperature(data.currentDayDewPoint?.keys, day);
      if (value >= -120 && value <= 65) dewC = value;
    } catch { /* No usable dew point curve. */ }
    return {
      baseC, dewC, visibility: SavedWeather.visibility(cloud?.AerosolDensity),
      precipitation: SavedWeather.precipitation(cloud?.RainIntensity, baseC),
      thunderstorms: SavedWeather.thunderstorms(cloud)
    };
  }

  // World2 build 27120041. The map lists the ordinary landing fee. Use the
  // pump's charge per litre before the UI rounds its currency string.
  static costs(airport, record) {
    const {name, economy} = airport;
    const flags = record("Airport:" + name)?.FacilityUnlocked;
    if (!economy || !Array.isArray(flags) || flags.length !== economy.slots ||
        !flags.every(flag => typeof flag === "boolean")) return null;
    const lockdown = economy.lockdown ? record("Lockdown:" + name)?.enabled : false;
    const fuel = flags[3] && Number.isFinite(economy.litre) && typeof lockdown === "boolean" ?
      economy.litre * (lockdown ? 3 : 1) : null;
    return {fuel, landing: economy.landing + 10 * flags.filter(Boolean).length};
  }

  constructor(save, airports = []) {
    const record = key => save?.[key]?.value;
    const profile = record("SaveProfile");
    const elapsed = record("GameTime:GameTime")?.ElapsedTimeInternal;
    const scripted = record("WeatherRailRoad:WeatherController")?.weatherRailRoadActive;
    if (!profile || profile.NewGame || !Number.isFinite(elapsed) || elapsed < 0 ||
        typeof scripted !== "boolean") throw new Error("Incomplete career save");
    const {x, z} = profile.PlayerPosition || {};
    if (![x, z].every(Number.isFinite)) throw new Error("Missing position");
    this.position = {x, z};
    this.elapsed = elapsed;
    this.stations = new Map();
    this.outlook = new Map();
    this.services = new Map();
    for (const {name} of airports) {
      const item = record("Airport:" + name);
      if (!item) continue;
      const flags = item.FacilityUnlocked;
      const slots = {cell:1, maintenance:2, fuel:3, hangar:4, medical:7};
      const services = Array.isArray(flags) && flags.length >= 8 ?
        Object.keys(slots).filter(key => flags[slots[key]] === true) : null;
      this.services.set(name,{services,discovered:item.Discovered});
    }
    const tanks = ["Port", "Starboard"].map(side => record("FuelTank:" + side + "FuelTank")?.currentFuel);
    if (tanks.every(t => Number.isFinite(t) && t >= 0 && t < 83)) {
      this.fuelL = tanks.reduce((sum,t) => sum + Math.max(0, Math.min(78.19275,t - 3.63685)),0);
    }
    const installed = id => record("UpgradeItemGameObject:" + id)?.AttachOnLoad;
    const prop = Array.from("ABCDEF").filter(id => installed("Propeller" + id));
    const wheels = ["13A","13B","16","19","22","24","26"].filter(id =>
      record("UpgradeItemTyres:MainWheels" + id)?.AttachOnLoad);
    if (prop.length === 1 && wheels.length === 1) this.equipment = {
      prop:prop[0], wheels:wheels[0], Slats:installed("Slats"), WingDroops:installed("WingDroops"),
      VortexGenerators:installed("VortexGenerators")
    };
    const day = elapsed % 1, mins = Math.floor(elapsed * 1440);
    this.time = SavedWeather.clock(mins);
    this.costs = new Map(airports.map(a => [a.name, SavedWeather.costs(a, record)]));
    this.briefings = new Map();
    const prefix = "WeatherStation:";
    for (const key of Object.keys(save)) {
      if (key.startsWith(prefix)) this.briefings.set(key.slice(prefix.length), SavedWeather.briefing(record(key), mins));
    }
    const intro = scripted && SavedWeather.introWeather(record("IntroStep7:Step7")?.introMissionTracker,
      record("MissionController:Player(Clone)")?.CurrentMissions, elapsed);
    this.scripted = intro?.wind;
    this.local = new Map();
    this.regions = SavedWeather.centers.map(([name, x, z]) => {
      const data = record("MapRegion:" + name)?.regionalTemperatureData;
      const baseC = SavedWeather.temperature(data?.currentDayTimeTemperature?.keys, day);
      const speed = record("RegionalWindDatas:" + name)?.currentRegionWindSpeed;
      if (!(baseC >= -80 && baseC <= 65) || !Number.isFinite(speed) || speed < 0 || speed > 50) {
        throw new Error("Invalid regional weather");
      }
      const cloud = intro?.cloud ?? record("RegionCloudDatas:" + name)?.generatedCloudData;
      const region = SavedWeather.conditions(data, cloud, day, baseC);
      region.cover = cloud?._Metar;
      region.lightningFrequency = cloud?.LightingFrequency;
      try {
        const rh = SavedWeather.temperature(data.currentDayRelativeHumidity?.keys, day);
        if (rh >= 0 && rh <= 100) region.humidity = rh;
      } catch { /* Optional in older saves. Never infer RH from a rounded dew point. */ }
      const nextWind = record("RegionalWindDatas:" + name)?.savedNextWindData;
      this.outlook.set(name, {
        temperature:data.currentDayTimeTemperature?.keys, nextTemperature:data.nextDayTimeTemperature?.keys,
        rh:data.currentDayRelativeHumidity?.keys, nextRh:data.nextDayRelativeHumidity?.keys,
        dew:data.currentDayDewPoint?.keys, nextDew:data.nextDayDewPoint?.keys,
        cloud, nextCloud:record("RegionCloudDatas:" + name)?.generatedCloudDataTomorrow,
        nextKt:nextWind && nextWind.maxWindSpeed === nextWind.minWindSpeed ? nextWind.minWindSpeed * 1.94384 : null
      });
      this.local.set(name, region);
      return {x, z, baseC, kt: speed * 1.94384};
    });
  }

  regionAt({x, z}) {
    const area = SavedWeather.areas.find(([, w, e, s, n]) => w < x && x < e && s < z && z < n);
    return this.local.get(area?.[0]);
  }

  // Intersect each centerline leg with the actual rectangular game regions.
  // Strict midpoint tests leave edge-aligned legs and out-of-bounds spans blank.
  sections(legs) {
    if (this.scripted && !this.live) return [];
    const sections = [];
    for (const leg of legs) {
      if (!leg.nm) continue;
      const cuts = new Set([0, 1]);
      for (const [, w, e, s, n] of SavedWeather.areas) {
        for (const [key, edge] of [["x", w], ["x", e], ["z", s], ["z", n]]) {
          const t = (edge - leg.from[key]) / (leg.to[key] - leg.from[key]);
          if (t > 0 && t < 1) cuts.add(t);
        }
      }
      const sorted = [...cuts].sort((a, b) => a - b);
      const at = t => leg.total - leg.nm * (1 - t);
      for (let i = 1; i < sorted.length; i++) {
        const a = sorted[i - 1], b = sorted[i];
        const region = this.regionAt(SavedWeather.point(leg, (a + b) / 2));
        if (!region) continue;
        const prior = sections.at(-1);
        if (prior?.region === region && Math.abs(prior.end - at(a)) < 1e-8) prior.end = at(b);
        else sections.push({start: at(a), end: at(b), region});
      }
    }
    return sections;
  }

  airport(point) {
    const {facility} = point;
    const station = this.stations.get(facility.name);
    const {east, north} = station && [station.east,station.north].every(Number.isFinite) ?
      station : this.at(point, facility.elevation_ft);
    const speed = Math.hypot(east, north);
    const from = (Math.atan2(-east, -north) * 180 / Math.PI + 360) % 360;
    // Project the unrounded vector onto the surveyed runway axes. Positive
    // values mean a headwind and a crosswind from the right, respectively.
    const runways = facility.runways.flatMap(({ends, course_deg}) => {
      if (!Number.isFinite(course_deg)) return [];
      const angle = course_deg * Math.PI / 180;
      const head = -east * Math.sin(angle) - north * Math.cos(angle);
      const cross = -east * Math.cos(angle) + north * Math.sin(angle);
      return ends.split("/").map((end, i) => ({end, head: i ? -head : head, cross: i ? -cross : cross}));
    });
    return {
      ...this.regionAt(point), briefing: this.briefings.get(facility.name),
      sky:station?.sky, baseM:station?.baseM, liveWind:Number.isFinite(station?.east),
      speed, from, calm: speed < .5, runways, qnh: 1013 // Game station uses standard pressure at sea level.
    };
  }

  blend(x, y, z) {
    let sum = 0, temperatures = 0, speeds = 0;
    for (const r of this.regions) {
      const weight = Math.max(0, 1 - Math.hypot(r.x - x, y - (r.y || 0), r.z - z) / 40000);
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
