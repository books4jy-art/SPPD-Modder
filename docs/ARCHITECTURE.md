# Phone Destroyer Canvas: investigation and architecture

This document records what was checked before any code was written, what was found, and how
the framework is built as a result. Each statement says how it was verified. Anything not
verified is marked **unverified**.

Target: **South Park: Phone Destroyer 5.4.2** (Android package `com.ubisoft.dragonfire`),
used with an independently operated private server.

---

## 1. The reference: Canvas (Sky: Children of the Light)

Sources read: the `Canvas/` folder of `thatskymod/Sky-CotL-Scripts` (README, KNOWLEDGE,
CLONING, TROUBLESHOOTING) and this repository's own `ThatSkyMod-Android` source.

| Aspect | How Canvas does it |
|---|---|
| What it is | An Android app ("Sky Modloader") that wraps the Sky app and loads mods into the game process at runtime. |
| Plugin format | Native Android libraries (`.so`), e.g. `libTSM.so`. |
| Install / remove | "Add Mod" imports a `.so`; a bin icon removes it. Mods are identified by file name. |
| Enable / disable | Only by adding or removing the file. |
| Settings | Not provided by Canvas. Each mod has its own menu (TSM draws an ImGui menu in the game). |
| Compatibility | None. Mods are tied to one game build (TSM: Sky 0.35.2) because they patch fixed memory addresses; on another build they "do nothing or crash". |
| Errors | Manual: remove all mods, re-add one at a time. |

What a mod like TSM actually does (from `ThatSkyMod-Android/src`): it hooks game functions
(`game/hooks`), writes bytes at fixed addresses (`game/memory/Patch.cpp`, `PatchManager.cpp`),
runs Lua inside the game (`game/interop`), and calls the game's web API with the player's
own session (`network/ApiClient.cpp`).

**What carries over:** a central manager, separate plugins, add a plugin without rebuilding.
**What does not carry over well:** in-process patching. Cards, currencies and energy in a
server-backed game are stored by the server. Changing the numbers in the client's memory does
not change what the server stores, and the server decides what you own. An in-process mod also
breaks with every game build and has full access to the player's account.

---

## 2. The private server

The only public South Park: Phone Destroyer private server found is **SPPDPS**
(`github.com/NOTPIES/SPPDPS`, Apache-2.0). Its files were read directly.

| Question | Finding |
|---|---|
| Language | TypeScript on Node.js (Express 5). `typeorm` and `zod` are dependencies. |
| How it loads features | `Source/Handlers/Server.ts` loads every file in `Source/Routes/` and mounts its `default.App` at `default.DefaultAPI`. This is a natural place to add an admin API. |
| Game routes (login, cards, decks, currency, energy) | **None in the public repository.** The `Routes` folder is missing. |
| Player data model | **None.** No database tables, entities or JSON files. |
| Admin API, admin commands, debug endpoints | **None.** A comment says `IS_DEBUG` "can be used to enable test endpoints", but there are none. |
| Configuration | Environment variables: `PORT`, `SERVER_URL`, `ENVIRONMENT`, `ENDPOINT_AUTHENTICATION` (a required header), `SANDBOX_IDS`, `UBI_APPID`. |
| Protocol | JSON over HTTP. Error format copies Ubisoft services (`errorCode`, `httpCode`, `transactionId`…). |
| Client redirection | Its README lists two patches to `libil2cpp.so` **for game version 5.3.7**: a licence check and TLS certificate validation. These are not for 5.4.2 and Canvas does not include or apply them. |

Your private server may be a different or newer code base. **Unverified:** how your server
stores players, cards, currencies and energy. Canvas needs that server to expose the admin API
in `ADMIN_API.md`; that is the single server-side requirement.

---

## 3. The 5.4.2 game files

Source: the Android data folder you shared (`com.ubisoft.dragonfire/files` and `/cache`).
Bundles were downloaded and opened locally with UnityPy.

| Finding | Evidence |
|---|---|
| Engine: **Unity 2022.3.62f2** | Header of every bundle checked (`configs`, `ui/button`, `ui/common`). |
| Bundle format | A short UTF-16 prefix (e.g. `DFAB1a9f…`, 72 bytes) followed by a standard `UnityFS` bundle. |
| Game data lives in one bundle: `files/Assets/configs` | 816 text entries: `CardsCatalog`, `LevelsCatalog`, `GearCatalog`, `SettingsCatalog`, `AvatarPartsCatalog`, `pvp_settings`, `team_settings`, `techtree_settings`, `general_settings`, … plus **294** `cardNNNNNNNNNN`, **103** `level…`, **241** `gear…`, **131** `avatarpart…` entries. |
| **All 816 entries are encrypted** | Each is Base64 text that decodes to bytes starting `0c 2a f2`, followed by data with ~8 bits/byte entropy (no readable text, not plain zlib). Card names, stats, costs, upgrade levels and energy rules **cannot be read** from these files. Canvas does not try to break this encryption. |
| Card themes | Sound bank names in `rawfiles_Android.txt` use the suffixes `Adv`, `Fan`, `Mys`, `Sci`, `Sup`, `Gen` (e.g. `SoundBank_KyleSci.bnk`), matching the game's themes. |
| UI style | `ui/common` and `ui/button` textures: cream paper panels, black slanted title strips, grey paper texture. Canvas's web page imitates this look in CSS only. No game artwork is copied into the project. |
| Ads SDKs present | Unity Ads and ironSource ("supersonicads") caches in `/cache`. Not relevant to Canvas. |

### The 5.4.2 XAPK

Source: the unpacked XAPK in the same Drive folder. Files over the connector's 10 MB limit
(`libil2cpp.so` 70 MB, `global-metadata.dat` 13 MB, `libunity.so`, `libAkSoundEngine.so`)
could not be downloaded, so the game's own C# code has **not** been examined yet.

| Finding | Evidence |
|---|---|
| Version **5.4.2**, version code 257, arm64-v8a only, Android 7.0+ (SDK 24), target SDK 36 | `manifest.json` |
| Game logic is IL2CPP (C# compiled to native code) | `libil2cpp.so` + `assets/bin/Data/Managed/Metadata/global-metadata.dat` |
| The Java code is only platform glue | Strings of `classes.dex`–`classes3.dex`: `com.ubisoft.dragonfireandroidplugin` (main activity, push notifications, web views, file/permission helpers), `com.ubisoft.dragonfireopeniab` (in-app purchases), `com.ubisoft.orion.privacycore` (privacy/consent). No game server traffic is handled in Java. |
| Licence check runs in Java | `com.ubisoft.dragonfireandroidplugin.google.DragonFireLicenseChecker`. Canvas does not touch it. |
| Ubisoft hosts named in the Java code are support and privacy services only | `csts-mob.ubi.com` (customer support web view), `*.houston-services.ubi.com` (geo-IP, key-value, privacy, purchase consent). The game's own login and game-data addresses are therefore in the IL2CPP part. |
| Third-party SDKs | Firebase (analytics, crash reporting, messaging), Google Play services and billing, Unity Ads, ironSource, Meta Audience Network, Wwise audio. |

**Still needed to close the protocol gap:** `global-metadata.dat`. It contains the names of the
game's classes, methods and fields and its text strings, which show what the game sends to its
server and expects back. `libil2cpp.so` is not needed for that.

Not examined: the four `abacktools-…zip` app backups (≈540 MB). App backups often contain login
tokens, so they should not be shared further.

---

## 4. Resulting architecture

```
┌────────────────────────── Canvas (runs on your computer) ───────────────────────────┐
│  Web page (127.0.0.1:8765)  ◄──►  Mod manager  ◄──►  Plugins (plugins/<id>/)         │
│                                    │   config.json, logs, compatibility checks       │
│                                    ▼                                                  │
│                              Connector  ── "sandbox": local practice data             │
│                                         ── "http_admin": your private server          │
└─────────────────────────────────────┼───────────────────────────────────────────────┘
                                      ▼  HTTPS + admin token (docs/ADMIN_API.md)
                      Private server: /admin/v1/capabilities, /admin/v1/op/<operation>
                                      ▼
                             the server's own player database
```

| Requirement | Where it is met |
|---|---|
| Central mod manager | `canvas/plugin_manager.py` |
| Modular plugins | A folder with `plugin.json` + `plugin.py` (class based on `CanvasPlugin`). |
| Enable / disable | Switches in the web page; state saved in `data/config.json`. |
| Configurable settings | Declared in `plugin.json`; the page builds the form; values are validated. |
| Persistent configuration | `data/config.json` (written atomically; a corrupt file is set aside, not lost). |
| Error reporting | Error log in the page and `data/logs/canvas.log`; a crashing plugin is switched off, the rest keep running. |
| Compatibility checks | Plugin API version, Canvas version, **game version (5.4.2)**, and the server operations each plugin needs. |
| Add plugins without rebuilding | Drop a folder in `plugins/`, press *Rescan plugins*. *Reload plugin* picks up edits. |

Every server feature is an **operation** with a name such as `player.resources.set`. The server
lists the operations it supports; a plugin lists the ones it needs. Canvas only lets a plugin
use operations it declared, so you can see exactly what each plugin can touch.

### Where each piece of functionality belongs

| Belongs in… | What |
|---|---|
| **The framework** | Plugin loading, switches, settings, storage, error log, compatibility, server connection, safety rules (local-only page, refusal of official service addresses). |
| **Plugins** | All features: card viewer, deck builder, test currency, energy configuration, game-file tools. |
| **The private server** | The data and the rules: which cards a player owns and at what level, currency balances, energy limits and regeneration, and the admin API that lets Canvas change them. |

---

## 5. Feasibility of the requested features

### Works now (no extra access)
- The whole framework: plugin manager, switches, settings, storage, error log, checks.
- Sandbox server with placeholder data, for writing and testing plugins today.
- Game Files Inspector: bundle list, Unity version, list of card/level/gear IDs from your own files.
- Plugins that only *show* data the server already sends through the admin API.

### Needs administrative access on the private server
The server must implement the matching operations in `ADMIN_API.md` and give you a token.
For SPPDPS this now exists: `server-extension/sppdps/` (verified on upstream commit `137fae9`).
The plugins below are written: Card Lab, Test Resources, Energy Lab. Upstream SPPDPS has no game
routes and stores no player data, so by default the extension keeps its own file, which the game
does not read. Its player-data bridge (`server-extension/sppdps/docs/BRIDGE_DESIGN.md`) connects the
plugins to a server's real records once an operator provides them.

| Feature | Operations needed |
|---|---|
| View all cards | `cards.catalog` |
| Give a test account cards it does not own | `player.cards.set` (copies) |
| Change card upgrade levels | `player.cards.set` (level) |
| Experimental decks | `player.decks.get`, `player.decks.set` |
| Configurable test currency / quantities | `player.resources.get`, `player.resources.set` |
| Remove resource restrictions | Server-side rule switches (e.g. a `server.rules.set` operation); depends on how your server enforces costs. |
| Energy limit and regeneration for an account | `player.energy.get`, `player.energy.set` |

### Cannot currently be implemented with the information available
| Feature | Why |
|---|---|
| Real card names, stats, costs, max levels | The 5.4.2 config files are encrypted. The data must come from the server (which needs it to run the game). |
| Changing in-battle energy rules (max energy, regeneration speed during a match) | **Unverified** whether battles are simulated by the client, the server, or both. If the client uses its own encrypted `SettingsCatalog`/`pvp_settings`, the server cannot change them without the client accepting server-sent rules. |
| Anything for the official servers | Out of scope by design; Canvas refuses publisher addresses. |
| Integration with your server's existing data | Its code and data model were not available to examine. |

---

## 6. Long-term structure (Phase 2)

```
 Hosts (interchangeable)          Core (Python, canvas/)                     Data
 ─────────────────────            ─────────────────────────────────────     ─────────────
 Browser page          ┐          web.py ── Host API (docs/HOST_API.md)
 Android app (WebView) ├─ pages ─►plugin_manager.py ── plugins/<id>/ (PLUGIN_API.md)
 Android overlay       │  or JSON      │ settings + storage persist
 future in-game host   ┘               ▼
                                  connectors/
                                   ├ sandbox ── sandbox_authority (sbx_ tokens) ── data/sandbox/
                                   │            sandbox_store ── game/ (catalog, economy,
                                   │                                    energy, rules)
                                   └ http_admin ── operator's tester token ── private server
```

| Layer | Rule |
|---|---|
| `canvas/game/` | Game systems as plain functions over dictionaries. No UI, no network. |
| Sandbox store + authority | The sandbox "server": an isolated world and a local token authority with the same permissions model as the SPPDPS extension. |
| Plugins | Declarative panels and actions; reach data only through declared operations. |
| Game host (`canvas/host/`) | Adapters, lifecycle, plugin permissions and compatibility for a hosted game (`ctx.host`). Only games that ship GameLink expose state; see [GAME_HOST.md](GAME_HOST.md). |
| Hosts | Show pages or render the JSON; hold no game logic. Android detection, overlay and any future in-game extension are separate pieces. |

Details: [PLUGIN_API.md](PLUGIN_API.md), [HOST_API.md](HOST_API.md), [SANDBOX.md](SANDBOX.md),
[ANDROID.md](ANDROID.md), [INTEGRATION.md](INTEGRATION.md).
