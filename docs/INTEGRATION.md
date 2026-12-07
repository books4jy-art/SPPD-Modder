# Investigation: extension interfaces and authorised client integration

Question: is there a documented way for SPPD Modder to appear *inside* South Park: Phone
Destroyer (package `com.ubisoft.dragonfire`, 5.4.2), like Canvas does in Sky?

## Findings

| Route | Status |
|---|---|
| A documented modding, plugin or scripting interface in the game | **None found.** No SDK, mod loader or scripting host is published for Phone Destroyer, and the 5.4.2 configuration files are encrypted. |
| A documented intent or deep-link API for other apps | **None documented.** Android lets the app check the game is installed and launch it; that is all SPPD Modder uses. |
| A server-driven UI the game shows (e.g. web views from the server) | **Unknown.** Not documented; would only ever show what the private server sends, under its operator's control. |
| Android overlay window (`SYSTEM_ALERT_WINDOW`) | **Available, implemented.** A separate window above the game; no access to the game's screen, memory or input. |
| Foreground app detection (usage access) | **Available, implemented.** Says which app is in front, nothing more. |
| Accessibility services | Not used. They can read and operate other apps' screens; that is far beyond a menu button and Android restricts them to accessibility uses. |
| Android Game Mode / game dashboard | Only the game itself (or the system) can use these; no third-party extension point. |
| Modified, repackaged or injected game client | **Not part of this project.** It would mean changing someone else's app without a licence to do so. |

## What "authorised client integration" would need

An in-game SPPD Modder needs a host *inside* the client that someone with the rights to the
client provides, for example:

1. the game's developer shipping an extension or scripting environment, or
2. a private-server operator distributing a client they are authorised to distribute, which
   includes such an environment.

Neither exists today. If one appears, it needs to provide either a web view that can load a
local page (Host API level 1) or a way to make HTTP requests and draw simple forms and tables
(level 2). See [HOST_API.md](HOST_API.md).

## How the project stays ready for it

- Game rules are in `canvas/game/` (no UI), server access goes through named operations with
  permission checks, and plugins return data rather than UI ([PLUGIN_API.md](PLUGIN_API.md)).
- Every front end (browser, Android app, overlay) is a host that loads the same pages. The
  overlay code (`android/.../OverlayController.java`) only knows page addresses; replacing it
  with an in-game host means writing a new host, not changing plugins.
- Detection (`ForegroundTracker`, `GameWatchService`), the overlay (`OverlayController`) and
  any future in-game extension are separate pieces: detecting that the game is open grants no
  access to the game.

See also [REAL_CLIENT_ASSESSMENT.md](REAL_CLIENT_ASSESSMENT.md): what it would take to connect
SPPD Modder to a real client on a private server, and a proof-of-concept plan.
