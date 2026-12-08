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
   ├── GameAdapter (adapters.py)     — per game: package, supported versions, capabilities + evidence
   ├── HostSession (lifecycle.py)    — stopped / launching / connected / running / lost; launch, attach,
   │                                   restart, close, one automatic reconnect
   └── Platform (platforms.py)
         ├── DesktopPlatform  — runs the test game as a child process; GameLink over loopback + token
         └── AndroidPlatform  — GameHostBridge.java: package version, launch intent, usage access,
                                GameLinkClient (bound Messenger service, signature permission)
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
- **Isolation.** Plugins run inside the Canvas process. They are isolated at the API level: a plugin can
  only reach the game through `ctx.host`, and only what it declared and you granted. A plugin that raises
  an error is put in the `error` state, and the host and other plugins keep running. OS-level isolation
  (running each plugin in an Android `isolatedProcess` service with no permissions) is possible later.
  It would cost an IPC hop per call and is not part of this proof of concept.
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

## 4. Phone Destroyer capability matrix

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

## 5. Proof of concept: what you can try

- **Computer:** the Diagnostics page (`/integration`) → *Game host*. Pick "SPPD Modder Test Game" and press
  **launch**. The test game starts as a separate process and links with a one-time token. Enable *Test Game
  Lab* and tick its sensitive permissions. The plugin then reads coins and energy, changes them within the
  ranges the game declares, runs `play` and `pause`, and launches, restarts or closes the game. Killing the
  game process sets the session to `lost`; **attach** or **restart** recovers it.
- **Android:** install `testgame-debug.apk` and the SPPD Modder APK, both built from this repository with
  the same debug key, so the signature permission is granted. The host binds to the test game's GameLink
  service over Binder. The test game runs as its own process with its own UI.
- **Phone Destroyer selected:** version, launch and foreground work. Everything else shows as unavailable,
  with the reason from the table above.

## 6. Tests

- `tests/test_game_host.py` covers compatibility for existing plugins, version gating, permission grants,
  undeclared permissions, crash → lost → restart/attach, the link token, and the Android path with a fake
  bridge.
- `android/gamelink` → `GameLinkTest` covers protocol dispatch.
- `android/testgame` → `TestGameTest` covers the game rules and a real Binder round trip under Robolectric.
- `android/app` → `GameHostBridgeTest` covers version lookup, launch, and usage access (unknown vs known).
