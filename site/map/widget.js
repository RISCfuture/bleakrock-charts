"use strict";

// Windows 11 Adaptive Card only. No fetch interception, chart cache or telemetry.
const tag = "bleakrock-charts";

async function resource(path) {
  const response = await fetch(new URL(path, self.registration.scope), {cache: "no-cache"});
  if (!response.ok) throw new Error("Could not load widget asset: " + response.status);
  return response.json();
}

async function render(widget) {
  if (widget?.definition.tag !== tag) return;
  const {msAcTemplate, data} = widget.definition;
  const [template, {edition, coverage, links}] = await Promise.all([resource(msAcTemplate), resource(data)]);
  const values = {edition, coverage};
  for (const [key, path] of Object.entries(links)) values[key] = new URL(path, self.registration.scope).href;
  await self.widgets.updateByTag(tag, {template: JSON.stringify(template), data: JSON.stringify(values)});
}

for (const type of ["widgetinstall", "widgetresume"]) {
  self.addEventListener(type, event => event.waitUntil(render(event.widget)));
}
self.addEventListener("activate", event => {
  if (self.widgets) event.waitUntil(self.widgets.getByTag(tag).then(render));
});
