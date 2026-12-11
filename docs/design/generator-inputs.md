# Chart design inputs

The generator evaluates the authored inputs against the local game's facilities and terrain before publishing the chart set. Install an editable checkout with `python -m pip install -e .` to pick up changes on the next run.

## Airways

Each station route has a designator, title, radio family and ordered list of proposed alignments. The design tries each alignment in order and publishes the first one whose legs and through-turns meet the simulator criteria. A station name refers to the game's airport record, and the selected radio family determines which transmitter position to use. [Airway definitions](../../src/bleakrock_charts/data/airways.json) · [Enroute evaluation method](IFR-method.md)

An intersection route names two VORs, their outbound grid radials in matching order, and the five-letter fix at the intersection. Its optional altitude-change fix uses the second VOR's radial and the named cross-station radial. The evaluator checks reception, terrain and turns for the resulting alignment before publication. [VOR profile evaluation](../../src/bleakrock_charts/enroute/vor_profile.py)

## Terminal procedures

The terminal design file associates a published five-letter name with a station, radial in whole degrees, and DME in nautical miles. The generator matches those definitions to surveyed candidate fixes, preserving the name across leg labels, notes and the procedure register. Minimum safe altitude sectors use clockwise grid bearings from the facility. The generator calculates sector heights from the survey. [Terminal design inputs](../../src/bleakrock_charts/data/terminal.json) · [Terminal chart design](terminal-design.md)

The approach search tries pairs of final and intermediate segment lengths in the listed order. Radial sweeps have their own length pairs. An airport entry can extend the set of missed approach point (MAP) advances for aligned approaches. Each value uses nautical miles. The procedure evaluator applies the same obstacle and radio tests to each candidate. [Approach evaluation method](terminal-approach-method.md)

The enroute renderer first looks in its output directory for `Bleakrock-terminal-procedures.json`. If it is absent, the renderer uses the bundled approach index for the named game build. The `--terminal-procedures PATH` option explicitly selects a register. Update the bundled index when a new edition changes the build or the airports qualifying for approaches. [Bundled approach index](../../src/bleakrock_charts/data/published-approaches.json)

## Reproduce the released sheets

From the activated environment, generate the terminal book before the enroute sheets. The first edition used 200 DPI for the enroute terrain raster.

```sh
bleakrock-charts terminal --out charts
bleakrock-charts enroute --dpi 200 --out charts
```

For repeated local builds, supply `--from-cache PATH` to reuse a directory containing `data.json`, `terrain.npz`, and `island.png`. For the terminal book, also supply `--ground FILE` to reuse a survey made with `bleakrock-charts survey --game INSTALL --out ground.json`. The terminal evaluator can use an existing enroute network via `--airspace FILE`. Keep the cache, survey and enroute network from the same game build.
