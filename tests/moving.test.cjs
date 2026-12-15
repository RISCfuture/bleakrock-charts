// Run with node --test tests/moving.test.cjs. Uses no installation or network.
const {test} = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");

const read = name => fs.readFileSync(path.join(__dirname, "../site/map", name), "utf8");
const site = "https://example.invalid/bleakrock-charts/";
const modules = ["navdata.js", "performance.js", "profile.js", "profile_view.js", "diagram.js", "moving.js"];
const {ProfileTerrain, NavData, profileClearance, profileObstacles, movingPosition, movingProgress,
  cruiseRange, diagramPoint} = vm.runInNewContext(modules.map(read).join("\n") +
  "\n({ProfileTerrain, NavData, profileClearance, profileObstacles, movingPosition, movingProgress, cruiseRange, diagramPoint})", {
    document: {baseURI: site, currentScript: {dataset: {terrain: "terrain", survey: "survey"}}},
    location: {href: site}, URL
  });
const near = (a, b, eps = 1e-7) => assert.ok(Math.abs(a - b) < eps, a + " differs from " + b);
const point = (x, z, ident) => ({x: x * 1852, z: z * 1852, ident});
const a = point(0, 0, "A"), b = point(10, 0, "B"), c = point(10, 10, "C");
const route = {legs: [{from: a, to: b, nm: 10, total: 10}, {from: b, to: c, nm: 10, total: 20}]};
const legs = ProfileTerrain.legs(route);

test("track projection and waypoint sequencing respect finite legs, turns and route crossings", () => {
  assert.equal(movingPosition([], b), null);
  const p = movingPosition(legs, point(3, -.2));
  near(p.cross, .2);
  near(p.station, 3);
  near(movingPosition(legs, point(-4, 3)).cross, 5);
  near(movingPosition(legs, point(10, 11)).station, 20);
  assert.equal(movingPosition(legs, b, 0).index, 1);
  assert.equal(movingPosition(legs, point(9.96, 0), 1).index, 1);
  const reversed = ProfileTerrain.legs({legs: [route.legs[0], {from:b, to:a, nm:10, total:20}]});
  near(movingPosition(reversed, point(3, 0), 1).station, 17);
  near(movingPosition(reversed, point(3, 0), 0).station, 3);
});

test("bearing is grid, distance is direct, and time/fuel only extrapolate on route", () => {
  const result = {
    clock: 6,
    segments: [{nm: 2.5, seconds: 120, lph: 32}, {nm: 7.5, seconds: 180, lph: 12},
      {nm: 10, seconds: 400, lph: 18}],
    total: {nm: 20, seconds: 700, fuel: 22}
  };
  const readout = sample => movingProgress(movingPosition(legs, sample), sample, route, result);
  const halfway = readout(point(5, 0));
  near(halfway.bearing, 90);
  near(halfway.nm, 5);
  assert.equal(halfway.next, "B");
  near(halfway.fuel, 14.4);
  near(halfway.eta, 520);
  near(readout(a).eta, result.total.seconds);
  near(readout(a).fuel, result.total.fuel);
  near(readout(point(10, 2)).bearing, 0);
  near(readout(c).eta, 0);
  assert.equal(readout(c).bearing, null);
  const off = readout(point(6, 3));
  near(off.nm, 5);
  assert.equal(off.eta, null);
  assert.equal(off.fuel, null);
});

test("cruise range integrates local wind, aircraft consumption and game clock, clipped at chart edges", () => {
  const plane = {...a, extra:{fuelL:6, clock:6}};
  const model = {sampleInAir: () => ({kt:100, lph:20, fpm:0})};
  const bounds = {west:-18520, south:-18520, east:18520, north:18520};
  const calm = cruiseRange(plane, model, {}, null, bounds);
  for (const edge of calm.ring) near(NavData.distance(a, edge), 5);
  const wind = {at: () => ({east:10, north:0})};
  const w = cruiseRange(plane, model, {}, wind, bounds);
  near(w.ring[18].x / 1852, 5.5);
  near(w.ring[54].x / 1852, -4.5);
  near(w.ring[0].z / 1852, Math.sqrt(100 ** 2 - 10 ** 2) / 20);
  const edge = cruiseRange({...plane, x: 9 * 1852}, model, {}, null, bounds);
  assert.ok(edge.ring.every(p => p.x <= bounds.east + 1e-6));
  assert.ok(edge.arcs.flat().every(p => p.x < bounds.east));
  assert.equal(cruiseRange(a, model, {}, wind, bounds), null);
});

test("reserve and empty rings share one wind integration and spend game-clock minutes only once", () => {
  const model = {clock:6, sampleInAir: () => ({kt:100, lph:20, fpm:0})};
  const plane = {...a,extra:{fuelL:60}};
  const bounds = {west:-185200, south:-185200, east:185200, north:185200};
  const wind = {at: () => ({east:10,north:0})};
  const vfr = cruiseRange(plane,model,{},wind,bounds,30);
  const ifr = cruiseRange(plane,model,{},wind,bounds,45);
  near(vfr.reserveL,10);
  near(ifr.reserveL,15);
  near(vfr.reserve.ring[18].x / 1852, 110 * 50 / 120);
  near(ifr.reserve.ring[54].x / 1852, -90 * 45 / 120);
  near(vfr.ring[18].x / 1852,55);
  assert.deepEqual(vfr.ring,ifr.ring);
  assert.equal(vfr.reserve.arcs.length,1);
  assert.equal(vfr.reserve.arcs[0].length,73);
  const faster = cruiseRange({...plane,extra:{clock:12,fuelL:60}},model,{},wind,bounds,30);
  near(faster.reserveL,vfr.reserveL);
  near(faster.reserve.ring[18].x,vfr.reserve.ring[18].x / 2);
});

test("reserve can run out or meet the chart edge independently of the empty ring", () => {
  const model = {clock:6, sampleInAir: () => ({kt:100, lph:20, fpm:0})};
  const bounds = {west:-18520, south:-18520, east:18520, north:18520};
  const range = fuelL => cruiseRange({...a, extra:{fuelL}},model,{},null,bounds,30);
  for (const fuel of [3,10]) {
    const limit = range(fuel);
    assert.equal(limit.reserve,null);
    near(limit.ring[0].z / 1852,100 * fuel / 120);
  }
  const clipped = range(17);
  assert.equal(clipped.arcs.length,0);
  assert.equal(clipped.reserve.arcs.length,1);
  near(clipped.reserve.ring[0].z / 1852,700/120);
  assert.equal(range(40).reserve.arcs.length,0);
});

test("terrain highlights interpolate both exact thresholds, retaining coverage gaps", () => {
  const ridge = [{nm:0, ft:0}, {nm:3, ft:1500}, {nm:4, ft:null}, {nm:5, ft:1000}, {nm:6, ft:1000}];
  const level = [{nm:0, ft:1500}, {nm:6, ft:1500}];
  const bands = profileClearance(ridge, level);
  assert.equal(bands.length, 3);
  assert.equal(bands[0].limit, 1000);
  near(bands[0].points[0].nm, 1);
  near(bands[0].points.at(-1).nm, 2);
  assert.equal(bands[1].limit, 500);
  near(bands[1].points.at(-1).nm, 3);
  near(bands[2].points[0].nm, 5);
  assert.equal(bands[2].limit, 500);
  const valley = [{nm:0, ft:1800}, {nm:1, ft:0}, {nm:2, ft:1800}];
  assert.equal(profileClearance([{nm:0, ft:0}, {nm:2, ft:0}], valley).length, 3);
});

test("stock obstacle projections retain the 0.5 NM corridor, rounded bends and return passes", () => {
  const found = profileObstacles(legs, [
    point(3, -.25), point(4, .251), point(-.05, 0), point(10.1, -.1), point(10, 10.02), point(10.2, 5)
  ]);
  assert.equal(found.length, 3);
  near(found[0].nm, 3);
  near(found[1].nm, 10);
  near(found[2].nm, 15);
  const outBack = ProfileTerrain.legs({legs: [route.legs[0], {from:b, to:a, nm:10, total:20}]});
  assert.equal(profileObstacles(outBack, [point(3, .1)]).length, 2);
});

test("published ground plans match airport locations and mask the header, compass and scale", () => {
  const features = JSON.parse(read("features.json"));
  const survey = JSON.parse(read("survey.json"));
  const nav = new NavData(features);
  assert.equal(survey.build, String(features.game_build));
  assert.equal(survey.edition, features.edition);
  assert.ok(survey.obstacles.length > 0);
  assert.ok(survey.obstacles.every(p => p.top_ft - p.base_ft >= 20));
  const plans = features.groups.flatMap(g => (g.airport?.plates || [])
    .filter(p => p.title === "Airport diagram").map(p => [p.index, nav.world(g.x, g.y)]));
  assert.equal(Object.keys(survey.diagrams).length, plans.length);
  assert.ok(plans.length);
  for (const [index, arp] of plans) {
    const plan = survey.diagrams[index];
    const [x, z, u, v] = plan.center;
    const at = (a, b) => diagramPoint(plan, {x: x + (a - u) / plan.scale, z: z - (b - v) / plan.scale});
    assert.ok(diagramPoint(plan, arp));
    assert.ok(at(u, v));
    assert.equal(at(200, 30), null);
    assert.equal(at(27, 85), null);
    assert.equal(at(64, plan.mask[2][1] - 12), null);
    assert.equal(at(200, 560), null);
    assert.ok(diagramPoint(plan, {x, z: z + 20})[1] < at(u, v)[1]);
  }
});

test("the published approach and departure masks cover their fields, excluding insets and profiles", () => {
  const features = JSON.parse(read("features.json"));
  const survey = JSON.parse(read("survey.json"));
  const nav = new NavData(features);
  for (const group of features.groups) {
    for (const plate of group.airport?.plates || []) {
      if (plate.title === "Airport diagram") continue;
      const plan = survey.procedures[plate.index];
      if (plate.title.endsWith("notes")) {
        assert.equal(plan, undefined);
        continue;
      }
      const [cx, cz, u, v] = plan.center;
      const at = (a, b) => diagramPoint(plan, {x: cx + (a - u) / plan.scale, z: cz - (b - v) / plan.scale});
      assert.ok(diagramPoint(plan, nav.world(group.x, group.y)), plate.index);
      assert.equal(at(200, 100), null);
      assert.equal(at(200, 520), null);
      assert.equal(at(30, 275), null);
      if (plate.index === "10-3") {
        assert.equal(at(120, 140), null); // obstacle note
        assert.equal(at(363, 150), null); // north arrow
      }
      if (plate.index === "23-1") assert.equal(at(51, 153), null); // contour key
    }
  }
});
