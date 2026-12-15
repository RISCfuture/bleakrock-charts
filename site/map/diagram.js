"use strict";

// Capture the URL before navigation changes the tab's location.
const surveyURL = new URL(document.currentScript.dataset.survey, document.baseURI);
let surveyRequest;

function loadSurvey() {
  if (!surveyRequest) {
    surveyRequest = fetch(surveyURL).then(async response => {
      if (!response.ok) throw new Error("No airport survey");
      const data = await response.json();
      if (data.build !== String(assets.gameBuild) || data.edition !== assets.edition)
        throw new Error("Incompatible airport survey");
      return data;
    }).catch(error => {
      surveyRequest = null;
      throw error;
    });
  }
  return surveyRequest;
}

function diagramMask({mask, size}) {
  return "polygon(" + mask.map(([x,y]) => x * 100 / size[0] + "% " + y * 100 / size[1] + "%").join(",") + ")";
}

function diagramPoint({mask, center, scale, size}, sample) {
  const [cx, cz, u, v] = center;
  const x = u + (sample.x - cx) * scale, y = v - (sample.z - cz) * scale;
  // The plane disappears as soon as its reference point leaves the real map.
  // Clip its wings too, so they cannot cover the scale, header or notes.
  let inside = false;
  for (let i = 0, j = mask.length - 1; i < mask.length; j = i++) {
    const [x1,y1] = mask[j], [x2,y2] = mask[i];
    if ((y1 > y) !== (y2 > y) && x < x1 + (x2 - x1) * (y - y1) / (y2 - y1)) inside = !inside;
  }
  return inside ? [100 * x / size[0], 100 * y / size[1]] : null;
}

let diagramAircraft, diagramLayer, diagramData, diagramPending, retrySurvey = 0;

function drawPlateAircraft(sample = diagramAircraft) {
  diagramAircraft = sample;
  const image = $("plate-image");
  const index = $("viewer-select").value;
  if (!sample || image.hidden || !$("plate-dialog").open) {
    if (diagramLayer) diagramLayer.hidden = true;
    return;
  }
  if (!diagramData) {
    if (!diagramPending && performance.now() >= retrySurvey) {
      diagramPending = loadSurvey().then(data => {
        diagramData = data;
        drawPlateAircraft();
      }).catch(() => {
        diagramPending = null;
        retrySurvey = performance.now() + 30000;
        announce("Plate position unavailable.");
      });
    }
    return;
  }
  const diagram = diagramData.diagrams[index] || diagramData.procedures[index];
  const position = diagram && diagramPoint(diagram, sample);
  if (!position) {
    if (diagramLayer) diagramLayer.hidden = true;
    return;
  }
  if (!diagramLayer) {
    image.parentElement.style.position = "relative";
    diagramLayer = document.createElement("div");
    diagramLayer.id = "plate-aircraft";
    diagramLayer.setAttribute("aria-hidden", "true");
    diagramLayer.style.cssText = "position:absolute;pointer-events:none";
    const plane = profileSvg("svg", {viewBox: "0 0 40 40"}, diagramLayer);
    plane.style.cssText = "position:absolute;width:28px;height:28px;filter:drop-shadow(0 1px 2px #0c285588)";
    profileSvg("path", {d: "M20 1Q23 2 23 8V13L39 18V22L23 21L22 32L28 34V37L20 36L12 37V34L18 32L17 21L1 22V18L17 13V8Q17 2 20 1Z",
      fill: "#0064d8", stroke: "white", "stroke-width": 2, "stroke-linejoin": "round"}, plane);
    image.after(diagramLayer);
    new ResizeObserver(() => drawPlateAircraft()).observe(image);
  }
  Object.assign(diagramLayer.style, {left: image.offsetLeft + "px", top: image.offsetTop + "px",
    width: image.offsetWidth + "px", height: image.offsetHeight + "px", clipPath: diagramMask(diagram)});
  Object.assign(diagramLayer.firstElementChild.style, {left: position[0] + "%", top: position[1] + "%",
    transform: "translate(-50%,-50%) rotate(" + sample.heading + "deg)"});
  diagramLayer.hidden = false;
}
