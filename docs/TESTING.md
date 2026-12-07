# Testing SPPD Modder

Two kinds of testing:

1. **Automated** – run on a computer, no phone needed (section 1).
2. **Manual, on a real phone** – the checklist in sections 2–9. Tick each box; if a step does
   not give the expected result, write down the step number and what happened (section 10).

---

## 1. Automated tests

| Command | Covers |
|---|---|
| `python -m unittest -v` | Card catalogue integrity (no duplicates, every field valid or flagged), documented vs assumed rules, deck restrictions, upgrades, resource limits, energy regeneration and overtime, saved-sandbox migration and damaged files, local tokens (format, hashing, tampering, expiry, revoke, regenerate), refused and malformed requests over HTTP, sandbox isolation (no network, never reaches a connected server, credentials never mixed), plugins. |
| `cd android && ./gradlew testDebugUnitTest -PbuildPython=python3.13` | Robolectric (the Android framework on a computer): game detection from usage events, button shown and removed with the game, tap / long-press / drag / Back key, position clamped and restored, rotation, permission withdrawn mid-game, preview, service restart after the app is killed, screen-off slow polling. |

What automated tests cannot prove: how a specific phone's launcher, battery saver or maker
skin treats overlays and background services, and how the real game reports itself. That is
what the manual checklist is for.

## Before you start

- Phone with Android 7.0+ (64-bit). Note the model and Android version.
- Phone Destroyer installed (package `com.ubisoft.dragonfire`). The checklist never needs you
  to log in to a server; sections 2–9 work fully offline.
- Install the newest `apk/SPPD-Modder.apk`.

## 2. Install and start

- [ ] 2.1 Install the APK. **Expected:** installs; icon *SPPD Modder* appears.
- [ ] 2.2 Open it. **Expected:** *Starting SPPD Modder…* then the plugin page within ~10 s
      (first start) or ~3 s (later).
- [ ] 2.3 Header shows *Connected: SPPD Sandbox (local, isolated)* and *tester token "local-tester"*.
- [ ] 2.4 Close the app from recent apps, open it again. **Expected:** starts normally; your
      changes from section 3 (if done) are still there.

## 3. Sandbox (offline)

- [ ] 3.1 Tap **Sandbox**. **Expected:** *Collection · 0/174 unlocked*, card grid, wallet bar.
- [ ] 3.2 Tick *Unconfirmed only*. **Expected:** 19 cards, each with a yellow **?**; open one:
      the uncertain field says *(unconfirmed)*.
- [ ] 3.3 Choose *Summoned units*. **Expected:** A Cock, Crusader, Potted Plant, Snake; opening one
      says it cannot be collected (no Unlock button).
- [ ] 3.4 Unlock 12 cards from Adventure + Sci-Fi + Neutral, build a deck in **Decks**, save.
      **Expected:** saved without warning. Add a Fantasy card: refused (*at most 2 themes*).
- [ ] 3.5 Open an unlocked card, **Upgrade**. **Expected:** level +1; coins and that theme's
      materials go down by the shown cost. Set coins to 0 with **−**: upgrade refused, nothing changes.
- [ ] 3.6 **Sandbox settings**: set a limit of 200 for Cartman Cash, save. **Expected:** cash
      shows at most 200; **+** past 200 is refused.
- [ ] 3.7 **Battle** with your deck. **Expected:** energy starts at 8, rises about 1 point per
      3 s, stops at 10. Play a card: energy drops by its cost. **Overtime on**: rises twice as fast.
- [ ] 3.8 **About the data**: lists documented, assumed and not simulated mechanics.
- [ ] 3.9 Settings labels show **WIKI** or **ASSUMED** tags.

## 4. Plugins and local tokens

- [ ] 4.1 Back to **Plugins**, switch on Test Resources; set coins to 1234. Open the Sandbox
      page. **Expected:** wallet shows 1,234 within a second.
- [ ] 4.2 **Sandbox → Access**: issue a token named *limited* with only *resources* and a
      maximum of 500. **Expected:** listed as in use; Server Inspector shows its permissions.
- [ ] 4.3 In Test Resources set coins to 501. **Expected:** refused (*cannot be above 500*). 500 works.
- [ ] 4.4 In Card Lab give a card. **Expected:** refused (*may not use player.cards.set*).
- [ ] 4.5 **Revoke** *limited*. **Expected:** the next plugin action is refused (*no sandbox token* or *revoked*).
      **Regenerate** it: works again.
- [ ] 4.6 **Connection** → *Private server admin API*, paste any token starting `sbx_`.
      **Expected:** refused: *this is a local sandbox token*. Switch back to *Sandbox*.

## 5. Overlay permissions

Open **Game overlay…** at the top of the app.

- [ ] 5.1 Phone Destroyer shows *installed*. (If not: the overlay cannot be tested.)
- [ ] 5.2 *Usage access: needed* → **Grant usage access** → find SPPD Modder → allow → Back.
      **Expected:** *granted*.
- [ ] 5.3 Same for *Display over other apps*. **Expected:** *granted*; the switch becomes usable.
- [ ] 5.4 Android 13+: a notification permission prompt appears once; allow it.
- [ ] 5.5 Switch on *Show the SPPD Modder menu over Phone Destroyer*. **Expected:** a
      notification *SPPD Modder overlay is on*.
- [ ] 5.6 **Show the menu button now (preview)**. **Expected:** home screen with the yellow **SP**
      button; it disappears after about 1 minute.

## 6. Game detection

- [ ] 6.1 Open Phone Destroyer. **Expected:** the SP button appears within ~2 s.
- [ ] 6.2 Press Home. **Expected:** the button disappears within ~2 s.
- [ ] 6.3 Open the game from recent apps. **Expected:** the button is back.
- [ ] 6.4 Switch to another app and back to the game. **Expected:** gone in the other app, back in the game.
- [ ] 6.5 Turn the screen off and on while in the game. **Expected:** after unlocking into the
      game, the button is back (within ~5 s).
- [ ] 6.6 In **Game overlay…** → *Testing*: *Detection running: yes*, and after 6.1 the app in
      front was `com.ubisoft.dragonfire`.

## 7. Panel

- [ ] 7.1 Tap SP. **Expected:** a panel with the page chosen in settings (default Card Lab), the
      game visible around it.
- [ ] 7.2 Change the page in the panel's list. **Expected:** loads; reopening the panel later
      shows this page again.
- [ ] 7.3 Type in a text field (e.g. Test Resources amount). **Expected:** keyboard appears and typing works.
- [ ] 7.4 Tap **✕**. **Expected:** panel closes, button stays. Tap SP again: opens.
- [ ] 7.5 Press Back while the panel is open. **Expected:** panel closes (or goes back a page first).
- [ ] 7.6 Tap the game outside the panel. **Expected:** the game reacts; the panel stays.
- [ ] 7.7 **Full app**. **Expected:** SPPD Modder opens on the same page; the button disappears
      (the game is no longer in front). Return to the game: the button is back.
- [ ] 7.8 Turn on *Open the menu panel as soon as the game starts*, restart the game.
      **Expected:** the panel opens by itself.

## 8. Drag, hide, restore

- [ ] 8.1 Drag SP to another place. **Expected:** follows the finger, does not open the panel.
- [ ] 8.2 Drag it past every edge. **Expected:** stops at the screen edge, never off screen.
- [ ] 8.3 Leave and reopen the game. **Expected:** the button is where you left it.
- [ ] 8.4 Long-press SP. **Expected:** message *hidden until the game is opened again*; button gone.
- [ ] 8.5 Leave the game and open it again. **Expected:** the button is back.
- [ ] 8.6 **Reset menu button position** in settings. **Expected:** next time it is at the left edge.

## 9. Restart, rotation, unexpected closing

- [ ] 9.1 Rotate the phone while the button is shown (if the game rotates). **Expected:** the
      button stays on screen.
- [ ] 9.2 Rotate with the panel open. **Expected:** the panel resizes (narrower in landscape)
      and stays usable.
- [ ] 9.3 Swipe SPPD Modder away in recent apps while the overlay is on, then open the game.
      **Expected:** detection keeps working (the notification is still shown).
- [ ] 9.4 Restart the phone, open SPPD Modder once, then the game. **Expected:** works without
      switching the overlay on again.
- [ ] 9.5 While the game is open, force-stop it (*Settings → Apps → Phone Destroyer → Force stop*).
      **Expected:** the button is gone when you are back outside the game.
- [ ] 9.6 While the button is shown, withdraw *Display over other apps* in Android settings.
      **Expected:** no crash; the notification says *Paused: display over other apps is off*.
      Grant it again: detection resumes.
- [ ] 9.7 Notification → **Turn off**. **Expected:** notification gone; no button in the game;
      the switch in **Game overlay…** is off.

## 10. Reporting a problem

Note: phone model, Android version, SPPD Modder version (bottom of the plugin page), the step
number, what you expected and what happened. Include the *Testing* lines from **Game overlay…**
and, if there is one, the text in the plugin page's *Error log*.

## Known limitations

See *Known limitations* in the [README](../README.md#known-limitations). In short: game data is
from the fan wiki and partly assumed; the overlay is a separate window, not part of the game;
phone makers' battery and pop-up settings can block overlays.
