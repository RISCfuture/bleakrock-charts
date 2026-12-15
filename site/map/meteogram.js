"use strict";

// The temperature and dew point rows supply exact values for the two traces.
// Missing samples leave gaps. In particular there may be no next-day dew point.
function temperaturePlot(table, samples) {
  const values = samples.flatMap(s => [s.baseC, s.dewC]).filter(Number.isFinite);
  if (!values.length) return;
  const lo = Math.min(...values), hi = Math.max(...values);
  const range = Math.max(5, hi - lo);
  const row = table.insertRow(), label = element("th", "°C");
  label.scope = "row";
  row.append(label);
  const plot = row.insertCell();
  plot.colSpan = samples.length;
  plot.className = "meteogram-plot";
  const svg = profileSvg("svg", {
    viewBox: "0 0 " + samples.length * 50 + " 44", preserveAspectRatio: "none", "aria-hidden": true
  }, plot);
  for (const key of ["baseC", "dewC"]) {
    const group = profileSvg("g", {class: key}, svg);
    let path = "", pen = "M";
    samples.forEach((s, i) => {
      if (!Number.isFinite(s[key])) { pen = "M"; return; }
      const x = 50 * i + 25, y = 22 - (s[key] - (lo + hi) / 2) * 36 / range;
      path += pen + x + " " + y;
      pen = "L";
      profileSvg("circle", {cx: x, cy: y, r: 2.2, fill: "currentColor"}, group);
    });
    if (path) profileSvg("path", {d: path, stroke: "currentColor", "stroke-width": 1.8, fill: "none"}, group);
  }
}

function addMeteogram(panel, weather, point) {
  const tomorrow = forecastWeather(weather, 24);
  if (!tomorrow) return;
  const samples = [];
  for (let hour = 0; hour <= 24; hour++) {
    const view = hour === 24 ? tomorrow : forecastWeather(weather, hour);
    if (!view) return;
    const wx = view.airport(point);
    const flight = flightCategory(wx, point.facility.elevation_ft);
    samples.push({...wx, flight, time: view.time, tomorrow: view.next, noWind: view.noWind});
  }
  const heading = element("h3", "24-hour forecast", "meteogram-heading");
  heading.append(helpButton("meteogram-help", "Reading the forecast",
    "Shaded times are tomorrow. Scroll sideways for later hours. Flight combines visibility and ceiling when both are known. " +
    "Wind turns amber at 15 kt and red at 25 kt. Precipitation goes from green to amber to red. " +
    "Thunder is amber if possible and red if forecast."));
  const scroll = element("div", undefined, "meteogram");
  scroll.tabIndex = 0;
  scroll.setAttribute("role", "region");
  scroll.setAttribute("aria-label", "Hourly regional forecast in game time");
  scroll.onkeydown = e => e.stopPropagation();
  const table = element("table"), body = table.createTBody();
  scroll.append(table);
  const header = table.createTHead().insertRow();
  header.append(element("th", "Time"));
  for (const sample of samples) {
    const cell = element("th", sample.time);
    cell.scope = "col";
    if (sample.tomorrow) {
      cell.className = "tomorrow";
      cell.title = sample.time + " tomorrow";
      cell.setAttribute("aria-label", cell.title);
    }
    header.append(cell);
  }
  const row = (label, format, className) => {
    const tr = body.insertRow(), title = element("th", label);
    if (className) tr.className = className;
    title.scope = "row";
    tr.append(title);
    for (const sample of samples) {
      const cell = tr.insertCell();
      cell.textContent = format(sample, cell) ?? "—";
    }
  };
  const temp = v => Number.isFinite(v) ? String(Math.round(v)).replace("-", "−") : null;
  row("Temp", s => temp(s.baseC), "baseC");
  temperaturePlot(body, samples);
  row("Dew", s => temp(s.dewC), "dewC");
  row("Wind kt", (s, cell) => {
    if (s.noWind || !Number.isFinite(s.speed)) return;
    if (s.calm) return "Calm";
    const kt = Math.round(s.speed);
    if (kt >= 15) cell.dataset.threat = kt >= 25 ? "high" : "moderate";
    return NavData.pad3(s.from) + "°\n" + kt;
  });
  row("Vis km", ({visibility: v}, cell) => {
    if (!Number.isFinite(v)) return;
    cell.dataset.flightCategory = categoryForLimits(Infinity, v);
    return v === 10000 ? "≥10" : v === 9999 ? "≈10" : v / 1000;
  });
  if (samples.some(s => s.sky)) row("Sky", (s, cell) => {
    const ft = s.flight?.ft;
    if (Number.isFinite(ft)) {
      cell.dataset.flightCategory = categoryForLimits(ft, Infinity);
      cell.title = "Ceiling " + intFormat.format(Math.round(ft)) + " ft AGL";
    }
    return s.sky;
  });
  if (samples.some(s => s.flight?.category)) row("Flight", (s, cell) => {
    if (s.flight?.category) cell.dataset.flightCategory = s.flight.category;
    return s.flight?.category;
  }, "forecast-category");
  row("Precip.", (s, cell) => {
    const intensity = s.precipitation?.split(" ")[0];
    const threat = {Light:"light", Moderate:"moderate", Heavy:"high"}[intensity];
    if (threat) cell.dataset.threat = threat;
    return s.precipitation?.replace("Moderate", "Mod.").replace(" ", "\n");
  });
  row("Thunder", (s, cell) => {
    if (s.thunderstorms === "Possible") cell.dataset.threat = "moderate";
    if (s.thunderstorms === "Yes") cell.dataset.threat = "high";
    return s.thunderstorms;
  });
  panel.append(heading, scroll);
}
