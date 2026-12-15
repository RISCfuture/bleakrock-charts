// Synthetic weather, grid and terrain. Run with node --test tests/weather.test.cjs.
const {test} = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const vm = require("node:vm");
const path = require("node:path");

const source = ["navdata", "profile", "weather", "environment", "atmosphere", "vertical", "overlays"]
  .map(file => fs.readFileSync(path.join(__dirname, "../site/map", file + ".js"), "utf8")).join("\n");
const context = {atob};
const SavedWeather = vm.runInNewContext(source + "\nSavedWeather;", context);
const {readGrid, gridPixel, liveWeather, forecastWeather, flightCategory, turbulenceStrength,
  atmospherePixels, rainColor, drawAtmosphere, drawVerticalWeather} = context;
const grid = {
  width:2, height:2, baseM:800, topM:1500, threshold:.1,
  // SW + SE, then NW + NE. Clouds in the NW, rain in the NE.
  cloud:Buffer.from([0,0,70,0]).toString("base64"), rain:Buffer.from([51,0,34,231]).toString("base64")
};
const box = {west:-500, east:500, south:-500, north:500};
const point = {x:-49870,z:-50297};
const turbulence = {windSpeedRollOff:6,heightRollOff:40,blendWindMaxHeight:10,maxGustPeakFrac:.35,fixedStep:.01};
const terrain = {meta:{width:2,height:1,step:128000,west:-128000,south:0},cells:[100,0x8001]};
const curve = value => [0,1].map(time => ({time,value,inTangent:0,outTangent:0}));

function snapshot() {
  return {
    v:1, elapsed:50.75, grid, turbulence,
    regions:SavedWeather.centers.map(([name,x,z]) => ({
      name,x,z,y:0,kt:15,baseC:12,dewC:10,humidity:80,temperature:curve(12),dew:curve(10),rh:curve(80),
      cloud:{AerosolDensity:0,RainIntensity:0,LightningEnabled:false},
      nextTemperature:curve(-2),nextDew:curve(-6),nextRh:curve(70),nextKt:21,
      nextCloud:{AerosolDensity:.55,RainIntensity:.4,LightningEnabled:false}
    })),
    strikes:[{...point,ageSeconds:40},{...point,ageSeconds:121}],
    airports:[{name:"Morton",east:3,north:4,sky:"BKN",baseM:800,nextSky:"SCT"}]
  };
}

test("live input uses station wind, rejects incomplete regions and falls back for individual missing fields", () => {
  const raw = snapshot();
  const save = liveWeather(raw,point);
  const wx = liveWeather({...raw,grid:null,regions:raw.regions.map(r=>({...r,dewC:null,kt:17}))},point,save);
  assert.equal(wx.at(point,1000).north,17);
  assert.equal(wx.regionAt(point).dewC,10);
  assert.equal(wx.mixed,true);
  const obs = wx.airport({...point,facility:{name:"Morton",elevation_ft:400,runways:[]}});
  assert.equal(obs.speed,5);
  assert.equal(obs.sky,"BKN");
  assert.equal(wx.grid,null);
  assert.equal(wx.strikes.length,1);
  assert.equal(liveWeather({...raw,regions:raw.regions.slice(1)},point),null);
  assert.equal(liveWeather({...raw,v:3},point),null);
  const scripted = liveWeather({...raw,isScripted:true,scripted:{east:-7,north:0}},point);
  assert.equal(scripted.at(point,4000).east,-7);
  assert.equal(forecastWeather(scripted,1),null);
  const generated = liveWeather({...raw,isScripted:true},point);
  assert.ok(generated.grid);
  assert.equal(forecastWeather(generated,1),null);
});

test("forecast crosses midnight without carrying forward observed clouds, lightning or station wind", () => {
  const source = liveWeather(snapshot(),point);
  assert.equal(forecastWeather(source,0),source);
  const today = forecastWeather(source,3);
  assert.equal(today.regionAt(point).baseC,12);
  assert.equal(today.stations.size,0);
  const next = forecastWeather(source,6);
  assert.equal(next.time,"00:00");
  assert.equal(next.grid,null);
  assert.equal(next.strikes.length,0);
  assert.equal(next.regionAt(point).precipitation,"Moderate snow");
  assert.equal(next.stations.get("Morton").sky,"SCT");
  assert.equal(next.stations.get("Morton").baseM,undefined);
  assert.equal(next.at(point,5000).north,21);
  assert.equal(source.stations.get("Morton").sky,"BKN");
  assert.equal(forecastWeather(source,25),null);
  source.outlook.get("Autumn").nextKt = null;
  assert.equal(forecastWeather(source,8).noWind,true);
});

test("flight categories require sky data and apply cloud bases in feet AGL", () => {
  const category = (sky,ft,sm) => flightCategory({sky,baseM:(ft+500)*.3048,visibility:sm*1609.344},500)?.category;
  assert.equal(category(undefined,900,10),undefined);
  assert.equal(category("BKN",490,10),"LIFR");
  assert.equal(category("OVC",800,10),"IFR");
  assert.equal(category("BKN",1800,10),"MVFR");
  assert.equal(category("SCT",300,10),"VFR");
  assert.equal(category("CLR",0,.8),"LIFR");
  assert.equal(category("CLR",0,3),"MVFR");
});

test("native south-first cloud and rain grids produce north-up rasters and respect strict thresholds", () => {
  const weather = liveWeather(snapshot(),point);
  assert.equal(readGrid({...grid,width:513}),null);
  assert.equal(readGrid({...grid,rain:"AA=="}),null);
  assert.equal(gridPixel(weather.grid,{x:128000,z:0}),null);
  assert.equal(gridPixel(weather.grid,{x:-100,z:100}).cloud,70/255);
  const pixels = (field,ft=4000) => atmospherePixels(weather,field,ft,null,box);
  const mask = image => [3,7,11,15].map(i => image.pixels[i] > 0);
  assert.deepEqual(mask(pixels("cloud")),[true,false,false,false]);
  assert.deepEqual(mask(pixels("ice")),[true,false,false,false]);
  assert.equal(pixels("ice",800/.3048).painted,false);
  assert.equal(pixels("ice",1600/.3048).painted,false);
  assert.deepEqual(mask(pixels("precip-grid")),[false,true,false,false]);
  assert.equal(rainColor(.2),"transparent");
  assert.notEqual(rainColor(.21),rainColor(.92));
  weather.grid.threshold = 70/255;
  assert.equal(pixels("ice").painted,false);
  assert.notDeepEqual(pixels("temp",1000).pixels,pixels("temp",5000).pixels);
  assert.deepEqual(pixels("spread",1000).pixels,pixels("spread",5000).pixels);
});

test("surface turbulence falls off with AGL and omits missing, estimated or buried samples", () => {
  const weather = liveWeather(snapshot(),point);
  const survey = {x:-100,z:100};
  assert.ok(turbulenceStrength(weather,survey,100,terrain) > 1);
  assert.equal(turbulenceStrength(weather,survey,0,terrain),null);
  assert.equal(turbulenceStrength(weather,survey,4000,terrain),0);
  assert.equal(turbulenceStrength(weather,{x:100,z:100},100,terrain),null);
  assert.equal(turbulenceStrength(weather,survey,100,null),null);
  const raster = atmospherePixels(weather,"turbulence",100,terrain,{west:-256,east:256,north:256,south:0});
  assert.equal(raster.pixels[3],255);
  assert.equal(raster.pixels[7],0);
});

test("simulated satellite follows game daylight, with cold-top enhancement at night", () => {
  const source = liveWeather(snapshot(),point);
  const tint = t => {
    source.elapsed = t;
    return [...atmospherePixels(source,"cloud",0,null,box).pixels.slice(0,4)];
  };
  assert.deepEqual(tint(.2395),tint(.5));
  assert.notDeepEqual(tint(.5),tint(.74));
  assert.deepEqual(tint(.74),tint(.1));
  source.grid.topM = 5150;
  const cold = tint(.8);
  assert.ok(cold[2] > cold[0]);
  assert.equal(tint(.5)[3],cold[3]);
});

test("model guidance uses the correct day, region and cloud deck without extrapolating a satellite image", () => {
  const raw = snapshot();
  for (const r of raw.regions) {
    r.cloud.sky = "SCT";
    Object.assign(r.nextCloud, {sky:"OVC", RainIntensity:.91, LightningEnabled:true});
  }
  const wx = liveWeather(raw,point);
  const today = forecastWeather(wx,1), tomorrow = forecastWeather(wx,9);
  assert.equal(context.iceRisk(today,point),2);
  assert.equal(context.iceRisk(tomorrow,point),4);
  assert.equal(context.thunderRisk(today.regionAt(point)),0);
  assert.equal(context.thunderRisk({lightningFrequency:0,thunderstorms:"Yes"}),0);
  assert.equal(context.thunderRisk({lightningFrequency:4}),1);
  assert.equal(context.thunderRisk({lightningFrequency:15}),2);
  assert.equal(context.thunderRisk({lightningFrequency:50}),3);
  assert.equal(context.thunderRisk(tomorrow.regionAt(point)),3);
  assert.equal(tomorrow.grid,null);
  assert.equal(atmospherePixels(tomorrow,"ice",4000,null,box).painted,true);
  assert.equal(atmospherePixels(tomorrow,"ice",6000,null,box).painted,false);
  assert.equal(atmospherePixels(tomorrow,"thunder",1000,null,box).painted,true);
  assert.equal(atmospherePixels(today,"thunder",1000,null,box).painted,false);
  assert.equal(context.iceRisk(tomorrow,{x:200000,z:100000}),null);
});

test("raster opacity changes reuse images, and simulated precipitation draws above the selected field", () => {
  let encoded = 0;
  const layers = {altitude:4000, weather:liveWeather(snapshot(),point),key(){},overlay:[]};
  Object.assign(context,{
    nav:{bounds:box}, $:()=>({checked:true}),mapPoint:p=>p,
    L:{latLngBounds:(a,b)=>[a,b],imageOverlay:(url,extent,opts)=>({addTo:map=>map.push({url,extent,...opts})})},
    element:()=>({getContext:()=>({createImageData:(w,h)=>({data:new Uint8ClampedArray(w*h*4)}),putImageData(){}}),
      toDataURL:()=>++encoded})
  });
  drawAtmosphere(layers,"ice",.5);
  drawAtmosphere(layers,"ice",.9);
  assert.equal(encoded,2);
  assert.deepEqual(layers.overlay.map(r=>r.url),[1,2,1,2]);
  assert.equal(layers.overlay[2].opacity,.9);
  assert.equal(layers.overlay[3].pane,"chartShading");
  layers.altitude=9000;
  drawAtmosphere(layers,"ice",.5);
  assert.equal(layers.overlay.length,5);
  assert.equal(layers.overlay.at(-1).url,2);
});

test("vertical profile separates sky, exposure, precipitation, freezing level, wind and turbulence", () => {
  const node = (tag,attrs,parent,text) => {
    const child = {tag,attrs,text,style:{},children:[],querySelector(){},
      append(c){this.children.push(c);},setAttribute(k,v){this.attrs[k]=v;}};
    parent?.append(child);
    return child;
  };
  const off = new Set();
  Object.assign(context,{profileSvg:node, $:id=>({checked:true,disabled:off.has(id)})});
  const weather = liveWeather(snapshot(),point);
  const args = {
    box:{x:40,y:30,width:600,height:150}, x:nm=>40+nm*75, y:ft=>180-ft/40, total:8,ceiling:6000,
    legs:[{from:{x:-7408,z:10},total:8,nm:8,dx:1,dz:0}],
    profile:{path:[{nm:0,ft:4000},{nm:8,ft:4000}]},terrain,weather
  };
  const render = overrides => {
    const svg = node("svg",{});
    drawVerticalWeather(svg,{...args,...overrides});
    assert.doesNotMatch(JSON.stringify(svg),/NaN|Infinity|undefined/);
    return Object.fromEntries((svg.children[1]?.children || []).map(n=>[n.attrs.class,n.children]));
  };
  const groups = render({});
  assert.equal(groups["profile-wind"].length,10);
  assert.equal(context.windBarb(15,0).children[0].text,"270° · 15 kt");
  assert.equal(context.windBarb(0,0).children[0].text,"Calm");
  assert.equal(groups["profile-ice"].length,2);
  assert.match(groups["profile-cloud"][0].attrs.d,/H340V114.38H339Z$/);
  assert.match(groups["profile-rain"][0].attrs.d,/^M340 30H341V40/);
  assert.match(groups["profile-freeze"][0].attrs.d,/^M40 80L/);
  assert.ok(groups["profile-turbulence"].every(n=>!n.attrs.d.includes("M400 ")));
  assert.deepEqual(Object.keys(render({weather:null})),[]);
  assert.equal(render({profile:null})["profile-wind"],undefined);
  off.add("wx-profile-cloud");
  assert.equal(render({})["profile-cloud"],undefined);
  assert.equal(render({terrain:null})["profile-turbulence"],undefined);
  assert.equal(render({weather:forecastWeather(weather,2)})["profile-rain"],undefined);
});
