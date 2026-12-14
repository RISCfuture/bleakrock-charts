"use strict";

// Leaflet's Simple CRS is in chart pixels. Convert each endpoint separately
// before measuring, so rectangular chart frames cannot bias grid bearings.
function rulerReading(a, b) {
  const nm = NavData.distance(a, b);
  const bearing = nm < .00001 ? "—" : NavData.pad3(NavData.course(a, b)) + "° grid";
  return nm.toFixed(2) + " NM  ·  " + bearing;
}

class MapRuler {
  constructor() {
    this.active = false;
    this.layer = L.layerGroup();
    $("ruler").disabled = false;
    $("ruler").onclick = () => this.active ? this.stop() : this.start();
    $("ruler-reset").onclick = () => { this.clear(); $("map").focus(); };
    $("ruler-close").onclick = () => { this.stop(); $("ruler").focus(); };
    map.on("mousemove", event => {
      if (this.active && this.ends.length === 1 && !this.dragging) this.draw(event.latlng);
    });
    $("map").addEventListener("keydown", event => {
      if (!this.active || event.key !== "Enter" || event.target !== $("map")) return;
      event.preventDefault();
      this.place(map.getCenter());
    });
  }

  start() {
    layers.toggle(false);
    map.closePopup();
    this.active = true;
    $("map").classList.add("measuring");
    $("ruler").setAttribute("aria-pressed", "true");
    $("ruler-panel").hidden = false;
    this.layer.addTo(map);
    this.clear();
    $("map").focus({preventScroll: true});
  }

  stop() {
    if (!this.active) return;
    this.active = false;
    this.layer.clearLayers().remove();
    $("map").classList.remove("measuring");
    $("ruler").setAttribute("aria-pressed", "false");
    $("ruler-panel").hidden = true;
  }

  clear() {
    this.layer.clearLayers();
    this.ends = [];
    this.dragging = false;
    this.line = L.polyline([], {color: "#102546", weight: 3, interactive: false, className: "ruler-line"}).addTo(this.layer);
    $("ruler-reading").textContent = "Choose the first point";
    $("ruler-reset").disabled = true;
  }

  place(latlng) {
    if (this.ends.length === 2) this.clear();
    const name = this.ends.length ? "B" : "A";
    const icon = L.divIcon({className: "ruler-point", iconSize: [25,25], html: name});
    const end = L.marker(latlng, {icon, draggable: true, title: "Drag point " + name, keyboard: false,
      zIndexOffset: 1500, bubblingMouseEvents: false});
    end.on("dragstart", () => { this.dragging = true; });
    end.on("drag", () => this.draw());
    end.on("dragend", () => { this.dragging = false; this.draw(); });
    this.ends.push(end.addTo(this.layer));
    $("ruler-reset").disabled = false;
    this.draw();
  }

  draw(cursor) {
    const a = this.ends[0].getLatLng();
    const b = this.ends[1]?.getLatLng() || cursor;
    this.line.setLatLngs(b ? [a, b] : []);
    const world = ll => {
      const p = map.project(ll, assets.maxZoom);
      return nav.world(p.x / assets.width, p.y / assets.height);
    };
    $("ruler-reading").textContent = b ? rulerReading(world(a), world(b)) : "Choose the end point";
  }
}
