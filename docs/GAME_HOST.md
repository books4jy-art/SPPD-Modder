# Game host: architecture and proof of concept

This document covers the long-term "game host" design for SPPD Modder. It compares the Android
architectures that could be used, explains their limits, and describes the proof of concept. That proof of
concept runs against a test game we wrote ourselves, so nothing in it touches Phone Destroyer's client.

## 1. The question: can we do what Canvas for Sky does?

Canvas for Sky starts the game *inside its own app* (a virtual container) and injects code into the game
process. That is how it reaches the game's memory and functions.

**For Phone Destroyer, no.** Running the game in a container and injecting code is client modification: the
game's own code ends up running alongside code it never agreed to. That is excluded by this project's rules
(no patched, wrapped or injected client) and by the rights holder's terms. Detecting the game on the device
does not grant permission to change how it runs.

What we can build is the **cooperative** version of the same idea. A game that *chooses* to support plugins
includes a small library (GameLink) and exposes a defined interface. The host talks to it across a normal
process boundary. The test game in this repository works this way. Phone Destroyer does not include GameLink,
so for SPPD the host can only do what Android lets any app do, plus what the server operator allows.

## 2. Android architectures compared

| Approach | How it reaches the game | Isolation and process boundary | Works with an unmodified SPPD client? | Used here |
|---|---|---|---|---|
| Ordinary overlay (`SYSTEM_ALERT_WINDOW`) | It doesn't: it draws a window over other apps | Separate app and process. It cannot read another app's memory, views or files | Yes, but it only gets "is the game in front" (with usage access) | Yes (existing overlay) |
| **Cooperative SDK over a bound service (GameLink)** | The game exports a service protected by a permission. The host binds and exchanges messages | Separate processes. The game decides what it exposes, and Binder checks the caller's identity | No. The game must include the SDK | **Yes (chosen design)** |
| Content provider / broadcasts exported by the game | Same idea, with a different IPC primitive | Separate processes; permission-protected | No. The game must export them | No (Binder messages are simpler for request/response) |
| `sharedUserId` / Instrumentation | Same Linux user, or a test runner inside the target process | Only possible when both APKs are signed with the **same key** | No. We do not hold Ubisoft's signing key, and re-signing is repackaging | No |
| Virtual container (VirtualApp, Parallel-Space style; Canvas for Sky) | The host loads the game's APK into its own process | No boundary: the game runs as the host's code | Only by running the client in a modified environment | **Excluded** |
| Repackaged APK / injected `.so` / Frida gadget | Changes the game's files | None | It is a modified client | **Excluded** |
| Root, `ptrace`, Frida server, memory editors | Attaches to the running process | Breaks the OS sandbox | Needs a rooted device and modifies execution | **Excluded** |
| Accessibility service / MediaProjection | Reads the screen or UI tree, sends taps | Separate process; the user must enable it explicitly | Sees pixels or views, not game state. Most Unity games show a single surface | No (screen scraping is fragile; automating input may break server terms) |
| Server side (SPPDPS operator API) | Changes server records the client loads | Fully outside the client | Yes, **with the operator's authorization** | Yes (`ctx.server`) |

### Limits that apply whichever approach is chosen

- **App isolation.** Each Android app runs as its own Linux user with its own private files. Nothing in the
  normal SDK lets app A read app B's memory, views or private storage. An overlay is a window, not a
  window into the other app.
- **Process boundary.** Everything crosses Binder IPC as data. The host can never call a function inside
  the game, only send a message that the game's own code chooses to handle. If the game process dies,
  the link dies with it. The host notices this and marks the session `lost` (see the lifecycle below).
- **Lifecycle control.** An app may *start* another app's launcher activity. It may **not** close another
  app. `killBackgroundProcesses` only affects background processes and is not a real "close". So "close" is
  only available when the game offers it through GameLink.
- **Foreground state.** Knowing which app is in front needs the user to grant usage access
  (`PACKAGE_USAGE_STATS`). Without it the host reports "unknown". It never guesses.
- **Package visibility (Android 11+).** The host must list target packages in `<queries>` to see them at all.
- **Permission trust.** `GAME_LINK` is a `signature` permission, so only apps signed with the same key as the
  declaring app can bind. That fits a game and host from the same developer. A third-party game would need
  a different trust model, such as an allow-list of host signatures checked inside the game's service.
- **Client compatibility.** A game that does not ship GameLink gets no state, actions or events. No version
  of the host changes that.

## 3. Components

```
plugin (plugin.json + plugin.py)
   │  ctx.host  (HostAccess: declared → granted → capability check)
   ▼
GameHost  (canvas/host/runtime.py)  ── permissions.py (normal / sensitive, user grants)
   │                                 └─ compatibility (adapter versions, plugin "games", requires_host)
   ├── GameAdapter (adapters.py)     — per game: package, supported versions, capabilities + evidence,
   │     │                             and its Integration (or none)
   │     └── Integration (integration.py) → GameConnection: describe / read / write / act / events / close
   │           ├── GameLinkIntegration   (protocol.py)
   │           └── OrchardWire           (orchard_wire.py)
   ├── HostSession (lifecycle.py)    — stopped / launching / connected / running / lost; launch, attach,
   │                                   disconnect, restart, close, one automatic reconnect
   └── Platform (platforms.py)       — starts games and opens transports, nothing protocol-specific
         ├── DesktopPlatform  — runs the desktop test games as child processes (loopback sockets)
         └── AndroidPlatform  — GameHostBridge.java: package version, launch intent (+ extras), usage
                                access, GameLinkClient (bound service), WireClient (local socket)
```

- **Plugin runtime.** This is the existing PluginManager: it loads, validates, enables, disables and
  reloads plugins, and a plugin's failure is contained to that plugin. Host features are added to the
  manifest, so plugins without them are unaffected (all six included plugins still load unchanged):

  ```json
  "host_permissions": ["game.info", "game.state.read", "game.state.write", "game.actions", "game.lifecycle"],
  "games": {"testgame": ">=1.0.0, <2.0.0"},
  "requires_host": ["game.state.read"]
  ```

  A plugin whose `games` doesn't match the selected adapter or installed version, or whose `requires_host`
  capability is unavailable, is marked **incompatible** with the reason shown. It is never half-loaded.
- **Isolation.** A plugin can only reach the game through `ctx.host`, and only what it declared and you
  granted. A plugin that raises an error is put in the `error` state, and the host and other plugins keep
  running. On a computer each plugin can also run in **its own process**, with limits and a file and
  network policy (section 8). On Android plugins still run inside the app's process.
- **Host API (`ctx.host`).** `can(perm)`, `info()`, `capabilities()`, `state(keys)`, `set_state(key, value)`,
  `run(action, args)`, `events(since)`, `launch()`, `close()`, `restart()`. Each call checks, in order:
  declared in the manifest, granted by the user (sensitive permissions only), capability supported by the
  adapter, and available right now. If a check fails, the call raises a `HostAccessError` whose code says
  which one.
- **Permissions.** `game.info`, `game.state.read` and `game.events` are *normal* and allowed once declared.
  `game.state.write`, `game.actions` and `game.lifecycle` are *sensitive* and need a tick on the Diagnostics
  page. Grants are saved per plugin in the config. Undeclared permissions are always refused.
- **GameLink protocol v1.** JSON messages `{id, method, params}` → `{id, ok, result | error{code,message}}`.
  The methods are `link.hello` (identity, version, readable and writable keys with ranges, actions, events),
  `state.get`, `state.set`, `action.run`, `events.poll` and `game.close`. The game validates every
  request; the host never assumes a write succeeded without the reply.

## 4. Two integrations, one host API

To check that plugins depend on the host API and not on GameLink, there is a second fictional game,
**Pocket Orchard** (`android/orchard`, desktop twin `canvas/host/orchard_sim.py`). It uses **Orchard
Wire**, an interface designed separately from GameLink. GameLink and the first test game are
unchanged.

| | GameLink v1 (SPPD Modder Test Game) | Orchard Wire v2 (Pocket Orchard) |
|---|---|---|
| Encoding | JSON objects | Tab-separated text frames, JSON only in payloads |
| Exchange | Request → response, numbered ids, one at a time | Tagged requests, answers in any order, plus unsolicited frames |
| Android transport | Bound service (Messenger over Binder) | Abstract-namespace `LocalSocket` the game listens on while it runs |
| Who may connect (Android) | Binder enforces a `signature` permission on the service | No OS permission. The game checks the peer's uid/package and signing key itself; the host also checks who is listening, because anyone can take an abstract socket name |
| Secret | None beyond the permission (desktop: a token on the first line) | A key the host puts in the **launch intent**; every login proves it with HMAC-SHA256 over a fresh nonce |
| Discovery | `link.hello`: readable keys, writable keys with ranges, actions, events | `READY` manifest: *features* (`observe`, `command`, `feed`), fields, commands |
| Read state | `state.get` | `LOOK` |
| Change state | `state.set` within declared ranges | **Not possible** |
| Actions | `action.run` | `DO` |
| Events | Game keeps a log; host polls `events.poll {since}` | Game **pushes** `E` frames; the host keeps the buffer (lost on disconnect) |
| Close the game | `game.close` | **No quit command**: the host can only disconnect |
| Started from the home screen | GameLink still works (the service is exported) | No interface: there is no key, so nobody can log in |
| Version | Protocol 1; game 1.x supported | Wire major 2 (`orchard-wire/3` is refused as incompatible); game 2.x supported |

**What the host core sees.** Each integration turns its protocol into one `GameConnection`
(`describe`, `read`, `write`, `act`, `events`, `request_close`, `close`, `alive`). `describe()` returns
the same neutral description for both games (game id, name, version, protocol, readable, writable,
actions, events, can_close). Lifecycle, permissions, compatibility and `ctx.host` use only that.
The adapter maps the integration's own vocabulary onto host capabilities. For example, Orchard's
`feed` feature becomes `game.events`.

**What plugins see.** The same `ctx.host` calls. `Test Game Lab` no longer names a game: it requires
`game.state.read` and builds its actions from what the game describes, so it runs on both games. On
Pocket Orchard it shows no "Set a value" action, and `set_state` is refused with code `unsupported`.
A plugin that *requires* `game.state.write` is enabled for the test game and marked incompatible for
Pocket Orchard. A plugin that requires `game.events` works with both. Plugins that do not use the
host are unaffected. A plugin can still pin specific games with `"games"` when it really depends on
one game's data.

**Lifecycle with each game.** `close()` closes the test game. For Pocket Orchard it only disconnects
and the game keeps running; `capabilities()["game.close"]` tells a plugin which will happen. The
host-side `attach` and the automatic reconnect work the same for both: each opens a new connection
through the integration. For Orchard that means a new HMAC login.

### Remaining architectural limitations

- **Integrations are built into the host.** A new protocol means new Python code in `canvas/host`
  (and a transport method on each platform). There is no integration-plugin mechanism, and adding
  one would mean running third-party protocol code inside the host.
- **The capability vocabulary is fixed.** A game feature with no host capability (for example
  Orchard's per-command metadata such as `cost`) is not visible to plugins except through
  `info()["game"]`, which is free-form. Adding a capability changes the host API.
- **One game session at a time per adapter, and one selected adapter.** Plugins cannot talk to two
  games at once.
- **Value types are not described.** `writable` has ranges for numbers only; neither protocol
  describes strings, lists or units in a way the host checks.
- **Events differ in durability.** GameLink events survive a host reconnect because the game keeps
  them. Orchard events pushed while disconnected are lost. The host API hides the transport but
  not that difference.
- **Orchard's key lives in host memory.** If SPPD Modder's process restarts, it has a new key and
  cannot log in to an Orchard game it started earlier. The game must be relaunched from the host.
  GameLink has no such limit.
- **Process isolation is desktop-only and opt-in.** See section 8. On Android, plugins still run in
  the app's process with API-level isolation only.
- **Neither Android transport has run on a device yet.** Device tests are written and compile;
  see section 9 and `docs/DEVICE_TESTING.md`.
- **None of this applies to Phone Destroyer.** It has no integration, so it gets neither GameLink
  nor Orchard Wire. It stays limited to the matrix below.

## 5. Phone Destroyer capability matrix

The `sppd` adapter reports these labels exactly, and the Diagnostics page shows them:

| Capability | Status | Evidence | Notes |
|---|---|---|---|
| Installed version | Supported (Android) | **Documented** | `PackageManager` gives `versionName` for `com.ubisoft.dragonfire` |
| Launch | Supported (Android) | **Documented** | Standard launch intent |
| Foreground detection | Supported (Android, with usage access) | **Documented** | `UsageStatsManager` events; "unknown" without access |
| Close | Not supported | **Documented** | Android does not let one app close another |
| Read game state | Not supported | **Needs authorization** | The client exposes no interface. Only the rights holder could add one |
| Change game state | Not supported | **Needs authorization** | Same as above |
| Run game actions | Not supported | **Needs authorization** | Same as above |
| Game events | Not supported | **Unverified** | No exported events are known. Not investigated further, because that would mean analysing the client |
| Player data | Through the server only | **Needs authorization** | Available only through an operator-run admin API (`http_admin`) with an operator-issued tester token. The local sandbox and the mock environment do not count |

"Needs authorization" means the feature would have to come from Ubisoft (a client interface) or from the
private-server operator (server records). The host does not try to work around that.

## 6. Proof of concept: what you can try

- **Computer:** the Diagnostics page (`/integration`) → *Game host*. Pick "SPPD Modder Test Game" and press
  **launch**. The test game starts as a separate process and links with a one-time token. Enable *Test Game
  Lab* and tick its sensitive permissions. The plugin then reads coins and energy, changes them within the
  ranges the game declares, runs `play` and `pause`, and launches, restarts or closes the game. Killing the
  game process sets the session to `lost`; **attach** or **restart** recovers it.
- **Android:** install `testgame-debug.apk` and the SPPD Modder APK, both built from this repository with
  the same debug key, so the signature permission is granted. The host binds to the test game's GameLink
  service over Binder. The test game runs as its own process with its own UI.
- **Pocket Orchard:** pick it as the adapter and launch it. The Test Game Lab plugin keeps working
  without changes: it shows Orchard's fields, runs `water`/`harvest`/`plant`/`rest`, and shows
  pushed events. On Android, install `orchard-debug.apk` (same debug key) and launch it **from SPPD
  Modder**, which hands it the key.
- **Phone Destroyer selected:** version, launch and foreground work. Everything else shows as unavailable,
  with the reason from the table above.

## 7. Tests

- `tests/test_game_host.py` covers compatibility for existing plugins, version gating, permission grants,
  undeclared permissions, crash → lost → restart/attach, the link token, and the Android path with a fake
  bridge.
- `android/gamelink` → `GameLinkTest` covers protocol dispatch.
- `android/testgame` → `TestGameTest` covers the game rules and a real Binder round trip under Robolectric.
- `tests/test_game_host_orchard.py` covers the second integration: one plugin on both games, partial
  compatibility, version and capability discovery, missing permissions, unavailable capabilities
  (no write, no close), incompatible game and wire versions, wrong key, a game that stops answering,
  launch failure, crash, a dropped connection that recovers by itself, a restarted host attaching,
  and the Android path through a fake bridge.
- `android/orchard` → `OrchardTest` covers the rules, the HMAC login, frames and pushed events, and
  peer trust.
- `android/app` → `GameHostBridgeTest` covers launch extras and the wire peer check, as well as version lookup, launch, and usage access (unknown vs known).
- `tests/test_game_host_resilience.py` covers both games at once (killing one leaves the other),
  credentials that are not interchangeable, and malformed messages in both directions for both
  protocols.
- `tests/test_plugin_isolation.py` covers process isolation (section 8).
- `android/app/src/androidTest` → `GameHostDeviceTest` is the device test (section 9). **It has not
  been run.**

## 8. Plugin runtime isolation

### Options considered

| Option | What it isolates | Cost / blocker | Decision |
|---|---|---|---|
| In-process, API permissions (before) | What a plugin can *ask the host* for | A crash, hang, memory leak or `open()` in a plugin affects the whole app | Kept as the default and the Android mode |
| **Worker process per plugin** (Python subprocess) | Crashes, hangs, memory, CPU, environment, the host's memory and tokens | Process start (~50–100 ms), one IPC round trip per ctx call | **Implemented (desktop)** |
| Worker + OS sandbox (Linux namespaces / Landlock / seccomp, e.g. bubblewrap; macOS `sandbox-exec`; Windows AppContainer) | Files, network and syscalls enforced by the kernel | Platform-specific, often needs extra tools or privileges | Recommended next step; not built |
| Android `android:process=":plugins"` service | Crashes and memory, away from the UI | Needs a second Chaquopy runtime in that process; not tried | Design option |
| Android `isolatedProcess` service | No permissions, no app files, no network: the strongest Android sandbox | Chaquopy unpacks and reads Python from app storage, which an isolated process cannot read; would need packaging work. **Unverified** | Design option |
| WebAssembly / restricted interpreter | Everything | Plugins would no longer be ordinary Python; existing plugins break | Rejected (breaks the plugin API) |

### What is implemented (`canvas/isolation/`)

Process isolation is **opt-in**:
- globally: config `runtime.isolation = "process"`, or the environment variable
  `CANVAS_PLUGIN_ISOLATION=process`;
- per plugin: `"isolation": "process"` in `plugin.json`. A plugin can ask for *more* isolation, never
  less.

Where a second Python process cannot run (Android/Chaquopy), the plugin runs in-process. The plugin's
`runtime` status and the error log say so.

- **Same plugin API.** The worker loads the plugin's ordinary `CanvasPlugin` class. Its `ctx` is a
  proxy: `ctx.server`, `ctx.host`, `ctx.storage`, `ctx.log`/`warn` calls go back to the host and run
  against the host's real `PluginContext`. All the permission checks (declared server operations,
  host permissions, your grants) therefore stay in the host, and errors keep their types
  (`HostAccessError` with its code, `ActionError`, `ConnectorError`, `MissingCapability`). Only an
  allow-list of ctx members is reachable. Every bundled plugin, and the whole test suite, passes in
  both modes.
- **Explicit host and network access.** The worker holds no server token and no host objects. It
  reaches the server and the game only through `ctx`. Direct network connections are refused unless
  the manifest lists the address, e.g. `"network": ["127.0.0.1:9000"]`.
- **Restricted files.** Write access is limited to the plugin's own data folder. Read access is
  limited to the plugin's folder, its data folder, and the Python and Canvas code it needs. The
  host's `config.json` (which holds the connection token), other plugins' data, and the rest of the
  disk are refused.
- **No new processes, signals or native code.** `subprocess`, `os.fork`/`exec`/`system`, `os.kill`,
  `ctypes` and `resource` are refused.
- **Clean environment.** The worker starts with an empty environment (`python -I`), so host
  environment variables such as tokens and paths are not inherited.
- **Limits.** These are per plugin; a manifest may lower them, never raise them. The defaults:

  | Limit | Default |
  |---|---|
  | Memory (`RLIMIT_AS`) | 512 MB |
  | CPU time (`RLIMIT_CPU`) | 120 s |
  | File size | 16 MB |
  | Open files | 64 |
  | No core dumps | — |
  | Time per call | 10 s |
  | ctx calls per call | 1000 |
  | Reply size | 1 MB |

- **Startup and shutdown.**
  - Startup: init, then `on_enable`. A failure in either kills the worker and marks the plugin
    `error`, as before.
  - Shutdown: `on_disable`, then an exit message, a 2 s wait, then kill.
  - Plugin `print()` output goes to `data/plugins/<id>/worker.log`, never into the protocol.
- **Crash recovery.**
  - A worker that crashes, hangs past its time limit, runs out of memory or CPU, or sends an
    oversized reply is killed.
  - The call fails with a plain message and other plugins are untouched.
  - The plugin restarts on its next use, running `on_enable` again; its storage is kept.
  - Three crashes within five minutes switch it to `error`. Switching it on again starts fresh.
  - The call that crashed is **not** retried automatically, because it may have had side effects.

### Security considerations

- **The worker boundary is real for crashes and resources:** memory, CPU, a time limit, separate
  memory, and no tokens in the worker. It is **not** a hard boundary for files, network and
  syscalls. Those are enforced by a Python audit hook (PEP 578), which CPython documents as *not* a
  sandbox: code in the same interpreter can work around it. It stops mistakes and casual misuse.
  A deliberately hostile plugin needs the OS sandbox layer from the table above. Until then, **only
  install plugins you trust.**
- **Root.** If SPPD Modder runs as root, a plugin could raise its own kernel limits again. Don't run
  it as root.
- **Not on Windows.** There are no `resource` limits (the time limit and audit hook still apply).
- **Not on Android.** None of section 8 applies. Plugins share the app's process, files and
  permissions, so the API permission checks are the only barrier.
- **Untrusted plugins should be denied `game.lifecycle` and `game.state.write`,** whatever the
  runtime: those grants act on the game, not the plugin's own process.

## 9. Android device validation

**Status: written, compiled, not run.** This environment has no Android device, emulator or hardware
virtualization, so none of the device tests have been executed. Nothing here should be read as
verified on a phone.

- **Instrumentation tests: `GameHostDeviceTest`.** These are 12 tests run from inside SPPD Modder
  against both installed test games. They cover:
  - install and version;
  - launch through the host;
  - GameLink connect, and Orchard HMAC login;
  - state changes and events;
  - wrong key and malformed logins;
  - malformed and unknown requests;
  - a game started without a key;
  - background and reopen;
  - disconnect and reconnect;
  - a new host connection to running games;
  - force-stopped games and fresh relaunch;
  - the two games not interfering with each other.

  `android/run-device-tests.sh` installs everything and runs them. The test APK builds.
- **Manual checklist** (`docs/DEVICE_TESTING.md`, M1–M17). This covers what instrumentation
  can't:
  - the Python host on Android through the Diagnostics page;
  - killing the host process;
  - *Don't keep activities*;
  - an Orchard 3.0.0 build (`-PorchardVersion=3.0.0`);
  - an APK with a different signing key;
  - rotation;
  - the Phone Destroyer capability view.

  Every row is marked *not run*.
- **What the desktop runs cover in their place.** The same protocols and the same Python host,
  with both games as separate processes:
  - crash, hang, dropped connection, reattach;
  - wrong key and version;
  - malformed frames;
  - both games at once.

  They cannot show Android-specific behavior: Binder death notification timing, `LocalSocket`
  peer credentials, process kills under memory pressure, OEM background limits.
- **Behavior expected on a device, to confirm there:**
  - Orchard's server stops when its activity is destroyed. With *Don't keep activities* or a
    low-memory kill, the host sees `lost` and must relaunch Orchard; GameLink's bound service keeps
    the test game reachable.
  - A restarted SPPD Modder cannot reattach to an Orchard game it started earlier, because the key
    is new.

## 10. Regression results (this milestone)

| Check | Result |
|---|---|
| Python suite, default runtime | 153 tests, all pass |
| Python suite, every plugin forced in-process (`CANVAS_PLUGIN_ISOLATION=inprocess`) | 153 tests, all pass |
| Python suite, every plugin forced into its own process (`CANVAS_PLUGIN_ISOLATION=process`) | 153 tests, all pass |
| Both test games through the host (GameLink and Orchard Wire, desktop processes) | Pass (`test_game_host*.py`) |
| Existing plugins: all 6 bundled plugins enable, draw and run in both runtimes | Pass |
| Phone Destroyer reported as unsupported for state, write and actions (*needs authorization*), events *unverified*, no close | Pass (`test_game_host.py`) |
| Sandbox, admin API connector, mock environment, security tests | Pass (in the suites above) |
| SPPDPS server extension (`npm test`) | 25 tests, all pass |
| Android unit tests (Robolectric: app, gamelink, testgame, orchard) | 39 tests, all pass |
| Android builds: app, testgame, orchard, instrumentation APK | All build |
| Android device tests and manual checklist | **Not run** (no device available) |

