"use strict";

const LINK_MESSAGES = {
  idle: ["Bleakrock Connect", "Run Deadstick with the mod on this PC."],
  connecting: ["Connecting", "Looking for Deadstick on this PC…"],
  pairing: ["Pairing", "Press F8 in Deadstick to connect this tab."],
  waiting: ["Connected", "Waiting for an aircraft. Load a flight in Deadstick."],
  stale: ["No update", "Waiting for fresh simulator data."],
  offline: ["Offline", "Check that Deadstick and Bleakrock Connect are running on this PC."],
  busy: ["Busy", "Another tab is waiting for approval. Try again shortly."],
  expired: ["Pairing expired", "Connect again and press F8 in Deadstick."],
  unsupported: ["Incompatible data", "Check the Bleakrock Connect version."]
};

class TelemetryPanel {
  constructor() {
    this.link = new BleakrockLink(sample => this.show(sample));
    this.airports = [...nav.byIdent.values()].flat().filter(p => p.kind === "APT");
    this.button = $("telemetry");
    this.strip = $("instruments");
    this.button.disabled = false;
    $("sim-install").onclick = () => $("sim-install-dialog").showModal();
    this.button.onclick = () => {
      if (!this.strip.hidden && this.link.token && !this.link.paired) this.link.disconnect();
      this.toggle(this.strip.hidden);
    };
    $("sim-connect").onclick = () => {
      this.keepView = Boolean(routes.read().view);
      this.link.connect();
    };
    $("sim-stop").onclick = () => this.link.disconnect();
    $("sim-center").onclick = () => this.center();
    // The bottom strip occupies its own row, including when a message wraps.
    this.resize = new ResizeObserver(() => map.invalidateSize({animate: false}));
    this.resize.observe($("map"));
    this.show({state:"idle"});
    if (this.link.resume()) {
      this.keepView = true;
      this.toggle(true);
    }
  }

  toggle(open) {
    this.strip.hidden = !open;
    this.button.setAttribute("aria-expanded", String(open));
  }

  center() {
    if (this.position) map.setView(this.position, Math.max(map.getZoom(), assets.maxZoom - 1), {animate:false});
  }

  positionMarker(sample) {
    if (!sample || !bounds.contains(mapPoint(sample))) {
      this.marker?.remove();
      this.position = null;
      return;
    }
    this.position = mapPoint(sample);
    if (!this.marker) {
      const svg = profileSvg("svg", {viewBox: "0 0 40 40", "aria-hidden":true});
      profileSvg("path", {
        d: "M20 1Q23 2 23 8V13L38 17Q39 17 39 19V22L23 21L22 32L28 34V37L21 36L20 39L19 36L12 37V34L18 32L17 21L1 22V19Q1 17 2 17L17 13V8Q17 2 20 1Z",
        fill:"#0064d8",stroke:"white","stroke-width":2,"stroke-linejoin":"round"
      }, svg);
      this.marker = L.marker(this.position, {
        icon: L.divIcon({html: svg, className:"ownship", iconSize:[40,40]}),
        interactive:false, keyboard:false, zIndexOffset:2000
      });
    }
    this.marker.setLatLng(this.position);
    if (!map.hasLayer(this.marker)) this.marker.addTo(map);
    this.marker.getElement().firstElementChild.style.transform = "rotate(" + sample.heading + "deg)";
    // Never pull the pilot back while panning, editing or following a deep link.
    if (!this.keepView && !selected && !plan.text && !plan.tab && !ruler.active &&
        !map.getBounds().contains(this.position)) this.center();
    this.keepView = true;
  }

  show(sample) {
    const {state} = sample;
    const ready = state === "ready";
    const active = Boolean(this.link.token);
    this.positionMarker(ready ? sample : null);
    const [label, message] = ready ?
      [sample.paused ? "Paused" : sample.onFoot ? "On foot" : "Live", this.position ? "" : "Off chart"] :
      LINK_MESSAGES[state];
    this.strip.dataset.state = state;
    this.strip.classList.toggle("paused", Boolean(sample.paused));
    this.button.classList.toggle("enabled", this.link.paired === true);
    const set = (id, value) => {
      const field = $(id);
      if (field.textContent !== value) field.textContent = value;
    };
    set("sim-status", label);
    set("sim-message", message);
    $("sim-data").hidden = !ready;
    $("sim-center").hidden = !this.position;
    $("sim-install").hidden = active;
    $("sim-connect").hidden = active;
    $("sim-stop").hidden = !active;
    if (!ready) return;

    const nearest = this.airports.reduce((a,b) => NavData.distance(sample,a) <= NavData.distance(sample,b) ? a : b);
    const climb = Math.round(sample.fpm / 10) * 10;
    set("sim-speed", String(Math.round(sample.knots)));
    set("sim-track", sample.track === null ? "—" : NavData.pad3(sample.track) + "°");
    set("sim-heading", NavData.pad3(sample.heading) + "°");
    set("sim-alt", intFormat.format(Math.round(sample.feet)));
    set("sim-vs", climb ? (climb > 0 ? "+" : "−") + intFormat.format(Math.abs(climb)) : "0");
    set("sim-nearest", nearest.ident);
    set("sim-range", NavData.distance(sample,nearest).toFixed(1));
  }
}
