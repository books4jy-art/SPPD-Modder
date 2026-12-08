# Game host: Android device test plan

This plan covers both integrations on a real Android device or emulator: **GameLink** (SPPD Modder
Test Game) and **Orchard Wire** (Pocket Orchard). It only uses apps built from this repository.
Phone Destroyer is not involved.

> **Status: NOT RUN ON A DEVICE.** The development environment has no Android device, no emulator
> and no hardware virtualization. The instrumentation tests below are written and compiled
> (`app-debug-androidTest.apk` builds), but none has been executed. Every row in the manual
> checklist is marked *not run*. Update this file with the date, device, Android version and results
> when it is run.

## 1. Setup

1. Build everything on **one** machine, so the three APKs share the same debug signing key. GameLink's
   signature permission and Orchard Wire's peer checks both depend on that.
2. Connect a device with USB debugging on, or start an emulator, and check `adb devices`.
3. Run `android/run-device-tests.sh`. It installs `testgame-debug.apk`, `orchard-debug.apk` and SPPD
   Modder, then runs `GameHostDeviceTest`. Results go to `android/app/build/reports/androidTests/`.
4. Then work through the manual checklist (section 3) using the SPPD Modder app.

## 2. Automated: `GameHostDeviceTest` (instrumentation)

These tests run inside the SPPD Modder app process, with its real package name, uid and signing key.
They use the real Android transports (`GameLinkClient` over Binder and `WireClient` over a local
socket) against the two installed games. They use `am force-stop` and `input keyevent` through the
test's shell access.

| # | Plan item | Test | Status |
|---|---|---|---|
| 1 | Install, versions visible to the host | `bothTestGamesAreInstalledAndVisible` | not run |
| 2–4 | Launch via host, connect, state + events (GameLink) | `gameLinkLaunchConnectStateAndEvents` | not run |
| 2–4 | Launch via host with key, HMAC login, state + pushed events (Orchard) | `orchardLaunchLoginStateAndPushedEvents` | not run |
| 9 | Wrong key and malformed login refused | `orchardRefusesWrongKeyAndBadLogin` | not run |
| 9 | Orchard started from the home screen offers no interface | `orchardStartedFromTheHomeScreenOffersNoInterface` | not run |
| 9 | Malformed and unknown requests refused; connection survives | `malformedMessagesAreRefusedAndTheConnectionSurvives` | not run |
| 9 | Versions reported match the installed packages | `reportedVersionsMatchTheInstalledPackages` | not run |
| 5 | Home, then reopen: both connections and states survive | `backgroundingAndReopeningKeepsBothConnections` | not run |
| 6 | Disconnect, reconnect: game state kept | `disconnectAndReconnectKeepGameState` | not run |
| 7 | A new host connection attaches to running games | `aNewHostConnectionAttachesToRunningGames` | not run |
| 8 | Force-stopped games detected; relaunch is fresh | `killedGamesAreDetectedAndRelaunchingStartsFresh` | not run |
| 10 | The two games do not affect each other | `theTwoGamesAreIndependent` | not run |

What instrumentation cannot cover:
- **The Python host on Android.** That is `AndroidPlatform`, `AndroidLink` and `AndroidLines`
  under Chaquopy. Its logic is tested on a computer and through a fake bridge; on a device it is
  covered only by the manual checklist below.
- **Killing the host.** The tests run inside SPPD Modder, so killing it would end the test.
- **A different signing key.** That needs an APK built on another machine.
- **Real low-memory kills and OEM background limits.**

## 3. Manual checklist (physical device)

Use **SPPD Modder → Diagnostics → Game host**, plus the *Test Game Lab* plugin. Tick its sensitive
permissions there: `game.lifecycle`, `game.actions`, and `game.state.write` for the test game.

| # | Step | Expected | Status |
|---|---|---|---|
| M1 | Install both games from `run-device-tests.sh`; open each from the home screen | Both start; Orchard shows "Orchard Wire off (not started by SPPD Modder)" | not run |
| M2 | Game host → adapter *SPPD Modder Test Game* → **launch** | Game opens; session `connected`, protocol `gamelink/1`, installed 1.0.0 supported | not run |
| M3 | Test Game Lab → *Set a value* coins = 500, then *Run a game action* `play` | Coins 510 in the game screen; events listed in the plugin | not run |
| M4 | Adapter *Pocket Orchard* → **launch** | Orchard opens showing "Orchard Wire on"; session `connected`, `orchard-wire/2` | not run |
| M5 | Test Game Lab on Orchard: run `water`, `rest`, `harvest` | Values change in the game; `watered`, `grew`, `harvested` events; no *Set a value* action | not run |
| M6 | Orchard: Test Game Lab → *Close game* | Session `stopped` ("disconnected; the game keeps running"); Orchard still open | not run |
| M7 | Each game: press Home for 1 minute, reopen SPPD Modder, read state | Still connected, or reconnects on the first read; values kept | not run |
| M8 | Each game: **disconnect**, then **attach** | Reconnects; values kept | not run |
| M9 | Swipe SPPD Modder away from recents (host killed) with both games running; reopen it; **attach** each | Test game attaches. Orchard: **refused (wrong key)**, because the new host process has a new key. Relaunch Orchard from SPPD Modder to recover (known limitation) | not run |
| M10 | While connected: Settings → Apps → *game* → **Force stop** | Next read: session `lost` ("not running any more"); **launch** recovers with fresh state | not run |
| M11 | Developer options → *Don't keep activities* on; background each game, return | GameLink service stays bound; Orchard's activity is destroyed, which stops its server, so the session is `lost` and needs a relaunch from the host (expected behavior, record it) | not run |
| M12 | `adb shell am kill io.github.sppdmodder.orchard` while it is in the background | Same as M10 for Orchard | not run |
| M13 | `./run-device-tests.sh --orchard-3` (installs Orchard 3.0.0), then reopen Diagnostics | "version 3.0.0 is not supported (this adapter supports >=2.0.0, <3.0.0)"; Test Game Lab incompatible on Orchard; still fine on the test game | not run |
| M14 | Install a `testgame-debug.apk` built on **another machine** (different debug key) | **launch** opens it, but the connection is refused (`link_failed`); nothing is read | not run |
| M15 | With both games connected, force-stop one | The other stays `connected` and keeps working | not run |
| M16 | Adapter *South Park: Phone Destroyer* (installed or not) | State, write, actions: *needs authorization*; events: *unverified*; close: unavailable; no plugin can read game state | not run |
| M17 | Rotate the screen and lock/unlock during M3 and M5 | No crash; connections survive | not run |

## 4. Also covered on a computer (no device needed)

`tests/test_game_host.py`, `tests/test_game_host_orchard.py` and `tests/test_game_host_resilience.py`
run the same scenarios through the Python host, using the desktop versions of both games as
separate processes:
- crash and relaunch;
- a dropped connection that recovers by itself;
- attach from a new host session;
- wrong key, wrong protocol version, unsupported game version;
- a game that stops answering;
- malformed frames in both directions;
- both games at once, where killing one leaves the other working.

These tests do run here, and their results are in `docs/GAME_HOST.md`.
