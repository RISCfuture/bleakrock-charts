# Bleakrock departure design

These departure studies use Deadstick's installed runway, radio and terrain data. A runway can support an instrument climb, a climb requiring visual conditions, or neither. The terminal booklet selects from the complete runway screen. The simulator has no procedure-approval authority or flight inspection.

## Runway screening

The study evaluates all 74 takeoff directions at 33 airports. In each direction, a native elevation sample penetrated the unrestricted mountainous diverse departure surface. The witness test uses the higher of two upper bounds from the DER and the departure reference point. It records a location, altitude and lower bound on penetration. A single positive result rules out unrestricted course selection. [FAA Order 8260.3G, §13-2](https://www.faa.gov/documentLibrary/media/Order/Order_8260.3G.pdf#page=285)

The two-mile initial area starts 500 feet either side of the departure end and splays 15 degrees. The inner surface starts at the runway's width and elevation. The outer portions allow the section 2 height adjustment. The calculation uses native closed-cell maxima at a 16 m evaluation spacing, conservative cell intersection, and stock structures where available. The physical pavement end supplies the elevation when measured. An obstacle beyond the pavement can control from the first few feet. Low, close-in penetrations have a separate takeoff note. The gradient calculation covers the remaining obstacles. [FAA Order 8260.3G, §§3-5 and 13-1](https://www.faa.gov/documentLibrary/media/Order/Order_8260.3G.pdf#page=149)

In the outer island, terrain-renderer cell maxima cover 512 m squares. The calculation adds the 30 m vertical allowance established by comparison with native terrain. A regional upper bound clearing the surface can support an assessment. Where it penetrates the initial area, its location inside the cell is unknown, so the instrument design remains unresolved. The initial-area check takes coarse cells from the terrain survey's own coverage mask, so an interior cell filled from a regional maximum is treated the same way as an outer-island cell. Verified ocean cells beyond the detailed extent are exact sea level and are not coarse. The same upper bounds can still support a visual-climb floor or a higher segment.

## Facility routes and holds

The search tries straight departures first, then a runway-course climb to 400 feet above DER and a turn direct to a conventional station. The ground track uses game-grid courses. The turning design limits the aircraft to 120 KIAS and encloses early and late capture paths. The conventional corridor widens with distance from the VOR or NDB. Its secondary areas receive full primary clearance. Each crossing specifies an existing airway, direction and altitude. The handoff uses that airway's overhead turn templates and credits an early station crossing. [FAA Order 8260.3G, §13-3](https://www.faa.gov/documentLibrary/media/Order/Order_8260.3G.pdf#page=295)

Where a direct route failed, the study tested available runway-aligned VOR radials with DME turn fixes and incoming facility courses with a climbing hold. A hold candidate required an identifiable radio station, complete entry and holding-area coverage, a reachable entry altitude with 1,380 feet of modeled clearance, continuous reception, and a pattern rated for the intended climb altitude. A hold cannot resolve an obstacle before the aircraft reaches protected holding altitude. None of the additional holds or radial/DME turns yielded a qualifying instrument departure in this build. [FAA Order 8260.3G, Chapter 16](https://www.faa.gov/documentLibrary/media/Order/Order_8260.3G.pdf)

| Instrument runway | Route and crossing | Minimum climb |
|---|---|---|
| Beggs 21 | MTN at 10,000 ft, V11 toward OKN | 390 ft/NM |
| Oakden 15 | BL at 10,500 ft, A7 toward BC | 455 ft/NM |
| Oakden 19 | MTN at 8,200 ft, V11 toward BS | 200 ft/NM |
| Oakden 26 | MTN at 8,200 ft, V11 toward BS | 200 ft/NM, with low close-in terrain notes |

The screen caps instrument gradients at 500 ft/NM and provides a visual alternative for each nonstandard instrument gradient. It retains the gradient up to the published crossing altitude. Real VCOA-only treatment of obstacles requiring more than 500 ft/NM can require FAA Flight Standards approval. Bleakrock visual-only entries document a simulator design assumption. [FAA Order 8260.3G, §13-2-2](https://www.faa.gov/documentLibrary/media/Order/Order_8260.3G.pdf#page=290)

## Visual climbs

A routed visual climb requires the published weather throughout the climb. The pilot must keep the airport in sight, remain within the stated radius, avoid nearby terrain and obstacles visually, and cross the named radio facility at the specified altitude. The 120-KIAS area includes the entire initial area of each runway. Where visibility would impose a smaller operating radius, the published radius is reduced. A 1,000-foot buffer above the controlling visual-area or rising-route envelope sets the floor. The subsequent course, receiving station, crossing altitude and onward airway are specified. A takeoff with a visual-climb-only result has no screened instrument path from the runway. [FAA AIM 5-2, Departure Procedures](https://www.faa.gov/air_traffic/publications/aim_html/chap5_section_2.html) · [FAA Order 8260.3G, §13-4](https://www.faa.gov/documentLibrary/media/Order/Order_8260.3G.pdf#page=333)

Eastell 15 has a measured terrain cell at the edge of the DER starting surface. Eastell 33 has 1,144-foot ground roughly 1,427 feet past the DER and 466 feet left of centerline. Sparks' four runway ends remain unresolved for an instrument climb because the 512 m cell bounds penetrate the low initial surfaces. Both airports support routed visual climbs. Morton 18 initially needs 280 ft/NM, but the runway-aligned southbound radial encounters a 2,301-foot terrain cell after 2.23 NM, requiring about 546 ft/NM. Boyce and Ball exceed the cap in their initial areas. Tinman 34 needs 488 ft/NM initially and lacks a continuing route within the cap.

Across all 33 surveyed airports, 29 support a routed visual climb in this build. Patel and Yarwood lack an assessed low-altitude exit. The visual areas at Bampoe and Cheetham reach the chart ceiling. Near-runway ordinary trees, save-dependent construction, aircraft climb capability and weather observations remain outside the stock-object survey. Real-world TERPS flight inspection, obstacle survey and approval have no simulator equivalent.
