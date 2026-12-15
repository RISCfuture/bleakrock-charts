"use strict";

// All distances are along the route, with conditions sampled on its centerline.
// The depth of a game cloud is global. Only its horizontal coverage varies.
function drawVerticalWeather(svg, {box, x, y, total, ceiling, legs, profile, terrain, weather}) {
  if (!weather || !legs.length || !(total > 0) || !(box.width > 0 && box.height > 0 && ceiling > 0)) return;
  const enabled = name => {
    const toggle = $("wx-profile-" + name);
    return toggle?.checked && !toggle.disabled;
  };
  const grid = weather.grid;
  const cloud = grid && enabled("cloud"), ice = enabled("ice"), rain = grid && enabled("rain");
  const freeze = enabled("freeze"), wind = profile && !weather.noWind && enabled("wind");
  const turbulence = terrain && !weather.noWind && enabled("turbulence");
  const thunder = enabled("thunder");
  if (!(cloud || ice || rain || freeze || wind || turbulence || thunder)) return;

  const defs = svg.querySelector("defs") || profileSvg("defs", {}, svg);
  profileSvg("rect", box, profileSvg("clipPath", {id:"vertical-bounds"}, defs));
  const scene = profileSvg("g", {"clip-path":"url(#vertical-bounds)", "pointer-events":"none"}, svg);
  const group = name => profileSvg("g", {class:"profile-" + name}, scene);
  const position = nm => ProfileTerrain.position(legs, nm);
  const n = Math.ceil(box.width);
  const width = box.width / n;
  const indexNM = i => (i + .5) * total / n;
  const round = value => +value.toFixed(2);

  // Batch adjacent columns by paint so a long flight needs a handful of SVG
  // paths rather than thousands of individual raster cells.
  const paths = new Map();
  const band = (paint, i, top, bottom) => {
    if (!(bottom > top)) return;
    const left = round(box.x + i * width), right = round(box.x + (i+1) * width);
    const rectangle = "M" + left + " " + round(top) + "H" + right + "V" + round(bottom) + "H" + left + "Z";
    paths.set(paint, (paths.get(paint) || "") + rectangle);
  };
  const paintBands = (name, attrs) => {
    if (!paths.size) return;
    const parent = group(name);
    for (const [paint, d] of paths) {
      profileSvg("path", {d, "shape-rendering":"crispEdges", ...attrs(paint)}, parent);
    }
    paths.clear();
  };

  if (cloud || ice || rain) {
    const samples = Array.from({length:n}, (_, i) => gridPixel(grid, position(indexNM(i))));
    const deck = icingDeck(weather);
    const base = deck.baseM / .3048, top = deck.topM / .3048;
    if (cloud && top > 0 && base < ceiling) {
      const shade = profileSvg("linearGradient", {id:"sky-cloud", gradientUnits:"userSpaceOnUse",
        x1:0, x2:0, y1:y(top), y2:y(base)}, defs);
      profileSvg("stop", {offset:0, "stop-color":"#ffffff"}, shade);
      profileSvg("stop", {offset:1, "stop-color":"#667c93"}, shade);
      samples.forEach((sample,i) => {
        if (sample?.cloud > 0) band(Math.ceil(12 * Math.sqrt(sample.cloud)), i, y(top), y(base));
      });
      paintBands("cloud", level => ({fill:"url(#sky-cloud)", opacity:level / 12}));
    }
    if (rain) {
      // PrecipitationController tests the horizontal texture only. Even a
      // live grid cannot support a claim about the height of the returns.
      samples.forEach((sample,i) => {
        if (sample?.rain > .2) band(rainColor(sample.rain), i, box.y, box.y + 10);
      });
      paintBands("rain", fill => ({fill}));
    }
    if (ice && top > 0 && base < ceiling) {
      const hatch = profileSvg("pattern", {id:"sky-ice",width:6,height:6,patternUnits:"userSpaceOnUse"}, defs);
      profileSvg("path", {d:"M0 6L6 0", stroke:"#006eb5", "stroke-width":1.4, opacity:.6}, hatch);
      samples.forEach((sample,i) => {
        // AircraftIcing uses IsPlayerInCloud, not a separate temperature test.
        const risk = iceRisk(weather,position(indexNM(i)));
        if (!risk) return;
        band(grid ? "zone" : ICE_SCALE[risk-1][1], i, y(top), y(base));
        if (!profile) return;
        const ft = profileHeight(profile.path, indexNM(i));
        if (ft > base && ft < top) band("encounter", i, y(ft) - 5, y(ft) + 5);
      });
      paintBands("ice", kind => kind === "zone" ? {fill:"url(#sky-ice)"} :
        kind === "encounter" ? {fill:"#005ea3", opacity:.9} : {fill:kind, opacity:.43});
    }
  }

  if (thunder) {
    // The simulator has no storm height. Use a strip above the route.
    const start = box.y + (enabled("rain") ? 11 : 0);
    for (let i = 0; i < n; i++) {
      const risk = thunderRisk(weather.regionAt(position(indexNM(i))));
      if (risk) band(THUNDER_SCALE[risk-1][1], i, start, start + 8);
    }
    paintBands("thunder", fill => ({fill}));
  }

  if (turbulence) {
    // Use the point survey only where known, and stop as soon as the game's
    // AGL-dependent gust envelope goes to zero. Terrain masks the lower edge.
    const step = ceiling / box.height;
    for (let i = 0; i < n; i++) {
      const p = position(indexNM(i));
      const ground = groundAt(terrain,p);
      if (ground == null) continue;
      for (let ft = ground; ft < ceiling; ft += step) {
        const color = turbulenceColor(turbulenceStrength(weather, p, ft, terrain));
        if (!color) break;
        band(color, i, y(ft + step), y(ft));
      }
    }
    paintBands("turbulence", fill => ({fill, opacity:.86}));
  }

  if (freeze) {
    const count = Math.ceil(box.width / 4);
    let d = "", start = true;
    for (let i = 0; i <= count; i++) {
      const nm = total * i/count, p = position(nm);
      // The simulator applies 3°C per 1,000 ft. Its regional blend itself
      // varies slightly with altitude, so refine the crossing at that height.
      let ft = 0;
      for (let j = 0; j < 3; j++) {
        const metres = Math.max(0, Math.min(ceiling,ft)) * .3048;
        const baseC = weather.blend(p.x,405 + metres,p.z).baseC;
        ft = Number.isFinite(baseC) ? baseC * 1000 / 3 : NaN;
        if (!Number.isFinite(ft)) break;
      }
      if (!Number.isFinite(ft)) { start = true; continue; }
      d += (start ? "M" : "L") + round(x(nm)) + " " + round(y(ft));
      start = false;
    }
    if (d) {
      const line = group("freeze");
      for (const [stroke, weight] of [["#ffffff",3.4],["#007897",1.8]]) {
        profileSvg("path", {d, fill:"none", stroke, "stroke-width":weight, "stroke-dasharray":"5 3"}, line);
      }
    }
  }

  if (wind) {
    const row = group("wind");
    const count = Math.max(1, Math.floor(box.width / 58));
    const center = box.y + (enabled("vis") ? 34 : 18) + (enabled("rain") ? 10 : 0) + (thunder ? 9 : 0);
    for (let i = 0; i < count; i++) {
      const nm = total * (i + .5) / count;
      const {east,north} = weather.at(position(nm), profileHeight(profile.path,nm));
      if (![east,north].every(Number.isFinite)) continue;
      const barb = windBarb(east,north);
      barb.setAttribute("x", x(nm) - 17);
      barb.setAttribute("y", center - 17);
      barb.style.width = barb.style.height = "34px";
      row.append(barb);
    }
  }
}
