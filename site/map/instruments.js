"use strict";

class InstrumentStrip {
  static key = "bleakrock.instruments.v1";
  static defaults = [
    "speed", "track", "heading", "alt", "vs", "nearest", "gradient", "fuel",
    "next", "distance", "eta", "wind"
  ];
  static groups = {
    Flight: {
      speed: "Ground speed", track: "Track", heading: "Heading", alt: "Altitude MSL",
      vs: "Vertical speed", gradient: "Climb gradient", agl: "Altitude AGL",
      ias: "Indicated airspeed", tas: "True airspeed",
      wind: "Wind", oat: "Outside air temp."
    },
    Engine: {
      rpm: "Engine RPM", flow: "Fuel flow", fuel: "Usable fuel"
    },
    Navigation: {
      nearest: "Nearest airport", next: "Next waypoint", bearing: "Bearing to next",
      distance: "Distance to next", eta: "Destination ETA", ete: "Time en route",
      arrival: "Fuel at destination", clock: "Game time", daylight: "Daylight left"
    }
  };

  constructor() {
    this.airports = [...nav.byIdent.values()].flat().filter(point => point.kind === "APT");
    const menu = document.createElement("select");
    for (const [label, fields] of Object.entries(InstrumentStrip.groups)) {
      const group = document.createElement("optgroup");
      group.label = label;
      for (const [key, name] of Object.entries(fields)) group.append(new Option(name, key));
      menu.append(group);
    }
    let saved;
    try { saved = JSON.parse(localStorage.getItem(InstrumentStrip.key)); } catch { /* use defaults */ }
    // Preserve saved positions (including intentional repeats). Fill new slots
    // with unused readings, even when upgrading from the six-slot strip.
    const order = new Set([...InstrumentStrip.defaults, ...Array.from(menu.options, o => o.value)]);
    this.choices = Array.isArray(saved) ? saved.slice(0, order.size) : [];
    const unused = [...order].filter(key => !this.choices.includes(key));
    for (let i = 0; i < order.size; i++) {
      if (!order.has(this.choices[i])) this.choices[i] = unused.shift();
    }
    this.menu = menu;
    this.list = $("sim-data");
    this.cells = [];
    this.resize = new ResizeObserver(([entry]) => {
      const width = entry.contentRect.width;
      if (!width) return; // Disconnected or hidden.
      const cellWidth = parseFloat(getComputedStyle(this.list).gridAutoColumns);
      const count = Math.min(this.choices.length, Math.floor(width / cellWidth));
      if (count === this.cells.length) return;
      // Leave existing selectors (and keyboard focus) alone when resizing.
      while (this.cells.length > count) this.cells.pop().box.remove();
      while (this.cells.length < count) this.cells.push(this.createCell(this.cells.length));
      this.configure();
    });
    this.resize.observe(this.list);
  }

  createCell(i) {
    const box = element("div"), title = element("dt"), reading = element("dd");
    const pick = this.menu.cloneNode(true);
    pick.setAttribute("aria-label", "Instrument " + (i + 1));
    pick.value = this.choices[i];
    pick.onchange = () => {
      this.choices[i] = pick.value;
      try { localStorage.setItem(InstrumentStrip.key, JSON.stringify(this.choices)); }
      catch { /* This tab can still change instruments with storage disabled. */ }
      this.configure();
    };
    const label = element("span"), number = element("span"), secondary = element("span");
    label.setAttribute("aria-hidden", "true");
    title.append(label, icon("chevron-down"), pick);
    reading.append(number, secondary);
    box.append(title, reading);
    this.list.append(box);
    return {box, label, pick, number, secondary};
  }

  configure() {
    const short = {
      ias: "IAS", tas: "TAS", oat: "OAT", bearing: "BRG to next", distance: "Dist. to next",
      eta: "Dest. ETA", ete: "Dest. ETE", arrival: "Fuel at dest."
    };
    const used = new Set();
    for (const {box, pick, label, number, secondary} of this.cells) {
      const key = pick.value;
      pick.title = pick.selectedOptions[0].text;
      label.textContent = short[key] || pick.title;
      box.title = {
        track: "Course over ground, grid north", heading: "Aircraft nose direction, grid north",
        gradient: "Feet gained or lost per nautical mile over the ground",
        bearing: "Grid bearing to the next waypoint", eta: "Estimated arrival in game time",
        ete: "Estimated flying time remaining", arrival: "Usable fuel less the estimated remaining route burn",
        daylight: "Game hours and minutes until sunset", wind: "Wind from, grid north"
      }[key] || pick.title;
      // Independent selectors can deliberately repeat a reading.
      number.removeAttribute("id");
      secondary.removeAttribute("id");
      secondary.classList.toggle("instrument-distance", key === "nearest");
      if (!used.has(key)) {
        // The Flight tab already owns #sim-fuel.
        number.id = key === "fuel" ? "sim-usable-fuel" : "sim-" + key;
        if (key === "nearest") secondary.id = "sim-range";
      }
      used.add(key);
    }
    this.show(this.sample, this.progress);
  }

  show(sample, progress) {
    this.sample = sample;
    this.progress = progress;
    for (const {box, pick, number, secondary} of this.cells) {
      const value = sample && this.read(pick.value, sample, progress);
      const [main, suffix = "", warning = false] = value || ["—"];
      if (number.textContent !== main) number.textContent = main;
      if (secondary.textContent !== suffix) secondary.textContent = suffix;
      box.classList.toggle("instrument-warning", warning);
      // Reserve room for units, airport distances and full grid coordinates.
      const compact = pick.value === "nearest" ? main.length > 3 :
        main.length > 6 && (suffix !== "" || pick.value === "next");
      number.classList.toggle("instrument-compact", compact);
      number.classList.toggle("instrument-long", main.length > (suffix ? 8 : 10));
    }
  }

  read(key, sample, progress) {
    const extra = sample.extra || {};
    const valid = Number.isFinite;
    const integer = (n, unit) => valid(n) && [intFormat.format(Math.round(n)), unit];
    const degrees = n => valid(n) && [NavData.pad3(n) + "°"];
    const knots = mps => valid(mps) && integer(mps * 3600 / 1852, "kt");
    const litres = n => valid(n) && [n.toFixed(1), "L", n < 0];
    const seconds = progress?.eta;
    const day = extra.gameDays;
    switch (key) {
      case "speed": return integer(sample.knots, "kt");
      case "track": return degrees(sample.track);
      case "heading": return degrees(sample.heading);
      case "alt": return integer(sample.feet, "ft");
      case "vs":
      case "gradient": {
        const gradient = key === "gradient";
        if (!valid(sample.fpm) || (gradient && (!valid(sample.knots) || sample.knots < 1))) return;
        // Use the unrounded velocity components. Both use physical time, even at 6×.
        const rate = gradient ? Math.round(60 * sample.fpm / sample.knots) : Math.round(sample.fpm / 10) * 10;
        const sign = rate > 0 ? "+" : rate < 0 ? "−" : "";
        return [sign + intFormat.format(Math.abs(rate)), gradient ? "ft/NM" : "fpm"];
      }
      case "nearest": {
        if (!this.airports.length) return;
        const nm = p => NavData.distance(sample, p);
        const near = this.airports.reduce((a, b) => nm(a) <= nm(b) ? a : b);
        return [near.ident, nm(near).toFixed(1)];
      }
      case "agl": return valid(extra.aglM) && integer(extra.aglM / .3048, "ft");
      case "ias": return knots(extra.iasMps);
      case "tas": return knots(extra.tasMps);
      case "wind": {
        const {windEastMps: east, windNorthMps: north} = extra;
        if (!valid(east) || !valid(north)) return;
        const speed = Math.round(Math.hypot(east, north) * 3600 / 1852);
        return speed ? [NavData.pad3(Math.atan2(east, north) * 180 / Math.PI + 180) + "°", speed + " kt"] : ["Calm"];
      }
      case "oat": return integer(extra.oatC, "°C");
      case "rpm": return integer(extra.rpm);
      case "flow": return valid(extra.flowLph) && [extra.flowLph.toFixed(1), "L/h"];
      case "fuel": return litres(extra.fuelL);
      case "next": return progress?.next && [String(progress.next)];
      case "bearing": return degrees(progress?.bearing);
      case "distance": return valid(progress?.nm) && [progress.nm.toFixed(1), "NM"];
      case "ete": return valid(seconds) && [duration(seconds)];
      case "eta":
        return valid(seconds) && valid(day) && valid(extra.clock) && extra.clock > 0 &&
          [SavedWeather.clock(Math.floor(day * 1440 + seconds * extra.clock / 60))];
      case "arrival":
        return valid(extra.fuelL) && valid(progress?.fuel) && litres(extra.fuelL - progress.fuel);
      case "clock": return valid(day) && [SavedWeather.clock(Math.floor(day * 1440))];
      case "daylight": {
        if (!valid(day)) return;
        const time = day % 1;
        // GameTime.SUNRISE_TIME and SUNSET_TIME, in fractions of a game day.
        return time < .2395 || time >= .74 ? ["Night"] : [SavedWeather.clock(Math.ceil((.74 - time) * 1440))];
      }
    }
  }
}
