# Compatibility assessment: connecting SPPD Modder to a real Phone Destroyer client

Written December 2026 for SPPD Modder 0.3.1 (plus the unreleased battle simulator).
Scope: South Park: Phone Destroyer 5.4.2 for Android (package `com.ubisoft.dragonfire`), played on a
private server you are allowed to use. The official servers and accounts are out of scope.

Every statement is labelled:

- **[Verified]**: checked in this repository, in a public source (linked), or on the device APIs we use.
- **[Assumption]**: likely, but not checked.
- **[Unknown]**: nobody has checked it, and the answer changes the plan.

---

## Summary

1. **The game has no extension, plugin, scripting or host interface.** None is documented, and no
   public material describes one. An *in-game* SPPD Modder that the client loads is not possible
   without the rights holder adding such an interface.
2. **No supported way exposes live game state to outside tools.** No API, intent, content provider
   or broadcast exists for this. The Android overlay sees which app is in front, and nothing else.
3. **The only realistic route to real game data is the server.** Everything the client does on a
   private server passes through that server. With the operator's cooperation, the server can expose
   that data through the Canvas admin API, which SPPD Modder already speaks. That is a
   *server-side* extension, not an in-game one. To the player it can look close to one: the
   overlay above the game shows live, real account data.
4. **Today that route stops at one missing piece.** Our SPPDPS extension keeps its own player
   store, and SPPDPS does not yet store players, cards, currencies or energy. So changes made through
   Canvas on SPPDPS are **not** what the game client sees. The proof of concept below is about
   closing that gap with the operator.
5. **The local Sandbox is not the game.** It is a practice model built from fan-wiki facts plus
   labelled assumptions. Results from it, battles especially, predict nothing about the real game.

---

## 1. Documented extension, plugin or host interfaces

| Possible interface | Finding | Status |
|---|---|---|
| Official modding SDK, mod loader or scripting host | None published for Phone Destroyer. No public announcement or documentation mentions one. | [Verified] (none found in public sources; absence can't be proven completely) |
| Ubisoft modding permission programme for mobile games | None found. Ubisoft's EULA forbids reverse engineering, decompiling, derivative works, and "cheat"/"hack" programs ([EULA](https://www.ubisoft.com/legal/documents/eula/en-GB), [Terms of Use](https://www.ubisoft.com/legal/documents/termsofuse/en-US)). | [Verified] for the general documents. Which version applies to this title in your region: [Unknown] |
| Continued official development that might add one | Wikipedia reports that in June 2022 the official page announced the final card (Dr. Mephesto) and one last balance pass, after which new content ended ([Wikipedia](https://en.wikipedia.org/wiki/South_Park:_Phone_Destroyer)). | [Verified] (secondary source). Current state of the official servers: [Unknown] |
| Engine-level hooks (the game is a Unity IL2CPP build) | Unity gives *the game's developers* ways to extend the game. Third parties can use them only by modifying the client. | [Verified] that it is a Unity IL2CPP build (the Game Files plugin reads the Unity version; the SPPDPS README refers to `libil2cpp.so`). Using it is out of scope. |
| Android intents, deep links, content providers | None documented. Android lets another app check the game is installed and launch it. SPPD Modder does exactly that. | [Verified] for what we use. [Assumption] that no undocumented exported component is useful; we won't look for one by taking the APK apart. |
| Web views the server can open inside the client | Not documented. Some live-service games show news or offers as server-sent web pages, and whether this one does is unknown. If it does, the page would be server content in the client's own view, chosen and served by the operator. | [Unknown] |

**Conclusion:** no interface exists that lets SPPD Modder run *inside* the client without modifying it.

## 2. Supported mechanisms that expose game state

| Mechanism | What it gives | Status |
|---|---|---|
| Android usage access (`UsageStatsManager`) | Whether the game is in the foreground. No screen, memory, input or network access. | [Verified]. Implemented in `ForegroundTracker`/`GameWatchService` |
| Overlay window (`SYSTEM_ALERT_WINDOW`) | A separate window drawn above the game. It cannot read or change the game. | [Verified]. Implemented in `OverlayController` |
| Game's local files (`Android/data/com.ubisoft.dragonfire`) | Asset bundles and their Unity version, readable by the owner of the device. The configuration is encrypted. Android 11+ restricts other apps' access to this folder, so the plugin runs on a computer with a copy. | [Verified]. Read-only `game_files` plugin. We will not decrypt the configuration. |
| Accessibility service / screen capture | Technically could read the screen. Google Play limits accessibility to accessibility use, and both read another app's content in ways nobody authorised. | Rejected |
| Network interception (proxy, certificate bypass) | Needs the client changed to trust another certificate. | Rejected: it modifies the client |
| **The private server** | Everything the client sends and receives: account, collection, decks, currencies, and whatever the game reports about battles. | [Verified] in principle (the server *is* the other end). What SPPDPS currently implements: see §5 |

**Conclusion:** the only authorised source of real game state is the server, and only with its
operator's permission.

**Package metadata of the user's copy [Verified].** Read from the plain-text package `manifest.json`
the user supplied (December 2026). Only the declared metadata was read. The binaries, IL2CPP
metadata and signature files were not opened.

| Field | Value |
|---|---|
| Package | `com.ubisoft.dragonfire` |
| Version | 5.4.2 (version code 257) |
| SDK | min 24, target 36 |
| Splits | base plus `config.arm64_v8a` (64-bit ARM only) |
| Relevant permissions | `INTERNET`, `ACCESS_NETWORK_STATE`, `com.android.vending.CHECK_LICENSE`, `BILLING`, push messaging |

The client declares a Play licence check (`CHECK_LICENSE`). SPPD Modder does not touch it, and
whether a private-server client passes it is outside this project. The manifest declares no
exported interface meant for other apps.

## 3. SPPD Modder modules reusable without modification

| Module | Reusable as is? | Notes |
|---|---|---|
| Plugin system (`canvas/plugin_manager.py`, `plugin_api.py`, `PluginStorage`, permission checks per declared operation) | **Yes** | It doesn't care where data comes from. |
| Connector interface and `http_admin` connector, admin API v1 (`docs/ADMIN_API.md`) | **Yes** | Already built to talk to a real server, with tester tokens, limits and the sandbox-token refusal. |
| Plugins Card Lab, Test Resources, Energy Lab, Server Inspector | **Yes**, wherever the server implements their operations | Capability negotiation switches off any plugin whose operations are missing. |
| Host API levels 1–2, web pages, Android app, overlay, detection | **Yes** | The overlay is a host that loads pages; it shows server data, not game memory. |
| `canvas/game/catalog.py`, `economy.py`, `rules.py` (deck rules, upgrade costs, caps) | **Mostly**: logic yes, data no | Rules are documented facts or assumptions. A real server's own values must win (see the catalog adapter in §4). |
| `canvas/game/facts.py` | **Yes** | It is the way to keep "documented / assumed / from the server" visible. |
| `canvas/game/energy.py`, `canvas/game/combat.py`, the Sandbox store and battles | **Only as local practice tools** | They simulate. They cannot observe or steer a real battle, which runs in the client and, for PvP, between client and server. Nothing in them should be presented as the real game. |
| SPPDPS extension (`server-extension/sppdps`) | **No; it needs work** | See §5. |

## 4. Additional interfaces and adapters required

In order of need, all on the **server** side or in SPPD Modder, none in the client:

1. **Server data bridge (essential).** `CanvasStore.ts` must read and write the server's *real* player
   records through its `PlayerStore` interface, the ones the game handlers use, instead of its own
   JSON file. Until then, what Canvas changes and what the client shows are different data.
   *Owner: server operator (or us, with their approval).*
2. **Server catalogue adapter.** An admin operation (`cards.catalog` already exists) must return the cards
   the server *actually serves*, with their real ids. SPPD Modder would then prefer it to the wiki
   catalogue, mark the fact source as "server", and map wiki ids to server ids where they differ.
   *Owner: operator for the data; us for the mapping.*
3. **Read-only state operations (new, optional).** For example `player.battles.get` (results the client
   reports to the server), `server.events.get`, `player.session.get` (online or not). Proposed as admin
   API v1 additions that stay optional through capabilities. *What the client actually reports is
   [Unknown] and needs the operator's protocol knowledge.*
4. **Change notification (new, optional).** A small `GET /admin/v1/changes?since=<revision>` (long
   poll) so the overlay updates as soon as the account changes, as the Sandbox page already does.
5. **Version and compatibility handshake.** `server.info.game_version` already exists. Add a
   `client_versions` list so SPPD Modder warns when the server, client and catalogue disagree.
6. **Client-side apply rules.** The server decides when a change reaches the client. It may be at
   once, at the next sync or at the next login. This is [Unknown] for SPPDPS. The plugin UI must
   show the server's answer (e.g. `applies: "next_login"`) instead of guessing. Proposal: an optional
   `applies` field in operation results.

**Not needed, and not to be built:** client patches, injected libraries, certificate bypasses, memory
readers, accessibility or screen-reading adapters.

## 5. What needs the operator's (or the rights holder's) cooperation

| Item | Who | Why |
|---|---|---|
| Running the admin API, issuing tester tokens, choosing limits | Private-server operator | Their server and their players' data. Already supported. |
| Bridge to real player data (§4.1) | Operator | It changes their server's code. |
| Saying which operations apply when (§4.6), and what the client reports (§4.3) | Operator | Only they know their server's handlers. |
| How players' clients reach the server | Operator | **[Verified] from its README:** SPPDPS's client setup uses patches to the game's `libil2cpp.so` (license check and certificate validation) for 5.3.7. SPPD Modder does not make, distribute or apply those patches. Whether the operator's client distribution is authorised is between them and the rights holder. |
| Anything *inside* the client (a host for SPPD Modder pages) | Rights holder (Ubisoft / RedLynx) | Only they can add an extension point to their client. There is no sign they will. |
| Current SPPDPS layout | Operator / upstream | **[Verified], updated:** upstream has no `Source/Routes`, but its loader (`Handlers/Server.ts`) reads that folder and crashes without it. With the folder created, the extension loads and works (both `ts-node` and built). Full record: `server-extension/sppdps/docs/COMPATIBILITY.md`. |
| Player-data storage in SPPDPS | Upstream | **[Verified] (our own extension's header):** "SPPDPS does not yet store players, cards, currencies or energy". The last upstream commits are from June 2025 ([commits](https://github.com/NOTPIES/SPPDPS/commits/main/)). |

## 6. Proof-of-concept plan (authorised test environment)

Goal: show, on a real client connected to a private server you are allowed to use, that a change
made with an SPPD Modder plugin appears in the game. Also show the result coming back to the
overlay. Do it without touching the client.

**Prerequisites (the stop/go gate):**
- The server operator agrees in writing (a message is enough) to the test, gives you a **tester token**
  limited to one test account, and confirms the client they distribute is one they may distribute.
  You use that client unchanged and do not modify it yourself.
- One throwaway test account on that server. No official account is ever involved.

**Steps:**

| # | Step | Who | Result / measure |
|---|---|---|---|
| 0 | Re-test `server-extension/sppdps` against current upstream SPPDPS. Fix the install path (`Routes` vs `Handlers`). | Us | **Done** (Dec 2026): `tools/check-upstream.sh` passes on commit `137fae9`. The bridge and the operator test plan are in `server-extension/sppdps/docs/`. |
| 1 | List which data the server already keeps for real (account, collection, currencies, decks) and which handlers the client calls for it. | Operator, with us | A table: game data → server handler → `PlayerStore` method. |
| 2 | Build the data bridge for **one** value first: coins (`player.resources.get/set`). | Operator or us, reviewed by operator | Canvas reads the same coins the client shows. |
| 3 | End-to-end check: Test Resources plugin with the tester token sets coins; restart the game; read it in the client. | Tester | Pass/fail, plus *when* it shows up: at once, after a sync, or after a restart. Record it as the `applies` value. |
| 4 | Repeat for card levels (Card Lab) and decks. | Same | Same table, extended. |
| 5 | Catalogue adapter: server returns its real card list; SPPD Modder compares it with the wiki catalogue and reports differences. | Us + operator | Diff report; facts marked "server". |
| 6 | Overlay: point the Android overlay at the plugin pages connected to the server, with the game open. | Us | Live account data next to the running game, with no game access. Uses existing code only. |
| 7 | (Optional) Change notification and one read-only report (e.g. recent battle results), *if* step 1 shows the client sends them. | Operator + us | Overlay updates after a battle. |
| 8 | Security review: tester token limited to the test account, sandbox tokens refused, no official endpoints contacted, audit log checked. | Us | Existing security tests, plus one test against the real server. |

**Out of scope for every step:** patching or repackaging the client, certificate bypasses, decrypting
game configuration, reading game memory or screen, and any contact with official servers or accounts.

**What would change this plan:** an official statement or tool from the rights holder offering an
extension interface. If that happens, the new piece is a host adapter (Host API level 1 or 2), and
plugins and game modules stay as they are. That is why the host interface is kept separate.
