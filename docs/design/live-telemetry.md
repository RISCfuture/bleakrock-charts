# Future task — optional Deadstick telemetry plugin

Status is deferred. The atlas continues to use local career save imports.

## Goal

Let a player on the simulator PC connect the GitHub Pages atlas to Deadstick for current airport weather. Retain the existing offline .dsg workflow and keep all telemetry on the player's computer.

## First experiment

- Verify the supported game build. On the Unity thread, use `GetAirportsInWorld()`, `GetCurrentPixelCoord()` and `GetCloudMetarAtPosition()` to request the same cloud classifications the briefing uses. Record the layer base, station, sampling time and briefing validity. Compare with in-game reports, including after sleep, while moving and in scripted weather.
- Stagger samples, measure frame cost and check for pending or failed GPU reads that could return cached or default clear skies. Respect discovery and briefing availability. Never change save state or issue a briefing on the player's behalf.
- Start with a read-only HTTP endpoint on loopback. Validate the host and browser origin, pair explicitly, limit messages to selected fields and stop listening when the game closes. Test browser permissions from the deployed HTTPS origin. Mark stale data and handle disconnection gracefully.

## Later possibilities

Evaluate position streaming over WebSocket, aircraft and fuel state, and a georeferenced cloud texture for map and profile views. Validate texture coverage against actual observations before depicting cloud encounters. A tablet connection would need a separate opt-in LAN design.
