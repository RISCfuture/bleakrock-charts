# Chart design inputs

The generator evaluates the authored inputs against the local game's facilities and terrain before publishing the chart set. Install an editable checkout with `python -m pip install -e .` to pick up changes on the next run.

## Airport remarks

[Airport remarks](../../src/bleakrock_charts/data/airport_remarks.json) maps a runway airport's game name to an ordered list of short entries. An airport with nothing to report has no entry. The map shows one entry per line on both chart layers. The airport diagram repeats the list in a box on the first sheet only. Beggs uses a caution heading for flight training.

Use the English `AIRPORT_DESCRIPTIONS` records and the ground survey for the same game build. Check landmarks and wind cones against the runway edges and numbered thresholds. Include only what a Chart Supplement would print: hazards and obstructions, wildlife, services, wind cone locations and flight training. Omit geography, history, traffic counts, airline or cargo routes, and layout the airport diagram already shows, such as hangar, apron and runway intersection locations. Omit game mechanics and player-specific labels. Keep wildlife reports qualified. The [FAA Alaska Chart Supplement](https://aeronav.faa.gov/Upload_313-d/supplements/CS_AK_20250807.pdf#page=171) illustrates the terse airport remarks style. Rebuild the terminal book and [map index](../site.md) together after edits.

## Airways

Each station route has a designator, title, radio family and ordered list of proposed alignments. The design tries each alignment in order and publishes the first one whose legs and through-turns meet the simulator criteria. A station name refers to the game's airport record, and the selected radio family determines which transmitter position to use. [Airway definitions](../../src/bleakrock_charts/data/airways.json) · [Enroute evaluation method](IFR-method.md)

An intersection route names two VORs, their outbound grid radials in matching order, and the five-letter fix at the intersection. Its optional altitude-change fix uses the second VOR's radial and the named cross-station radial. The evaluator checks reception, terrain and turns for the resulting alignment before publication. [VOR profile evaluation](../../src/bleakrock_charts/enroute/vor_profile.py)

## Terminal procedures

The terminal design file associates a published five-letter name with a station, radial in whole degrees, and DME in nautical miles. The generator matches those definitions to surveyed candidate fixes, preserving the name across leg labels, notes and the procedure register. Minimum safe altitude sectors use clockwise grid bearings from the facility. The generator calculates sector heights from the survey. [Terminal design inputs](../../src/bleakrock_charts/data/terminal.json) · [Terminal chart design](terminal-design.md)

The approach search tries pairs of final and intermediate segment lengths in the listed order. Radial sweeps have their own length pairs. An airport entry can extend the set of missed approach point (MAP) advances for aligned approaches. Each value uses nautical miles. The procedure evaluator applies the same obstacle and radio tests to each candidate. [Approach evaluation method](terminal-approach-method.md)

The enroute renderer first looks in its output directory for `Bleakrock-terminal-procedures.json`. If it is absent, the renderer uses the bundled approach index for the named game build. The `--terminal-procedures PATH` option explicitly selects a register. Update the bundled index when a new edition changes the build or the airports qualifying for approaches. [Bundled approach index](../../src/bleakrock_charts/data/published-approaches.json)

## Game build

Every extraction and survey records the Steam build of the installation it read. The generator finds the game's `appmanifest_*.acf` in the `steamapps` folder above `common`, or in any Steam library listed in `libraryfolders.vdf`, by matching the manifest's `installdir` to the selected installation. If no manifest matches, for example in a copied installation, generation stops. Supply `--build ID` with the Steam build ID (Steam › Deadstick › Properties › Updates), or set `BLEAKROCK_GAME_BUILD`. The build forms part of the extraction cache key. It must match the bundled approach index for the enroute sheets to use it. The VOR receiver model applies only to builds whose cockpit DME code has been checked. For any other build, plain VORs are charted without DME and the generator prints a warning. [Receiver data](../../src/bleakrock_charts/game/radios.py)

Unknown or misspelled keys in `airways.json` and `terminal.json` are rejected, as are station lists that repeat a station.

## Reproduce the released sheets

From the activated environment, generate the terminal book before the enroute sheets. The first edition used 200 DPI for the enroute terrain raster.

```sh
bleakrock-charts terminal --out charts
bleakrock-charts enroute --dpi 200 --out charts
```

Each sheet and plate prints an edition line such as `REV 1.4.0  EFF 15 DEC 26  BUILD 27120041`. Without options it reads `PREVIEW  NOT FOR RELEASE` with the build. For a release, pass the tag and the UTC date the GitHub release will be published to both commands, as `--edition v1.4.0 --effective 2026-12-15`. The options go together. The airspace and terminal procedure JSON outputs record them as `"edition": {"revision": "1.4.0", "effective": "2026-12-15", "build": "27120041"}` (`revision` and `effective` are `null` for a preview), and both registers print the line below their headings. [Release guide](../releases.md)

For repeated local builds, supply `--from-cache PATH` to reuse a directory containing `data.json`, `terrain.npz`, and `island.png`. For the terminal book, also supply `--ground FILE` to reuse a survey made with `bleakrock-charts survey --game INSTALL --out ground.json`. The terminal evaluator can use an existing enroute network via `--airspace FILE`. Keep the cache, survey and enroute network from the same game build.
