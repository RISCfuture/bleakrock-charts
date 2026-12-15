# Bleakrock pilot chart pack

For *Deadstick – Bush Pilot Simulator Demo*, Steam build **27120041**. Use the sectional to find a pass or recognize an airfield, the low enroute sheet to plan a radio route, and the terminal book to brief a departure or approach. These independent, simulation-only charts use FAA sectional and enroute conventions and Jeppesen-style terminal plates. Each sheet and plate prints its revision, effective date and game build, `REV 1.6.1  EFF 15 DEC 26  BUILD 27120041`. The effective date is the UTC date of publication.

© 2026 [Tim Morgan](https://tim.codes/) · [Chart updates and interactive atlas](https://riscfuture.github.io/bleakrock-charts/)

| Open | What to look for |
|---|---|
| [VFR sectional](Bleakrock-VFR-Sectional.pdf) | Terrain, water, landmarks, VFR reporting points, airfields, radio aids and Class E floors. The left margin indexes airfields and named geographic features by grid square. |
| [IFR low enroute chart](Bleakrock-IFR-Enroute.pdf) | Airways, station frequencies, radials and bearings, distances, minimum altitudes and crossing restrictions. Green airport symbols identify the four fields with published approaches. Brown identifies the other depicted fields. |
| [Terminal plate book](Bleakrock-Terminal-Charts.pdf) | Open the PDF bookmarks or select an airport on page 1. Each airport section starts with its diagram and runway information, followed by any graphic departure and the approaches. |

**North and units.** Use the simulator compass. All charted courses use grid north, with X east and Z north. Distances are nautical miles (NM), altitude and elevation are feet above the game’s sea level (MSL), airspace floors marked AGL are above local ground, and plate visibility is in statute miles (SM). Print the two enroute sheets at actual size for 1:250,000, or use their graphic scales at any zoom.

**Airport remarks.** Select a runway airport on the [interactive map](https://riscfuture.github.io/bleakrock-charts/) to read its remarks. Airports with nothing to report show none. The remarks combine in-game descriptions with surveyed facilities, windsocks and hazards. Wildlife reports come from the game text. Their occurrence in the simulation is unconfirmed. “Thld” means runway threshold.

## Reading the enroute sheets

**Sectional.** Small open black circles mark all 15 settlements and the village of Penance. Three Corners lies 3 NM north of Morton on the way to Boyce. Four ticks around an airport symbol indicate stock fuel service. The airport data line gives elevation, lighting, longest runway in hundreds of feet, and UNICOM. The `L` marks runway lighting that operates at night and in fog. Blue maximum elevation figures include terrain and surveyed obstructions in each measured grid square. In surveyed areas the contours are 500 ft apart vertically, with heavier lines every 2,500 ft. A dashed magenta boundary encloses Class E to the surface. At a feathered boundary the shading extends toward the lower floor.

The light-blue strips carry the six Victor airways. Read the V-number along the strip. Beside a VOR compass rose, the arrow and degree value give the outbound radial. A boxed number gives the station-to-station distance in NM on a direct leg. At TAVRI, NORVA and KELVO the small arrows point back to the two VORs that define the bend. Use the IFR sheet for airway altitudes and crossing restrictions.

**Low enroute.** Black V airways use VOR/DME. The number beside a VOR course is a radial **from** the station. Brown A, B, G and R airways use NDBs. Their arrowed bearings point **toward** the beacon. Tune VORs in MHz and NDBs in kHz. All five island VORs provide cockpit DME, which measures slant range.

Victor terrain checks use 2 NM primary and 3 NM total half-widths, widened with the tracking distance. Turns use full-size protection. Read the minimum enroute altitude (MEA) above each route badge. An asterisk identifies a lower minimum obstruction clearance altitude (MOCA) when applicable. Boxed mileages span successive stations, and plain mileages break the route at fixes. An X flag calls for a crossing or turning altitude check. When changing airways, look up the incoming and outgoing legs in the directional table. `N/E` means that transfer is unavailable. For example, V17 from Beggs toward Sparks has an 11,300 ft MEA to KELVO, a 16,100 ft minimum turning altitude at KELVO, and a 16,000 ft MEA onward to Sparks. In the reverse direction the KELVO turn requires 13,600 ft. [Airway register and directional restrictions](References/Bleakrock-airway-register.md)

## VFR reporting points

A **magenta flag** marks a visual checkpoint. Look at the foot of the staff for the landmark. The underlined name is what you would say over the radio. The five-letter code below it is what you enter in the planner. At an airport checkpoint, only the airport name is underlined. Crowe keeps its airport code, `APT:CW`.

For example, flying north from Morton toward Boyce, look for the village of [Three Corners](https://riscfuture.github.io/bleakrock-charts/vp/vptcr/) 3 NM ahead. From there, Boyce is another 5.1 NM on a grid course of 020°. The same flag serves traffic at both fields.

**Bearings below are from the airport to the point**, clockwise from grid north. Distances are in NM. A point can serve several airports. Each assignment lies within 10 NM. The table covers all 12 fields with assignments.

| Airport | Reporting points in clockwise order |
|---|---|
| Ball (BL) | 176° · 3.4 NM · Skylark Hill `VPSKH`<br>234° · 7.4 NM · Godswood Light `VPGDL` |
| Beggs (BS) | 029° · 6.8 NM · Crowe `APT:CW`<br>079° · 5.4 NM · Spelter Skerries `VPSPS`<br>355° · 4.3 NM · Beggs Light `VPBGL` |
| Boyce (BC) | 008° · 4.2 NM · Godswood Village `VPGDV`<br>200° · 5.1 NM · Three Corners `VPTCR`<br>301° · 4.8 NM · Littleneck Fishery `VPLNF` |
| Crowe (CW) | 245° · 4.1 NM · Beggs Light `VPBGL` |
| Eastell (ESL) | 019° · 2.5 NM · Guttermouth Fork `VPGMF`<br>338° · 5.3 NM · Whiles Manor `VPWHM` |
| Jones (JS) | 062° · 5.0 NM · Westerly Farm `VPWSF`<br>347° · 2.5 NM · Jones Light `VPJLT` |
| Lawless (LLS) | 007° · 7.5 NM · Skylark Hill `VPSKH`<br>085° · 4.2 NM · Greyhound Light `VPGHL`<br>312° · 7.1 NM · Godswood Village `VPGDV` |
| Morton (MTN) | 000° · 3.0 NM · Three Corners `VPTCR`<br>105° · 4.2 NM · Westerly Farm `VPWSF` |
| Oakden (OKN) | 160° · 6.9 NM · Westwater Supplies `VPWWS`<br>205° · 3.2 NM · Flint Lookout `VPFLK`<br>293° · 2.9 NM · Vigil `VPVGL` |
| Rickman (RKM) | 122° · 6.9 NM · Sharktooth Light `VPSTL` |
| Sparks (SPK) | 326° · 3.7 NM · Sparks Bend `VPSBD` |
| Tinman (TM) | 119° · 4.7 NM · Beggs Light `VPBGL`<br>351° · 3.2 NM · Shoulder Ranch `VPSHR` |

**Planning a flight.** In the [atlas](https://riscfuture.github.io/bleakrock-charts/), select a flag, label or airport to see the associated points and fields. Use **Find** to search by name or code. Choose **Add to route** or enter `APT:MTN VPTCR APT:BC VPLNF` in **FPL**. [Open this 12.9 NM example](https://riscfuture.github.io/bleakrock-charts/vfr/?route=APT:MTN+VPTCR+APT:BC+VPLNF&fpl=navlog) to see the leg courses and distances. The flags appear on the sectional. The route and navlog work on either layer.

**Using the landmarks.** You can report abeam a feature. For Skylark Hill, use the lower ground west of the 2,823 ft summit. At Sharktooth Light, identify the light from the seaward side. Sharktooth Light and Sparks Bend rely on the water outlines in the coarse game map. Check terrain and visibility yourself. A direct line in the planner joins the coordinates and gives no assurance of terrain clearance. The OROCA in the navlog covers whole grid cells and can be much higher than the terrain along your line.

The chart team selected permanent landmarks, assigned the VP codes and named the lights, lookout, hill and river bend. The other names come from the game. We considered paved fields and those with at least 800 m of runway. Quick had no clear candidate within the available terrain coverage. Shorter unpaved strips remain available as airports in the planner.

## Using the terminal book

The entire island shares one numbering area. The airport sections are alphabetical in the PDF. The table lists them by plate series.

| Airport | First PDF page | Airport diagram / info | Graphic obstacle departure | Approaches |
|---|---:|---|---|---|
| Oakden (OKN) | 11 | 10-9, 10-9A | 10-3 | 13-1 VOR/DME-A, 16-1 NDB-B |
| Morton (MTN) | 7 | 20-9, 20-9A | — | 23-1 VOR/DME-A, 26-1 NDB-B |
| Beggs (BS) | 2 | 30-9 | 30-3 | 33-1 VOR/DME-A |
| Jones (JS) | 5 | 40-9 | — | 43-1 VOR/DME-A |

**Before departure**, find your runway on the diagram, then read its takeoff minima, departure routing and climb gradient. Textual obstacle departure procedures (ODPs) and visual-climb instructions are on the airport sheets. Oakden’s departure notes continue on 10-9A and Morton’s on 20-9A. A visual climb over the airport requires the printed ceiling, visibility and radius until the stated altitude. Check which runway ends have an assessed instrument departure. [Runway-by-runway terminal register](References/Bleakrock-terminal-register.md)

**Before the approach**, get current local QNH from the airport weather report in the game and set the altimeter. All six approaches have **daytime Category A circling minima**. Read the minimum descent altitude (MDA) and visibility from the circle-to-land row. The parenthesized height is above the airport. Brief the missed approach and tune or preset the receiver it requires. Morton NDB-B uses Morton 421 kHz on the procedure turn and on the 150° inbound course to station passage. For the missed approach, use Morton VOR/DME 114.5 MHz to reach the hold on R-150 at 14 DME. Use the segment and holding altitudes to fly the published procedure. The V11 feeder entry on Beggs VOR/DME-A is 8,100 ft at BS. The Jones and Morton VOR/DME-A feeder entries are 7,600 ft at MTN.

**Emergency sector altitudes.** On all approaches and graphical departures the MSA applies within **12.5 NM** of the station printed on the plate. This local radius is a Deadstick convention. Beyond 12.5 NM, use the **25 NM** column below for emergency terrain clearance within that distance. Both radii use 1,000 ft of vertical clearance. The Beggs and Morton VOR/DME-A initial fixes and missed holds extend outside the local circle. Jones uses MTN. Bearings run clockwise **from** the station, referenced to game-grid north.

| Station | Sector | Within 12.5 NM (ft MSL) | Within 25 NM (ft MSL) |
|---|---|---:|---:|
| BS | 110°–230° | 2,500 | 2,500 |
| BS | 230°–320° | 7,100 | 7,600 |
| BS | 320°–110° | 11,000 | 18,600 |
| MTN | 040°–130° | 7,100 | 18,600 |
| MTN | 130°–310° | 3,400 | 5,700 |
| MTN | 310°–040° | 5,000 | 10,000 |
| OKN | 040°–140° | 21,800 | 21,800 |
| OKN | 140°–040° | 9,000 | 18,600 |

## Sources and survey

| Source | What it contributes |
|---|---|
| **Installed game assets** | Airport and beacon identifiers, tuning frequencies, runway objects, stock services and lights, terrain tiles, world-map imagery, waterways and a Class A volume from 18,000 to 60,000 ft MSL. Geographic names such as Skylark Plains and Caraway River come from localized search areas and airport descriptions. A search-area name can identify a landform without pinpointing its summit. |
| **Measured from the scenery** | The survey examined 37 runways at 33 fields (74 ends), using runway surfaces, threshold geometry and visual-aid placements. It measured the footprints and tops of scenery objects such as towers, tanks and hangars. Generated vegetation, moving objects and player upgrades have incomplete coverage. Fuel and facility symbols describe a fresh game. |
| **Terrain coverage** | Of 64 world tiles, 36 have detailed terrain with a vertex every 4 m. These supplied measured spot heights, contours and cell maxima. Elsewhere the sectional uses the game’s map imagery. Procedure assessment uses coarser maximum-height data with allowances for uncertainty. Diagonal hatching on a terminal plan marks coarse coverage. The sectional’s 22,706 ft high point is the highest vertex measured in the detailed tiles. |
| **Designed for this pack** | The Class E areas, named airways and intersections, route and procedure altitudes, approaches, holds, missed approaches, departures, minima and plate numbers. Surface Class E surrounds Beggs, Eastell, Morton, Oakden and Sparks. The routes and procedures were screened against game terrain and modeled radio reception using FAA procedure-design criteria as a reference. They have no flight inspection or operational approval. |

## Chart-reading references

- **Sectional and low enroute symbols.** Start with the VFR and IFR Enroute chapters. The Alaska sheets illustrate the conventions used here. [FAA Aeronautical Chart Users’ Guide](https://www.faa.gov/air_traffic/flight_info/aeronav/digital_products/aero_guide/) · [FAA sectional catalog](https://www.faa.gov/air_traffic/flight_info/aeronav/digital_products/vfr/) · [FAA enroute catalog](https://www.faa.gov/air_traffic/flight_info/aeronav/digital_products/ifr/)
- **Terminal plate layout.** In the linked edition, PDF pages 65–70 explain departures, 71–75 airport diagrams, and 76–84 approaches. Worked chart examples begin on page 117. [Introduction to Jeppesen Navigation Charts](https://recursosdeaviacion.com/wp-content/uploads/2020/05/introduction-to-jeppesen-navigation-charts.pdf#page=65)
- **Flying the procedures.** Chapters 1, 2 and 4 cover departures, enroute operations and approaches, respectively. [FAA Instrument Procedures Handbook](https://www.faa.gov/regulations_policies/handbooks_manuals/aviation/instrument_procedures_handbook)
