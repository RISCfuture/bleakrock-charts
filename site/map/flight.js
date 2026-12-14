"use strict";

// Flight inputs live in browser history. Only explicit edits change the device defaults.
class FlightPanel {
  constructor(catalog, build, onUpdate, onEdit) {
    this.catalog = catalog?.v === 1 && catalog.aircraft?.some(a => a.build === String(build)) ?
      {...catalog, aircraft: catalog.aircraft.filter(a => a.build === String(build))} : null;
    this.onUpdate = onUpdate;
    this.onEdit = onEdit;
    this.key = "bleakrock.flight.v1";
    this.tables = new Map();
    $("retry-flight").onclick = () => {
      if (!this.catalog) location.reload();
      else {
        this.error = "";
        this.refresh();
      }
    };
    if (!this.catalog) return;
    $("flight-controls").hidden = false;
    this.defaultWeatherText = $("weather-status").textContent;
    this.enableWeatherImport();
    $("weather-remove").onclick = () => {
      this.weather = null;
      this.refresh();
      $("weather-upload").focus();
    };
    for (const ac of this.catalog.aircraft) $("flight-aircraft").add(new Option(ac.name, ac.id));
    $("flight-aircraft").onchange = event => {
      const ac = this.catalog.aircraft.find(a => a.id === event.target.value);
      this.settings = FlightPerformance.defaults(ac);
      this.fill();
      this.edit();
    };
    $("configure").onclick = () => {
      this.renderEquipment(this.settings.equipment);
      $("aircraft-dialog").showModal();
    };
    $("stock-equipment").onclick = () => this.renderEquipment(FlightPerformance.defaults(this.aircraft).equipment);
    $("equipment-form").onsubmit = event => {
      event.preventDefault();
      const equipment = {};
      for (const option of this.aircraft.options) {
        const field = $("equipment-" + option.id);
        equipment[option.id] = option.choices ? field.value : field.checked;
      }
      $("aircraft-dialog").close();
      this.edit({equipment});
    };
    $("power-options").onchange = event => this.edit({power: event.target.value});
    $("power-help").onclick = () => $("power-dialog").showModal();
    $("flight-altitude").oninput = () => this.edit();
    $("flight-altitude").onblur = () => {
      if (!this.invalid) $("flight-altitude").value = intFormat.format(this.settings.altitude);
    };
    $("flight-weight").oninput = () => this.edit();
    $("weight-unit").onchange = () => {
      this.displayWeight();
      this.edit();
    };
  }

  get aircraft() {
    return this.catalog.aircraft.find(a => a.id === this.settings.aircraft);
  }

  restore(payload, state) {
    if (!this.catalog) return;
    const incoming = payload !== null ? AtlasRoutes.decodeFlight(payload) : state?.flight;
    let settings = incoming;
    const valid = FlightPerformance.valid(this.catalog, settings);
    $("flight-import").textContent = !valid && (payload !== null || state?.flight) ?
      "The shared flight settings are invalid or unavailable. Your route is intact and local settings are shown." : "";
    if (!valid) {
      try { settings = JSON.parse(localStorage.getItem(this.key)); } catch { settings = null; }
    }
    this.settings = FlightPerformance.valid(this.catalog, settings) ? settings :
      FlightPerformance.defaults(this.catalog.aircraft[0]);
    this.fill();
  }

  fill() {
    this.invalid = "";
    this.error = "";
    const s = this.settings;
    $("flight-aircraft").value = s.aircraft;
    $("flight-altitude").value = intFormat.format(s.altitude);
    $("weight-unit").value = s.unit;
    this.displayWeight();
    for (const field of ["flight-altitude", "flight-weight"]) $(field).removeAttribute("aria-invalid");
    $("power-options").replaceChildren(...this.aircraft.profiles.map(profile => {
      const label = element("label");
      const radio = element("input");
      Object.assign(radio, {type: "radio", name: "power", value: profile.id, checked: s.power === profile.id});
      label.append(radio, element("span", profile.label));
      return label;
    }));
    $("configure").disabled = !this.aircraft.options.length;
  }

  displayWeight() {
    const weight = this.settings.weight * ($("weight-unit").value === "kg" ? .45359236 : 1);
    this.shownWeight = String(Number(weight.toFixed(1)));
    $("flight-weight").value = this.shownWeight;
  }

  enableWeatherImport() {
    const dialog = $("weather-dialog"), picker = $("weather-file"), choose = $("weather-choose");
    const apply = $("weather-apply"), copy = $("weather-copy"), error = $("weather-error");
    const filename = $("weather-filename"), hint = $("weather-hint");
    let pending = null, revision = 0;
    const reset = () => {
      revision++;
      pending = null;
      picker.value = "";
      filename.textContent = "Choose a .dsg file";
      hint.textContent = "or drop it here";
      copy.textContent = "Copy path";
      error.textContent = "";
      apply.disabled = true;
      choose.classList.remove("dragging");
    };
    $("weather-upload").onclick = () => {
      reset();
      dialog.showModal();
    };
    dialog.onclose = reset;
    $("weather-cancel").onclick = () => dialog.close();
    $("weather-form").onsubmit = event => {
      event.preventDefault();
      if (!pending) return;
      this.weather = pending;
      dialog.close();
      this.refresh();
    };
    copy.onclick = async () => {
      const path = $("weather-path");
      try {
        await navigator.clipboard.writeText(path.textContent);
        copy.textContent = "Copied";
      } catch {
        window.getSelection().selectAllChildren(path);
        copy.textContent = "Path selected";
      }
    };

    // Parse locally, but don't replace the active weather until Apply. Ignore
    // late reads after another selection or the dialog being dismissed.
    const preview = async file => {
      if (!file || !dialog.open) return;
      reset();
      const selection = revision;
      if (!/\.dsg$/i.test(file.name) || file.size > 64 * 1024 * 1024) {
        error.textContent = "Choose one .dsg career save up to 64 MB.";
        return;
      }
      filename.textContent = file.name;
      hint.textContent = "Reading weather…";
      try {
        const data = await file.text();
        if (revision !== selection || !dialog.open) return;
        pending = SavedWeather.parse(data);
        hint.textContent = "Saved at " + pending.time + " game time · Choose another";
        apply.disabled = false;
      } catch {
        if (revision !== selection || !dialog.open) return;
        hint.textContent = "Choose another file";
        error.textContent = "Couldn’t read weather. Choose a full Deadstick career save." +
          (this.weather ? " Previous weather retained." : "");
      }
    };
    picker.onchange = () => preview(picker.files[0]);
    choose.ondragover = event => {
      event.preventDefault();
      choose.classList.add("dragging");
    };
    choose.ondragleave = () => choose.classList.remove("dragging");
    choose.ondrop = event => {
      event.preventDefault();
      const files = event.dataTransfer.files;
      if (files.length === 1) preview(files[0]);
      else {
        reset();
        error.textContent = "Drop one .dsg file at a time.";
      }
    };
    choose.onclick = async () => {
      if (typeof window.showOpenFilePicker !== "function") return picker.click();
      // A shared picker ID lets supporting browsers remember the saves folder.
      const selection = revision;
      let handle;
      try {
        [handle] = await window.showOpenFilePicker({
          id: "deadstick-saves",
          types: [{description: "Deadstick career saves", accept: {"application/octet-stream": [".dsg"]}}]
        });
      } catch (e) {
        if (e.name !== "AbortError" && dialog.open && selection === revision) picker.click();
        return;
      }
      try {
        const file = await handle.getFile();
        if (selection === revision) preview(file);
      } catch {
        if (selection === revision) {
          reset();
          error.textContent = "Couldn’t open that save. Choose the file again.";
        }
      }
    };
  }

  renderWeather(legs) {
    const status = $("weather-status");
    $("weather-remove").hidden = !this.weather;
    $("weather-upload").querySelector("span").textContent = this.weather ? "Replace .dsg" : "Upload .dsg";
    status.classList.toggle("flight-warning", !this.weather);
    if (!this.weather) {
      status.textContent = this.defaultWeatherText;
      return;
    }
    const air = this.weather.reference(legs, this.settings.altitude);
    const speed = Math.hypot(air.east, air.north);
    const from = Math.atan2(-air.east, -air.north) * 180 / Math.PI;
    const wind = speed < .5 ? "Calm" : pad3(from + 360) + "° at " + Math.round(speed) + " kt";
    const temp = (air.baseC - .003 * this.settings.altitude).toFixed(1).replace("-", "−");
    const where = legs.at(-1)?.total ? "Midpoint" : "Saved position";
    status.textContent = "Saved " + this.weather.time + " game time · " + where + " at cruise · " + wind + " · " +
      temp + " °C" + (this.weather.scripted ? " · Scripted wind estimate" : "");
    return air;
  }

  renderTargets(model, air) {
    const {altitude, weight} = this.settings;
    $("power-profiles").replaceChildren(...this.aircraft.profiles.flatMap(profile => {
      const {rpm, lph} = model.sampleInAir(profile.id, altitude, weight, air);
      const title = element("dt", profile.label);
      title.append(element("span", intFormat.format(Math.round(rpm)) + " RPM · " + lph.toFixed(1) + " L/h"));
      return [title, element("dd", profile.description)];
    }));
  }

  renderEquipment(equipment) {
    const options = $("equipment-options");
    options.replaceChildren();
    for (const option of this.aircraft.options) {
      const field = element(option.choices ? "select" : "input");
      field.id = "equipment-" + option.id;
      const label = element("label");
      label.htmlFor = field.id;
      if (option.choices) {
        label.className = "flight-label";
        label.textContent = option.label;
        for (const choice of option.choices) {
          const item = new Option(choice.label + (choice.disabled ? " (unavailable)" : ""), choice.id);
          item.disabled = Boolean(choice.disabled);
          field.add(item);
        }
        field.value = equipment[option.id];
        options.append(label, field);
      } else {
        field.type = "checkbox";
        field.checked = equipment[option.id];
        label.append(field, option.label);
        options.append(label);
      }
    }
  }

  edit(changes = {}) {
    const ac = this.aircraft;
    const raw = $("flight-altitude").value.trim();
    const altitude = /^(?:\d+|\d{1,3},\d{3})$/.test(raw) ? Number(raw.replace(",", "")) : NaN;
    const unit = $("weight-unit").value;
    const factor = unit === "kg" ? .45359236 : 1;
    const input = $("flight-weight").value.trim();
    // Keep the original value across unit switches. Never round the stored
    // weight by reading a rounded conversion back from the input.
    const weight = input === this.shownWeight ? this.settings.weight :
      /^\d+(?:\.\d+)?$/.test(input) ? Number(input) / factor : NaN;
    const invalidAltitude = !(altitude >= ac.altitudes[0] && altitude <= ac.altitudes.at(-1));
    const invalidWeight = !(weight >= ac.weights[0] && weight <= ac.weights.at(-1));
    $("flight-altitude").setAttribute("aria-invalid", invalidAltitude);
    $("flight-weight").setAttribute("aria-invalid", invalidWeight);
    this.invalid = invalidAltitude ? "Enter a cruise altitude from " + ac.altitudes[0] + " to " +
      intFormat.format(ac.altitudes.at(-1)) + " ft MSL." : invalidWeight ?
      "Enter a takeoff weight from " + Math.ceil(ac.weights[0] * factor * 10) / 10 + " to " +
      Math.floor(ac.weights.at(-1) * factor * 10) / 10 + " " + unit + "." : "";
    const next = {...this.settings, ...changes, unit};
    if (!invalidAltitude) next.altitude = altitude;
    if (!invalidWeight) {
      next.weight = weight;
      this.shownWeight = input;
    }
    if (!this.invalid && !FlightPerformance.valid(this.catalog, next)) this.invalid = "Unsupported aircraft configuration.";
    this.settings = next;
    this.error = "";
    if (!this.invalid) {
      $("flight-import").textContent = "";
      try { localStorage.setItem(this.key, JSON.stringify(next)); } catch { /* Storage may be disabled. */ }
      this.onEdit();
    }
    this.refresh();
  }

  // Load only a selected table. A late response from a previous configuration
  // may fill the cache but must never overwrite the current results.
  async load(ac, digest, key) {
    this.loading = key;
    try {
      const table = await json("performance/" + digest + ".json");
      this.tables.set(key, new FlightPerformance(ac, table, this.catalog.clock));
    } catch {
      if (this.loading === key) this.error = "Aircraft performance is unavailable. Retry on Flight.";
    }
    if (this.loading === key) {
      this.loading = null;
      this.refresh();
    }
  }

  refresh() {
    let results = {};
    const legs = plan.result?.legs || [];
    const air = this.catalog && this.renderWeather(legs);
    let message = this.invalid || this.error;
    if (!this.catalog) message = "The aircraft catalog is unavailable. Retry on Flight.";
    else if (!message && (plan.tab === "flight" || plan.result?.legs.length)) {
      const digest = FlightPerformance.tableKey(this.aircraft, this.settings.equipment);
      const key = this.aircraft.id + "/" + digest;
      const model = this.tables.get(key);
      if (model) {
        this.loading = null;
        try {
          results = model.calculate(legs, this.settings, undefined, this.weather);
          if (plan.tab === "flight") this.renderTargets(model, air);
          message = results.warning;
        } catch (error) {
          message = error instanceof RangeError && this.weather ? error.message :
            "Flight is outside the available performance data.";
        }
      } else {
        if (this.loading !== key) this.load(this.aircraft, digest, key);
        message = "Loading performance…";
      }
    }
    $("retry-flight").hidden = Boolean(this.catalog && !this.error);
    $("copy-plan").disabled = plan.tab === "flight" && (!this.catalog || Boolean(this.invalid));
    $("flight-message").textContent = message || "";
    $("power-help").disabled = !results.cruise;
    $("cruise-card").hidden = !results.cruise;
    if (results.cruise) {
      const {kt, lph} = results.cruise;
      $("cruise-kt").textContent = Math.round(kt) + " kt";
      $("cruise-lph").textContent = lph.toFixed(1) + " L/h";
    }
    this.onUpdate(results, message);
  }
}
