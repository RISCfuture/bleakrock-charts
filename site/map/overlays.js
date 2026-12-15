"use strict";

const CATEGORY_COLORS = {LIFR:"#782092", IFR:"#bb2026", MVFR:"#155cb0", VFR:"#177344"};
const BADGE_NAMES = {
  wind:"Surface winds · kt", ceiling:"Ceiling · ft AGL", density:"Density altitude · ft",
  temp:"Field temperature · °C", category:"Flight category"
};

function weatherLabel(wx) {
  return (wx.hours ? "+" + wx.hours + " h · " : wx.live ? (wx.mixed ? "Live + save " : "Live ") : "Saved ") + wx.time;
}

// Point the shaft into the wind, anchored at the station end.
// Speed rounds to the nearest 5 kt, using pennants for 50 and halves for 5.
function windBarb(east, north) {
  const svg = profileSvg("svg", {viewBox:"0 0 34 34", width:34, height:34, class:"wind-symbol"});
  const speed = Math.hypot(east,north), angle = Math.atan2(-east,-north)*180/Math.PI;
  profileSvg("title", {}, svg, speed < .5 ? "Calm" : NavData.pad3((angle+360)%360) + "° · " + Math.round(speed) + " kt");
  const g = profileSvg("g", {transform:"rotate(" + angle + " 17 17)", stroke:"#133651",
    fill:"#fff", "stroke-width":1.7, "stroke-linecap":"round"},svg);
  if (speed < .5) {
    profileSvg("circle", {cx:17,cy:17,r:4},g);
    return svg;
  }
  profileSvg("path", {d:"M17 28V6"},g);
  let units = Math.round(speed/5), y = units === 1 ? 10 : 6;
  while (units >= 10 && y < 24) {
    profileSvg("path", {d:"M17 "+y+"l8 -3 -8 8Z",fill:"#133651"},g);
    y += 7;
    units -= 10;
  }
  while (units > 0 && y < 28) {
    profileSvg("path", {d:"M17 "+y+(units >= 2 ? "l8 -3" : "l4 -1.5")},g);
    units -= 2;
    y += 3.7;
  }
  profileSvg("circle", {cx:17,cy:28,r:2},g);
  return svg;
}

function weatherBadge(mode, source, point) {
  if (!source || !BADGE_NAMES[mode]) return;
  const wx = source.airport(point), elevation = point.facility.elevation_ft;
  const badge = (text, color = "#214363", title = String(text)) => ({text,color,title});
  if (mode === "category" || mode === "ceiling") {
    const info = flightCategory(wx,elevation);
    if (!info) return;
    if (mode === "category") return info.category && badge(info.category,CATEGORY_COLORS[info.category]);
    return badge(info.ft === Infinity ? "None" : String(Math.round(info.ft)), "#304b66", wx.sky + " · " +
      (info.ft === Infinity ? "No ceiling" : Math.round(info.ft) + " ft AGL"));
  }
  if (mode === "wind" && !source.noWind) {
    const dir = wx.from*Math.PI/180;
    const text = element("span", undefined, "surface-wind");
    text.append(windBarb(-wx.speed*Math.sin(dir),-wx.speed*Math.cos(dir)), String(Math.round(wx.speed)));
    return badge(text, "#214363", wx.calm ? "Calm" : NavData.pad3(wx.from)+"° · "+Math.round(wx.speed)+" kt");
  }
  const c = source.at(point,elevation).baseC - elevation*.003;
  if (mode === "density") return badge(intFormat.format(Math.round(densityAltitude(elevation,c))));
  if (mode === "temp") return badge(Math.round(c)+"°", c <= 0 ? "#245998" : "#8e4428");
}

function drawWind(layers) {
  const size = map.getSize(), level = layers.altitude;
  // A world-anchored screen grid avoids swimming while the map pans.
  const origin = map.latLngToContainerPoint(mapPoint({x:0,z:0}));
  const step = 78;
  const start = value => (value % step + step) % step;
  for (let i = start(origin.x); i < size.x; i += step) {
    for (let j = start(origin.y); j < size.y; j += step) {
      const at = map.containerPointToLatLng([i,j]);
      const {x,y} = map.project(at, assets.maxZoom);
      const p = nav.world(x/assets.width,y/assets.height);
      if (!layers.weather.regionAt(p) || groundAt(profilePanel.terrain,p) > level) continue;
      const {east,north} = layers.weather.at(p,level);
      const icon = L.divIcon({html:windBarb(east,north), iconSize:[34,34], className:"wind-field"});
      L.marker(at,{icon,interactive:false,keyboard:false,pane:"chartShading"}).addTo(layers.overlay);
    }
  }
  layers.key("Wind · " + intFormat.format(level) + " ft MSL");
}

function drawLightning(layers) {
  const wx = layers.weather;
  if ($("wx-strikes").checked) {
    for (const strike of wx.strikes) {
      const bolt = L.divIcon({html:icon("zap"),className:"lightning-strike",iconSize:[22,22]});
      L.marker(mapPoint(strike), {icon:bolt,interactive:false,keyboard:false,opacity:1-.7*strike.ageSeconds/120}).addTo(layers.overlay);
    }
    layers.key("Local strikes · Last 2 min", [], "zap");
  }
}
