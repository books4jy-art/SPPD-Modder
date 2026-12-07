# SPPD Modder (Phone Destroyer Canvas)

A plugin manager for experimenting with **South Park: Phone Destroyer 5.4.2** on a **private
server you operate**. Inspired by Canvas (Sky Modloader): one central manager, separate plugins
you can switch on and off, each with its own settings.

Unlike Canvas for Sky, this Canvas does **not** inject code into the game. It runs on your
computer, shows a web page, and changes test data through an admin interface on your private
server. Why, and what was found in the 5.4.2 game files: see [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).

It refuses to connect to the publisher's official services.

**What is in it (0.3.0)**

- **SPPD Sandbox**: a local, isolated practice world with 178 cards, decks, currencies and
  materials, upgrades and simulated battle energy, with its own local tester tokens.
  [docs/SANDBOX.md](docs/SANDBOX.md)
- **Plugins** with a documented, versioned API and persistent settings and storage.
  [docs/PLUGIN_API.md](docs/PLUGIN_API.md)
- **Hosts**: browser, Android app, and an optional Android overlay over Phone Destroyer, all
  showing the same pages. [docs/HOST_API.md](docs/HOST_API.md)
- Research on in-game integration: [docs/INTEGRATION.md](docs/INTEGRATION.md)

## Install

1. Install **Python 3.9 or newer** from https://www.python.org/downloads/
   (on Windows, tick "Add Python to PATH" in the installer).
2. Download this `PhoneDestroyerCanvas` folder.
3. Nothing else is required. Optional, for the Game Files Inspector's entry list:
   ```bash
   python -m pip install UnityPy
   ```

## Run

Open a terminal (Windows: *Command Prompt*) in the `PhoneDestroyerCanvas` folder and run:

```bash
python canvas.py
```

Your browser opens http://127.0.0.1:8765. Press **Ctrl+C** in the terminal to stop.
(Use `python3` instead of `python` on macOS/Linux if needed. Another port: `python canvas.py --port 8766`.)

## Android app

**Download:** [`apk/SPPD-Modder.apk`](apk/SPPD-Modder.apk). Copy it to the phone, open it and allow
"install unknown apps" for your file manager or browser when Android asks.

The app contains Canvas and its own Python, so nothing else is needed. It does **not** modify,
patch or inject anything into the game; it is a separate app that talks to your private server's
admin API, exactly like the computer version.

Optional: **Game overlay…** in the app shows a small SP menu button over Phone Destroyer while
the game is open (needs *Usage access* and *Display over other apps*). Details, limits and how
to build it yourself: [docs/ANDROID.md](docs/ANDROID.md).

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

`server-extension/sppdps/` adds the admin API and a player store to an SPPDPS server. See its
README for the files to copy and the `.env` setting.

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

```bash
python -m unittest -v
```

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
docs/                     architecture, admin API, plugin guide
tests/                    automated tests
data/                     created on first start: config, logs, sandbox data (not shared)
```
