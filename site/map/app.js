"use strict";

const $ = (id) => document.getElementById(id);
const layerButtons = [...document.querySelectorAll("[data-chart]")];
const intFormat = new Intl.NumberFormat("en-US");
let chart, routes, selected, shownPlate;
let restoring = false;
let map, assets, bounds, tiles, popup, active, plateAirport;
let entries = [];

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
  const url = view ? routes.viewURL(chart, map) : routes.url(chart, selected, shownPlate);
  const title = shownPlate ? selected.name + " · " + shownPlate.index + " · " + shownPlate.title :
    selected ? selected.name + " · " + (selected.type || "Airport") + " " + selected.ident :
      chart === "ifr" ? "IFR low enroute" : "VFR sectional";
  document.title = title + " · Bleakrock";
  if (replace || url.href !== location.href) {
    const state = selected ? null : {center: map.getCenter(), zoom: map.getZoom()};
    history[replace ? "replaceState" : "pushState"](state, "", url);
  }
}

function restoreRoute(state) {
  const {chart: layer, entry, facility, plate, view} = routes.read();
  restoring = true;
  for (const dialog of document.querySelectorAll("dialog[open]")) dialog.close();
  shownPlate = selected = null;
  map.closePopup();
  if (chart !== layer) setChart(layer);
  if (entry) {
    navigate(entry, facility);
    if (plate) openPlate(facility, plate.index);
  } else if (view) {
    map.setView(coordinate(view.u, view.v), view.zoom, {animate: false});
  } else if (state?.center) {
    map.setView(state.center, state.zoom, {animate: false});
  } else {
    map.setView(coordinate(.45, .47), Math.max(assets.maxZoom - 1.5, map.getBoundsZoom(bounds, true)), {animate: false});
  }
  restoring = false;
  recordRoute(true, Boolean(view));
}

async function copyLink(url) {
  const status = document.querySelector($("plate-dialog").open ? "#plate-dialog .copy-status" : "main .copy-status");
  try {
    await navigator.clipboard.writeText(url.href);
    clearTimeout(status.timer);
    status.textContent = "Link copied";
    status.timer = setTimeout(() => status.textContent = "", 2200);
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
  const target = active?.marker.getElement() || $("map");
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
  panel.append(choices, body);
  const copy = $("copy-plate").cloneNode(true);
  copy.removeAttribute("id");
  copy.onclick = () => copyLink(routes.url(chart, selected));
  panel.querySelector(".feature-head .icon-button").before(copy);
  selectFacility(facility);
  showPopup(panel, at);
  pinPopup();
}

function choose(matches, at) {
  if (matches.length === 1) {
    openFacility(matches[0].entry, matches[0].facility, at);
    return;
  }
  if (active) active.marker.getElement().classList.remove("active");
  active = null;
  selected = null;
  recordRoute();
  const panel = panelShell("Select a facility");
  const list = element("ul", undefined, "choice-list");
  for (const {entry, facility} of matches) {
    const li = element("li");
    const control = button(facility.name, () => openFacility(entry, facility));
    control.append(element("small", facility.ident + " · " + (facility.type || "Airport")));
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
  map.on("click", (event) => {
    const matches = hitsAt(event);
    if (matches.length) choose(matches, event.latlng);
    else map.closePopup();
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
      if (active) active.marker.getElement().classList.remove("active");
      active = null;
      selected = null;
      recordRoute();
    });
    addLocations(features.groups);
    routes = new AtlasRoutes(entries, features.world_bounds_m, assets);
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
