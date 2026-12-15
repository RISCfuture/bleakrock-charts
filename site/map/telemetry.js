"use strict";

const LINK_MESSAGES = {
  idle: ["Bleakrock Connect", "Run Deadstick with the mod on this PC."],
  connecting: ["Connecting", "Looking for Deadstick on this PC…"],
  waiting: ["Connected", "Waiting for an aircraft. Load a flight in Deadstick."],
  stale: ["No update", "Waiting for fresh simulator data."],
  offline: ["Offline", "Check that Deadstick and Bleakrock Connect are running on this PC."],
  retrying: ["Reconnecting", "Waiting for the gaming PC. Check Wi-Fi and tablet access in Deadstick."],
  full: ["Device limit", "Use F7 in Deadstick to disconnect an unused device."],
  busy: ["Busy", "Another tab is waiting for approval. Try again shortly."],
  expired: ["Pairing expired", "Connect again and press F8 in Deadstick."],
  unsupported: ["Incompatible data", "Check the Bleakrock Connect version."]
};

const TABLET_MESSAGES = {
  idle: ["Bleakrock Connect", "Connect to the gaming PC for live flight data."],
  connecting: ["Connecting", "Contacting Deadstick…"],
  offline: ["Offline", "Check Wi-Fi and tablet access on the gaming PC."]
};

function openConnectSetup() {
  $("sim-install-dialog").showModal();
}

function connectSetupButton() {
  const setup = button("Install Connect", openConnectSetup, "text-link connect-setup");
  setup.title = "Download and install Bleakrock Connect for live weather";
  setup.setAttribute("aria-haspopup", "dialog");
  setup.setAttribute("aria-controls", "sim-install-dialog");
  setup.prepend(icon("download"));
  return setup;
}

class TelemetryPanel {
  constructor() {
    this.link = new BleakrockLink(sample => this.show(sample));
    this.instruments = new InstrumentStrip();
    this.button = $("telemetry");
    this.strip = $("instruments");
    this.button.disabled = false;
    $("sim-install").onclick = openConnectSetup;
    for (const row of document.querySelectorAll(".weather-sources")) row.append(connectSetupButton());
    if (this.link.lan) {
      $("sim-setup-intro").textContent = "Bleakrock Connect is already running on the PC serving this page. " +
        "For live weather, tap Connect in Telemetry and approve the matching code with F8 in Deadstick. " +
        "The ZIP below is for installation on a Windows gaming PC.";
    }
    this.button.onclick = () => {
      if (!this.strip.hidden && this.link.token && !this.link.paired) this.link.disconnect();
      this.toggle(this.strip.hidden);
    };
    $("sim-connect").onclick = () => {
      this.keepView = Boolean(routes.read().view);
      this.link.connect();
    };
    $("sim-stop").onclick = () => this.link.disconnect();
    // The bottom strip occupies its own row, including when a message wraps.
    this.resize = new ResizeObserver(() => map.invalidateSize({animate: false}));
    this.resize.observe($("map"));
    this.show({state:"idle"});
    if (this.link.lan) this.toggle(true);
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
    const code = state === "pairing" && this.link.token.slice(0,6).toUpperCase();
    const [label, message] = ready ?
      [sample.paused ? "Paused" : sample.onFoot ? "On foot" : "Live", this.position ? "" : "Off chart"] :
      code ? ["Pairing", "Match code " + code + " in Deadstick, then press F8 on the PC."] :
      (this.link.lan && TABLET_MESSAGES[state]) || LINK_MESSAGES[state];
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
    $("sim-install").hidden = active || this.link.lan;
    $("sim-connect").hidden = active;
    $("sim-stop").hidden = !active;
    this.latest = ready ? sample : null;
    drawPlateAircraft(this.latest);
    const progress = moving.show(this.latest);
    this.instruments.show(this.latest, progress);
    flightPanel.setAircraft(this.latest, progress);
    layers.setAircraft(this.latest);
    this.environment(this.latest);
  }

  // Fetch the larger weather grid once per revision. A disconnect, a new
  // pairing or a stale revision must never leave old reports marked live.
  async environment(sample) {
    const revision = sample?.environment;
    if (!revision) {
      this.revision = this.pending = null;
      clearTimeout(this.expiry);
      flightPanel.setLive(null);
      return;
    }
    if (this.pending || this.revision === revision) return;
    const token = this.link.token;
    const request = this.pending = this.link.request("environment", token);
    const snapshot = await request.catch(() => null);
    if (this.pending !== request || this.link.token !== token) return;
    this.pending = null;
    this.revision = revision;
    if (snapshot?.v !== 1 || (!snapshot.weather && !snapshot.airports)) return;
    clearTimeout(this.expiry);
    this.expiry = setTimeout(() => flightPanel.setLive(null), 13000);
    flightPanel.setLive(snapshot);
  }
}
