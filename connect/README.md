# Bleakrock Connect 0.1.0 preview

Bleakrock Connect is an optional, read-only MelonLoader mod for the Windows x64 Deadstick demo, build 27120041. It supplies the Bleakrock atlas on the same PC with live aircraft position and motion. For simulation only.

## Install

1. Exit Deadstick. Keep a backup of your saves before installing mods.
2. Install [MelonLoader 0.7.3](https://github.com/LavaGang/MelonLoader/releases/tag/v0.7.3) for Windows x64 in the game folder if needed. The preview zip contains only this mod and these instructions.
3. Copy `Mods\BleakrockConnect.dll` from the zip into the game's `Mods` folder. The DLL should sit directly inside `Mods`.
4. Start Deadstick normally from Steam. Look for `[Bleakrock_Connect] Listening` in `MelonLoader\Latest.log`. There is no separate application to launch.

To uninstall, close Deadstick and remove `Mods\BleakrockConnect.dll`. This leaves MelonLoader and other mods alone.

## Connect

1. Open the matching atlas preview on the simulator PC. Use the **Telemetry** gauge beside the stacked Layers icon and choose **Connect**.
2. Check the address in the in-game banner. For the local preview it should say `http://127.0.0.1:8962`. Press **F8** in Deadstick within 45 seconds to share aircraft data. If it expires, click **Connect** to try again.
3. Load a flight. The blue aircraft points along the nose. Use **Center on aircraft** to bring it into view. You can hide the strip with the gauge and keep the marker on either chart. Use **Disconnect** in the strip to stop the feed.

Track is the direction of motion over the ground, hidden below 1 kt. Track and heading use grid north. The altitude is the aircraft transform's geometric height above the game's ocean surface. Ground speed and vertical speed use the aircraft's physical velocity. On foot, the marker remains with the airplane. The nearest airport distance is horizontal.

The atlas hides the aircraft while loading or when data goes stale. A pause can show a frozen position labeled **Paused** if Unity is still sending samples. If the strip says **Offline**, check the loader log and confirm the game and the matching local atlas are both running.

## Local data

The server listens on `127.0.0.1:26773` only. It checks the browser origin against `http://127.0.0.1:8962` and `https://riscfuture.github.io`. The public site needs a matching frontend before it can use this preview. A second pairing replaces the previous one. A random session key stays in tab storage so a refresh can resume the connection. Disconnect, approve a different pairing or quit Deadstick to revoke it.

The game samples at up to 10 Hz while a paired client is polling. The visible map polls at 5 Hz. The data contains X/Z position in metres, geometric altitude, east/north/up velocity, heading, and paused and on-foot flags. The bridge exposes no game commands, save files, weather, player identity or career data. The atlas keeps this feed local and out of shared URLs.

## Build from source

Use Windows PowerShell or PowerShell with the .NET Framework C# compiler. From the repository's `connect` directory, with Deadstick closed and MelonLoader installed, run

```powershell
.\build.ps1 -Game 'D:\SteamLibrary\steamapps\common\Deadstick - Bush Pilot Simulator Demo' -Install
```

Every successful build creates `bin\BleakrockConnect.dll` and `bin\Bleakrock-Connect.zip` and prints their SHA-256 hashes. Omit `-Install` to leave the installed mod unchanged. If the loader files are staged elsewhere, use `-LoaderRoot` for the directory containing `MelonLoader`. The script checks the game's assembly hash for compatibility and compiles against local assemblies. Game files are never part of the build output.

To refresh the instructions around an already tested DLL, run `.\archive.ps1`. To stage a reviewed package for the next atlas build, run `Copy-Item -LiteralPath .\bin\Bleakrock-Connect.zip -Destination ..\site\map\Bleakrock-Connect.zip` and include that ZIP in the change. Pages serves this copy without a game installation.
