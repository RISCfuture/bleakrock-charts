# Reading the Deadstick sectional

The sectional depicts the 33 runway-equipped sites registered in World2. The examples below use the installed demo’s stock configuration, Steam build 27120041. Purchased upgrades can change what a player finds on arrival.

## Airports

| Example | Symbol | Stock game evidence |
| --- | --- | --- |
| Morton (MTN) | Solid magenta disc with an oriented runway cutout and four fuel ticks | Paved runway, unlocked fuel pump, automatic runway-edge lights |
| Boyce (BC) | Open magenta circle with four fuel ticks | Gravel runway and unlocked fuel pump |
| Jones (JS) | Open magenta circle | Soft-surface runway and no unlocked fuel pump |
| Oakden (OKN) | Solid magenta disc with a scaled runway pattern | Three paved runways, automatic edge lighting, fuel available through an upgrade |

The renderer uses runway headings and displaced center positions to preserve parallel and intersecting strips. The filled airport symbol starts at 1,500 feet of hard surface. A hard runway of 8,070 feet or longer receives an outlined runway drawing. Shorter hard patterns may also be charted to scale on FAA sheets, according to local legibility. All qualifying hard fields in this game fit the compact symbol. The open symbol covers the other runways. [FAA Chart Users’ Guide, VFR terms and symbols](https://www.faa.gov/air_traffic/flight_info/aeronav/Digital_Products/aero_guide/)

Airport names and identifiers use medium-weight upright lettering. Elevations and UNICOM use wider italic numerals. The PDF approximates the sectional’s Helvetica 65 and Copperplate 31 A-B Italic with Helvetica-family outlines. The station frequency uses condensed bold numerals. [IAC 2, Appendices 5 and 6](https://www.faa.gov/air_traffic/flight_info/aeronav/iac/media/IAC2/IAC-2-21OCT2026-complete.pdf#page=146)

The airport label gives the game name and identifier, followed by field elevation in feet above the game ocean, lighting, longest runway in hundreds of feet and the planner’s UNICOM frequency. The rounding breakpoint is 70 feet into each hundred. A dash occupies the lighting column at unlit sites. World2 supplies a common 122.8 MHz UNICOM display and no operating tower assignment or CTAF designation. The game supplies two- or three-letter identifiers, including BS at Beggs. They are meaningful inside Deadstick.

Fuel ticks follow the installed fuel pump and the default unlocked state used by the game’s airport fuel check. Only Morton and Boyce meet this condition in the stock scene. All five major fields, Ball and Tinman have functioning runway-edge light components. The game automatically lights them from roughly 17:46 to 05:45 on the game clock, and in fog. The chart uses *L for that schedule. The stars beside certain real airport icons refer to rotating beacons, a separate installation. [IAC 2, §§3.9.2.3–3.9.2.5 and Appendix 5](https://www.faa.gov/air_traffic/flight_info/aeronav/iac/media/IAC2/IAC-2-21OCT2026-complete.pdf#page=89)

## Radio aids

On the issued Anchorage sectional, Gulkana’s station type interrupts the top of the blue identification box. The underlying relief color and linework remain visible inside the box. The airport data and station identification occupy separate labels. Hoonah on the Juneau sheet gives another example of the different magenta and blue inks used for neighboring LF and VHF stations. [Anchorage sectional, October 2026](https://aeronav.faa.gov/visual/10-29-2026/PDFs/Anchorage.pdf) · [Juneau sectional, October 2026](https://aeronav.faa.gov/visual/10-29-2026/PDFs/Juneau.pdf)

In Deadstick, five airports have a VOR and NDB with the same name, identifier and position. Each receives one transparent blue box. The NDB frequency is magenta, the VOR frequency is blue, and the identifier and stacked Morse letters appear once. The upper-border title identifies the VOR/DME. A small locating cutout in the hard-field symbol and a graduated blue rose plot its position. The NDB stipple breaks around the airport symbol. Fields with an NDB alone receive a magenta box. Underlining denotes a frequency carrying identification without voice. The chart uses the game’s north axis for the roses. [IAC 2, §§3.9.3.2–3.9.3.8 and Appendix 6](https://www.faa.gov/air_traffic/flight_info/aeronav/iac/media/IAC2/IAC-2-21OCT2026-complete.pdf#page=147)

All five VORs provide slant-range DME to the simulator receiver. Their sectional plates read VOR/DME. The source component enum reads VOR at every site. Their MHz display comes directly from Deadstick’s planner digit convention. For example, raw 114050 is 114.50 MHz in the game planner. Every chart, plate and the atlas print it the FAA and Jeppesen way, without the trailing zero: 114.5. An NDB’s integer frequency is in kHz. The game’s ADF checks slant range against the NDB’s own range setting. Its VOR receiver uses a height-dependent radio horizon.

## Printed edges, north spokes and leaders

On the issued Anchorage sheet at Gulkana, the north spoke ends at the airport and beacon artwork. Gray road and blue water strokes break around the magenta disc and individual fuel ticks. At nearby Copper Center 2, detail reappears in the center of the open airport circle. The generator reproduces this with a 0.48-point clearance around the airport ink, sampling the local terrain tint beneath it. Both edges of an open ring receive clearance. Fuel ticks have their own outline. The 0.48-point width is a visual match at the printed size. [Anchorage sectional, Gulkana and Copper Center 2](https://aeronav.faa.gov/visual/10-29-2026/PDFs/Anchorage.pdf)

The zero spoke stops at the airport silhouette and carries a filled, outward-pointing wedge at the inner rim. Appendix 6 also shows tapered heads at the numbered divisions. Game-grid north supplies the orientation. Ordinary names and spot heights stay beside their features. An ambiguous displaced airport or station label can receive a fine dotted leader that stops outside the symbol. Station plate interiors remain transparent. [IAC 2 §3.9.1](https://www.faa.gov/air_traffic/flight_info/aeronav/iac/media/IAC2/IAC-2-21OCT2026-complete.pdf#page=85) · [IAC 2 Appendix 6, compass rose detail](https://www.faa.gov/air_traffic/flight_info/aeronav/iac/media/IAC2/IAC-2-21OCT2026-complete.pdf#page=147)

## Victor airways

The sectional draws the published V11, V12, V13, V15, V16 and V17 centerlines. The 0.060-inch blue strip overprints terrain. A 7 pt condensed bold designator sits on the strip, and a 9 pt oblique outbound radial with an arrow sits just outside each terminal compass rose. Direct station legs carry whole nautical miles in a 0.010-inch outline. The Gulkana detail on the Anchorage sectional provides a printed reference for these colors, sizes and alignments. [FAA Chart Users’ Guide, VFR symbology p. 28](https://aeronav.faa.gov/user_guide/cug-complete_20260709.pdf#page=28) · [IAC 2 §3.9.4.7](https://www.faa.gov/air_traffic/flight_info/aeronav/iac/media/IAC2/IAC-2-21OCT2026-complete.pdf#page=102) · [IAC 2 Appendix 7, A-29](https://www.faa.gov/air_traffic/flight_info/aeronav/iac/media/IAC2/IAC-2-21OCT2026-complete.pdf#page=153) · [Anchorage sectional](https://aeronav.faa.gov/visual/10-29-2026/PDFs/Anchorage.pdf)

At the three course changes, two fine arrows point toward the defining VORs and the fix name appears in 6 pt bold oblique. V16 runs straight past LUMIR, which the IFR sheet identifies for its change of MEA. The broad Class E feathering on the sectional continues to show the airspace floor. It follows the airway area, so the outside of each airway bend is a mitred corner and each airway end is rounded. The centerline strips themselves are unchanged.

## Source fields

The extractor joins the world’s airport references, airfield transforms, runway objects, English localization, airport design data and navaid components. It checks active runway-edge fixtures through the transform hierarchy. Building lights, taxiway lights and approach-slope lights alone do not qualify a field for a runway-light entry. The 118 named isolated settlements, farms, mines and similar destinations receive cultural classification. Eight scenario destinations receive mission classification. Their records remain available in the cache.
