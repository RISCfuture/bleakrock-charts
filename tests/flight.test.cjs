// Run with node --test tests/flight.test.cjs. No browser or game assets required.
const {test} = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const vm = require("node:vm");
const path = require("node:path");

const read = name => fs.readFileSync(path.join(__dirname, "../site/map", name), "utf8");
const {FlightPerformance, SavedWeather} = vm.runInNewContext(
  read("weather.js") + "\n" + read("performance.js") + "\n({FlightPerformance, SavedWeather});");
const {ProfileTerrain, profileHeight, profileStrikes} = vm.runInNewContext(
  read("navdata.js") + "\n" + read("profile.js") + "\n({ProfileTerrain, profileHeight, profileStrikes});");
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
  const cruise = model.calculate([leg(fix, fix, 0), {...leg(fix, fix, 20), course: 115}], flight);
  assert.equal(cruise.rows[0].kt, null);
  assert.equal(cruise.rows[0].heading, null);
  assert.equal(cruise.rows[0].windKt, null);
  assert.equal(cruise.rows[1].windKt, 0);
  assert.equal(cruise.rows[1].windFrom, null);
  near(cruise.rows[1].heading, 115);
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

function save() {
  const data = {
    SaveProfile: {value: {NewGame: false, PlayerPosition: {x: -44500, z: -44500}}},
    "GameTime:GameTime": {value: {ElapsedTimeInternal: 3.5}},
    "WeatherRailRoad:WeatherController": {value: {weatherRailRoadActive: false}}
  };
  for (const [name] of SavedWeather.centers) {
    const keys = [0, 1].map(time => ({time, value: 5, inTangent: -2, outTangent: 2}));
    data["MapRegion:" + name] = {value: {regionalTemperatureData: {currentDayTimeTemperature: {keys}}}};
    data["RegionalWindDatas:" + name] = {value: {currentRegionWindSpeed: 5}};
  }
  return data;
}

test("DSG snapshots evaluate Hermite curves, skip unrelated ES3 NaNs and reject incomplete data", () => {
  const source = save();
  const json = JSON.stringify(source).replace(/}$/, ',"battery":NaN,"ocean":-Infinity,"label":"NaN"}');
  const wx = SavedWeather.parse("\uFEFF" + json);
  assert.equal(wx.time, "12:00");
  const air = wx.reference([], 0);
  near(air.baseC, 5.5);
  near(air.north, 9.7192);
  near(air.east, 0);
  assert.throws(() => SavedWeather.parse("{}"));
  assert.throws(() => SavedWeather.parse(json.replace('"currentRegionWindSpeed":5', '"currentRegionWindSpeed":NaN')));
  source["MapRegion:Autumn"].value.regionalTemperatureData.currentDayTimeTemperature.keys.reverse();
  assert.throws(() => new SavedWeather(source));
});

test("regional gradient and scripted controller targets produce wind vectors toward the correct quadrant", () => {
  const data = save();
  for (const key of data["MapRegion:Wetlands"].value.regionalTemperatureData.currentDayTimeTemperature.keys) key.value = -10;
  const point = {x: -44500, z: -36000};
  const wind = new SavedWeather(data).at(point, 5000);
  near(wind.north, -9.7192);
  near(wind.east, 0);
  data["WeatherRailRoad:WeatherController"].value.weatherRailRoadActive = true;
  const mission = {isMissionActive: true, introWeatherIndexStart: 2, introWeatherIndexEnd: 3};
  data["IntroStep7:Step7"] = {value: {introMissionTracker: [mission]}};
  const scripted = new SavedWeather(data).at(point, 5000);
  near(scripted.east, 9.7192);
  near(scripted.north, 0);
  mission.isMissionCompleted = true;
  near(new SavedWeather(data).at(point, 5000).east, 7 * 1.94384);
});

test("tailwind, headwind and crosswind change ground time and fuel without changing TAS", () => {
  const wx = new SavedWeather(save());
  const south = {...fix, x: -44500, z: -44500}, north = {...south, z: -25980};
  for (const [course, expected] of [[0, 129.7192], [180, 110.2808], [90, Math.sqrt(120**2 - 9.7192**2)]]) {
    const trip = model.calculate([{...leg(south, north, 10), course}], flight, undefined, wx);
    const [row] = trip.rows;
    near(row.windKt, 9.7192);
    near(row.windFrom, 180);
    near(row.heading, course === 90 ? 90 + Math.asin(9.7192 / 120) * 180 / Math.PI : course);
    near(row.kt, expected);
    near(trip.cruise.kt, 120);
    near(trip.total.kt, expected);
    near(trip.total.seconds, 36000 / expected);
    near(trip.total.fuel, 1200 / expected);
  }
  assert.throws(() => FlightPerformance.groundspeed(mode(60, 0, 60), {along: 0, cross: 70}), /course/);
});

test("leg wind is a time-weighted vector and headings wrap across grid north", () => {
  const route = [{...leg({...fix, x: 0, z: 0}, {...fix, x: 0, z: 3704}, 2), course: 0}];
  const fly = (first, second) => model.calculate(route, flight, undefined, {
    at: ({z}) => ({baseC: 5, ...(z < 1852 ? first : second)}),
    reference: () => ({baseC: 5})
  }).rows[0];
  // Equal distances, but the second mile takes longer in the headwind.
  const row = fly({east: 10, north: 0}, {east: 10, north: -20});
  const first = Math.sqrt(120 ** 2 - 10 ** 2), second = first - 20;
  const headwind = 20 * first / (first + second);
  near(row.kt, 2 / (1 / first + 1 / second));
  near(row.windKt, Math.hypot(10, headwind));
  near(row.windFrom, 360 - Math.atan2(10, headwind) * 180 / Math.PI);
  near(row.heading, 360 - Math.asin(10 / 120) * 180 / Math.PI);

  const balanced = fly({east: 10, north: -20}, {east: -10, north: -20});
  near(balanced.windKt, 20);
  assert.equal(balanced.windFrom, 0);
  assert.equal(balanced.heading, 0);
});

test("climb and descent use their own wind cells, keeping the original physical rates", () => {
  const wx = new SavedWeather(save());
  const south = {...airport(), x: -44500, z: -44500}, north = {...south, z: -25980};
  const trip = model.calculate([{...leg(south, north, 10), course: 0},
    {...leg(north, south, 10, 20), course: 180}], flight, undefined, wx);
  const out = (10 - up - 9.7192 / 60) / 129.7192;
  const back = (10 - down + 9.7192 / 30) / 110.2808;
  near(trip.rows[0].seconds, 60 + out * 3600);
  near(trip.rows[1].seconds, 120 + back * 3600);
  near(trip.rows[0].heading, 0);
  near(trip.rows[1].heading, 180);
  near(trip.profile.toc, up + 9.7192 / 60);
  near(trip.profile.tod, 20 - down + 9.7192 / 30);
  near(profileHeight(trip.profile.path, trip.profile.toc / 2), 500);
  near(profileHeight(trip.profile.path, 12), 1000);
  near(profileHeight(trip.profile.path, (trip.profile.tod + 20) / 2), 500);
  near(profileHeight(trip.profile.path, 20), 0);
  for (const row of trip.rows) {
    near(row.windFrom, 180);
    near(row.windKt, 9.7192);
  }
  near(trip.total.fuel, 6 + 120 * (out + back));
});

test("corridor follows turns, samples both sides, excludes distant peaks and preserves unknown coverage", () => {
  const origin = {x: 0, z: 0}, north = {x: 0, z: 1852}, east = {x: 1852, z: 1852};
  const legs = ProfileTerrain.legs({legs: [leg(origin, origin, 0), leg(origin, north, 1), leg(north, east, 1, 2)]});
  const edges = ProfileTerrain.edges(legs);
  for (const side of edges) {
    near(Math.abs(side[0].x), 463);
    near(Math.abs(side.at(-1).z - 1852), 463);
  }
  near(ProfileTerrain.position(legs, 1.25).x, 463);
  near(ProfileTerrain.position(legs, 1.25).z, 1852);
  const cells = new Uint16Array(80 * 80);
  const terrain = new ProfileTerrain({west: -1600, south: -1600, step: 64, width: 80, height: 80}, cells);
  cells[25 * 80 + 18] = 800;
  cells[26 * 80 + 31] = 0x8000 | 1200;
  cells[26 * 80 + 33] = 22000;
  cells[58 * 80 + 20] = 4500; // outer arc at the turn
  const samples = terrain.sample(legs);
  assert.equal(samples[0].ft, 800);
  assert.ok(samples.some(s => s.ft === 1200 && s.estimated));
  assert.equal(Math.max(...samples.map(s => s.ft)), 4500);
  assert.equal(samples.find(s => s.nm === 1).ft, 4500);
  assert.equal(terrain.section(-1560, 0, 0, 1).ft, null);
  const start = {...origin, ...airport(675)}, end = {...east, ...airport(800)};
  const colocated = ProfileTerrain.legs({legs: [leg(start, origin, 0), leg(origin, north, 1),
    leg(north, east, 1, 2), leg(east, end, 0, 2)]});
  const pinned = terrain.sample(colocated);
  assert.equal(pinned[0].ft, 675);
  assert.equal(pinned.at(-1).ft, 800);
});

const trace = pairs => pairs.map(([nm, ft]) => ({nm, ft}));
test("strikes interpolate the first entry per ridge, handle flight bends and skip data gaps", () => {
  const legs = [leg(fix, fix, 4)];
  const ground = trace([[0, 500], [1, 1500], [2, 1500], [3, 500], [4, 2500]]);
  const level = trace([[0, 1000], [4, 1000]]);
  const hits = profileStrikes(ground, level, legs);
  assert.equal(hits.length, 2);
  near(hits[0].nm, .5);
  near(hits[1].nm, 3.25);
  near(hits[1].ft, 1000);
  assert.equal(profileStrikes(trace([[0, 0], [2, null], [4, 0]]), level, legs).length, 0);
  const bend = trace([[0, 2000], [1, 500], [4, 2000]]);
  near(profileStrikes(level, bend, legs)[0].nm, 2 / 3);
  const fine = trace([[0, 0], [1, 2000], [2, 999], [2.01, 2000], [4, 0]]);
  assert.equal(profileStrikes(fine, level, legs, 64 / 1852).length, 1);
});

test("only shallow local airport contacts are suppressed, including during descent", () => {
  const legs = [leg(airport(), airport(), 4)];
  const flight = trace([[0, 0], [1, 500], [3, 500], [4, 0]]);
  const low = trace([[0, 0], [.1, 250], [.3, 0], [3.7, 0], [3.9, 250], [4, 0]]);
  assert.equal(profileStrikes(low, flight, legs).length, 0);
  assert.equal(profileStrikes(low, flight, [leg(fix, fix, 4)]).length, 2);
  low[1].ft = 800;
  low[4].ft = 800;
  const severe = profileStrikes(low, flight, legs);
  assert.equal(severe.length, 2);
  near(severe[0].nm, 0);
  assert.ok(severe[1].nm > 3.7 && severe[1].nm < 3.9);
  const extended = trace([[0, 0], [.2, 150], [.6, 350], [1, 0], [4, 0]]);
  near(profileStrikes(extended, flight, legs)[0].nm, 0);
  const high = trace([[0, 0], [.2, 330], [.3, 0], [4, 0]]);
  const fast = trace([[0, 0], [1, 1500], [4, 0]]);
  assert.equal(profileStrikes(high, fast, legs).length, 1);
});

test("weather-corrected stock cruise approximates a direct non-ISA solve at the route midpoint", () => {
  const aircraft = JSON.parse(read("performance/catalog.json")).aircraft[0];
  const stock = FlightPerformance.defaults(aircraft);
  const table = JSON.parse(read("performance/" + FlightPerformance.tableKey(aircraft, stock.equipment) + ".json"));
  const steed = new FlightPerformance(aircraft, table, 6);
  // Direct solver at 5000 ft with a regional base temperature of 0.4 °C.
  const sample = steed.sampleInAir("normal", 5000, 640, {baseC: .4});
  near(sample.kt, 95.45445, .02);
  near(sample.lph, 25.78607, .02);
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
