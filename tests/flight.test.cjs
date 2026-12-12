// Run with node --test tests/flight.test.cjs. No browser or game assets required.
const {test} = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const vm = require("node:vm");
const path = require("node:path");

const read = name => fs.readFileSync(path.join(__dirname, "../site/map", name), "utf8");
const FlightPerformance = vm.runInNewContext(read("performance.js") + "\nFlightPerformance;");
const ac = {
  id: "test-aircraft", profiles: [{id: "fast"}], usableFuelLitres: 20,
  options: [{id: "skis", default: false}], tables: {"0": "clean", "1": "skis"},
  altitudes: [0, 1000, 3000], weights: [100, 300],
  defaults: {altitude: 1000, weight: 200, power: "fast"}
};
const flight = FlightPerformance.defaults(ac);
const mode = (kt, fpm, lph) => ({kt, fpm, lph, throttle: 80, mixture: 90, rpm: 2000});
const phases = {climb: mode(60, 1000, 40), fast: mode(120, 0, 20), descent: mode(90, -500, 10)};
const model = new FlightPerformance(ac, {v: 1, phases}, 6);
const airport = (elevation_ft = 0) => ({kind: "APT", facility: {elevation_ft}});
const fix = {kind: "VP"};
const leg = (from, to, nm, total = nm) => ({from, to, nm, total});
const near = (a, b, eps = 1e-7) => assert.ok(Math.abs(a - b) < eps, a + " differs from " + b);

test("aircraft-specific defaults, options and bilinear interpolation on uneven axes", () => {
  const catalog = {aircraft: [ac]};
  assert.ok(FlightPerformance.valid(catalog, flight));
  for (const edit of [{v: 2}, {equipment: {skis: 1}}, {aircraft: "unknown"}, {weight: 99},
                     {unit: "oz"}, {power: "other"}, {altitude: 3100}]) {
    assert.equal(FlightPerformance.valid(catalog, {...flight, ...edit}), false);
  }
  assert.equal(FlightPerformance.tableKey(ac, {skis: true}), "skis");
  const data = {...phases, fast: {...phases.fast, kt: [80,90,100,110,120,130], lph: [10,20,50]}};
  const grid = new FlightPerformance(ac, {v: 1, phases: data}, 6);
  const p = grid.sample("fast", 1500, 250);
  near(p.kt, 112.5);
  near(p.lph, 27.5);
  near(grid.sample("fast", 3000, 300).kt, 130);
  assert.throws(() => grid.sample("fast", 3001, 250));
  assert.throws(() => new FlightPerformance(ac, {v: 1, phases: {}}));
});

test("level flight, zero-length legs and sixfold fuel draw", () => {
  const cruise = model.calculate([leg(fix, fix, 0), leg(fix, fix, 20)], flight);
  assert.equal(cruise.rows[0].kt, null);
  near(cruise.total.seconds, 600);
  near(cruise.total.gameSeconds, 3600);
  near(cruise.total.fuel, 20);
  near(cruise.total.kt, 120);
  assert.equal(model.calculate([], flight).total, undefined);
  assert.equal(model.calculate([leg(fix, fix, 0)], flight).total, undefined);
});

// Hand-computed horizontal distances for exactly one minute of climb and two of descent.
const up = Math.sqrt(60 ** 2 - (1000 * .3048 * 60 / 1852) ** 2) / 60;
const down = Math.sqrt(90 ** 2 - (500 * .3048 * 60 / 1852) ** 2) / 30;

test("fuel warning uses aircraft capacity before rounding and only above the limit", () => {
  const legs = [leg(fix, fix, 20), leg(fix, fix, .01, 20.01)];
  assert.equal(model.calculate(legs.slice(0, 1), flight).total.overCapacity, false);
  const trip = model.calculate(legs, flight);
  assert.equal(trip.rows[0].overCapacity, false);
  assert.equal(trip.rows[1].overCapacity, true);
  assert.equal(trip.total.overCapacity, true);
  const larger = new FlightPerformance({...ac, usableFuelLitres: 21}, {v: 1, phases}, 6);
  assert.equal(larger.calculate(legs, flight).total.overCapacity, false);
});

test("climb-only and descent-only profiles at non-airport endpoints", () => {
  const ascent = model.calculate([leg(airport(), fix, up)], flight);
  near(ascent.total.seconds, 60);
  near(ascent.total.fuel, 4);
  const descent = model.calculate([leg(fix, airport(), down)], flight);
  near(descent.total.seconds, 120);
  near(descent.total.fuel, 2);
});

test("phase boundaries cross legs without restarting at intermediate airports", () => {
  const d = up + 20 + down;
  const single = model.calculate([leg(airport(), airport(), d)], flight);
  const middle = airport(2700);
  const split = model.calculate([leg(airport(), middle, up / 2),
    leg(middle, fix, up / 2 + 20 + down / 2, d - down / 2), leg(fix, airport(), down / 2, d)], flight);
  near(split.total.seconds, 780);
  near(split.total.fuel, 26);
  near(split.total.kt, d * 3600 / 780);
  near(split.total.fuel, single.total.fuel);
  near(split.rows[0].seconds, 30);
  near(split.rows[1].seconds, 690);
  near(split.rows[1].totalFuel, 25);
  near(split.rows[2].totalSeconds, 780);
  near(split.rows[2].totalFuel, 26);
});

test("infeasible profiles preserve cruise estimates but suppress route performance", () => {
  const short = [leg(airport(), airport(), (up + down) / 2)];
  const result = model.calculate(short, flight);
  near(result.peak, 500, 1.1);
  assert.match(result.warning, /Maximum achievable/);
  assert.ok(result.cruise);
  assert.equal(result.total, undefined);
  assert.equal(result.rows, undefined);
  assert.ok(model.calculate(short, {...flight, altitude: result.peak}).total);
  assert.match(model.calculate([leg(airport(1100), fix, 4)], flight).warning, /below/);
  assert.match(model.calculate([leg(airport(1000), airport(), 1)], flight).warning, /field elevation/);
  near(model.calculate([leg(fix, airport(), down / 2)], flight).peak, 500, 1.1);
});

test("shipped tables and settings are compatible with the frontend", () => {
  const catalog = JSON.parse(read("performance/catalog.json"));
  for (const aircraft of catalog.aircraft) {
    const settings = FlightPerformance.defaults(aircraft);
    assert.ok(FlightPerformance.valid(catalog, settings));
    for (const hash of new Set(Object.values(aircraft.tables))) {
      const table = JSON.parse(read("performance/" + hash + ".json"));
      const actual = new FlightPerformance(aircraft, table, catalog.clock);
      // The power help explains the presets in order of speed and fuel per mile.
      for (const ft of aircraft.altitudes) {
        for (const weight of aircraft.weights) {
          let previous;
          for (const profile of aircraft.profiles) {
            const p = actual.sample(profile.id, ft, weight);
            if (previous) {
              assert.ok(p.kt > previous.kt);
              assert.ok(p.lph / p.kt > previous.lph / previous.kt);
            }
            previous = p;
          }
        }
      }
      for (const profile of aircraft.profiles) {
        const result = actual.calculate([leg(airport(1200), airport(5000), 70)],
          {...settings, power: profile.id, altitude: 12345});
        assert.ok(result.total.fuel > 0 && result.total.kt > 0);
        near(result.rows[0].seconds, result.total.seconds);
      }
    }
  }
});
