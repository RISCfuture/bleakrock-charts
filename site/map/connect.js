"use strict";

// All coordinates refer to Deadstick's world origin. Keep SI at the wire boundary.
class BleakrockLink {
  constructor(onChange) {
    this.onChange = onChange;
    this.key = "bleakrock.connect.v1";
    // Only HTML from the tablet bundle opts in. Pages keeps using loopback.
    this.lan = globalThis.document?.documentElement?.dataset.connect === "lan";
    this.base = this.lan ? "/v1/" : "http://127.0.0.1:26773/v1/";
    this.generation = 0;
    if (this.lan) {
      const wake = () => {
        if (document.hidden || !this.paired || !this.token) return;
        clearTimeout(this.timer);
        this.poll();
      };
      document.addEventListener("visibilitychange", wake);
      window.addEventListener("pageshow", wake);
      window.addEventListener("online", wake);
    }
  }

  static read(sample) {
    if (sample?.v !== 1) return null;
    if (sample.state === "waiting" || sample.state === "stale") return {state: sample.state};
    const {x, z, altitudeM, eastMps, northMps, upMps, heading, paused, onFoot} = sample;
    if (sample.state !== "ready" || typeof paused !== "boolean" || typeof onFoot !== "boolean" ||
        ![x,z,altitudeM,eastMps,northMps,upMps,heading].every(Number.isFinite) ||
        heading < 0 || heading > 360) return null;
    const knots = Math.hypot(eastMps, northMps) * 3600 / 1852;
    const track = knots < 1 ? null : (Math.atan2(eastMps, northMps) * 180 / Math.PI + 360) % 360;
    return {state: "ready", x, z, knots, track, heading, feet: altitudeM / .3048, fpm: upMps * 60 / .3048,
      paused, onFoot, ...(Number.isInteger(sample.environment) ? {environment:sample.environment} : {}),
      ...(sample.extra && typeof sample.extra === "object" ? {extra:sample.extra} : {})};
  }

  async request(action, token) {
    const abort = new AbortController();
    const timeout = setTimeout(() => abort.abort(), 2000);
    try {
      const response = await fetch(this.base + action, {
        method: action === "aircraft" || action === "environment" ? "GET" : "POST", signal: abort.signal,
        cache: "no-store", credentials: "omit", redirect: "error",
        mode: this.lan ? "same-origin" : "cors", referrerPolicy: this.lan ? "same-origin" : "no-referrer",
        headers: {Authorization: "Bearer " + token}
      });
      if (response.status === 202) return {state: "pairing"};
      if (response.status === 429) return {state: "full"};
      if (response.status === 409) return {state: "busy"};
      if (response.status === 401) return {state: "expired"};
      if (response.status !== 200) return {state: "unsupported"};
      if (action === "disconnect") return;
      if (action === "environment") return response.json();
      return BleakrockLink.read(await response.json()) || {state: "unsupported"};
    } finally {
      clearTimeout(timeout);
    }
  }

  connect() {
    if (this.token) return;
    this.token = Array.from(crypto.getRandomValues(new Uint8Array(32)), n => n.toString(16).padStart(2, "0")).join("");
    this.onChange({state: "connecting"});
    this.poll("pair");
  }

  resume() {
    let token;
    try { token = sessionStorage.getItem(this.key); } catch { /* storage disabled */ }
    if (!token || !/^[0-9a-f]{64}$/.test(token)) return false;
    this.token = token;
    this.paired = true;
    this.onChange({state: "connecting"});
    this.poll();
    return true;
  }

  async poll(action = "aircraft") {
    const token = this.token, generation = ++this.generation;
    let report;
    try { report = await this.request(action, token); }
    catch { report = {state: "offline"}; }
    if (this.token !== token || generation !== this.generation) return;
    if (this.lan && this.paired && report.state === "offline") {
      // Drop stale readings during Wi-Fi interruptions and iPad suspension.
      this.timer = setTimeout(() => this.poll(), 2500);
      this.onChange({state:"retrying"});
      return;
    }
    if (!["pairing", "ready", "waiting", "stale"].includes(report.state)) {
      this.clear();
    } else {
      if (report.state !== "pairing" && !this.paired) {
        this.paired = true;
        try { sessionStorage.setItem(this.key, token); } catch { /* scoped to this page */ }
      }
      const interval = report.state === "ready" && !document.hidden ? 200 : 800;
      this.timer = setTimeout(() => this.poll(), interval);
    }
    this.onChange(report);
  }

  clear() {
    clearTimeout(this.timer);
    this.token = null;
    this.paired = false;
    try { sessionStorage.removeItem(this.key); } catch { /* storage disabled */ }
  }

  disconnect() {
    if (this.token) this.request("disconnect", this.token).catch(() => {});
    this.clear();
    this.onChange({state: "idle"});
  }
}
