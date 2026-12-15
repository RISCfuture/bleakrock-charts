"use strict";

// Resolve before pushState changes the page's relative path.
const profileTerrainURL = new URL(document.currentScript.dataset.terrain, location.href);

function profileSvg(tag, attributes, parent, text) {
  const node = document.createElementNS("http://www.w3.org/2000/svg", tag);
  for (const [name, value] of Object.entries(attributes)) node.setAttribute(name, value);
  if (text !== undefined) node.textContent = text;
  if (parent) parent.append(node);
  return node;
}

function strikeSymbol(parent, x, y) {
  const group = profileSvg("g", {transform: "translate(" + x + " " + y + ")", class: "strike-symbol"}, parent);
  for (const [stroke, width] of [["white", 5.5], ["#dc101e", 3.3]]) {
    profileSvg("path", {d: "M-5,-5L5,5M-5,5L5,-5", stroke, "stroke-width": width, "stroke-linecap": "round"}, group);
  }
}

function profileInterval(target) {
  const base = 10 ** Math.floor(Math.log10(target));
  return base * [1, 2, 2.5, 5, 10].find(n => n * base >= target);
}

// Use the same corridor maximum and flight path as the strike calculation.
// Split at both sets of vertices and solve each threshold crossing on the
// two linear segments. Never bridge a gap in the survey.
function profileClearance(samples, path) {
  const bands = [];
  let i = 0, j = 0, previous;
  while (i < samples.length || j < path.length) {
    const nm = Math.min(samples[i]?.nm ?? Infinity, path[j]?.nm ?? Infinity);
    if (samples[i]?.nm === nm) i++;
    if (path[j]?.nm === nm) j++;
    const ft = profileHeight(samples, nm);
    if (ft === null) { previous = null; continue; }
    const delta = profileHeight(path, nm) - ft;
    if (previous && nm > previous.nm) {
      const cuts = [0, 1];
      for (const threshold of [500, 1000]) {
        const t = (threshold - previous.delta) / (delta - previous.delta);
        if (t > 0 && t < 1) cuts.push(t);
      }
      cuts.sort((a, b) => a - b);
      const at = t => ({nm: previous.nm + (nm - previous.nm) * t, ft: previous.ft + (ft - previous.ft) * t});
      for (let k = 1; k < cuts.length; k++) {
        const a = cuts[k - 1], b = cuts[k];
        const clearance = previous.delta + (delta - previous.delta) * (a + b) / 2;
        if (clearance > 1000) continue;
        const limit = clearance <= 500 ? 500 : 1000;
        const start = at(a), end = at(b), band = bands.at(-1);
        if (band?.limit === limit && Math.abs(band.points.at(-1).nm - start.nm) < 1e-8)
          band.points.push(end);
        else bands.push({limit, points: [start, end]});
      }
    }
    previous = {nm, ft, delta};
  }
  return bands;
}

// Project each surveyed structure onto every pass within the corridor.
// A bend can see the same structure from both legs. Show it once, at the
// closest station, but retain later passes on a return or crossing route.
function profileObstacles(legs, obstacles) {
  const result = [];
  for (const item of obstacles) {
    let previous;
    for (const leg of legs) {
      const x = item.x - leg.from.x, z = item.z - leg.from.z;
      const along = x * leg.dx + z * leg.dz;
      if ((leg === legs[0] && along < 0) || (leg === legs.at(-1) && along > leg.nm * NM_M)) continue;
      const offset = Math.max(0, Math.min(leg.nm * NM_M, along));
      const distance = Math.hypot(x - offset * leg.dx, z - offset * leg.dz);
      if (distance > ProfileTerrain.halfWidth) continue;
      const nm = leg.total - leg.nm + offset / NM_M;
      if (previous && nm - previous.nm < 2 * ProfileTerrain.halfWidth / NM_M) {
        if (previous.distance <= distance) continue;
        result.pop();
      }
      previous = {...item, distance, nm};
      result.push(previous);
    }
  }
  return result.sort((a, b) => a.nm - b.nm);
}

class ProfilePanel {
  constructor(build) {
    this.build = build;
    strikeSymbol($("profile-strike-key"), 0, 0);
    this.layer = L.layerGroup();
    this.chart = $("profile-chart");
    this.readout = $("profile-readout");
    this.key = element("div", "", "profile-key profile-supplement");
    this.chart.before(this.key);
    $("profile-obstacles").addEventListener("change", () => { this.obstacleError = false; });
    this.resize = new ResizeObserver(() => {
      if (this.route && this.chart.clientWidth && this.chart.clientWidth !== this.width) this.draw();
    });
    this.resize.observe(this.chart);
    $("retry-terrain").onclick = () => this.load();
  }

  async load() {
    if (this.loading) return;
    this.loading = true;
    this.failed = false;
    this.render();
    try {
      this.terrain = await ProfileTerrain.load(profileTerrainURL, this.build);
    } catch {
      this.failed = true;
    }
    this.loading = false;
    this.render();
    if (["terrain", "turbulence"].includes($("wx-field").value) || $("wx-wind").checked) layers.draw();
  }

  hide() {
    this.clearCursor();
    this.layer.remove().clearLayers();
    this.route = this.samples = null;
    this.refit = false;
    map.setMaxBounds(bounds.pad(.08));
  }

  preview(inserting) {
    // A pending dragged point is not yet part of the calculated flight.
    if (inserting) this.layer.remove();
    else this.layer.addTo(map);
  }

  coordinate(point) {
    const {u, v} = nav.normalized(point.x, point.z);
    return coordinate(u, v);
  }

  fit() {
    this.refit = this.loading || Boolean(flightPanel.loading);
    const size = map.getSize();
    const panel = $("fpl-panel").getBoundingClientRect();
    const right = panel.width + 48, top = Math.min(size.y - 134, panel.height + 90);
    const beside = size.x - right >= 340;
    const points = this.legs.flatMap(leg => [this.coordinate(leg.from), this.coordinate(leg.to)]);
    // Make room for the panel even when the entire island fits onscreen.
    // Leaflet would otherwise center it *under* the panel at overview zoom.
    map.setMaxBounds(null);
    const bottom = beside ? Math.min(size.y * .4, 36 + $("outlook-row").offsetHeight +
      $("layer-key").offsetHeight + ($("outlook-row").hidden ? 0 : 10)) : 32;
    const left = beside && !$("level-row").hidden ? 104 : 32;
    map.fitBounds(L.latLngBounds(points), {paddingTopLeft: [left, beside ? 78 : top],
      paddingBottomRight: [beside ? right : 54, bottom], maxZoom: assets.maxZoom, animate: false});
    map.setMaxBounds(bounds.pad(.08).extend(map.getBounds()));
  }

  update(route, profile, message) {
    if (route !== this.route) {
      this.clearCursor();
      this.route = route;
      this.legs = ProfileTerrain.legs(route);
      this.samples = null;
    }
    this.profile = profile;
    this.message = message;
    if (!this.terrain && !this.loading && !this.failed) this.load();
    else this.render();
  }

  render() {
    if (!this.route) return;
    this.clearCursor(true);
    this.layer.clearLayers();
    this.preview(Boolean(plan.pending || plan.dragging));
    for (const edge of ProfileTerrain.edges(this.legs)) {
      L.polyline(edge.map(p => this.coordinate(p)), {className: "profile-corridor", interactive: false,
        weight: 2, dashArray: "0.1 5", lineCap: "round", color: "#000", opacity: .95, smoothFactor: 0}).addTo(this.layer);
    }
    if (this.terrain && !this.samples) this.samples = this.terrain.sample(this.legs);
    this.strikes = this.samples && this.profile ?
      profileStrikes(this.samples, this.profile.path, this.legs, this.terrain.meta.step / NM_M) : [];
    const cross = profileSvg("svg", {width: 20, height: 20, "aria-hidden": true});
    strikeSymbol(cross, 10, 10);
    const icon = L.divIcon({className: "profile-strike", iconSize: [20, 20], html: cross.outerHTML});
    for (const hit of this.strikes) {
      const at = this.coordinate(ProfileTerrain.position(this.legs, hit.nm));
      L.marker(at, {icon, interactive: false, keyboard: false, zIndexOffset: 500}).addTo(this.layer);
    }
    const missing = this.samples?.some(s => s.ft === null);
    $("profile-message").textContent = [this.message, this.loading ? "Loading terrain…" : this.failed ? "Terrain is unavailable. Strike checks are off." :
      missing ? "Terrain is unavailable in the gray sections." : ""].filter(Boolean).join(" ");
    $("retry-terrain").hidden = !this.failed;
    $("profile-estimate").hidden = !this.samples?.some(s => s.estimated);
    this.draw();
    if (this.refit) this.fit();
  }

  draw() {
    const focus = this.chart.contains(document.activeElement), station = this.cursorStation;
    this.clearCursor(true);
    const width = this.width = this.chart.clientWidth;
    if (!width) return;
    const total = this.legs.at(-1).total, profile = this.profile;
    const samples = this.samples || [];
    this.key.replaceChildren();
    const clearance = $("profile-clearance").checked && profile && samples.length;
    if (clearance) this.key.append(element("span", "≤ 1,000 ft", "profile-yellow-key"),
      element("span", "≤ 500 ft", "profile-red-key"));
    const obstacles = $("profile-obstacles").checked ? this.obstacles() : [];
    const peak = Math.max(moving?.peak() || 0,
      obstacles.reduce((ft, s) => Math.max(ft, s.top_ft), 0),
      samples.reduce((ft, s) => Math.max(ft, s.ft || 0), profile?.altitude || 0));
    const compact = width < 470;
    const increment = profileInterval(Math.max(500, peak * 1.08) / (compact ? 4 : 5));
    const ceiling = Math.max(increment, Math.ceil(peak * 1.08 / increment) * increment);
    const left = 45, right = width - 10, top = 30, bottom = compact ? 178 : 225;
    const x = nm => left + nm / total * (right - left);
    const y = ft => bottom - (bottom - top) * ft / ceiling;
    const svg = profileSvg("svg", {viewBox: "0 0 " + width + " " + (bottom + 30), tabindex: 0,
      role: "img", "aria-label": "Flight profile, " + total.toFixed(1) + " NM. " +
        (profile ? "Cruise " + intFormat.format(profile.altitude) + " feet. " : "") +
        (this.strikes.length ? "Terrain strikes at " + this.strikes.map(s => s.nm.toFixed(1)).join(", ") + " NM." :
          $("profile-message").textContent) + " Use the arrow keys to inspect distances."});
    const defs = profileSvg("defs", {}, svg);
    const sky = profileSvg("linearGradient", {id: "profile-sky", x2: 0, y2: 1}, defs);
    profileSvg("stop", {offset: 0, "stop-color": "var(--sky-top, #aad8f1)"}, sky);
    profileSvg("stop", {offset: 1, "stop-color": "var(--sky-bottom, #f2faff)"}, sky);
    const hatch = profileSvg("pattern", {id: "estimated", width: 6, height: 6, patternUnits: "userSpaceOnUse"}, defs);
    profileSvg("path", {d: "M0,6L6,0", stroke: "var(--hatch, #51412c)", opacity: .32}, hatch);
    const box = {x: left, y: top, width: right - left, height: bottom - top};
    profileSvg("rect", {...box, fill: "url(#profile-sky)"}, svg);
    drawVerticalWeather(svg, {box, x, y, total, ceiling, legs: this.legs, profile,
      terrain: this.terrain, weather: layers.weather});
    layers.profile(svg, box, x, this.legs);
    const label = (x, y, text, anchor = "end", cls = "") =>
      profileSvg("text", {x, y, "text-anchor": anchor, class: cls}, svg, text);
    const line = (x1, y1, x2, y2, extra) =>
      profileSvg("line", {x1, y1, x2, y2, stroke: "var(--grid, #385769)", ...extra}, svg);
    const points = list => list.map(p => x(p.nm).toFixed(2) + "," + y(p.ft).toFixed(2)).join(" ");

    // Clip the sectional's elevation bands to the exact line that is used
    // for strike detection. Leave an explicit break where coverage ends.
    const clip = profileSvg("clipPath", {id: "profile-land"}, defs);
    const runs = (key, draw) => {
      for (let i = 0; i < samples.length;) {
        let j = i + 1;
        while (j < samples.length && key(samples[j]) === key(samples[i])) j++;
        draw(key(samples[i]), i, j);
        i = j;
      }
    };
    runs(p => p.ft !== null, (known, i, j) => {
      const x1 = x(samples[i].nm), x2 = x(samples[j - 1].nm);
      if (!known) {
        profileSvg("rect", {...box, x: x1, width: x2 - x1, fill: "var(--no-data, #dce2e6)"}, svg);
        return;
      }
      const ridge = points(samples.slice(i, j));
      profileSvg("polygon", {points: x1 + "," + bottom + " " + ridge + " " + x2 + "," + bottom}, clip);
      profileSvg("polyline", {points: ridge, stroke: "var(--ridge, #73613f)", "stroke-width": 1.8, fill: "none"}, svg);
    });
    const land = profileSvg("g", {"clip-path": "url(#profile-land)"}, svg);
    for (const [ft, fill] of this.terrain?.meta.tints || []) {
      if (ft < ceiling) profileSvg("rect", {...box, height: y(ft) - top, fill: `var(--terrain-${ft}, ${fill})`}, land);
    }
    runs(p => p.estimated, (estimated, i, j) => {
      if (estimated) profileSvg("rect", {...box, x: x(samples[i].nm),
        width: x(samples[j - 1].nm) - x(samples[i].nm), fill: "url(#estimated)"}, land);
    });
    if (clearance) {
      for (const band of profileClearance(samples, profile.path)) {
        profileSvg("polyline", {points: points(band.points), class: "clearance-" + band.limit,
          "stroke-width": 4, "stroke-linejoin": "round", fill: "none"}, svg);
      }
    }
    label(left - 6, 18, "ft MSL");
    for (let ft = 0; ft <= ceiling; ft += increment) {
      label(left - 6, y(ft) + 4, intFormat.format(ft));
      line(left, y(ft), right, y(ft), {opacity: ft ? .24 : .55});
    }
    label(left - 12, bottom + 18, "NM");
    const interval = profileInterval(total * 54 / (right - left));
    for (let nm = 0; x(nm) < right - 42; nm += interval) {
      label(x(nm), bottom + 18, String(+nm.toFixed(3)), "middle");
    }
    label(right, bottom + 18, total.toFixed(total < 1 ? 2 : 1));

    const name = p => p.kind === "PT" ? "Point" : p.ident;
    label(left, 18, name(this.legs[0].from), "start", "station");
    label(right, 18, name(this.legs.at(-1).to), "end", "station");
    const gap = p => name(p).length * 7.5 + 4;
    let lastLabel = left + gap(this.legs[0].from);
    const finalLabel = right - gap(this.legs.at(-1).to);
    for (const leg of this.legs.slice(0, -1)) {
      const at = x(leg.total);
      line(at, top, at, bottom, {"stroke-dasharray": "3 3", opacity: .65});
      if (at - gap(leg.to) / 2 > lastLabel && at + gap(leg.to) / 2 < finalLabel) {
        label(at, 18, name(leg.to), "middle", "station");
        lastLabel = at + gap(leg.to) / 2;
      }
    }
    const visible = this.drawObstacles(svg, obstacles, x, y);
    if (profile) {
      const path = {points: points(profile.path), fill: "none", "stroke-linejoin": "round", "stroke-linecap": "round"};
      profileSvg("polyline", {...path, stroke: "var(--surface)", "stroke-width": 5}, svg);
      profileSvg("polyline", {...path, class: "profile-flight"}, svg);
      for (const nm of [profile.toc, profile.tod]) {
        if (nm > 0 && nm < total) profileSvg("circle", {cx: x(nm), cy: y(profile.altitude),
          r: 3.2, fill: "var(--surface)", stroke: "var(--route)", "stroke-width": 2}, svg);
      }
      for (const hit of this.strikes) strikeSymbol(svg, x(hit.nm), y(hit.ft));
    }
    moving?.profile(svg, {x, y, box, total});
    this.chart.replaceChildren(svg);
    this.summary();
    this.enableCursor(svg, {left, right, top, bottom, x, total, visible, station});
    if (focus) svg.focus({preventScroll: true});
  }

  obstacles() {
    if (this.obstacleList) {
      this.key.append(element("span", "Stock structures ≥ 20 ft", "profile-obstacle-key"));
      return profileObstacles(this.legs, this.obstacleList);
    }
    if (!this.obstacleError && !this.fetchingObstacles) {
      this.fetchingObstacles = true;
      loadSurvey().then(data => { this.obstacleList = data.obstacles; })
        .catch(() => { this.obstacleError = true; })
        .finally(() => {
          this.fetchingObstacles = false;
          if (this.route && $("profile-obstacles").checked) this.draw();
        });
    }
    this.key.append(element("span", this.obstacleError ? "Obstacle survey unavailable." : "Loading obstacles…"));
    return [];
  }

  drawObstacles(svg, obstacles, x, y) {
    // At overview scales retain the highest top for overlapping markers.
    const visible = [];
    for (const item of obstacles) {
      const previous = visible.at(-1);
      if (previous && x(item.nm) - x(previous.nm) < 5) {
        if (previous.top_ft >= item.top_ft) continue;
        visible.pop();
      }
      visible.push(item);
    }
    for (const item of visible) {
      const cx = x(item.nm), cy = y(item.top_ft);
      const g = profileSvg("g", {class: "profile-obstacle"}, svg);
      profileSvg("title", {}, g, item.kind + " · " + intFormat.format(Math.round(item.top_ft)) + " ft MSL");
      profileSvg("line", {x1: cx, x2: cx, y1: y(item.base_ft), y2: cy, stroke: "var(--obstacle)", "stroke-width": 2}, g);
      profileSvg("circle", {cx, cy, r: 2.6, stroke: "var(--surface)", fill: "var(--obstacle)"}, g);
    }
    return visible;
  }

  values(items) {
    this.readout.replaceChildren(...items.map(([name, value]) => {
      const pair = element("span", name + " ");
      pair.append(element("strong", value));
      return pair;
    }));
  }

  summary() {
    layers.profileReadout();
    if (!this.profile) return this.values([]);
    const {toc, tod, altitude} = this.profile;
    const nm = value => value.toFixed(1) + " NM";
    this.values([["Climb", nm(toc)], ["Cruise", intFormat.format(altitude) + " ft"],
      ["Descent", nm(this.legs.at(-1).total - tod)]]);
  }

  clearCursor(preserve = false) {
    this.dot?.remove();
    this.dot = null;
    if (!preserve) this.cursorStation = null;
  }

  enableCursor(svg, {left, right, top, bottom, x, total, visible, station}) {
    let nm = 0;
    const guide = profileSvg("line", {y1: top, y2: bottom, stroke: "var(--ink)", visibility: "hidden"}, svg);
    const inspect = value => {
      nm = Math.max(0, Math.min(value, total));
      this.cursorStation = nm;
      guide.setAttribute("x1", x(nm));
      guide.setAttribute("x2", x(nm));
      guide.setAttribute("visibility", "visible");
      const position = this.coordinate(ProfileTerrain.position(this.legs, nm));
      layers.profileReadout(nm);
      if (!this.dot) this.dot = L.circleMarker(position, {radius: 5, color: "white", weight: 2,
        fillColor: "#102546", fillOpacity: 1, interactive: false, className: "profile-cursor"}).addTo(this.layer);
      else this.dot.setLatLng(position);
      const feet = value => value == null ? "—" : intFormat.format(Math.round(value)) + " ft";
      const altitude = this.profile && profileHeight(this.profile.path, nm);
      const ground = this.samples && profileHeight(this.samples, nm);
      const values = [["", nm.toFixed(1) + " NM"], ["Flight", feet(altitude)], ["Terrain", feet(ground)]];
      if ($("profile-clearance").checked && altitude != null && ground != null)
        values.push(["Clearance", feet(altitude - ground)]);
      const near = visible.reduce((best, p) => Math.abs(p.nm - nm) < Math.abs((best?.nm ?? Infinity) - nm) ? p : best, null);
      if (near && Math.abs(x(near.nm) - x(nm)) <= 5) values.push([near.kind, feet(near.top_ft)]);
      this.values(values);
    };
    svg.onpointermove = svg.onpointerdown = event => {
      inspect((event.clientX - svg.getBoundingClientRect().left - left) / (right - left) * total);
    };
    svg.onkeydown = event => {
      const next = {Home: 0, End: total, ArrowLeft: nm - total / 100, ArrowRight: nm + total / 100}[event.key];
      if (next === undefined) return;
      event.preventDefault();
      inspect(next);
    };
    svg.onblur = svg.onpointerleave = () => {
      guide.setAttribute("visibility", "hidden");
      this.clearCursor();
      this.summary();
    };
    if (station != null) inspect(station);
  }
}
