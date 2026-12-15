"use strict";

// Resolve the aircraft onto the finite segments of the expanded route. Keep
// continuity at turns and self-crossings instead of skipping to a later fix.
function movingPosition(legs, p, prior = null) {
  if (!legs.length) return null;
  const candidates = legs.map((leg, index) => {
    const x = p.x - leg.from.x, z = p.z - leg.from.z;
    const along = (x * leg.dx + z * leg.dz) / NM_M;
    const offset = Math.max(0, Math.min(leg.nm, along));
    const cross = Math.hypot(x / NM_M - offset * leg.dx, z / NM_M - offset * leg.dz);
    return {index, leg, along, cross, station: leg.total - leg.nm + offset};
  });
  const nearest = candidates.reduce((a,b) => a.cross <= b.cross + 1e-7 ? a : b);
  const current = candidates[prior] || nearest;
  // Sequence in the vicinity of the fix, or once abeam and leaving it.
  const next = candidates[current.index + 1];
  if (next && (NavData.distance(p, current.leg.to) < Math.min(.05, current.leg.nm * .3) ||
      (current.along >= current.leg.nm && next.cross < current.cross && next.cross < .5))) return next;
  return current.cross <= nearest.cross + .075 ? current : nearest;
}

function movingProgress(position, sample, route, result) {
  if (!position) return null;
  const {leg, station, cross} = position;
  const nm = NavData.distance(sample, leg.to);
  const progress = {next: leg.to.ident, nm, bearing: nm > .001 ? NavData.course(sample, leg.to) : null,
    eta: null, fuel: null};
  if (result?.segments && cross <= .5 && result.total.nm === route.legs.at(-1).total) {
    // A single leg can contain several phases and winds. Follow the same
    // segments as the navlog, including a partial segment under the plane.
    let remaining = result.total.nm - station;
    progress.eta = 0;
    progress.fuel = 0;
    for (let i = result.segments.length - 1; i >= 0 && remaining > 1e-9; i--) {
      const part = result.segments[i];
      const elapsed = part.seconds * Math.min(1, remaining / part.nm);
      progress.eta += elapsed;
      progress.fuel += elapsed * result.clock * part.lph / 3600;
      remaining -= part.nm;
    }
  }
  return progress;
}

// An estimate at the selected cruise power and altitude. Integrate along
// straight radials through the same wind/temperature model as the navlog.
// Stop at the map edge. Only actually fuel-limited arcs have a border.
function cruiseRange(sample, model, settings, weather, bounds, reserveMinutes = 30) {
  const {altitude, power, weight} = settings;
  const fuel = sample.extra?.fuelL, rate = sample.extra?.clock || model.clock;
  if (!(fuel > 0 && rate > 0)) return null;
  // Hold a fixed amount at the selected cruise settings in local air.
  // L/h is per game hour. Only distance flown uses the clock multiplier.
  const flow = model.sampleInAir(power, altitude, weight, weather?.at(sample, altitude)).lph;
  const reserveL = flow * reserveMinutes / 60;
  if (!(reserveL > 0 && Number.isFinite(reserveL))) return null;
  const boundary = () => ({ring: [], arcs: []});
  const empty = boundary(), reserve = fuel > reserveL ? boundary() : null;
  const append = ({ring, arcs}, edge, reached) => {
    if (reached) {
      if (!arcs.length || arcs.at(-1).at(-1) !== ring.at(-1)) arcs.push([]);
      arcs.at(-1).push(edge);
    }
    ring.push(edge);
  };
  for (let i = 0; i <= 72; i++) {
    const theta = i * Math.PI / 36;
    const dx = Math.sin(theta), dz = Math.cos(theta);
    const limit = (d, start, min, max) => d ? ((d > 0 ? max : min) - start) / d : Infinity;
    const end = Math.min(limit(dx, sample.x, bounds.west, bounds.east),
      limit(dz, sample.z, bounds.south, bounds.north)) / NM_M;
    if (!(end > 0 && Number.isFinite(end))) return null;
    const point = miles => ({x: sample.x + dx * NM_M * miles, z: sample.z + dz * NM_M * miles});
    let miles = 0, remaining = fuel, reserveEdge;
    while (miles < end && remaining > 0) {
      const step = Math.min(1, end - miles);
      const air = weather?.at(point(miles + step / 2), altitude);
      const cruise = model.sampleInAir(power, altitude, weight, air);
      const along = air ? air.east * dx + air.north * dz : 0;
      const cross = air ? air.east * dz - air.north * dx : 0;
      if (Math.abs(cross) >= cruise.kt || Math.sqrt(cruise.kt ** 2 - cross ** 2) + along <= 0) break;
      const gs = FlightPerformance.groundspeed(cruise, {along, cross});
      const cost = cruise.lph * rate / gs;
      if (!Number.isFinite(cost) || cost <= 0) return null;
      // Locate both crossings in this same wind integration, including
      // the case where both fall inside one 1 NM step.
      if (reserve && !reserveEdge && cost * step >= remaining - reserveL) {
        reserveEdge = point(miles + (remaining - reserveL) / cost);
      }
      if (cost * step >= remaining) {
        miles += remaining / cost;
        remaining = 0;
      } else {
        remaining -= cost * step;
        miles += step;
        if (end - miles < 1e-8) break;
      }
    }
    const edge = point(miles);
    append(empty, edge, remaining === 0);
    if (reserve) append(reserve, reserveEdge || edge, !!reserveEdge);
  }
  return {...empty, reserve, reserveL};
}

class MovingMap {
  static corridor = ProfileTerrain.halfWidth / NM_M;

  constructor() {
    this.trail = [];
    this.legs = [];
    this.lines = L.layerGroup().addTo(map);
    const line = (className, color, weight, extra) =>
      L.polyline([], {className, color, weight, interactive: false, ...extra}).addTo(this.lines);
    this.fill = L.polygon([], {className: "fuel-reach", fillColor: "#098461", fillOpacity: .10,
      stroke: false, interactive: false}).addTo(this.lines);
    this.reserveBand = L.polygon([], {className: "fuel-margin", fillColor: "#ec8c20", fillOpacity: .16,
      fillRule: "evenodd", stroke: false, interactive: false}).addTo(this.lines);
    this.reserveLine = line("fuel-reserve", "#00785f", 2.8);
    this.range = line("fuel-limit", "#c02c38", 2.8, {dashArray: "8 5"});
    this.rangeKey = element("div");
    this.rangeKey.id = "fuel-key";
    this.reserveKey = element("span", "", "reserve-key");
    this.emptyKey = element("span", "Zero fuel", "empty-key");
    this.rangeKey.append(element("strong", "Fuel range"), this.reserveKey, this.emptyKey);
    this.origin = L.circleMarker([0,0], {radius: 5, color: "white", weight: 2,
      fillColor: "#008264", fillOpacity: 1, interactive: false});
    this.rangeHelp = $("moving-range-help");
    this.rangeDefault = this.rangeHelp.dataset.help;
    this.rangeNote = element("p", "", "wx-note");
    this.rangeNote.id = "moving-estimate";
    this.rangeNote.setAttribute("role", "status");
    $("moving-range").setAttribute("aria-describedby", this.rangeNote.id);
    $("moving-range").closest("fieldset").append(this.rangeNote);
    this.flown = line("flown-trail", "#0064d8", 2.6);
    this.upcoming = line("upcoming-legs", ROUTE.color, 12, {opacity: .2});
    this.active = line("active-leg", ROUTE.color, 6, {opacity: .83});
    this.vector = line("track-vector", "#0064d8", 2.3);
    for (const name of ["vector", "trail", "range"]) {
      $("moving-" + name).addEventListener("change", () => {
        if (name === "range") flightPanel.refresh();
        this.redraw();
      });
    }
    $("wx-options").addEventListener("reset", () => queueMicrotask(() => this.redraw()));
    const follow = $("moving-follow");
    follow.onclick = () => {
      const on = follow.getAttribute("aria-pressed") !== "true";
      this.follow(on);
      if (on) {
        if (ruler.active) ruler.stop();
        map.closePopup();
        telemetry.center();
        this.redraw();
      }
    };
    map.on("dragstart", () => this.follow(false));
    map.on("zoomend", () => this.drawVector());
    this.show(null);
  }

  follow(on) {
    $("moving-follow").setAttribute("aria-pressed", String(on));
    $("moving-follow").title = on ? "Stop following aircraft" : "Follow aircraft";
  }

  syncRoute() {
    const route = plan.result;
    if (route === this.route) return;
    this.route = route;
    this.legs = route ? ProfileTerrain.legs(route) : [];
    this.position = null;
    this.activeIndex = null;
    // Reproject recent history whenever the pilot edits or reverses a plan.
    let prior;
    for (const p of this.trail) {
      prior = movingPosition(this.legs, p, prior?.index);
      p.station = prior?.cross <= MovingMap.corridor ? prior.station : null;
    }
  }

  redraw() {
    this.activeIndex = null;
    return this.show(this.sample);
  }

  show(sample) {
    this.syncRoute();
    const previous = this.sample;
    this.sample = sample;
    const ready = Boolean(sample);
    const onChart = ready && bounds.contains(mapPoint(sample));
    if (!onChart) this.follow(false);
    $("moving-follow").hidden = !onChart;
    for (const id of ["moving-vector", "moving-trail",
        "profile-live", "profile-trail", "profile-vector"]) $(id).disabled = !ready;
    const repositioned = previous && sample && (NavData.distance(previous, sample) > .65 ||
      sample.extra?.gameDays < previous.extra?.gameDays - 1e-6);
    if (!ready || repositioned) {
      this.trail.length = 0;
      this.flown.setLatLngs([]);
      this.position = null;
      if (previous) this.rangeTime = 0;
    }
    this.position = sample ? movingPosition(this.legs, sample, this.position?.index) : null;
    this.drawActive();
    this.drawVector();
    this.drawRange();
    if (sample) {
      const last = this.trail.at(-1);
      if (!sample.paused && !sample.onFoot && (!last || NavData.distance(last, sample) * NM_M > 25)) {
        this.trail.push({x: sample.x, z: sample.z, feet: sample.feet,
          station: this.position?.cross <= MovingMap.corridor ? this.position.station : null});
        if (this.trail.length > 4500) this.trail.splice(0, 500);
        this.trailChanged = true;
      }
      const draw = $("moving-trail").checked;
      if (draw !== this.traceVisible || (draw && this.trailChanged)) {
        this.flown.setLatLngs(draw ? this.trail.map(mapPoint) : []);
        this.traceVisible = draw;
        this.trailChanged = false;
      }
      if ($("moving-follow").getAttribute("aria-pressed") === "true" && !ruler.active && !plan.dragging && !plan.pending &&
          !selected && bounds.contains(mapPoint(sample))) {
        // Leave the aircraft in the visible part of the chart when the
        // planner covers the right half on desktop or the top on mobile.
        const size = map.getSize(), target = size.divideBy(2);
        if (plan.tab) {
          const panel = $("fpl-panel").getBoundingClientRect();
          const width = size.x - panel.width - 16, top = panel.height + 68;
          if (width >= 200) target.x = width / 2;
          else if (size.y > top + 55) target.y = (top + size.y) / 2;
        }
        const shift = map.latLngToContainerPoint(mapPoint(sample)).subtract(target);
        if (shift.distanceTo([0,0]) >= 1) {
          // At low zoom a coastal airport can be inside the chart but too
          // close to the edge to center. Otherwise Leaflet animates a bounds
          // correction after every sample, even after Follow is released.
          map.setMaxBounds(null);
          map.panBy(shift, {animate:false});
          map.setMaxBounds(bounds.pad(.08).extend(map.getBounds()));
        }
      }
    }
    this.drawProfile();
    return movingProgress(this.position, sample, this.route, flightPanel.result);
  }

  drawActive() {
    const pos = this.position;
    const index = !plan.pending && !plan.dragging && pos ? pos.index : -1;
    if (index === this.activeIndex) return;
    this.activeIndex = index;
    $("map").classList.toggle("show-active-leg", index >= 0);
    const rest = index >= 0 ? this.legs.slice(index).map(leg => mapPoint(leg.to)) : [];
    this.upcoming.setLatLngs(rest.length > 1 ? rest : []);
    this.active.setLatLngs(index >= 0 ? [pos.leg.from, pos.leg.to].map(mapPoint) : []);
    this.active.bringToFront();
  }

  drawVector() {
    const p = this.sample;
    if (!p || !$("moving-vector").checked || p.track == null || p.knots < 1 || p.onFoot)
      return this.vector.setLatLngs([]);
    const angle = p.track * Math.PI / 180;
    const dx = Math.sin(angle), dz = Math.cos(angle);
    const point = minutes => mapPoint({x: p.x + dx * minutes * p.knots * NM_M / 60,
      z: p.z + dz * minutes * p.knots * NM_M / 60});
    const ends = [[point(0), point(3)]];
    const size = Math.min(5, map.project(point(0)).distanceTo(map.project(point(1))) / 3);
    for (let minute = 1; minute <= 3; minute++) {
      const tip = map.project(point(minute));
      ends.push([-size, size].map(t => map.unproject(tip.add([dz * t, dx * t]))));
    }
    this.vector.setLatLngs(ends);
  }

  showRangeKey() {
    if (this.rangeVisible) $("map-key").append(this.rangeKey);
    else this.rangeKey.remove();
    $("layer-key").hidden = !$("map-key").childElementCount;
  }

  drawRange() {
    const saved = flightPanel.saved;
    const control = $("moving-range");
    const fuelL = this.sample?.extra?.fuelL ?? saved?.fuelL;
    const center = this.sample || saved?.position;
    control.disabled = !center || !Number.isFinite(fuelL);
    const message = value => {
      if (this.rangeNote.textContent !== value) this.rangeNote.textContent = value;
    };
    if (control.disabled || !fuelL || !control.checked || !flightPanel.model || flightPanel.invalid) {
      if (this.rangeHelp.dataset.help !== this.rangeDefault) this.rangeHelp.dataset.help = this.rangeDefault;
      message(control.disabled || !control.checked ? "" : fuelL === 0 ? "No usable fuel." :
        flightPanel.loading ? "Calculating fuel range…" : "Check aircraft settings on Flight.");
      if (this.rangeVisible) {
        this.rangeVisible = false;
        this.fill.setLatLngs([]);
        this.reserveBand.setLatLngs([]);
        this.reserveLine.setLatLngs([]);
        this.range.setLatLngs([]);
        this.origin.remove();
        this.showRangeKey();
      }
      this.rangeTime = 0;
      return;
    }
    const source = this.sample?.extra?.fuelL != null ? "Live fuel" :
      this.sample ? "Saved fuel at live position" : "Saved fuel and position";
    const minutes = chart === "ifr" ? 45 : 30;
    const clock = this.sample?.extra?.clock || flightPanel.model.clock;
    if (performance.now() < this.rangeTime && this.rangeSource === source &&
        this.rangeMinutes === minutes && this.rangeClock === clock &&
        Math.abs(fuelL - this.rangeFuel) < .5 && (fuelL > this.reserveL) === (this.rangeFuel > this.reserveL) &&
        this.rangeSettings === flightPanel.settings &&
        this.rangeModel === flightPanel.model && this.rangeWeather === flightPanel.weather) return;
    this.rangeFuel = fuelL;
    this.rangeMinutes = minutes;
    this.rangeClock = clock;
    this.rangeSource = source;
    this.rangeSettings = flightPanel.settings;
    this.rangeModel = flightPanel.model;
    this.rangeWeather = flightPanel.weather;
    this.rangeTime = performance.now() + 5000;
    let limits;
    try {
      const p = {x: center.x, z: center.z, extra: {fuelL, clock}};
      limits = cruiseRange(p, flightPanel.model, flightPanel.settings, flightPanel.weather, nav.bounds, minutes);
    } catch (error) {
      if (!(error instanceof RangeError)) throw error;
    }
    const outer = limits?.ring.map(mapPoint) || [], inner = limits?.reserve?.ring.map(mapPoint) || [];
    this.fill.setLatLngs(inner);
    this.reserveBand.setLatLngs(inner.length ? [outer, inner] : outer);
    this.reserveLine.setLatLngs(limits?.reserve?.arcs.map(arc => arc.map(mapPoint)) || []);
    this.range.setLatLngs(limits?.arcs.map(arc => arc.map(mapPoint)) || []);
    if (limits && !this.sample) this.origin.setLatLng(mapPoint(center)).addTo(map);
    else this.origin.remove();
    this.reserveL = limits?.reserveL;
    this.rangeVisible = !!limits;
    if (limits) {
      const label = minutes + " min reserve";
      this.reserveKey.classList.toggle("in-reserve", !limits.reserve);
      this.reserveKey.textContent = !limits.reserve ? "In reserve · " + minutes + " min" :
        label + (limits.reserve.arcs.length ? "" : " off chart");
      this.emptyKey.textContent = limits.arcs.length ? "Zero fuel" : "Zero fuel off chart";
      this.rangeHelp.dataset.help = source + ". " + chart.toUpperCase() + " reserve uses " +
        limits.reserveL.toFixed(1) + " L at the selected cruise settings. Reserve time uses the game clock. " +
        "Range excludes climb, descent and terrain.";
      message("");
    } else {
      this.rangeHelp.dataset.help = this.rangeDefault;
      message("Fuel range unavailable.");
    }
    this.showRangeKey();
  }

  peak() {
    const live = this.position?.cross <= MovingMap.corridor && ($("profile-live").checked || $("profile-vector").checked);
    const trace = $("profile-trail").checked ? this.trail.reduce((max, point) =>
      point.station == null ? max : Math.max(max, point.feet), 0) : 0;
    return Math.max(trace, live ? this.sample.feet : 0);
  }

  profile(svg, {x, y, box, total}) {
    const clip = profileSvg("clipPath", {id: "moving-area"}, svg.querySelector("defs"));
    profileSvg("rect", box, clip);
    const group = profileSvg("g", {class: "moving-profile"}, svg);
    this.display = {x, y, box, total, svg, group};
    this.drawProfile();
  }

  drawProfile() {
    if (!this.display || plan.tab !== "profile") return;
    const {x,y,box,svg,group} = this.display;
    const p = this.sample, pos = this.position;
    group.replaceChildren();
    if (!p) return;
    if (y(this.peak()) < box.y && svg.isConnected) {
      profilePanel.draw();
      return;
    }
    const paths = profileSvg("g", {"clip-path": "url(#moving-area)"}, group);
    if ($("profile-trail").checked) {
      let path = "", join = false;
      for (const item of this.trail) {
        if (item.station == null) { join = false; continue; }
        path += (join ? "L" : "M") + x(item.station).toFixed(1) + " " + y(item.feet).toFixed(1);
        join = true;
      }
      if (path) profileSvg("path", {d: path, class: "profile-history"}, paths);
    }
    if (!pos || pos.cross > MovingMap.corridor) return;
    const current = {x: x(pos.station), y: y(p.feet)};
    if ($("profile-vector").checked && p.track != null && p.knots > 1 && !p.onFoot) {
      const angle = p.track * Math.PI / 180;
      const dx = p.knots * Math.sin(angle) / 60, dz = p.knots * Math.cos(angle) / 60;
      const along = dx * pos.leg.dx + dz * pos.leg.dz;
      const cross = dx * pos.leg.dz - dz * pos.leg.dx;
      const offset = ((p.x - pos.leg.from.x) * pos.leg.dz - (p.z - pos.leg.from.z) * pos.leg.dx) / NM_M;
      // Clip the current velocity projection at the fix or corridor boundary.
      const minutes = Math.min(3, along > 0 ? (pos.leg.total - pos.station) / along :
        along < 0 ? (pos.leg.total - pos.leg.nm - pos.station) / along : Infinity,
        cross ? (Math.sign(cross) * MovingMap.corridor - offset) / cross : Infinity);
      if (minutes > 0) profileSvg("line", {x1: current.x, y1: current.y, x2: x(pos.station + along * minutes),
        y2: y(p.feet + p.fpm * minutes), class: "profile-prediction"}, paths);
    }
    if ($("profile-live").checked) {
      // Keep the entire icon visible when the airplane is at a route endpoint.
      const symbol = profileSvg("path", {class: "profile-aircraft",
        transform: "translate(" + current.x + " " + current.y + ")",
        d: "M10 0Q9 -3 3 -3L-3 -8H-6L-3 -2H-8L-10 -5H-12L-11 1L-4 2L-8 8H-4L3 2Q9 2 10 0Z"}, group);
      profileSvg("title", {}, symbol, Math.round(p.feet).toLocaleString("en-US") + " ft MSL");
    }
  }
}
