"use strict";

const $ = (id) => document.getElementById(id);
const layerButtons = [...document.querySelectorAll("[data-chart]")];
const intFormat = new Intl.NumberFormat("en-US");
let chart, routes, selected, shownPlate, nav;
let restoring = false;
let map, assets, bounds, tiles, popup, active, plateAirport;
let entries = [];
let fixEntries = [];
// The current flight plan: normalized text, its parse and the FPL tab shown.
const plan = {text: "", result: null, tab: null, layer: null};

// VHF frequencies as printed on the charts: 122.8, 114.5, 109.55.
function mhz(value) {
  const text = Number(value).toFixed(2);
  return text.endsWith("0") ? text.slice(0, -1) : text;
}

function element(tag, text, className) {
  const node = document.createElement(tag);
  if (text !== undefined) node.textContent = text;
  if (className) node.className = className;
  return node;
}

function button(label, action, className) {
  const control = element("button", label, className);
  control.type = "button";
  control.addEventListener("click", (event) => {
    // A selection can replace the entire popup before Leaflet processes this click.
    event.stopPropagation();
    action();
  });
  return control;
}

function recordRoute(replace = false, view = false) {
  if (restoring) return;
  const url = routes.withPlan(view ? routes.viewURL(chart, map) : routes.url(chart, selected, shownPlate), plan.text, plan.tab);
  const title = shownPlate ? selected.name + " · " + shownPlate.index + " · " + shownPlate.title :
    selected?.kind === "FIX" ? selected.ident + " · Intersection" :
      selected?.kind === "PT" ? selected.name + " · Map point" :
        selected ? selected.name + " · " + (selected.type || "Airport") + " " + selected.ident :
          chart === "ifr" ? "IFR low enroute" : "VFR sectional";
  document.title = title + " · Bleakrock";
  if (replace || url.href !== location.href) {
    const state = selected ? null : {center: map.getCenter(), zoom: map.getZoom()};
    history[replace ? "replaceState" : "pushState"](state, "", url);
  }
}

function restoreRoute(state) {
  const {chart: layer, entry, facility, plate, fix, point, plan: linked, view} = routes.read();
  restoring = true;
  for (const dialog of document.querySelectorAll("dialog[open]")) dialog.close();
  shownPlate = selected = null;
  map.closePopup();
  if (chart !== layer) setChart(layer);
  setRoute(linked.route);
  showPlan(["route", "navlog"].includes(linked.tab) ? linked.tab : null);
  if (fix) {
    navigatePoint(fix);
  } else if (point) {
    navigatePoint(point);
  } else if (entry) {
    navigate(entry, facility);
    if (plate) openPlate(facility, plate.index);
  } else if (view) {
    map.setView(coordinate(view.u, view.v), view.zoom, {animate: false});
  } else if (plan.result?.waypoints.length > 1 && !state?.center) {
    const pts = plan.result.waypoints.map(({point}) => coordinate(point.u, point.v));
    map.fitBounds(L.latLngBounds(pts), {padding: [60, 60], maxZoom: assets.maxZoom - 1, animate: false});
  } else if (state?.center) {
    map.setView(state.center, state.zoom, {animate: false});
  } else {
    map.setView(coordinate(.45, .47), Math.max(assets.maxZoom - 1.5, map.getBoundsZoom(bounds, true)), {animate: false});
  }
  restoring = false;
  recordRoute(true, Boolean(view));
}

function announce(message) {
  const status = document.querySelector($("plate-dialog").open ? "#plate-dialog .copy-status" : "main .copy-status");
  clearTimeout(status.timer);
  status.textContent = message;
  status.timer = setTimeout(() => status.textContent = "", 2200);
}

async function copyLink(url) {
  try {
    await navigator.clipboard.writeText(url.href);
    announce("Link copied");
  } catch {
    const field = $("copy-url");
    field.value = url.href;
    $("copy-dialog").showModal();
    field.focus();
    field.select();
  }
}

function showNotice(message) {
  const notice = $("notice");
  notice.replaceChildren(document.createTextNode(message + " "));
  notice.append(Object.assign(element("a", "Reload"), {href: window.location.href}));
  notice.hidden = false;
}

async function json(path) {
  const response = await fetch(atlasRoot + path);
  if (!response.ok) throw new Error(path + " " + response.status);
  return response.json();
}

function coordinate(x, y) {
  return map.unproject([x * assets.width, y * assets.height], assets.maxZoom);
}

function setChart(selected) {
  chart = selected;
  if (tiles) tiles.remove();
  const layer = L.tileLayer(atlasRoot + assets.layers[chart].tiles, {
    bounds, tileSize: assets.tileSize, minZoom: -3, maxZoom: assets.maxZoom + 1,
    minNativeZoom: 0, maxNativeZoom: assets.maxZoom, noWrap: true, keepBuffer: 1
  });
  tiles = layer;
  layer.on("tileerror", () => {
    if (tiles === layer) showNotice("Some chart tiles could not load.");
  });
  $("notice").hidden = true;
  layer.addTo(map);
  for (const control of layerButtons) {
    control.disabled = false;
    control.setAttribute("aria-pressed", String(control.dataset.chart === chart));
  }
  recordRoute();
}

function front(group) {
  return group.airport || group.navaids[0];
}

function setReturnFocus() {
  const target = active?.marker?.getElement() || $("map");
  map.closePopup();
  target.focus({preventScroll: true});
}

function panelShell(title, ident) {
  const panel = element("section", undefined, "feature");
  panel.setAttribute("aria-label", title);
  const head = element("div", undefined, "feature-head");
  const heading = element("h2", title);
  if (ident) heading.append(" ", element("span", ident, "ident"));
  const close = button("", setReturnFocus, "icon-button");
  close.setAttribute("aria-label", "Close details");
  close.append(document.querySelector('#search-dialog [data-dismiss] svg').cloneNode(true));
  head.append(heading, close);
  panel.append(head);
  return panel;
}

function showPopup(panel, at) {
  // A new location gets Leaflet's normal placement and initial auto-pan.
  const previous = popup.getElement();
  if (previous) {
    previous.classList.remove("pinned");
    previous.style.removeProperty("height");
  }
  popup.setLatLng(at).setContent(panel).openOn(map);
  const focus = panel.querySelector("h2");
  focus.tabIndex = -1;
  focus.focus({preventScroll: true});
}

function pinPopup() {
  const host = popup.getElement();
  const panel = host.querySelector(".feature");
  // Leaflet anchors the outer box at the marker. Freeze its initial height
  // so the visible card can resize downwards without moving the tab row.
  if (!host.classList.contains("pinned")) {
    host.style.height = host.getBoundingClientRect().height + "px";
    host.classList.add("pinned");
  }
  const space = $("map").getBoundingClientRect().bottom - panel.getBoundingClientRect().top;
  panel.style.setProperty("--available", Math.max(96, space - 12) + "px");
}

function facts(rows) {
  const list = element("dl");
  for (const [key, value] of rows) list.append(element("dt", key), element("dd", value));
  return list;
}

function plateOptions(select, plates) {
  select.replaceChildren(...plates.map((p) => new Option(p.index + " · " + p.title, p.index)));
}

function showPlate(index) {
  const plate = plateAirport.plates.find((item) => item.index === index);
  const files = assets.plates.find((item) => item.page === plate.page);
  const dialog = $("plate-dialog");
  $("plate-heading").textContent = plateAirport.name + " terminal plates";
  $("viewer-select").value = plate.index;
  const popupSelect = $("airport-plate");
  if (popupSelect) popupSelect.value = plate.index;
  const image = $("plate-image");
  image.hidden = true;
  $("plate-status").textContent = "Loading plate…";
  // Both actions refer to the displayed chart number, never its book page.
  const {viewer, pdf} = routes.plateURL(plate, chart);
  $("plate-pdf").href = pdf.href;
  $("copy-plate").onclick = () => copyLink(viewer);
  image.alt = plateAirport.name + " " + plate.index + " " + plate.title;
  image.onload = () => {
    $("plate-status").textContent = "";
    image.hidden = false;
  };
  image.onerror = () => { $("plate-status").textContent = "Preview unavailable. Open the PDF to read this plate."; };
  image.src = atlasRoot + files.image;
  image.parentElement.scrollTop = 0;
  if (!dialog.open) dialog.showModal();
  shownPlate = plate;
  recordRoute();
}

function openPlate(airport, index) {
  plateAirport = airport;
  plateOptions($("viewer-select"), airport.plates);
  showPlate(index);
}

function renderAirport(panel, airport) {
  panel.append(facts([
    ["Elevation", intFormat.format(airport.elevation_ft) + " ft"],
    ["UNICOM", mhz(airport.unicom) + " MHz"],
    ["Fuel", airport.fuel ? "Available" : "None"],
    ["Runway lighting", airport.lighting ? "Yes" : "No"]
  ]), element("h3", airport.runways.length === 1 ? "Runway" : "Runways"));
  for (const rwy of airport.runways) {
    const row = element("p", undefined, "runway");
    row.append(element("strong", rwy.ends), element("span",
      intFormat.format(rwy.length_ft) + " × " + intFormat.format(rwy.width_ft) + " ft · " + rwy.surface));
    panel.append(row);
  }
  if (airport.remarks?.length) {
    const remarks = element("ul", undefined, "airport-remarks");
    for (const remark of airport.remarks) remarks.append(element("li", remark));
    panel.append(element("h3", "Airport remarks"), remarks);
  }
  if (airport.plates.length) {
    const picker = element("div", undefined, "plate-picker");
    const select = element("select");
    select.id = "airport-plate";
    const label = element("label", "Terminal plates");
    label.htmlFor = select.id;
    plateOptions(select, airport.plates);
    picker.append(label, select, button("View plate", () => openPlate(airport, select.value), "action"));
    panel.append(picker);
    for (const msa of airport.reference_msas || []) {
      const details = element("details");
      details.className = "msa-reference";
      details.append(element("summary", msa.radius_nm + " NM MSA · " + msa.facility));
      const bearing = (deg) => String(deg).padStart(3, "0") + "°";
      details.append(element("small", "Clockwise grid bearings from " + msa.facility + " · ft MSL"));
      details.append(facts(msa.sectors.map((s) => [
        s.end_deg - s.start_deg === 360 ? "All bearings" : bearing(s.start_deg) + "–" + bearing(s.end_deg),
        intFormat.format(s.altitude_ft)
      ])));
      panel.append(details);
    }
  } else {
    const note = element("small", "No published terminal plates.");
    panel.append(note);
  }
}

function navPoint(facility) {
  const kind = !facility.type ? "APT" : facility.type === "NDB" ? "NDB" : "VOR";
  return nav.byIdent.get(facility.ident).find((p) => p.kind === kind);
}

function routeAction(target) {
  const row = element("div", undefined, "route-action");
  row.append(button("Add to route", () => addToRoute(target()), "action add-route"));
  return row;
}

function headCopy(panel) {
  const copy = $("copy-plate").cloneNode(true);
  copy.removeAttribute("id");
  copy.onclick = () => copyLink(routes.url(chart, selected));
  panel.querySelector(".feature-head .icon-button").before(copy);
}

function deactivate() {
  if (active) active.marker.getElement().classList.remove("active");
  active = null;
}

function grid(point) {
  return NavData.gridText(point.x, point.z);
}

// Intersections and arbitrary chart points share one card layout.
function openPoint(point, at) {
  deactivate();
  const isFix = point.kind === "FIX";
  if (isFix) {
    active = fixEntries.find((item) => item.fix === point);
    active?.marker.getElement().classList.add("active");
  }
  selected = point;
  recordRoute();
  const panel = panelShell(isFix ? point.name : "Map point", isFix ? "Intersection" : undefined);
  panel.classList.add(isFix ? "fix-card" : "point-card");
  const body = element("div", undefined, "feature-body");
  const rows = [["Grid position", grid(point)]];
  if (isFix) {
    const airways = [...nav.airways.values()].filter((a) => a.fixes.includes(point.ident)).map((a) => a.id);
    if (airways.length) rows.push(["Airways", airways.join(", ")]);
  }
  body.append(facts(rows));
  if (isFix) {
    body.append(element("h3", "Defining radials"), facts(point.fix.radials.map((r) =>
      [r.ident + " R-" + NavData.pad3(r.radial), r.nm.toFixed(1) + " NM"])));
  } else {
    const near = nav.nearby(point);
    body.append(element("h3", "Nearby navaids"), facts(near.map(({aid, radial, nm}) =>
      [aid.ident + " " + (aid.kind === "VOR" ? "VOR" : "NDB"),
        (aid.kind === "VOR" ? "R-" + NavData.pad3(radial) : NavData.pad3(radial) + "° from") + " · " + nm.toFixed(1) + " NM"])));
    const vor = near.find((item) => item.aid.kind === "VOR");
    const frd = vor && vor.nm < 999.5 ? " or " + vor.aid.ident + NavData.pad3(vor.radial) + String(Math.round(vor.nm)).padStart(3, "0") : "";
    body.append(facts([["Route text", point.ident + frd]]));
    body.lastChild.classList.add("point-syntax");
  }
  panel.append(routeAction(() => point), body);
  headCopy(panel);
  showPopup(panel, at || coordinate(point.u, point.v));
}

function navigatePoint(point) {
  const zoom = restoring ? assets.maxZoom - 1 : Math.max(map.getZoom(), assets.maxZoom - 1);
  map.setView(coordinate(point.u, point.v), zoom, {animate: false});
  openPoint(point);
}

function openFacility(entry, facility, at = entry.position) {
  if (active) active.marker.getElement().classList.remove("active");
  active = entry;
  entry.marker.getElement().classList.add("active");
  const {group} = entry;
  const panel = panelShell(facility.name, facility.ident);
  const choices = element("div", undefined, "facility-options");
  choices.setAttribute("role", "group");
  choices.setAttribute("aria-label", "Facilities at this location");
  const body = element("div", undefined, "feature-body");
  const facilities = [group.airport, ...group.navaids].filter(Boolean);
  function selectFacility(choice) {
    selected = choice;
    recordRoute();
    for (const [i, control] of Array.from(choices.children).entries()) {
      control.setAttribute("aria-pressed", String(facilities[i] === choice));
    }
    body.replaceChildren();
    body.scrollTop = 0;
    if (choice === group.airport) renderAirport(body, choice);
    else body.append(facts([
      ["Station type", choice.type], ["Identifier", choice.ident],
      ["Frequency", choice.type === "NDB" ? choice.frequency + " kHz" : mhz(choice.frequency) + " MHz"]
    ]));
  }
  for (const choice of facilities) {
    choices.append(button(choice.type || "Airport", () => {
      if (choice !== selected) {
        pinPopup();
        selectFacility(choice);
      }
    }));
  }
  panel.append(choices, routeAction(() => navPoint(selected)), body);
  headCopy(panel);
  selectFacility(facility);
  showPopup(panel, at);
  pinPopup();
}

function choose(matches, at) {
  if (matches.length === 1) {
    if (matches[0].fix) openPoint(matches[0].fix, at);
    else openFacility(matches[0].entry, matches[0].facility, at);
    return;
  }
  deactivate();
  selected = null;
  recordRoute();
  const panel = panelShell("Select a facility");
  const list = element("ul", undefined, "choice-list");
  for (const {entry, facility, fix} of matches) {
    const li = element("li");
    const control = fix ? button(fix.name, () => openPoint(fix)) : button(facility.name, () => openFacility(entry, facility));
    control.append(element("small", fix ? "Intersection" : facility.ident + " · " + (facility.type || "Airport")));
    li.append(control);
    list.append(li);
  }
  panel.append(list);
  showPopup(panel, at);
}

function hitsAt(event) {
  const world = map.project(event.latlng, assets.maxZoom);
  const x = world.x / assets.width;
  const y = world.y / assets.height;
  const symbols = [];
  const labels = [];
  for (const entry of entries) {
    const distance = map.latLngToContainerPoint(entry.position).distanceTo(event.containerPoint);
    if (distance <= 22) symbols.push({entry, facility: front(entry.group), distance});
    for (const facility of entry.group.navaids) {
      const rect = facility.hits?.[chart];
      if (rect && x >= rect[0] && y >= rect[1] && x <= rect[2] && y <= rect[3]) {
        labels.push({entry, facility});
      }
    }
  }
  for (const item of fixEntries) {
    const distance = map.latLngToContainerPoint(item.position).distanceTo(event.containerPoint);
    if (distance <= 22) symbols.push({entry: item, fix: item.fix, distance});
  }
  symbols.sort((a, b) => a.distance - b.distance);
  // The printed symbol wins at its center. A tuning label wins over its enlarged touch target.
  const direct = symbols.filter((hit) => hit.distance <= 4);
  return direct.length ? direct : labels.length ? labels : symbols;
}

function navigate(entry, facility) {
  const zoom = restoring ? assets.maxZoom - 1 : Math.max(map.getZoom(), assets.maxZoom - 1);
  selected = facility;
  map.setView(entry.position, zoom, {animate: false});
  openFacility(entry, facility);
}

function addLocations(groups) {
  const icon = L.divIcon({className: "location-hit", iconSize: [44, 44], iconAnchor: [22, 22]});
  entries = groups.map((group) => {
    const position = coordinate(group.x, group.y);
    const label = front(group).name + " (" + front(group).ident + ")";
    const marker = L.marker(position, {icon, title: label, keyboard: false, interactive: false}).addTo(map);
    const entry = {group, marker, position};
    const target = marker.getElement();
    target.tabIndex = 0;
    target.setAttribute("role", "button");
    target.setAttribute("aria-label", label);
    target.addEventListener("click", (e) => {
      if (e.detail === 0) {
        e.stopPropagation();
        navigate(entry, front(group));
      }
    });
    target.addEventListener("keydown", (e) => {
      if (e.key === "Enter" || e.key === " ") {
        e.preventDefault();
        e.stopPropagation();
        navigate(entry, front(group));
      }
    });
    // Keep keyboard focus on the chart, including locations outside the current viewport.
    target.addEventListener("focus", () => {
      if (!map.getBounds().contains(position)) map.panTo(position, {animate: false});
    });
    return entry;
  });
  fixEntries = nav.fixes.map((fix) => {
    const position = coordinate(fix.u, fix.v);
    const marker = L.marker(position, {icon, title: fix.name + " intersection", keyboard: false, interactive: false}).addTo(map);
    const item = {fix, marker, position};
    const target = marker.getElement();
    target.tabIndex = 0;
    target.setAttribute("role", "button");
    target.setAttribute("aria-label", fix.name + " intersection");
    const open = (e) => {
      e.preventDefault();
      e.stopPropagation();
      navigatePoint(fix);
    };
    target.addEventListener("click", (e) => { if (e.detail === 0) open(e); });
    target.addEventListener("keydown", (e) => { if (e.key === "Enter" || e.key === " ") open(e); });
    target.addEventListener("focus", () => {
      if (!map.getBounds().contains(position)) map.panTo(position, {animate: false});
    });
    return item;
  });
  map.on("click", (event) => {
    const matches = hitsAt(event);
    if (matches.length) {
      choose(matches, event.latlng);
    } else if (popup.isOpen()) {
      // The first click away dismisses a card; the next one describes the chart point.
      map.closePopup();
    } else {
      const world = map.project(event.latlng, assets.maxZoom);
      const {x, z} = nav.world(world.x / assets.width, world.y / assets.height);
      if (nav.inside(x, z)) openPoint(nav.pointAt(Math.round(x / 10) * 10, Math.round(z / 10) * 10), event.latlng);
    }
  });
  map.on("mousemove", (event) => {
    $("map").style.cursor = hitsAt(event).length ? "pointer" : "";
  });
}

function renderSearch() {
  const term = $("query").value.trim().toLowerCase();
  const results = [];
  for (const entry of entries) {
    for (const facility of [entry.group.airport, ...entry.group.navaids].filter(Boolean)) {
      const kind = facility.type || "Airport";
      const label = [facility.name, facility.ident, kind].join(" ").toLowerCase();
      if (!label.includes(term)) continue;
      const control = button(facility.name, () => {
        $("search-dialog").close();
        navigate(entry, facility);
      }, "result-row");
      control.append(element("small", facility.ident + " · " + kind));
      results.push(control);
    }
  }
  for (const fix of nav.fixes) {
    if (!(fix.name + " intersection fix").toLowerCase().includes(term)) continue;
    const control = button(fix.name, () => {
      $("search-dialog").close();
      navigatePoint(fix);
    }, "result-row");
    control.append(element("small", "Intersection"));
    results.push(control);
  }
  $("search-results").replaceChildren(...results);
  if (!results.length) $("search-results").append(element("p", "No matching airports or navaids."));
  $("result-count").textContent = results.length + (results.length === 1 ? " match" : " matches");
  $("search-results").scrollTop = 0;
}

function enableControls() {
  $("copy-view").onclick = () => copyLink(routes.viewURL(chart, map));
  $("copy-view").disabled = false;
  for (const control of layerButtons) control.onclick = () => {
    if (chart !== control.dataset.chart) setChart(control.dataset.chart);
  };
  const fit = () => map.fitBounds(bounds, {padding: [10, 10], animate: false});
  $("fit").onclick = fit;
  $("fit").disabled = false;
  $("zoom-in").onclick = () => map.zoomIn(1);
  $("zoom-out").onclick = () => map.zoomOut(1);
  function updateZoom() {
    $("zoom-in").disabled = map.getZoom() >= map.getMaxZoom();
    $("zoom-out").disabled = map.getZoom() <= map.getMinZoom();
  }
  map.on("zoomend", updateZoom);
  updateZoom();
  $("find").disabled = false;
  $("find").onclick = () => {
    $("query").value = "";
    renderSearch();
    $("search-dialog").showModal();
    $("query").focus();
  };
  $("query").addEventListener("input", renderSearch);
  for (const dialog of document.querySelectorAll("dialog")) {
    dialog.querySelector("[data-dismiss]").onclick = () => dialog.close();
    dialog.addEventListener("click", (event) => {
      if (event.target !== dialog) return;
      const r = dialog.getBoundingClientRect();
      if (event.clientX < r.left || event.clientX > r.right || event.clientY < r.top || event.clientY > r.bottom) dialog.close();
    });
  }
  $("viewer-select").onchange = (e) => showPlate(e.target.value);
  $("plate-dialog").addEventListener("close", () => {
    // close events can arrive after a Back/Forward traversal has reopened the viewer.
    if ($("plate-dialog").open || !shownPlate) return;
    shownPlate = null;
    recordRoute();
  });
  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape" && popup.isOpen() && !document.querySelector("dialog[open]")) {
      setReturnFocus();
    }
  });
}

// Flight planner ----------------------------------------------------------

function setRoute(text, warn = false) {
  const result = nav.parse(text);
  plan.text = result.text;
  plan.result = result;
  $("route-text").value = result.text;
  const list = $("route-warnings");
  list.replaceChildren(...(warn ? result.warnings : []).map((w) => element("li", w)));
  renderNavlog(result);
  drawRoute(result);
  const count = result.waypoints.length;
  $("fpl-count").textContent = count ? String(count) : "";
  $("fpl").setAttribute("aria-label", "Flight plan" + (count ? ", " + count + " fixes" : ""));
  return result;
}

function editRoute(text) {
  const before = plan.text;
  setRoute(text, true);
  if (plan.text !== before) recordRoute(true);
}

function addToRoute(point) {
  const text = (plan.text ? plan.text + " " : "") + nav.token(point);
  editRoute(text);
  announce("Added " + nav.token(point) + " to route");
}

function navlogFix(point) {
  const cell = element("th", undefined, "navlog-fix");
  cell.scope = "row";
  const pan = button(point.kind === "PT" ? point.name : point.ident, () => map.panTo(coordinate(point.u, point.v)), "fix-link");
  pan.title = "Show on the chart";
  cell.append(pan, element("small", point.kind === "PT" ? "Point" : point.kind === "FIX" ? "Fix" : point.kind));
  return cell;
}

function renderNavlog(result) {
  const body = $("navlog").tBodies[0];
  body.replaceChildren();
  const rows = result.waypoints;
  $("navlog-empty").hidden = rows.length > 0;
  $("navlog").hidden = rows.length === 0;
  rows.forEach(({point}, i) => {
    const row = element("tr");
    row.append(navlogFix(point));
    const leg = result.legs[i - 1];
    if (!leg) {
      row.append(element("td", "Departure", "navlog-start"));
      row.lastChild.colSpan = 5;
    } else {
      const altitude = element("td");
      altitude.append(leg.altitude.ft === null ? "—" : intFormat.format(leg.altitude.ft),
        element("small", leg.altitude.label));
      row.append(element("td", leg.via || "Direct"), element("td", NavData.pad3(leg.course) + "°"),
        element("td", leg.nm.toFixed(1)), altitude, element("td", leg.total.toFixed(1)));
    }
    body.append(row);
  });
  const total = result.legs.at(-1)?.total || 0;
  $("navlog-total").textContent = total.toFixed(1) + " NM";
}

function drawRoute(result) {
  plan.layer.clearLayers();
  const points = result.waypoints.map(({point}) => coordinate(point.u, point.v));
  if (points.length < 1) return;
  const options = {interactive: false, lineCap: "round", lineJoin: "round"};
  if (points.length > 1) {
    L.polyline(points, {...options, color: "#ffffff", weight: 11, opacity: .9, className: "route-casing"}).addTo(plan.layer);
    L.polyline(points, {...options, color: "#c4128c", weight: 6, opacity: .92, className: "route-line"}).addTo(plan.layer);
  }
  for (const at of points) {
    L.circleMarker(at, {...options, radius: 6, color: "#ffffff", weight: 3, fillColor: "#c4128c", fillOpacity: 1, className: "route-fix"}).addTo(plan.layer);
  }
}

function showPlan(tab) {
  const open = Boolean(tab);
  $("fpl-panel").hidden = !open;
  $("fpl").setAttribute("aria-expanded", String(open));
  plan.tab = tab;
  if (!open) return;
  for (const name of ["route", "navlog"]) {
    const on = name === tab;
    $("tab-" + name).setAttribute("aria-selected", String(on));
    $("tab-" + name).tabIndex = on ? 0 : -1;
    $("fpl-" + name).hidden = !on;
  }
}

function enablePlanner() {
  const toggle = $("fpl");
  toggle.disabled = false;
  toggle.onclick = () => {
    showPlan(plan.tab ? null : "route");
    recordRoute(true);
    if (plan.tab) $("route-text").focus();
  };
  for (const name of ["route", "navlog"]) {
    $("tab-" + name).onclick = () => {
      if (name === "navlog") editRoute($("route-text").value);
      showPlan(name);
      recordRoute(true);
    };
  }
  $("fpl-tabs").addEventListener("keydown", (e) => {
    if (e.key !== "ArrowLeft" && e.key !== "ArrowRight") return;
    const next = plan.tab === "route" ? "navlog" : "route";
    $("tab-" + next).click();
    $("tab-" + next).focus();
  });
  $("fpl-close").onclick = () => {
    showPlan(null);
    recordRoute(true);
    toggle.focus();
  };
  $("route-form").addEventListener("submit", (e) => {
    e.preventDefault();
    editRoute($("route-text").value);
  });
  $("route-text").addEventListener("keydown", (e) => {
    if (e.key === "Enter" && !e.shiftKey) {
      e.preventDefault();
      editRoute($("route-text").value);
    }
  });
  $("route-text").addEventListener("blur", () => {
    if ($("route-text").value !== plan.text) editRoute($("route-text").value);
  });
  $("route-clear").onclick = () => {
    editRoute("");
    $("route-text").focus();
  };
  $("route-reverse").onclick = () => {
    editRoute(plan.text.split(" ").reverse().join(" "));
  };
  $("copy-plan").onclick = () => copyLink(routes.withPlan(routes.url(chart), plan.text, "navlog"));
}

async function start() {
  try {
    const [assetData, features] = await Promise.all([json("map-assets.json"), json("features.json")]);
    assets = assetData;
    if (assets.edition !== features.edition || String(assets.gameBuild) !== String(features.game_build)) {
      throw new Error("The map and features belong to different editions.");
    }
    const motion = !matchMedia("(prefers-reduced-motion: reduce)").matches;
    map = L.map("map", {
      crs: L.CRS.Simple, zoomControl: false, attributionControl: false, minZoom: -3,
      maxZoom: assets.maxZoom + 1, zoomSnap: .25, zoomDelta: .5, closePopupOnClick: false,
      maxBoundsViscosity: 1, zoomAnimation: motion, fadeAnimation: motion, markerZoomAnimation: motion
    });
    bounds = L.latLngBounds(coordinate(0, 0), coordinate(1, 1));
    map.setMaxBounds(bounds.pad(.08));
    // Leaflet creates keyboard-accessible marker elements only after the first view.
    map.setView(coordinate(.45, .47), assets.maxZoom - 1.5);
    popup = L.popup({
      closeButton: false, closeOnEscapeKey: false, minWidth: 0, maxWidth: 310,
      autoPanPaddingTopLeft: [10, 62], autoPanPaddingBottomRight: [10, 8]
    });
    map.on("popupclose", () => {
      deactivate();
      selected = null;
      recordRoute();
    });
    nav = new NavData(features);
    addLocations(features.groups);
    routes = new AtlasRoutes(entries, features.world_bounds_m, assets, nav);
    plan.layer = L.layerGroup().addTo(map);
    enablePlanner();
    restoreRoute(history.state);
    enableControls();
    window.addEventListener("popstate", event => restoreRoute(event.state));
    map.on("moveend", () => {
      if (active && popup.isOpen()) pinPopup();
      if (!restoring && !selected) recordRoute(true);
    });
  } catch (error) {
    console.error("Chart atlas could not start.", error);
    showNotice("The interactive chart could not load. You can still download the chart pack.");
  }
}

start();
