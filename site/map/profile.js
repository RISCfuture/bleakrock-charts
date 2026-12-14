"use strict";

// All horizontal geometry is in the simulator's X/Z metre grid. Only the
// final drawing step projects it onto the chart or the distance axis.
class ProfileTerrain {
  static halfWidth = .25 * NM_M;

  static async load(url, build) {
    const response = await fetch(url);
    if (!response.ok) throw new Error("Terrain download failed");
    const stream = response.body.pipeThrough(new DecompressionStream("gzip"));
    const data = new Uint8Array(await new Response(stream).arrayBuffer());
    const split = data.indexOf(10);
    const meta = JSON.parse(new TextDecoder().decode(data.subarray(0, split)));
    const view = new DataView(data.buffer, split + 1);
    if (meta.v !== 1 || meta.build !== String(build) || !(meta.step > 0) ||
        view.byteLength !== 2 * meta.width * meta.height) throw new Error("Incompatible terrain grid");
    const cells = new Uint16Array(meta.width * meta.height);
    for (let i = 0; i < cells.length; i++) {
      cells[i] = view.getUint16(i * 2, true) + (i % meta.width ? cells[i - 1] : 0);
    }
    return new ProfileTerrain(meta, cells);
  }

  constructor(meta, cells) {
    this.meta = meta;
    this.cells = cells;
  }

  static legs(route) {
    const legs = route.legs.filter(leg => leg.nm > 0).map(({from, to, nm, total}) => {
      const dx = (to.x - from.x) / (nm * NM_M), dz = (to.z - from.z) / (nm * NM_M);
      return {from, to, nm, total, dx, dz};
    });
    // A co-located station can be the first or last navigation fix. Keep
    // the endpoints the flight solver used for field elevation and alerts.
    if (legs.length) {
      legs[0].from = route.legs[0].from;
      legs.at(-1).to = route.legs.at(-1).to;
    }
    return legs;
  }

  static position(legs, nm) {
    const leg = legs.find(l => l.total >= nm) || legs.at(-1);
    const along = (nm - leg.total + leg.nm) * NM_M;
    return {x: leg.from.x + leg.dx * along, z: leg.from.z + leg.dz * along};
  }

  // Two offset tracks. Round the outside of turns and trim inside corners
  // at the intersection of their offsets where the adjacent legs allow it.
  static edges(legs) {
    return [-1, 1].map(side => {
      const points = [];
      const r = side * this.halfWidth;
      const offset = (p, leg) => ({x: p.x - r * leg.dz, z: p.z + r * leg.dx});
      let last;
      for (const leg of legs) {
        const p = leg.from;
        if (!last) points.push(offset(p, leg));
        else {
          const sin = last.dx * leg.dz - last.dz * leg.dx;
          const cos = last.dx * leg.dx + last.dz * leg.dz;
          const angle = Math.atan2(sin, cos);
          const trim = r * Math.tan(angle / 2);
          if (trim >= 0 && trim < Math.min(last.nm, leg.nm) * NM_M / 2) {
            points.push({x: p.x - r * leg.dz + trim * leg.dx, z: p.z + r * leg.dx + trim * leg.dz});
          } else {
            const steps = Math.max(1, Math.ceil(Math.abs(angle) * 10));
            for (let i = 0; i <= steps; i++) {
              const a = Math.atan2(last.dz, last.dx) + angle * i / steps;
              points.push({x: p.x - r * Math.sin(a), z: p.z + r * Math.cos(a)});
            }
          }
        }
        last = leg;
      }
      points.push(offset(last.to, last));
      return points;
    });
  }

  // Visit every grid cell crossed by the perpendicular section. Stepping
  // from cell boundary to boundary retains peaks in oblique corner cells.
  section(x, z, dx, dz) {
    const {west, south, step, width, height} = this.meta;
    const radius = ProfileTerrain.halfWidth / step;
    const u = (x - west) / step + dz * radius, v = (z - south) / step - dx * radius;
    let col = Math.floor(u), row = Math.floor(v);
    const sx = Math.sign(-dz), sz = Math.sign(dx);
    const du = 1 / Math.abs(dz), dv = 1 / Math.abs(dx);
    let nextU = sx ? Math.abs(col + (sx > 0 ? 1 : 0) - u) * du : Infinity;
    let nextV = sz ? Math.abs(row + (sz > 0 ? 1 : 0) - v) * dv : Infinity;
    let ft = 0, estimated = false;
    for (;;) {
      if (row < 0 || col < 0 || row >= height || col >= width) return {ft: null, estimated: false};
      const value = this.cells[row * width + col];
      ft = Math.max(ft, value & 0x7fff);
      if (value & 0x8000) estimated = true;
      if (Math.min(nextU, nextV) > radius * 2) break;
      if (nextU < nextV) { col += sx; nextU += du; }
      else { row += sz; nextV += dv; }
    }
    return {ft, estimated};
  }

  sample(legs) {
    const samples = [];
    const visit = (nm, x, z, dx, dz) => {
      const value = this.section(x, z, dx, dz), last = samples.at(-1);
      if (last && Math.abs(last.nm - nm) < 1e-9) {
        last.ft = last.ft === null || value.ft === null ? null : Math.max(last.ft, value.ft);
        last.estimated ||= value.estimated;
      } else samples.push({nm, ...value});
    };
    let previous;
    for (const leg of legs) {
      const {from, nm, total, dx, dz} = leg;
      if (previous) {
        // Sweep the unvisited outer arc at the waypoint. The inner sector
        // is already covered by one of the two straight strips.
        const angle = Math.atan2(previous.dx * dz - previous.dz * dx, previous.dx * dx + previous.dz * dz);
        const steps = Math.ceil(Math.abs(angle) * ProfileTerrain.halfWidth * 2 / this.meta.step);
        for (let i = 1; i < steps; i++) {
          const a = Math.atan2(previous.dz, previous.dx) + angle * i / steps;
          visit(total - nm, from.x, from.z, Math.cos(a), Math.sin(a));
        }
      }
      const count = Math.ceil(nm * NM_M * 2 / this.meta.step);
      for (let j = 0; j <= count; j++) {
        const d = nm * j / count;
        visit(total - nm + d, from.x + dx * d * NM_M, from.z + dz * d * NM_M, dx, dz);
      }
      previous = leg;
    }
    // At the point of takeoff or touchdown the path and the field meet.
    // An adjacent high cell still produces a crossing on the next interval.
    for (const [point, sample] of [[legs[0].from, samples[0]], [legs.at(-1).to, samples.at(-1)]]) {
      if (point.kind === "APT" && sample.ft !== null) sample.ft = point.facility.elevation_ft;
    }
    return samples;
  }
}

function profileHeight(path, nm) {
  let lo = 0, hi = path.length - 1;
  while (hi - lo > 1) {
    const mid = (lo + hi) >> 1;
    if (path[mid].nm < nm) lo = mid;
    else hi = mid;
  }
  const a = path[lo], b = path[hi];
  if (nm <= a.nm) return a.ft;
  if (nm >= b.nm) return b.ft;
  if (a.ft === null || b.ft === null) return null;
  return a.ft + (b.ft - a.ft) * ((nm - a.nm) / (b.nm - a.nm));
}

// Test all breakpoints of both polylines, independently of display resolution.
// An exact ground contact at a departure or arrival alone is not a strike.
function profileStrikes(samples, path, legs, resolutionNM = 0) {
  const strikes = [];
  const departure = legs[0].from, arrival = legs.at(-1).to, total = path.at(-1).nm;
  // A shallow brush with the field or the edge of the corridor is common
  // near the runway. Test the WHOLE encounter before suppressing its entry.
  const nearField = (point, distance, ft) => point.kind === "APT" && distance <= .5 &&
    ft <= point.facility.elevation_ft + 250;
  let entry, prev, lastExit = -Infinity, i = 0, j = 0;
  const finish = (end, uncertain = false) => {
    if (entry && (uncertain || entry.depth > 250 ||
        !(nearField(departure, end, entry.high) || nearField(arrival, total - entry.nm, entry.high)))) {
      // Gaps smaller than a terrain cell do not resolve a separate ridge.
      if (entry.nm - lastExit > resolutionNM) strikes.push({nm: entry.nm, ft: entry.ft});
      lastExit = end;
    }
    entry = null;
  };
  while (i < samples.length || j < path.length) {
    const nm = Math.min(samples[i]?.nm ?? Infinity, path[j]?.nm ?? Infinity);
    if (samples[i]?.nm === nm) i++;
    if (path[j]?.nm === nm) j++;
    const ground = profileHeight(samples, nm);
    if (ground === null) {
      finish(nm, true);
      lastExit = -Infinity;
      prev = null;
      continue;
    }
    const ft = profileHeight(path, nm), clearance = ft - ground;
    if ((clearance < 0) !== Boolean(entry)) {
      const at = prev ? prev.nm + (nm - prev.nm) * prev.clearance / (prev.clearance - clearance) : nm;
      const height = profileHeight(path, at);
      if (entry) {
        entry.high = Math.max(entry.high, height);
        finish(at);
      } else entry = {nm: at, ft: height, high: height, depth: 0};
    }
    if (entry) {
      entry.high = Math.max(entry.high, ft);
      entry.depth = Math.max(entry.depth, -clearance);
    }
    prev = {nm, clearance};
  }
  finish(total);
  return strikes;
}
