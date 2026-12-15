"use strict";

// Keep the native picker for touch and keyboard use. Its hit area covers the
// entire styled name, identifier and chevron in the card header.
function facilityPicker(panel, facilities, initial, onSelect) {
  const heading = panel.querySelector("h2");
  const picker = element("div", undefined, "facility-picker");
  const select = element("select");
  select.setAttribute("aria-label", "Facilities at this location");
  for (const item of facilities) {
    const type = item.type || "Airport";
    select.add(new Option(type + " · " + item.name + " (" + item.ident + ")", type));
  }
  select.selectedIndex = facilities.indexOf(initial);
  const arrow = icon("chevron-down");
  heading.append(arrow);
  select.onchange = () => {
    const item = facilities[select.selectedIndex];
    heading.replaceChildren(item.name, " ", element("span", item.ident, "ident"), arrow);
    onSelect(item);
  };
  heading.replaceWith(picker);
  picker.append(heading, select);
}

function airportCard(airport) {
  const card = element("div", undefined, "airport-card");
  const body = element("div", undefined, "feature-body");
  body.id = "airport-panel";
  body.setAttribute("role", "tabpanel");
  body.tabIndex = 0;
  const tabs = element("div", undefined, "airport-tabs");
  tabs.setAttribute("role", "tablist");
  tabs.setAttribute("aria-label", "Airport details");
  const pages = [
    ["Info", renderAirportInfo], ["Weather", renderAirportWeather],
    ["Nearby", renderNearby], ["Plates", renderAirportPlates]
  ];
  for (const [title, render] of pages) {
    const tab = button(title, () => {
      for (const control of tabs.children) {
        control.setAttribute("aria-selected", String(control === tab));
        control.tabIndex = control === tab ? 0 : -1;
      }
      body.setAttribute("aria-labelledby", tab.id);
      body.replaceChildren();
      render(body, airport);
      body.scrollTop = 0;
    });
    tab.id = "airport-tab-" + title.toLowerCase();
    tab.setAttribute("role", "tab");
    tab.setAttribute("aria-controls", "airport-panel");
    tabs.append(tab);
  }
  tabs.onkeydown = event => {
    const items = [...tabs.children], i = items.indexOf(event.target);
    const next = {ArrowLeft: items.at(i - 1), ArrowRight: items[(i + 1) % items.length],
      Home: items[0], End: items.at(-1)}[event.key];
    if (!next) return;
    event.preventDefault();
    event.stopPropagation();
    next.click();
    next.focus();
  };
  card.append(tabs, body);
  tabs.firstChild.click();
  return card;
}

function renderAirportPlates(panel, airport) {
  if (!airport.plates.length) {
    panel.append(element("p", "No published terminal plates."));
    return;
  }
  const list = element("ul", undefined, "airport-plates");
  for (const plate of airport.plates) {
    const item = element("li");
    const view = button("", () => openPlate(airport, plate.index));
    view.setAttribute("aria-haspopup", "dialog");
    view.append(element("strong", plate.index), element("span", plate.title), icon("chevron-right"));
    item.append(view);
    list.append(item);
  }
  panel.append(list);
}

function refreshAirportWeather() {
  const body = $("airport-panel");
  const render = {
    "airport-tab-info": renderAirportInfo, "airport-tab-weather": renderAirportWeather
  }[body?.getAttribute("aria-labelledby")];
  if (!active?.group?.airport || !render) return;
  const focus = document.activeElement;
  const restoreFocus = body.contains(focus);
  const scrollTop = body.scrollTop;
  const scrollLeft = body.querySelector(".meteogram")?.scrollLeft;
  const forecastFocus = focus?.closest(".meteogram, .meteogram-heading");
  preserveHelp(body, () => {
    body.replaceChildren();
    render(body, active.group.airport);
    body.scrollTop = scrollTop;
  });
  const forecast = body.querySelector(".meteogram");
  if (forecast && scrollLeft) forecast.scrollLeft = scrollLeft;
  if (restoreFocus) {
    const target = (focus.id && $(focus.id)) || (forecastFocus && forecast);
    (target || body).focus({preventScroll: true});
  }
}

// Facing down the runway, arrows point where the air is moving.
function windComponent(value, lateral) {
  const cell = element("span", undefined, "wind-component");
  const kt = Math.round(Math.abs(value));
  if (!kt) return cell;
  const [angle, code, description] = lateral ?
    (value > 0 ? [180, "XW", "crosswind from the right"] : [0, "XW", "crosswind from the left"]) :
    (value > 0 ? [90, "HW", "headwind"] : [-90, "TW", "tailwind"]);
  cell.title = kt + (kt === 1 ? " knot " : " knots ") + description;
  cell.setAttribute("role", "img");
  cell.setAttribute("aria-label", cell.title);
  const arrow = icon("arrow-right");
  arrow.style.transform = "rotate(" + angle + "deg)";
  cell.append(arrow, String(kt), element("small", code));
  return cell;
}

function renderRunways(panel, airport) {
  const wx = flightPanel.weather?.airport(navPoint(airport));
  const winds = wx && !wx.calm ? wx.runways : [];
  const best = preferredRunway(wx);
  const title = element("h3", airport.runways.length === 1 ? "Runway" : "Runways", "runway-heading");
  if (winds.length) title.append(element("small", wx.liveWind ? "Live wind (kt)" : "Estimated wind (kt)"));
  panel.append(title);
  for (const rwy of airport.runways) {
    const row = element("div", undefined, "runway");
    const size = intFormat.format(rwy.length_ft) + " × " + intFormat.format(rwy.width_ft) + " ft";
    const ends = rwy.ends.split("/").map(id => winds.find(wind => wind.end === id));
    if (ends.every(Boolean)) {
      row.classList.add("with-wind");
      for (const [i, {end, head, cross}] of ends.entries()) {
        const number = element("strong", end);
        if (end === best?.end) {
          number.className = "best-headwind";
          number.title = "Greatest headwind component";
          number.setAttribute("aria-label", "Runway " + end + ", greatest headwind component");
        }
        row.append(number, windComponent(head, false), windComponent(cross, true),
          element("span", i ? rwy.surface : size, "runway-detail"));
      }
    } else {
      row.append(element("strong", rwy.ends), element("span", size + " · " + rwy.surface));
    }
    panel.append(row);
  }
}

function visibilityText(metres) {
  if (metres == null) return "—";
  if (metres === 10000) return "10 km or more";
  if (metres === 9999) return "≈10 km";
  return intFormat.format(metres) + " m";
}

function renderAirportWeather(panel, airport) {
  const save = flightPanel.weather;
  const actions = element("div", undefined, "weather-sources");
  const upload = $("weather-upload").cloneNode(true);
  upload.id = "airport-upload";
  upload.onclick = flightPanel.openWeather;
  actions.append(upload, connectSetupButton());
  if (!save) {
    panel.append(element("p", flightPanel.defaultWeatherText, "flight-warning"), actions);
    return;
  }
  const point = navPoint(airport), wx = save.airport(point);
  const top = element("div", undefined, "airport-snapshot");
  upload.className = "text-link";
  upload.replaceChildren("Replace .dsg");
  const stamp = element("div", undefined, "help-row");
  stamp.append(element("strong", (save.live ? "Live " : "Saved ") + save.time + " game time"));
  top.append(stamp);
  if (!save.live) top.append(actions);
  panel.append(top);
  const {briefing} = wx;
  const rows = [];
  if (!save.live && (!briefing || briefing.expired)) {
    const status = briefing ? "Briefing expired." : "No briefing for this airport.";
    panel.append(element("p", status + " Get a fresh briefing in Deadstick, then save and import again.", "flight-warning"));
  } else if (!save.live) {
    const age = briefing.age;
    rows.push(["Briefing age", age >= 60 ? Math.floor(age / 60) + " h " + age % 60 + " min" : age + " min"]);
    rows.push(["Valid until", briefing.until + (briefing.tomorrow ? " tomorrow" : "")]);
  }
  const temp = c => Number.isFinite(c) ? String(Math.round(c)).replace("-", "−") : "—";
  const wind = wx.calm ? "Calm" : NavData.pad3(wx.from) + "° · " + Math.round(wx.speed) + " kt";
  const category = flightCategory(wx, airport.elevation_ft);
  if (category?.category) rows.push(["Flight category", category.category]);
  rows.push([wx.liveWind ? "Live wind" : "Estimated wind", wind], ["Visibility", visibilityText(wx.visibility)]);
  const cover = {CLR: "Clear", FEW: "Few", SCT: "Scattered", BKN: "Broken", OVC: "Overcast"};
  if (Object.hasOwn(cover, wx.sky)) {
    rows.push(["Sky", cover[wx.sky]]);
    if (Number.isFinite(wx.baseM) && wx.sky !== "CLR") {
      const ft = Math.max(0, wx.baseM / .3048 - airport.elevation_ft);
      rows.push([Number.isFinite(category?.ft) ? "Ceiling" : "Cloud base",
        intFormat.format(Math.round(ft)) + " ft AGL"]);
    }
  }
  rows.push(
    ["Precipitation", wx.precipitation ?? "—"],
    ["Thunderstorms", wx.thunderstorms ?? "—"],
    ["Temp / dew point", temp(wx.baseC) + " / " + temp(wx.dewC) + " °C"],
    ["QNH", wx.qnh + " hPa"]
  );
  const details = facts(rows);
  if (category?.category) details.querySelector("dd").dataset.flightCategory = category.category;
  panel.append(details);
  const note = save.live ?
    (save.mixed ? "Live conditions with saved regional data where live readings are missing." :
      "Temperature, visibility and precipitation are regional.") :
    save.scripted ?
    "Regional temperatures at save time. Scripted weather can change during missions." :
    "Regional temperatures at save time. Check winds in game, especially after sleeping.";
  stamp.append(helpButton("airport-wx-help","About airport weather",note));
  addMeteogram(panel, save, point);
}
