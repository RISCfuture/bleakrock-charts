"use strict";

// Flight-plan parsing and navlog geometry. Positions use the game grid:
// X metres east and Z metres north. Courses and radials are grid bearings.
const NM_M = 1852;
const KIND_LABEL = {APT: "Airport", VOR: "VOR/DME", NDB: "NDB", FIX: "Intersection", PT: "Point", VP: "VFR reporting point"};

function pad3(value) {
  return String(Math.round(value) % 360 || 360).padStart(3, "0");
}

class NavData {
  constructor(features) {
    const [west, south, east, north] = features.world_bounds_m;
    this.bounds = {west, south, east, north};
    this.byIdent = new Map();
    this.byName = new Map();
    this.navaids = [];
    for (const group of features.groups) {
      const facilities = [group.airport, ...group.navaids].filter(Boolean);
      for (const facility of facilities) {
        const kind = !facility.type ? "APT" : facility.type === "NDB" ? "NDB" : "VOR";
        const point = this.place({kind, ident: facility.ident, name: facility.name, facility, group}, group.x, group.y);
        if (kind !== "APT") this.navaids.push(point);
      }
    }
    this.fixes = (features.fixes || []).map(fix => this.place({kind: "FIX", ident: fix.ident, name: fix.name, fix}, fix.x, fix.y));
    this.checkpoints = (features.reporting_points || []).map(record => {
      const {ident, name, x, y} = record;
      const point = record.kind === "Airport" ? this.resolve("APT:" + ident) :
        this.place({kind: "VP", ident, name}, x, y);
      point.checkpoint = record;
      return point;
    });
    this.visual = this.checkpoints.filter(p => p.kind === "VP");
    this.airways = new Map((features.airways || []).map(airway => [airway.id, airway]));
    this.limits = features.crossing_limits || [];
    this.unavailable = new Set((features.unavailable_turns || []).map(t => [t.from, t.via, t.at, t.onto, t.to].join(" ")));
    this.grid = NavData.decodeGrid(features.obstacle_grid);
    this.oroca = (features.oroca || []).map(cell => {
      const [u0, v0, u1, v1] = cell.bounds;
      const a = this.world(u0, v1), b = this.world(u1, v0);
      return {west: a.x, south: a.z, east: b.x, north: b.z, ft: cell.ft};
    });
  }

  place(point, u, v) {
    Object.assign(point, {u, v}, this.world(u, v));
    const list = this.byIdent.get(point.ident) || [];
    list.push(point);
    this.byIdent.set(point.ident, list);
    const name = point.name.toUpperCase();
    if (!this.byName.has(name)) this.byName.set(name, point.ident);
    return point;
  }

  world(u, v) {
    const {west, south, east, north} = this.bounds;
    return {x: west + u * (east - west), z: north - v * (north - south)};
  }

  normalized(x, z) {
    const {west, south, east, north} = this.bounds;
    return {u: (x - west) / (east - west), v: (north - z) / (north - south)};
  }

  static distance(a, b) {
    return Math.hypot(b.x - a.x, b.z - a.z) / NM_M;
  }

  static course(a, b) {
    return (Math.atan2(b.x - a.x, b.z - a.z) * 180 / Math.PI + 360) % 360;
  }

  // "N2.41 W11.07": kilometres north and east of the simulator origin, as on the plates.
  static gridText(x, z, separator = " ") {
    return (z >= 0 ? "N" : "S") + (Math.abs(z) / 1000).toFixed(2) + separator +
      (x >= 0 ? "E" : "W") + (Math.abs(x) / 1000).toFixed(2);
  }

  token(point) {
    if (point.kind === "PT" || point.kind === "FIX") return point.ident;
    return this.byIdent.get(point.ident).length > 1 ? point.kind + ":" + point.ident : point.ident;
  }

  pointAt(x, z) {
    const ident = NavData.gridText(x, z, "");
    return Object.assign({kind: "PT", ident, name: NavData.gridText(x, z)}, {x, z}, this.normalized(x, z));
  }

  // The nearest VORs (radial and distance) and NDBs (bearing from the station).
  nearby(point, count = 2) {
    const ranked = this.navaids
      .map(aid => ({aid, nm: NavData.distance(aid, point), radial: NavData.course(aid, point)}))
      .sort((a, b) => a.nm - b.nm);
    return ["VOR", "NDB"].flatMap(kind => ranked.filter(item => item.aid.kind === kind).slice(0, count));
  }

  // Resolve one waypoint token. role is "first", "last", "VOR", "NDB" or "enroute".
  resolve(text, role) {
    const typed = /^(APT|VOR|NDB):(.+)$/.exec(text);
    let ident = typed ? typed[2] : text;
    if (!typed && !this.byIdent.has(ident) && this.byName.has(ident)) ident = this.byName.get(ident);
    const choices = this.byIdent.get(ident);
    if (choices) {
      if (typed) return choices.find(c => c.kind === typed[1]) || null;
      if (choices.length === 1) return choices[0];
      const order = role === "first" || role === "last" ? ["APT", "VOR", "NDB", "FIX"] :
        role === "NDB" ? ["NDB", "VOR", "APT", "FIX"] : ["VOR", "NDB", "FIX", "APT"];
      return order.map(kind => choices.find(c => c.kind === kind)).find(Boolean);
    }
    const grid = /^([NS])(\d{1,3}(?:\.\d{1,3})?)([EW])(\d{1,3}(?:\.\d{1,3})?)$/.exec(text);
    if (grid) {
      const z = Number(grid[2]) * 1000 * (grid[1] === "N" ? 1 : -1);
      const x = Number(grid[4]) * 1000 * (grid[3] === "E" ? 1 : -1);
      return this.inside(x, z) ? this.pointAt(x, z) : null;
    }
    // FAA fix-radial-distance from a VOR: OKN163027 is 27 NM on the OKN 163 radial.
    const frd = /^(?:VOR:)?([A-Z]{2,3})(\d{3})(\d{3})$/.exec(text);
    if (frd) {
      const station = (this.byIdent.get(frd[1]) || []).find(c => c.kind === "VOR");
      const radial = Number(frd[2]), nm = Number(frd[3]);
      if (!station || radial > 360) return null;
      const angle = radial * Math.PI / 180;
      const x = station.x + Math.sin(angle) * nm * NM_M, z = station.z + Math.cos(angle) * nm * NM_M;
      if (!this.inside(x, z)) return null;
      return Object.assign({kind: "PT", ident: station.ident + frd[2] + frd[3],
        name: station.ident + " R-" + frd[2] + " " + nm + " NM", station, radial, nm}, {x, z}, this.normalized(x, z));
    }
    return null;
  }

  inside(x, z) {
    const {west, south, east, north} = this.bounds;
    return x >= west && x <= east && z >= south && z <= north;
  }

  onAirway(airway, point) {
    if (!point || point.kind === "PT") return -1;
    return airway.fixes.indexOf(point.ident);
  }

  airwayPoint(airway, ident) {
    const choices = this.byIdent.get(ident) || [];
    const kind = airway.family === "VOR" ? "VOR" : "NDB";
    return choices.find(c => c.kind === kind) || choices.find(c => c.kind === "FIX") || choices[0];
  }

  // Parse route text into waypoints and legs. Unknown parts are removed with a warning.
  parse(text) {
    const raw = String(text || "").toUpperCase().split(/[\s,]+/).filter(Boolean);
    const warnings = [];
    const items = [];
    for (const word of raw) {
      if (word === "DCT" || word === "DIRECT") {
        warnings.push(word + " is not needed: fixes without an airway between them are flown direct.");
      } else if (this.airways.has(word)) {
        items.push({airway: this.airways.get(word), text: word});
      } else {
        items.push({text: word});
      }
    }
    // Waypoint roles: airports are expected at either end and airway endpoints
    // take the airway's station type.
    for (const item of items) {
      if (item.airway || this.resolve(item.text, "enroute")) continue;
      item.unknown = true;
      warnings.push("Removed " + item.text + ": unknown airport, navaid, intersection, airway or waypoint.");
    }
    const kept = items.filter(item => !item.unknown);
    const fixIndexes = kept.map((item, i) => item.airway ? -1 : i).filter(i => i >= 0);
    for (const i of fixIndexes) {
      const near = kept[i - 1]?.airway || kept[i + 1]?.airway;
      const role = i === fixIndexes[0] ? "first" : i === fixIndexes.at(-1) ? "last" :
        near ? (near.family === "VOR" ? "VOR" : "NDB") : "enroute";
      kept[i].point = this.resolve(kept[i].text, role);
    }
    // Join consecutive airways at their shared fix.
    const joined = [];
    for (const item of kept) {
      const previous = joined.at(-1);
      if (item.airway && previous?.airway) {
        const shared = previous.airway.fixes.find(ident => item.airway.fixes.includes(ident));
        if (shared) {
          joined.push({point: this.airwayPoint(item.airway, shared), text: shared, implied: true});
        } else {
          warnings.push("Removed " + item.text + ": it does not meet " + previous.text + ".");
          continue;
        }
      }
      joined.push(item);
    }
    const waypoints = [];
    const tokens = [];
    for (let i = 0; i < joined.length; i++) {
      const item = joined[i];
      if (!item.airway) {
        const last = waypoints.at(-1);
        if (last && last.point.kind === item.point.kind && last.point.ident === item.point.ident) continue;
        waypoints.push({point: item.point, via: null});
        tokens.push(this.token(item.point));
        continue;
      }
      const from = waypoints.at(-1)?.point;
      const next = joined[i + 1];
      const to = next && !next.airway ? next.point : null;
      const a = this.onAirway(item.airway, from), b = this.onAirway(item.airway, to);
      if (a < 0 || b < 0 || a === b) {
        const where = !from ? "it needs a fix before it" : !to ? "it needs a fix after it" :
          a < 0 ? from.ident + " is not on it" : b < 0 ? to.ident + " is not on it" : "it starts and ends at one fix";
        warnings.push("Removed " + item.text + ": " + where + ".");
        continue;
      }
      const step = b > a ? 1 : -1;
      for (let k = a + step; k !== b; k += step) {
        waypoints.push({point: this.airwayPoint(item.airway, item.airway.fixes[k]), via: item.airway.id, leg: Math.min(k, k - step)});
      }
      waypoints.push({point: to, via: item.airway.id, leg: Math.min(b, b - step), close: true});
      tokens.push(item.airway.id, this.token(to));
      i++;
    }
    for (let i = 1; i < waypoints.length - 1; i++) {
      const [a, b, c] = waypoints.slice(i - 1, i + 2);
      if (b.via && c.via && b.via !== c.via &&
          this.unavailable.has([a.point.ident, b.via, b.point.ident, c.via, c.point.ident].join(" "))) {
        warnings.push("The turn at " + b.point.ident + " from " + b.via + " onto " + c.via +
          " is not available below 18,000 ft (N/E in the airway register).");
      }
    }
    return {text: tokens.join(" "), waypoints, legs: this.legs(waypoints), warnings};
  }

  // Directional MCA/MTA rows published for a fix, optionally for one transition.
  limitsAt(ident, from, via, to, onto) {
    return this.limits.filter(l => l.at === ident && (from === undefined ||
      l.from === from && l.via === via && l.to === to && l.onto === onto));
  }

  // Rebuild route text from an edited waypoint list. Each entry keeps its airway
  // only while its predecessor is the one it had before the edit; otherwise
  // the pair is flown direct.
  rebuild(list) {
    const waypoints = list.map((w, k) => ({point: w.point,
      via: k > 0 && w.via && w.prev && w.prev === list[k - 1].point ? w.via : null}));
    // A direct pair that is one hop along a neighbouring leg's airway rejoins it.
    const hop = (via, a, b) => {
      const fixes = via && this.airways.get(via).fixes;
      return fixes && Math.abs(fixes.indexOf(a.ident) - fixes.indexOf(b.ident)) === 1 &&
        fixes.includes(a.ident) && fixes.includes(b.ident);
    };
    for (let k = 1; k < waypoints.length; k++) {
      if (waypoints[k].via) continue;
      const [a, b] = [waypoints[k - 1].point, waypoints[k].point];
      const near = [waypoints[k + 1]?.via, waypoints[k - 1].via].find(via => hop(via, a, b));
      if (near) waypoints[k].via = near;
    }
    return this.serialize(waypoints);
  }

  serialize(waypoints) {
    if (!waypoints.length) return "";
    const tokens = [this.token(waypoints[0].point)];
    let i = 1;
    while (i < waypoints.length) {
      const via = waypoints[i].via;
      if (!via) {
        tokens.push(this.token(waypoints[i].point));
        i++;
        continue;
      }
      const fixes = this.airways.get(via).fixes;
      const index = (k) => fixes.indexOf(waypoints[k].point.ident);
      const step = index(i) - index(i - 1);
      let j = i;
      while (j + 1 < waypoints.length && waypoints[j + 1].via === via && index(j + 1) - index(j) === step) j++;
      tokens.push(via, this.token(waypoints[j].point));
      i = j + 1;
    }
    return tokens.join(" ");
  }

  legs(waypoints) {
    const legs = [];
    let total = 0;
    for (let i = 1; i < waypoints.length; i++) {
      const from = waypoints[i - 1].point, to = waypoints[i].point, via = waypoints[i].via;
      const nm = NavData.distance(from, to);
      total += nm;
      const leg = {from, to, via, nm, total, course: NavData.course(from, to)};
      if (via) {
        const airway = this.airways.get(via);
        leg.altitude = {label: "MEA", ft: airway.legs[waypoints[i].leg]?.mea_ft ?? null};
      } else {
        leg.altitude = this.grid ? {label: "91.177", ft: this.offAirway(from, to)} :
          {label: "OROCA", ft: this.orocaAlong(from, to)};
      }
      legs.push(leg);
    }
    return legs;
  }

  static decodeGrid(grid) {
    if (!grid?.data) return null;
    const text = typeof atob === "function" ? atob(grid.data) : Buffer.from(grid.data, "base64").toString("binary");
    const codes = Uint8Array.from(text, ch => ch.charCodeAt(0));
    if (codes.length !== grid.cols * grid.rows) return null;
    return {...grid, codes};
  }

  // Highest obstacle top (ft) in any grid cell within radius NM of a leg.
  // null when any such cell is unmeasured land.
  obstacleNear(a, b, radiusNm = 4) {
    const g = this.grid;
    const r = radiusNm * NM_M;
    const [ox, oz] = g.origin_m;
    const span = (lo, hi, n) => [Math.max(0, Math.floor(lo / g.cell_m)), Math.min(n - 1, Math.floor(hi / g.cell_m))];
    const [c0, c1] = span(Math.min(a.x, b.x) - r - ox, Math.max(a.x, b.x) + r - ox, g.cols);
    const [r0, r1] = span(Math.min(a.z, b.z) - r - oz, Math.max(a.z, b.z) + r - oz, g.rows);
    let top = 0;
    for (let row = r0; row <= r1; row++) {
      for (let col = c0; col <= c1; col++) {
        const code = g.codes[row * g.cols + col];
        if (code === 0) continue;
        const cell = {west: ox + col * g.cell_m, south: oz + row * g.cell_m};
        cell.east = cell.west + g.cell_m;
        cell.north = cell.south + g.cell_m;
        if (NavData.rectDistance(a, b, cell) > r) continue;
        if (code === g.unmeasured) return null;
        top = Math.max(top, code * g.unit_ft);
      }
    }
    return top;
  }

  // 14 CFR 91.177(a)(2): 2,000 ft above the highest obstacle within 4 NM of
  // the course (the whole island is treated as a designated mountainous area).
  offAirway(a, b) {
    const top = this.obstacleNear(a, b);
    return top === null ? null : Math.ceil((top + 2000) / 100) * 100;
  }

  // Shortest distance in metres between segment ab and a rectangle.
  static rectDistance(a, b, cell) {
    if (NavData.crosses(a, b, cell)) return 0;
    const segment = (p) => {
      const dx = b.x - a.x, dz = b.z - a.z;
      const len = dx * dx + dz * dz;
      const t = len ? Math.max(0, Math.min(1, ((p.x - a.x) * dx + (p.z - a.z) * dz) / len)) : 0;
      return Math.hypot(p.x - a.x - t * dx, p.z - a.z - t * dz);
    };
    const box = (p) => Math.hypot(Math.max(cell.west - p.x, 0, p.x - cell.east), Math.max(cell.south - p.z, 0, p.z - cell.north));
    return Math.min(box(a), box(b), ...[[cell.west, cell.south], [cell.west, cell.north],
      [cell.east, cell.south], [cell.east, cell.north]].map(([x, z]) => segment({x, z})));
  }

  // Highest OROCA of the 10 NM cells a direct leg passes through.
  orocaAlong(a, b) {
    let best = null;
    for (const cell of this.oroca) {
      if (NavData.crosses(a, b, cell) && (best === null || cell.ft > best)) best = cell.ft;
    }
    return best;
  }

  static crosses(a, b, cell) {
    let t0 = 0, t1 = 1;
    const dx = b.x - a.x, dz = b.z - a.z;
    for (const [p, q] of [[-dx, a.x - cell.west], [dx, cell.east - a.x], [-dz, a.z - cell.south], [dz, cell.north - a.z]]) {
      if (p === 0) {
        if (q < 0) return false;
      } else {
        const r = q / p;
        if (p < 0) t0 = Math.max(t0, r);
        else t1 = Math.min(t1, r);
        if (t0 > t1) return false;
      }
    }
    return true;
  }
}

NavData.KIND_LABEL = KIND_LABEL;
NavData.pad3 = pad3;
if (typeof module !== "undefined") module.exports = {NavData};
