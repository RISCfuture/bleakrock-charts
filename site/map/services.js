"use strict";

const airportServices = {
  fuel: "Fuel", maintenance: "Maintenance", hangar: "Hangar", medical: "Medical center", cell: "Cell tower"
};

function serviceRows(airport) {
  const data = flightPanel.airportData;
  const costs = data?.costs.get(airport.name);
  const record = data?.services.get(airport.name);
  const flags = record?.services;
  const fuel = flags ? flags.includes("fuel") : airport.fuel;
  const rows = [["Fuel", Number.isFinite(costs?.fuel) ? "$" + costs.fuel.toFixed(2) + " / L" :
    flags || !costs ? (fuel ? "Available" : "None") : "—"]];
  if (Number.isFinite(costs?.landing)) rows.push(["Landing fee", "$" + costs.landing]);
  if (flags) {
    const other = Object.keys(airportServices).filter(k => k !== "fuel" && flags.includes(k));
    rows.push(["Other services", other.map(k => airportServices[k]).join(", ") || "None"]);
  }
  if (typeof record?.discovered === "boolean") rows.push(["Discovered", record.discovered ? "Yes" : "No"]);
  return rows;
}

function matchesService(entry, facility = entry.group.airport) {
  const selected = $("search-service").value;
  return !selected || !!(facility && facility === entry.group.airport &&
    flightPanel.airportData?.services.get(facility.name)?.services?.includes(selected));
}

let serviceSignature;

function updateServices() {
  const pick = $("search-service");
  const services = flightPanel.airportData?.services || new Map();
  if (!pick.onchange) {
    pick.replaceChildren(new Option("All locations", ""));
    for (const [key, name] of Object.entries(airportServices)) pick.add(new Option("Airport service · " + name, key));
    pick.onchange = renderSearch;
  }
  const records = [...services.values()];
  const wasFiltered = pick.value;
  pick.disabled = !records.some(r => Array.isArray(r.services));
  pick.hidden = pick.disabled;
  pick.title = pick.disabled ? "Connect or load a save to filter by service" : "Filter by available airport service";
  if (pick.disabled) pick.value = "";
  const signature = JSON.stringify([...services]);
  if ($("search-dialog").open && wasFiltered && serviceSignature !== signature) renderSearch();
  serviceSignature = signature;
}
