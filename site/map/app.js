"use strict";

const $ = (id) => document.getElementById(id);
const layerButtons = [...document.querySelectorAll("[data-chart]")];
// Resolve relative preview downloads before navigation changes the document URL.
for (const link of document.querySelectorAll('a[href$="vfr.pdf"]')) link.href = atlasRoot + "vfr.pdf";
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
    selected?.kind === "VP" ? selected.name + " · " + selected.ident :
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
  // Revalidate the manifest and facility index. Leaflet can cache the much
  // larger tile images normally because their paths identify one build.
  const response = await fetch(atlasRoot + path, {cache: "no-cache"});
  if (!response.ok) throw new Error(path + " " + response.status);
  return response.json();
}

function coordinate(x, y) {
  return map.unproject([x * assets.width, y * assets.height], assets.maxZoom);
}

async function recoverTiles(layer) {
  // Pages replaces the previous tile directory on deploy. An open tab may
  // first discover that on a pan or zoom. Check once per layer, and only
  // replace it if the server actually has a different, compatible tile set.
  if (tiles !== layer) return;
  try {
    const latest = await json("map-assets.json");
    if (tiles !== layer) return;
    const registration = ["edition", "gameBuild", "width", "height", "tileSize", "maxZoom"];
    if (registration.some(key => latest[key] !== assets[key])) {
      showNotice("An updated chart is available.");
      return;
    }
    if (latest.layers[chart].tiles !== assets.layers[chart].tiles) {
      assets = latest;
      loadTiles();
      return;
    }
  } catch (error) {
    console.warn("Could not check for updated chart tiles.", error);
  }
  if (tiles === layer) showNotice("Some chart tiles could not load.");
}

function loadTiles() {
  if (tiles) tiles.remove();
  const layer = L.tileLayer(atlasRoot + assets.layers[chart].tiles, {
    bounds, tileSize: assets.tileSize, minZoom: -3, maxZoom: assets.maxZoom + 1,
    minNativeZoom: 0, maxNativeZoom: assets.maxZoom, noWrap: true, keepBuffer: 1
  });
  tiles = layer;
  layer.once("tileerror", () => recoverTiles(layer));
  $("notice").hidden = true;
  layer.addTo(map);
}

function setChart(selected) {
  chart = selected;
  for (const item of fixEntries) {
    if (item.fix.kind === "VP") item.marker.getElement().hidden = chart !== "vfr";
  }
  loadTiles();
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

function checkpointList(panel, title, rows) {
  if (!rows.length) return;
  panel.append(element("h3", title));
  for (const {point, link} of rows) {
    const control = button("", () => {
      if (point.kind === "VP") navigatePoint(point);
      else navigate(entries.find(item => item.group === point.group), point.facility);
    }, "checkpoint-row");
    const name = element("span", point.name);
    name.append(" ", element("small", point.ident));
    const bearing = String(link.bearing).padStart(3, "0");
    control.append(name, element("span", bearing + "° · " + link.nm.toFixed(1) + " NM"));
    panel.append(control);
  }
}

function serves(panel, point) {
  if (!point.checkpoint) return;
  checkpointList(panel, "Reporting point for", point.checkpoint.airports.map(link =>
    ({point: nav.resolve("APT:" + link.ident), link})));
  panel.append(element("small", "Grid bearings from each airport."));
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
  const nearby = nav.checkpoints.map(point => ({
    point, link: point.checkpoint.airports.find(link => link.ident === airport.ident)
  })).filter(row => row.link).sort((a,b) => a.link.bearing - b.link.bearing);
  checkpointList(panel, "VFR reporting points · from field", nearby);
  serves(panel, navPoint(airport));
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
  row.append(button(plan.pending ? "Insert in route" : "Add to route", () => addToRoute(target()), "action add-route"));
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
  const isVisual = point.kind === "VP";
  if (isFix || isVisual) {
    active = fixEntries.find((item) => item.fix === point);
    active?.marker.getElement().classList.add("active");
  }
  selected = point;
  recordRoute();
  const panel = panelShell(isFix || isVisual ? point.name : "Map point",
    isVisual ? point.ident : isFix ? "Intersection" : undefined);
  panel.classList.add(isFix ? "fix-card" : "point-card");
  const body = element("div", undefined, "feature-body");
  const rows = [["Grid position", grid(point)]];
  if (isVisual) rows.unshift(["Landmark", point.checkpoint.kind]);
  if (isFix) {
    const airways = [...nav.airways.values()].filter((a) => a.fixes.includes(point.ident)).map((a) => a.id);
    if (airways.length) rows.push(["Airways", airways.join(", ")]);
  }
  body.append(facts(rows));
  if (isVisual) {
    serves(body, point);
  } else if (isFix) {
    body.append(element("h3", "Defining radials"), facts(point.fix.radials.map((r) =>
      [r.ident + " R-" + NavData.pad3(r.radial), r.nm.toFixed(1) + " NM"])));
    const limits = nav.limitsAt(point.ident);
    body.append(element("h3", "Crossing and turn limits"));
    if (limits.length) {
      body.append(facts(limits.flatMap((l) => [
        l.mca_ft && [l.from + " " + l.via + " → " + l.to, "MCA " + intFormat.format(l.mca_ft)],
        l.mta_ft && [l.from + " " + l.via + " → " + l.to + " " + l.onto, "MTA " + intFormat.format(l.mta_ft)]
      ].filter(Boolean))));
    } else {
      body.append(element("small", "No MCA or MTA. The airway MEAs cover every crossing."));
    }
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
  panel.append(body, routeAction(() => point));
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
  panel.append(choices, body, routeAction(() => navPoint(selected)));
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
    control.append(element("small", fix ? KIND_LABEL[fix.kind] : facility.ident + " · " + (facility.type || "Airport")));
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
  const printed = point => chart === "vfr" && point?.hits.some(([l,t,r,b]) =>
    x >= l && x <= r && y >= t && y <= b);
  for (const entry of entries) {
    const distance = map.latLngToContainerPoint(entry.position).distanceTo(event.containerPoint);
    if (distance <= 22) symbols.push({entry, facility: front(entry.group), distance});
    if (printed(entry.checkpoint)) labels.push({entry, facility: entry.group.airport});
    for (const facility of entry.group.navaids) {
      const rect = facility.hits?.[chart];
      if (rect && x >= rect[0] && y >= rect[1] && x <= rect[2] && y <= rect[3]) {
        labels.push({entry, facility});
      }
    }
  }
  for (const item of fixEntries) {
    if (item.fix.kind === "VP" && chart !== "vfr") continue;
    if (printed(item.fix.checkpoint)) labels.push({entry: item, fix: item.fix});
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
    const entry = {group, marker, position, checkpoint: group.airport && navPoint(group.airport).checkpoint};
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
  fixEntries = [...nav.fixes, ...nav.visual].map((fix) => {
    const position = coordinate(fix.u, fix.v);
    const title = fix.name + " " + KIND_LABEL[fix.kind];
    const marker = L.marker(position, {icon, title, keyboard: false, interactive: false}).addTo(map);
    const item = {fix, marker, position};
    const target = marker.getElement();
    target.tabIndex = 0;
    target.setAttribute("role", "button");
    target.setAttribute("aria-label", title);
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
  for (const fix of [...nav.fixes, ...nav.visual]) {
    const type = fix.kind === "VP" ? fix.ident + " · VFR reporting point" : "Intersection";
    if (!(fix.name + " " + type + " fix").toLowerCase().includes(term)) continue;
    const control = button(fix.name, () => {
      $("search-dialog").close();
      navigatePoint(fix);
    }, "result-row");
    control.append(element("small", type));
    results.push(control);
  }
  $("search-results").replaceChildren(...results);
  if (!results.length) $("search-results").append(element("p", "No matching locations."));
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

function setRoute(text) {
  const result = nav.parse(text);
  plan.text = result.text;
  plan.result = result;
  $("route-text").value = result.text;
  for (const id of ["route-warnings", "navlog-warnings"]) {
    $(id).replaceChildren(...result.warnings.map((w) => element("li", w)));
  }
  renderNavlog(result);
  drawRoute(result);
  return result;
}

function editRoute(text) {
  const before = plan.text;
  setRoute(text);
  if (plan.text !== before) recordRoute(true);
}

function editable() {
  const list = plan.result.waypoints;
  return list.map((w, k) => ({point: w.point, via: w.via, prev: k ? list[k - 1].point : null}));
}

function addToRoute(point) {
  const pending = plan.pending;
  plan.pending = null;
  if (pending) {
    const list = editable();
    list.splice(pending.index, 0, {point, via: null, prev: null});
    editRoute(nav.rebuild(list));
  } else {
    editRoute((plan.text ? plan.text + " " : "") + nav.token(point));
  }
  if (pending) map.closePopup();
  announce((pending ? "Inserted " : "Added ") + nav.token(point) + " in route");
}

function moveWaypoint(from, to) {
  const list = editable();
  const [item] = list.splice(from, 1);
  list.splice(to, 0, item);
  editRoute(nav.rebuild(list));
}

function deleteWaypoint(index) {
  const list = editable();
  const [item] = list.splice(index, 1);
  editRoute(nav.rebuild(list));
  announce("Removed " + nav.token(item.point) + " from route");
}

function navlogFix(point, index, result) {
  const row = element("tr", undefined, "navlog-fix-row");
  const grip = element("td", undefined, "navlog-grip");
  const handle = button("", () => {}, "grip");
  handle.setAttribute("aria-label", "Move " + nav.token(point) + " (arrow keys)");
  handle.append(icon("i-grip"));
  handle.addEventListener("pointerdown", (e) => dragRow(e, index));
  handle.addEventListener("keydown", (e) => {
    const to = e.key === "ArrowUp" ? index - 1 : e.key === "ArrowDown" ? index + 1 : null;
    if (to === null || to < 0 || to >= result.waypoints.length) return;
    e.preventDefault();
    moveWaypoint(index, to);
    $("navlog").querySelectorAll(".grip")[to]?.focus();
  });
  grip.append(handle);
  const cell = element("th", undefined, "navlog-fix");
  cell.scope = "row";
  cell.colSpan = 4;
  const pan = button(point.kind === "PT" ? point.name : point.ident, () => map.panTo(coordinate(point.u, point.v)), "fix-link");
  pan.title = "Show on the chart";
  cell.append(pan, element("small", point.kind === "PT" ? "Point" : point.kind === "FIX" ? "Fix" : point.kind));
  const [before, after] = [result.waypoints[index - 1], result.waypoints[index + 1]];
  if (before && after?.via) {
    for (const l of nav.limitsAt(point.ident, before.point.ident, result.waypoints[index].via, after.point.ident, after.via)) {
      if (l.mca_ft) cell.append(element("span", "MCA " + intFormat.format(l.mca_ft), "navlog-limit"));
      if (l.mta_ft) cell.append(element("span", "MTA " + intFormat.format(l.mta_ft), "navlog-limit"));
    }
  }
  const remove = element("td", undefined, "navlog-remove");
  const x = button("", () => deleteWaypoint(index), "icon-button");
  x.setAttribute("aria-label", "Remove " + nav.token(point) + " from route");
  x.append(icon("i-close"));
  remove.append(x);
  row.append(grip, cell, remove);
  return row;
}

function icon(id) {
  const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  svg.setAttribute("class", "icon");
  svg.setAttribute("aria-hidden", "true");
  const use = document.createElementNS("http://www.w3.org/2000/svg", "use");
  use.setAttribute("href", "#" + id);
  svg.append(use);
  return svg;
}

function navlogLeg(leg) {
  const row = element("tr", undefined, "navlog-leg");
  const distance = element("td", leg.nm.toFixed(1));
  distance.append(element("small", leg.total.toFixed(1)));
  const altitude = element("td", leg.altitude.ft === null ? "—" : intFormat.format(leg.altitude.ft));
  altitude.append(element("small", leg.altitude.label));
  if (leg.altitude.label === "91.177") {
    altitude.title = "2,000 ft above the highest terrain or obstruction within 4 NM of the leg (14 CFR 91.177(a)(2))";
  }
  row.append(element("td"), element("td", leg.via || "Direct", "navlog-via"),
    element("td", NavData.pad3(leg.course) + "°"), distance, altitude, element("td"));
  return row;
}

// Pointer drag on a row's handle; rows reorder at the nearest fix boundary.
function dragRow(event, from) {
  if (event.button !== 0) return;
  event.preventDefault();
  const handle = event.currentTarget;
  handle.setPointerCapture(event.pointerId);
  const rows = [...$("navlog").querySelectorAll(".navlog-fix-row")];
  rows[from].classList.add("dragging");
  let to = from;
  const move = (e) => {
    to = rows.filter((row) => {
      const r = row.getBoundingClientRect();
      return e.clientY > r.top + r.height / 2;
    }).length;
    if (to > from) to--;
    rows.forEach((row, k) => {
      row.classList.toggle("drop-above", k === to && to < from);
      row.classList.toggle("drop-below", k === to && to > from);
    });
  };
  const done = () => {
    handle.removeEventListener("pointermove", move);
    rows.forEach((row) => row.classList.remove("dragging", "drop-above", "drop-below"));
    if (to !== from) moveWaypoint(from, to);
  };
  handle.addEventListener("pointermove", move);
  handle.addEventListener("pointerup", done, {once: true});
  handle.addEventListener("pointercancel", () => { to = from; done(); }, {once: true});
}

function renderNavlog(result) {
  const body = $("navlog").tBodies[0];
  body.replaceChildren();
  const rows = result.waypoints;
  $("navlog-empty").hidden = rows.length > 0;
  $("navlog").hidden = rows.length === 0;
  rows.forEach(({point}, i) => {
    if (i) body.append(navlogLeg(result.legs[i - 1]));
    body.append(navlogFix(point, i, result));
  });
  const total = result.legs.at(-1)?.total || 0;
  $("navlog-total").textContent = total.toFixed(1) + " NM";
}

const ROUTE = {color: "#c4128c", opacity: .3, interactive: false, lineCap: "round", lineJoin: "round"};

function drawRoute(result, insert = plan.pending) {
  plan.layer.clearLayers();
  const points = result.waypoints.map(({point}) => coordinate(point.u, point.v));
  if (insert) points.splice(insert.index, 0, insert.latlng);
  if (points.length > 1) {
    L.polyline(points, {...ROUTE, weight: 12, className: "route-line"}).addTo(plan.layer);
  }
  points.forEach((at, k) => {
    const pending = insert && k === insert.index;
    L.circleMarker(at, {...ROUTE, radius: 12, weight: pending ? 3 : 0, fillOpacity: .3,
      dashArray: pending ? "4 4" : null, className: pending ? "route-fix pending" : "route-fix"}).addTo(plan.layer);
  });
}

// A dot follows the pointer along the route. Drag it to insert a fix on that leg.
function nearestLeg(containerPoint) {
  const waypoints = plan.result?.waypoints || [];
  let best = null;
  for (let i = 1; i < waypoints.length; i++) {
    const a = map.latLngToContainerPoint(coordinate(waypoints[i - 1].point.u, waypoints[i - 1].point.v));
    const b = map.latLngToContainerPoint(coordinate(waypoints[i].point.u, waypoints[i].point.v));
    const closest = L.LineUtil.closestPointOnSegment(containerPoint, a, b);
    const distance = closest.distanceTo(containerPoint);
    if (closest.distanceTo(a) < 14 || closest.distanceTo(b) < 14) continue;
    if (!best || distance < best.distance) best = {index: i, distance, point: closest};
  }
  return best && best.distance <= 10 ? best : null;
}

function enableRouteDrag() {
  // One marker stays on the map; it is hidden rather than removed so that
  // Leaflet's drag handler survives between drags.
  const handle = L.marker([0, 0], {
    draggable: true, keyboard: false, zIndexOffset: 1000, title: "Drag to add a fix to this leg",
    icon: L.divIcon({className: "route-handle", iconSize: [20, 20], iconAnchor: [10, 10]})
  }).addTo(map);
  const dot = handle.getElement();
  dot.hidden = true;
  // Hold the dot in place from the press until Leaflet's drag threshold is passed.
  dot.addEventListener("pointerdown", () => {
    plan.dragging = true;
    document.addEventListener("pointerup", () => {
      if (!plan.moved) plan.dragging = false;
    }, {once: true});
  });
  map.on("mousemove", (event) => {
    if (plan.dragging) return;
    const hit = !plan.pending && nearestLeg(event.containerPoint);
    dot.hidden = !hit;
    if (!hit) return;
    plan.leg = hit.index;
    handle.setLatLng(map.containerPointToLatLng(hit.point));
  });
  map.on("mouseout", () => { if (!plan.dragging) dot.hidden = true; });
  handle.on("dragstart", () => {
    plan.moved = true;
    map.closePopup();
  });
  handle.on("drag", () => drawRoute(plan.result, {index: plan.leg, latlng: handle.getLatLng()}));
  handle.on("dragend", () => {
    const latlng = handle.getLatLng();
    dot.hidden = true;
    plan.dragging = plan.moved = false;
    plan.pending = {index: plan.leg, latlng};
    drawRoute(plan.result);
    const matches = hitsAt({latlng, containerPoint: map.latLngToContainerPoint(latlng)});
    if (matches.length) {
      choose(matches, latlng);
    } else {
      const world = map.project(latlng, assets.maxZoom);
      const {x, z} = nav.world(world.x / assets.width, world.y / assets.height);
      openPoint(nav.pointAt(Math.round(x / 10) * 10, Math.round(z / 10) * 10), latlng);
    }
  });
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
  // Clicking Update or Navlog also blurs the textarea. Parse the edit only
  // once so the second event doesn't erase warnings for removed tokens.
  function applyEdit() {
    const text = $("route-text").value;
    if (text !== plan.text) editRoute(text);
  }
  const toggle = $("fpl");
  toggle.disabled = false;
  toggle.onclick = () => {
    showPlan(plan.tab ? null : "route");
    recordRoute(true);
    if (plan.tab) $("route-text").focus();
  };
  for (const name of ["route", "navlog"]) {
    $("tab-" + name).onclick = () => {
        applyEdit();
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
    applyEdit();
  });
  $("route-text").addEventListener("keydown", (e) => {
    if (e.key === "Enter" && !e.shiftKey) {
      e.preventDefault();
      editRoute($("route-text").value);
    }
  });
  $("route-text").addEventListener("blur", applyEdit);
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
    const [assetData, features] = await Promise.all([json("map-assets.json"), json(document.documentElement.dataset.features)]);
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
      // Dismissing the card for a dragged fix puts the route back.
      if (plan.pending && !plan.dragging) {
        plan.pending = null;
        drawRoute(plan.result);
      }
      deactivate();
      selected = null;
      recordRoute();
    });
    nav = new NavData(features);
    addLocations(features.groups);
    routes = new AtlasRoutes(entries, features.world_bounds_m, assets, nav);
    plan.layer = L.layerGroup().addTo(map);
    enablePlanner();
    enableRouteDrag();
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
