# Bleakrock Connect 0.3.0 preview

Bleakrock Connect is an optional, read-only MelonLoader mod for the Windows x64 Deadstick demo, build 27120041. It supplies aircraft instruments, weather and airport data to the Bleakrock atlas on your gaming PC and optionally on a tablet. For simulation only.

## Install

1. Exit Deadstick. Keep a backup of your saves before installing mods.
2. Install [MelonLoader 0.7.3](https://github.com/LavaGang/MelonLoader/releases/tag/v0.7.3) for Windows x64 in the game folder if needed. The preview zip contains only this mod and these instructions.
3. Copy `Mods\BleakrockConnect.dll` from the zip into the game's `Mods` folder. The DLL should sit directly inside `Mods`.
4. Start Deadstick normally from Steam. Look for `[Bleakrock_Connect] Listening` in `MelonLoader\Latest.log`. There is no separate application to launch.

To uninstall, close Deadstick and remove `Mods\BleakrockConnect.dll`. This leaves MelonLoader and other mods alone. You can also remove the downloaded atlas from `%LOCALAPPDATA%\Bleakrock Connect`.

## Connect on the gaming PC

1. Open the [atlas](https://riscfuture.github.io/bleakrock-charts/) or the matching preview on the simulator PC. Use the **Telemetry** gauge beside the stacked Layers icon and choose **Connect**.
2. Check the address in the in-game banner. For the local preview it should say `http://127.0.0.1:8962`. Press **F8** in Deadstick within 45 seconds to share aircraft, weather and airport data. If it expires, click **Connect** to try again.
3. Load a flight. The blue aircraft points along the nose. Use the **Follow aircraft** target beside the zoom buttons to track it. Select it again or drag the map to stop following. You can hide the strip with the gauge and keep the marker on either chart. Use **Disconnect** in the strip to stop the feed.

Track is the direction of motion over the ground, hidden below 1 kt. Track and heading use grid north. The altitude is the aircraft transform's geometric height above the game's ocean surface. Ground speed and vertical speed use the aircraft's physical velocity. On foot, the marker remains with the airplane. The nearest airport distance is horizontal.

Choose each strip heading to change the instrument. Your choices stay in this browser. The active leg is highlighted automatically during tracking. **Layers** offers a three-minute track vector, breadcrumbs, fuel range, airport overlays, simulated satellite imagery and weather guidance. The forecast time and vertical altitude sliders appear on the map for applicable layers. **Flight** lets you copy equipment and current weight into your plan. **Profile** groups its layers under **Display** and **Weather**. On registered terminal plates the position marker is clipped to the plan view.

The atlas hides the aircraft while loading or when data goes stale. A pause can show a frozen position labeled **Paused** if Unity is still sending samples. If the strip says **Offline**, check the loader log and confirm the game and the matching local atlas are both running.

## Connect an iPad or a second computer

1. Join the same trusted home network. The gaming PC can use Ethernet while the iPad uses Wi-Fi.
2. At the main or pause menu in Deadstick, press **F7**. If you see several PC addresses, choose the one for your home network. Click **Enable network access**. The first use downloads about 76 MB from the project's GitHub Pages site.
3. Scan the QR code with the iPad camera or enter the displayed `http://` address in Safari. Use the address shown on your PC, including port `26774`. The QR code contains only this address. The tablet shows the atlas with the instrument strip open.
4. Tap **Connect**. Compare the six characters on the iPad with the request in Deadstick. Press **F8** on the PC to approve within 45 seconds, or **F6** to decline. Pair one device at a time.
5. Press **F7** to hide or reopen the panel. Use **Disconnect** beside a device to revoke just that session. **Disable network access** stops serving the atlas and revokes all tablet sessions. PC connections through the usual atlas stay active.

Use a trusted network only. Local HTTP traffic, including the pairing credential, is unencrypted. Other devices on that subnet can open the charts while sharing is enabled. Each new telemetry session requires approval. The mod does not change your firewall or router settings. Network access starts off each time Deadstick launches.

**If Safari cannot open the page**, check the PC address in F7, guest Wi-Fi isolation and the network profile. If Windows Firewall is blocking the connection, use a [custom inbound rule](https://learn.microsoft.com/en-us/windows/security/operating-system-security/network-security/windows-firewall/configure) for `Deadstick - Bush Pilot Simulator.exe`, TCP local port `26774`, the Private profile only and the iPad address or Local subnet scope. Leave the public profile and PC-only port `26773` closed. No router port forwarding is needed.

**Updates and offline use.** The connector checks the atlas checksum over HTTPS each time you enable tablet access. It uses the last verified copy while fetching a new one and keeps it if the download fails. Refresh Safari after a successful update. To preload an offline copy, rename `atlas-v1.zip` to `atlas-<sha256>.zip`, replacing `<sha256>` with the 64 lowercase characters from `atlas-v1.sha256`. Put it directly in `%LOCALAPPDATA%\Bleakrock Connect` without unzipping it. The atlas never updates the DLL itself.

## Local data

The default listener binds to `127.0.0.1:26773`. Only the origins `http://127.0.0.1:8962` and `https://riscfuture.github.io` can pair there. The optional tablet listener binds to the selected private IPv4 address, accepts clients in the same subnet and serves the API at the atlas origin. Up to six browser tabs can be approved at once. Each tab keeps its own key in session storage. A tablet can resume after a refresh or a temporary network interruption. Quitting the game revokes every session.

While a paired tab is polling, the mod samples aircraft data up to ten times per second. The visible atlas polls five times per second. The aircraft feed includes simulator position, motion, heading, pause and on-foot flags, cockpit and engine readings, usable fuel, equipment, weight and game time. A separate snapshot about every five seconds carries regional weather curves, winds, airport sky readings, cloud and precipitation grids where available, recent local lightning, airport discovery, services and prices.

All readings come from the running game. The bridge provides no game controls, player names or save files. The atlas keeps readings and track history in memory and out of shared links. Refresh clears the track, while the paired tab can reconnect. Disconnecting clears live data. If you have imported a save in the atlas, the planner falls back to its weather, then to ISA and calm winds when no weather is available.

## Build from source

Use Windows PowerShell or PowerShell with the .NET Framework C# compiler. From the repository's `connect` directory, with Deadstick closed and MelonLoader installed, run

```powershell
.\build.ps1 -Game 'D:\SteamLibrary\steamapps\common\Deadstick - Bush Pilot Simulator Demo' -Install
```

Every successful build creates `bin\BleakrockConnect.dll` and `bin\Bleakrock-Connect.zip` and prints their SHA-256 hashes. Omit `-Install` to leave the installed mod unchanged. If the loader files are staged elsewhere, use `-LoaderRoot` for the directory containing `MelonLoader`. The script checks the game's assembly hash for compatibility and compiles against local assemblies. Game files are never part of the build output.

To build the tablet archive from an existing site, run `python tools/atlas_bundle.py _site` from the repository root. Pages runs this step on every site build.

To refresh the instructions around an already tested DLL, run `.\archive.ps1`. To stage a reviewed package for the next atlas build, run `Copy-Item -LiteralPath .\bin\Bleakrock-Connect.zip -Destination ..\site\map\Bleakrock-Connect.zip` and include that ZIP in the change. Pages serves this copy without a game installation.
