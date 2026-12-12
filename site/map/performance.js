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

  // Approximate the continuous vertical profile in slices of at most 100 ft.
  // Integrate once along the whole route, independent of intermediate fixes.
  vertical(mode, from, to, weightAt) {
    const segments = [];
    const count = Math.ceil(Math.abs(to - from) / 100);
    for (let i = 0; i < count; i++) {
      const altitude = from + (to - from) * (i + .5) / count;
      const {kt, fpm, lph} = this.sample(mode, altitude, weightAt(mode, altitude));
      const seconds = 60 * (to - from) / count / fpm;
      const horizontal = Math.sqrt(kt ** 2 - (fpm * 60 * .3048 / 1852) ** 2);
      if (!(horizontal > 0)) throw new RangeError("Invalid horizontal speed");
      segments.push({mode, nm: horizontal * seconds / 3600, seconds, lph});
    }
    return segments;
  }

  calculate(legs, flight, weightAt = () => flight.weight) {
    const {altitude, power} = flight;
    const cruise = this.sample(power, altitude, weightAt(power, altitude));
    const nm = legs.at(-1)?.total || 0;
    if (!nm) return {cruise};
    const field = p => p.kind === "APT" ? p.facility.elevation_ft : null;
    const departure = field(legs[0].from), arrival = field(legs.at(-1).to);
    const floor = Math.max(departure ?? 0, arrival ?? 0);
    const feet = value => value.toLocaleString("en-US") + " ft";
    if (altitude < floor) {
      return {cruise, warning: "Cruise altitude is below an endpoint. Select at least " + feet(floor) + " on Flight."};
    }
    const profile = peak => {
      const up = this.vertical("climb", departure ?? peak, peak, weightAt);
      const down = this.vertical("descent", peak, arrival ?? peak, weightAt);
      const level = nm - [...up, ...down].reduce((d, part) => d + part.nm, 0);
      return {up, down, level};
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
    const segments = [...up];
    if (level > 0) segments.push({mode: "cruise", nm: level, seconds: level / cruise.kt * 3600, lph: cruise.lph});
    segments.push(...down);

    const capacity = this.aircraft.usableFuelLitres;
    let index = 0, used = 0, totalSeconds = 0, totalFuel = 0;
    const rows = legs.map(leg => {
      let remaining = leg.nm, seconds = 0, fuel = 0;
      while (remaining > 1e-9 && index < segments.length) {
        const part = segments[index];
        const distance = Math.min(part.nm - used, remaining);
        const time = part.seconds * distance / part.nm;
        seconds += time;
        fuel += time * this.clock * part.lph / 3600;
        remaining -= distance;
        used += distance;
        if (used >= part.nm - 1e-10) {
          index++;
          used = 0;
        }
      }
      totalSeconds += seconds;
      totalFuel += fuel;
      return {seconds, fuel, totalSeconds, totalFuel, overCapacity: totalFuel > capacity,
        kt: seconds ? leg.nm * 3600 / seconds : null};
    });
    return {cruise, rows, total: {nm, seconds: totalSeconds, gameSeconds: totalSeconds * this.clock,
      fuel: totalFuel, capacity, overCapacity: totalFuel > capacity, kt: nm * 3600 / totalSeconds}};
  }
}
