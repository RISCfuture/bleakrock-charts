"use strict";

// The table axes use the simulator's cargo-screen pounds and feet MSL.
// kt = TAS, fpm = physical vertical speed, lph = litres per game-clock hour.
class FlightPerformance {
  static defaults(aircraft) {
    return {v: 1, aircraft: aircraft.id, ...aircraft.defaults, unit: "lb",
      equipment: Object.fromEntries(aircraft.options.map(o => [o.id, o.default]))};
  }

  static tableKey(aircraft, equipment) {
    const key = aircraft.options.map(o => o.choices ? equipment[o.id] : Number(equipment[o.id])).join("-");
    return aircraft.tables[key];
  }

  static valid(catalog, flight) {
    const ac = catalog.aircraft.find(a => a.id === flight?.aircraft);
    const inRange = (n, axis) => Number.isFinite(n) && n >= axis[0] && n <= axis.at(-1);
    return Boolean(ac && flight.v === 1 && ["lb", "kg"].includes(flight.unit) &&
      Number.isInteger(flight.altitude) && inRange(flight.altitude, ac.altitudes) &&
      inRange(flight.weight, ac.weights) && ac.profiles.some(p => p.id === flight.power) &&
      flight.equipment && ac.options.every(o => o.choices ?
        o.choices.some(c => c.id === flight.equipment[o.id] && !c.disabled) :
        typeof flight.equipment[o.id] === "boolean") &&
      FlightPerformance.tableKey(ac, flight.equipment));
  }

  constructor(ac, table, clock) {
    this.aircraft = ac;
    this.clock = clock;
    this.phases = table.phases;
    this.fields = ["kt", "rpm", "throttle", "mixture", "lph", "fpm"];
    const lengths = [ac.altitudes.length, ac.altitudes.length * ac.weights.length];
    const modes = ["climb", "descent", ...ac.profiles.map(p => p.id)];
    if (table.v !== 1 || !Number.isFinite(clock) || clock <= 0 || !modes.every(mode =>
      this.fields.every(field => {
        const column = this.phases?.[mode]?.[field];
        const usable = n => Number.isFinite(n) &&
          (!["kt", "rpm", "lph"].includes(field) || n > 0) &&
          (field !== "fpm" || (mode === "climb" ? n > 0 : mode === "descent" ? n < 0 : n === 0));
        return Array.isArray(column) ? lengths.includes(column.length) && column.every(usable) : usable(column);
      }))) throw new Error("Invalid performance table");
  }

  // Locate a sample on an irregular grid without extrapolating.
  static bracket(axis, n) {
    const end = axis.findIndex(x => x >= n);
    if (end < 0 || n < axis[0]) throw new RangeError("Outside performance table");
    const i = Math.max(0, end - 1);
    return [i, (n - axis[i]) / (axis[i + 1] - axis[i])];
  }

  sample(mode, altitude, weight) {
    const {altitudes, weights} = this.aircraft;
    const [i, h] = FlightPerformance.bracket(altitudes, altitude);
    const [j, w] = FlightPerformance.bracket(weights, weight);
    const lerp = (a, b, t) => a + (b - a) * t;
    const result = {};
    for (const field of this.fields) {
      const values = this.phases[mode][field];
      if (!Array.isArray(values)) {
        result[field] = values;
        continue;
      }
      const row = k => {
        if (values.length === altitudes.length) return values[k];
        const offset = k * weights.length + j;
        return lerp(values[offset], values[offset + 1], w);
      };
      result[field] = lerp(row(i), row(i + 1), h);
    }
    return result;
  }

  // Match local air density to the ISA table. The engine's intake correction
  // uses actual altitude and temperature separately (see performance/model.py).
  sampleInAir(mode, altitude, weight, weather) {
    if (!weather) return this.sample(mode, altitude, weight);
    const c = weather.baseC - .003 * altitude;
    const pressure = ft => 101325 * (1 - 6.8753498e-6 * ft) ** 5.2561;
    const isaC = ft => 15 - .0019812 * ft;
    const density = pressure(altitude) / (273.15 + c);
    const axis = this.aircraft.altitudes;
    let low = axis[0], high = axis.at(-1);
    for (let i = 0; i < 20; i++) {
      const mid = (low + high) / 2;
      if (pressure(mid) / (273.15 + isaC(mid)) > density) low = mid;
      else high = mid;
    }
    const equivalent = (low + high) / 2;
    const result = this.sample(mode, equivalent, weight);
    const afr = this.aircraft.verticalAfr?.[mode] ??
      this.aircraft.profiles.find(profile => profile.id === mode)?.target_afr;
    if (afr > 0) {
      const fuelFactor = (ft, temp) => Math.min(1,
        pressure(ft - 120 * temp) / (287.1 * (273.15 + temp)) * .00524 * .5 * .9 / .00022 / afr);
      result.lph *= fuelFactor(altitude, c) / fuelFactor(equivalent, isaC(equivalent));
    }
    return result;
  }

  // Freeze the save at its recorded game time. Resolve each wind vector onto
  // the leg's grid course. Keep the original single-cell leg in still air.
  static path(legs, weather, altitude) {
    const cells = [];
    for (const leg of legs) {
      if (!leg.nm) continue;
      const count = weather ? Math.ceil(leg.nm) : 1;
      for (let i = 0; i < count; i++) {
        const cell = {nm: leg.nm / count, along: 0, cross: 0};
        if (weather) {
          const air = weather.at(SavedWeather.point(leg, (i + .5) / count), altitude);
          const rad = leg.course * Math.PI / 180;
          cell.air = air;
          cell.along = air.east * Math.sin(rad) + air.north * Math.cos(rad);
          cell.cross = air.east * Math.cos(rad) - air.north * Math.sin(rad);
        }
        cells.push(cell);
      }
    }
    return cells;
  }

  static groundspeed({kt, fpm}, cell) {
    const vertical = fpm * 60 * .3048 / 1852;
    const gs = Math.sqrt(kt ** 2 - vertical ** 2 - cell.cross ** 2) + cell.along;
    if (!(gs > 0)) throw new RangeError("Wind prevents holding the planned course.");
    return gs;
  }

  // Step outward from each endpoint, backward along the route for descent.
  // Split at weather/leg boundaries as well as every 100 vertical feet.
  vertical(mode, field, peak, cells, weightAt) {
    const step = mode === "climb" ? 1 : -1;
    let index = step === 1 ? 0 : cells.length - 1;
    let available = cells[index].nm, height = field, distance = 0;
    const parts = [];
    while (peak - height > 1e-7) {
      const cell = cells[index];
      if (!cell) return {distance: Infinity};
      const rise = Math.min(100, peak - height);
      const altitude = height + rise / 2;
      const p = this.sampleInAir(mode, altitude, weightAt(mode, altitude), cell.air);
      const gs = FlightPerformance.groundspeed(p, cell);
      const seconds = Math.min(60 * rise / Math.abs(p.fpm), available * 3600 / gs);
      const nm = seconds * gs / 3600;
      parts.push({nm, seconds, lph: p.lph, cell, fieldSideFt: height});
      distance += nm;
      height += seconds * Math.abs(p.fpm) / 60;
      available -= nm;
      if (available < 1e-10) {
        index += step;
        available = cells[index]?.nm;
      }
    }
    return {parts, distance};
  }

  calculate(legs, flight, weightAt = () => flight.weight, weather = null) {
    const {altitude, power} = flight;
    const cruiseAir = weather?.reference(legs, altitude);
    const cruise = this.sampleInAir(power, altitude, weightAt(power, altitude), cruiseAir);
    const nm = legs.at(-1)?.total || 0;
    if (!nm) return {cruise};
    const cells = FlightPerformance.path(legs, weather, altitude);
    const field = p => p.kind === "APT" ? p.facility.elevation_ft : null;
    const departure = field(legs[0].from), arrival = field(legs.at(-1).to);
    const floor = Math.max(departure ?? 0, arrival ?? 0);
    const feet = value => value.toLocaleString("en-US") + " ft";
    if (altitude < floor) {
      return {cruise, warning: "Cruise altitude is below an endpoint. Select at least " + feet(floor) + " on Flight."};
    }
    const profile = peak => {
      const up = this.vertical("climb", departure ?? peak, peak, cells, weightAt);
      const down = this.vertical("descent", arrival ?? peak, peak, cells, weightAt);
      return {up, down, level: nm - up.distance - down.distance};
    };
    const {up, down, level} = profile(altitude);
    if (level < -1e-8) {
      let low = floor, high = altitude;
      if (profile(low).level < -1e-8) {
        return {cruise, warning: "Route too short for the change in field elevation. Add distance to the route."};
      }
      while (high - low > 1) {
        const mid = Math.floor((low + high) / 2);
        if (profile(mid).level >= 0) low = mid;
        else high = mid;
      }
      return {cruise, peak: low, warning: "Insufficient distance to reach " + feet(altitude) +
        ". Maximum achievable altitude is approximately " + feet(low) + ". Lower the altitude on Flight."};
    }
    // Preserve the actual wind-adjusted steps, including each change of slope.
    // Descent was integrated from the destination, so reverse both axes.
    const path = [];
    let station = 0;
    for (const part of up.parts) {
      path.push({nm: station, ft: part.fieldSideFt});
      station += part.nm;
    }
    const toc = up.distance, tod = Math.max(toc, nm - down.distance);
    path.push({nm: toc, ft: altitude});
    if (tod > toc) path.push({nm: tod, ft: altitude});
    station = tod;
    const descent = down.parts.reverse();
    for (const part of descent) {
      station += part.nm;
      path.push({nm: station, ft: part.fieldSideFt});
    }
    path.at(-1).nm = nm;
    const segments = up.parts;
    let start = 0;
    for (const cell of cells) {
      const end = start + cell.nm;
      const distance = Math.min(end, nm - down.distance) - Math.max(start, up.distance);
      if (distance > 0) {
        const p = weather ? this.sampleInAir(power, altitude, weightAt(power, altitude), cell.air) : cruise;
        const seconds = distance / FlightPerformance.groundspeed(p, cell) * 3600;
        segments.push({nm: distance, seconds, lph: p.lph, cell});
      }
      start = end;
    }
    segments.push(...descent);

    const capacity = this.aircraft.usableFuelLitres;
    let index = 0, used = 0, totalSeconds = 0, totalFuel = 0;
    const rows = legs.map(leg => {
      let remaining = leg.nm, seconds = 0, fuel = 0;
      let along = 0, cross = 0;
      while (remaining > 1e-9 && index < segments.length) {
        const part = segments[index];
        const distance = Math.min(part.nm - used, remaining);
        const time = part.seconds * distance / part.nm;
        seconds += time;
        fuel += time * this.clock * part.lph / 3600;
        along += time * part.cell.along;
        cross += time * part.cell.cross;
        remaining -= distance;
        used += distance;
        if (used >= part.nm - 1e-10) {
          index++;
          used = 0;
        }
      }
      totalSeconds += seconds;
      totalFuel += fuel;
      // Average wind components over flight time, including partial cells and
      // phase changes. Air velocity = ground velocity minus wind velocity.
      const kt = seconds ? leg.nm * 3600 / seconds : null;
      if (seconds) {
        along /= seconds;
        cross /= seconds;
      }
      const bearing = (forward, right) =>
        (leg.course + Math.atan2(right, forward) * 180 / Math.PI + 360) % 360;
      const windKt = seconds ? Math.hypot(along, cross) : null;
      const windFrom = windKt > 1e-9 ? bearing(-along, -cross) : null;
      const heading = seconds && Number.isFinite(leg.course) ? bearing(kt - along, -cross) : null;
      return {seconds, fuel, totalSeconds, totalFuel, overCapacity: totalFuel > capacity,
        kt, windKt, windFrom, heading};
    });
    return {cruise, rows, segments, clock: this.clock, profile: {path, toc, tod, altitude}, total: {nm, seconds: totalSeconds, gameSeconds: totalSeconds * this.clock,
      fuel: totalFuel, capacity, overCapacity: totalFuel > capacity, kt: nm * 3600 / totalSeconds}};
  }
}
