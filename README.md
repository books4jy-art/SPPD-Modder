# SPPD Modder

A plugin framework and local practice sandbox for **South Park: Phone Destroyer 5.4.2**,
inspired by Canvas (Sky Modloader): one central manager, separate plugins you can switch on
and off, each with its own settings.

SPPD Modder does **not** modify, patch or inject code into the game. It runs as its own program
(on a computer or as an Android app), and changes data only in its own local sandbox, or on a
private server through an admin interface the server's operator provides. It refuses to connect
to the publisher's official services. Background: [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).

**What is in it (0.3.1)**

- **SPPD Sandbox**: a local, isolated practice world: 174 collectible cards (plus 4 summoned
  units), decks, currencies and materials, upgrades and simulated battle energy, with its own
  local tester tokens. Every mechanic is labelled as documented (fan wiki) or assumed.
  [docs/SANDBOX.md](docs/SANDBOX.md)
- **Plugins** with a documented, versioned API and persistent settings and storage.
  [docs/PLUGIN_API.md](docs/PLUGIN_API.md)
- **Hosts**: browser, Android app, and an optional Android overlay over Phone Destroyer, all
  showing the same pages. [docs/HOST_API.md](docs/HOST_API.md)
- Research on in-game integration: [docs/INTEGRATION.md](docs/INTEGRATION.md)
- Game host (launch, link and plugin permissions; proof of concept with our own test game, and what is
  and isn't possible for Phone Destroyer): [docs/GAME_HOST.md](docs/GAME_HOST.md)
- Manual test checklist and known limitations: [docs/TESTING.md](docs/TESTING.md)

## Install

### Android

1. Download [`apk/SPPD-Modder.apk`](apk/SPPD-Modder.apk) on the phone (on GitHub: open the file,
   then *Download raw file*).
2. Open it. Android asks to allow installing apps from your browser or file manager: allow it,
   then tap **Install**.
3. Open **SPPD Modder**. The first start takes a few seconds while it unpacks.

Needs Android 7.0 or newer on a 64-bit phone. Updating: install the new APK over the old one;
your sandbox and settings are kept. Optional game overlay: [docs/ANDROID.md](docs/ANDROID.md).

### Computer (Windows, macOS, Linux)

1. Install **Python 3.9 or newer** from https://www.python.org/downloads/
   (on Windows, tick *Add Python to PATH* in the installer).
2. Download this repository: on GitHub, **Code → Download ZIP**, then unzip it.
3. Open a terminal (Windows: *Command Prompt*) in the unzipped folder and run:

```bash
python canvas.py
```

Your browser opens http://127.0.0.1:8765. Press **Ctrl+C** in the terminal to stop.
(On macOS/Linux use `python3` if `python` is not found.) Nothing else is required; optionally
`python -m pip install UnityPy` for the Game Files Inspector's entry list.

## What works offline, and what needs a server

| Feature | Offline (sandbox) | Needs a private server |
|---|---|---|
| Sandbox page: collection, decks, upgrades, wallet, battle energy, settings | yes | – |
| Plugins (Card Lab, Test Resources, Energy Lab, Server Inspector) on sandbox data | yes | – |
| Local tester tokens, permissions, change log | yes | – |
| Android app and overlay (detection, menu button, panel) | yes | – |
| Game Files Inspector (reads your own copy of the game files; computer only) | yes | – |
| The same plugins on a real test account | – | yes: a server with the admin API and a **tester token from its operator** |
| Anything inside the running game | not possible: SPPD Modder does not change the game | – |

The sandbox never contacts any server, and sandbox tokens (`sbx_…`) are refused if pasted into a
server connection. Switching plugins to a server is explicit (**Connection**) and is shown in
the header and on the sandbox page.

## Troubleshooting

| Problem | What to do |
|---|---|
| *"python" is not recognized* (Windows) | Reinstall Python with *Add Python to PATH*, or use `py canvas.py`. |
| *Address already in use* | SPPD Modder is already running, or another program uses the port: `python canvas.py --port 8766`. |
| The browser does not open | Open http://127.0.0.1:8765 yourself (or start with `--no-browser` and open it). |
| Page says *missing or wrong session secret* | The program was restarted: reload the page. |
| Android: *App not installed* | Uninstall an SPPD Modder built and signed by someone else first (Android refuses a different signing key), then install again. |
| Android: stays on *Starting SPPD Modder…* or shows an error | Close it from the recent-apps screen and open it again; if the error repeats, note the text shown. |
| Overlay button does not appear | In **Game overlay…** check both permissions say *granted* and the switch is on; use **Show the menu button now** to test it; on Xiaomi/Huawei/Oppo also allow *pop-up windows* / background running for SPPD Modder. See [docs/TESTING.md](docs/TESTING.md). |
| Plugin is *incompatible* | Its page says which server operation is missing: the connected server does not offer it. |
| *Connection: unauthorized* / *forbidden* | The token is wrong, revoked, expired or does not allow that action. Sandbox: see **Sandbox → Access**. Server: ask its operator. |
| *this is a local sandbox token* | An `sbx_` token only works in the sandbox. A server needs a tester token from its operator. |
| A notice says *the sandbox file was damaged* | The old file was kept as `world.damaged-….json` in the sandbox folder and a fresh sandbox started. |
| *The sandbox access file is damaged* | Delete `data/sandbox/authority.json` (on Android: clear the app's storage); a new local token is created. |
| Start completely fresh | Computer: delete the `data` folder. Android: *Settings → Apps → SPPD Modder → Storage → Clear storage*. |

Error details are in the **Error log** at the bottom of the plugin page and in `data/logs/canvas.log`.

## Known limitations

- **Game data** comes from the community fan wiki, not from the game: it may differ from 5.4.2.
  19 collectible cards have fields the wiki leaves empty (marked "?"). Maximum level 7, 3 s
  energy regeneration, upgrade costs and starting balances are **assumptions** (changeable).
  Combat, abilities, card stats, the match clock, ranks and packs are not simulated.
- **Overtime** is switched by hand in a sandbox battle; there is no 3-minute match clock.
- **Android overlay** is a separate window above the game: it cannot see into the game or
  change it, and some phone makers' battery or pop-up settings can block it. It has been tested
  with Robolectric (Android framework on a computer), not yet on a physical phone.
- **Game Files Inspector** cannot read the game's files on the phone (Android forbids it); use it
  on a computer.
- **Plugins added on the phone** are replaced when the app updates; add them to `plugins/` here
  and rebuild.
- **Servers** must implement [docs/ADMIN_API.md](docs/ADMIN_API.md); nothing works against a
  server without it, and the official servers are refused.

## Using it

- **Plugins** are listed on the left. The switch turns a plugin on or off; the badge shows its
  state: *on*, *off*, *incompatible* (the reason is shown on its page), *error* or *invalid*.
- **Game settings**: the game version your server runs (default 5.4.2) and, optionally, the
  location of your copy of the game's data folder (`Android/data/com.ubisoft.dragonfire`).
- **Connection**:
  - *Sandbox* (default): the local SPPD Sandbox in `data/sandbox/` (open it with the
    **Sandbox** button). Use it to try plugins; it never contacts a server.
  - *Private server admin API*: your server's address and admin token. The server must implement
    [docs/ADMIN_API.md](docs/ADMIN_API.md).
- **Error log** at the bottom; the same messages go to `data/logs/canvas.log`.

All settings are saved in `data/config.json`. Instead of saving the admin token there, you can
set the environment variable `CANVAS_ADMIN_TOKEN` before starting Canvas.

## Included plugins

| Plugin | What it does | Needs |
|---|---|---|
| Server Inspector | Shows the server's operations and lets you read a player's profile, cards, decks, resources and energy. Read-only. | `server.info` |
| Game Files Inspector | Reads your local 5.4.2 data folder: bundles, Unity version (2022.3.62f2), and the card/level/gear IDs in the `configs` bundle. Read-only. | A game files folder; UnityPy for the entry list |
| Card Lab | Card catalogue with owned levels, give cards (one or all), change upgrade levels, remove cards, save test decks. | `cards.catalog`, `player.cards.*`; decks optional |
| Test Resources | Set or add currency amounts, presets for every resource, safety limit, switch the `ignore_resource_costs` rule. | `player.resources.*`; rules optional |
| Energy Lab | Set current/maximum energy and regeneration time, refill, saved profiles, switch the `ignore_energy_costs` rule. | `player.energy.*`; rules optional |

## Server side (SPPDPS)

`server-extension/sppdps/` is the **operator package** for SPPDPS. It contains the admin API,
tester tokens and a player-data bridge to the server's real player records, plus install steps,
permissions, data contract, security and rollback procedures, a test plan starting with one value
for one player, and the questions an operator must answer first. It was verified on upstream
SPPDPS (commit `137fae9`).

Upstream SPPDPS stores no player data, so out of the box the extension keeps its own file **that
the game does not read**. Canvas says so in its header ("server data: standalone file"). Changes
reach a real client only after an operator connects the bridge to their server's records.

If you are a tester rather than the operator, the operator can give you a **tester token**: it
works only on your test account, within limits they choose, and every change is logged for them.
Canvas shows what your token allows in the header and in Server Inspector, and the plugins stay
within those limits.

## Try the admin API connection without a game server

```bash
python tools/reference_admin_server.py --token change-me
```

Then in Canvas: **Connection** → *Private server admin API*, address `http://127.0.0.1:8780`,
token `change-me`. This reference server is also the example to follow when adding the admin
API to a real server.

## Add a plugin

Copy `plugins/_template` to `plugins/<your_plugin_id>`, edit it, press **Rescan plugins**.
Details: [docs/WRITING_PLUGINS.md](docs/WRITING_PLUGINS.md).

## Tests

Automated tests (sandbox rules, catalogue, security, plugins):

```bash
python -m unittest -v
```

Android tests (detection, overlay, service; run on the computer with Robolectric):

```bash
cd android && ./gradlew testDebugUnitTest -PbuildPython=python3.13
```

Manual checks on a real phone: [docs/TESTING.md](docs/TESTING.md).

## Folder layout

```
canvas.py                 start here
canvas/                   the core (manager, settings, connectors, host API, web pages)
canvas/game/              game systems: cards, decks, currencies, energy, rules (no UI)
canvas/data/              card database (from the fan wiki)
plugins/                  one folder per plugin
tools/                    reference admin API server, card database fetcher
android/                  the Android app (Gradle project)
apk/                      the built Android app
server-extension/sppdps/  admin API + player store for SPPDPS (TypeScript)
docs/                     architecture, APIs, sandbox, Android, testing
tests/                    automated tests
data/                     created on first start: config, logs, sandbox data (not shared)
```
