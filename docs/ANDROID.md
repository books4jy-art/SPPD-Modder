# SPPD Modder on Android

## Install

1. Download `apk/SPPD-Modder.apk` from this repository onto the phone.
2. Open it. Android asks to allow installing apps from that source (browser or file manager):
   allow it, then install.
3. Open **SPPD Modder**. The first start takes a few seconds while it unpacks.

Needs Android 7.0 or newer on a 64-bit (arm64) phone. Emulators on PCs (x86_64) also work.

## What it is

- The same Canvas plugin manager as the computer version, with all plugins: Server Inspector,
  Game Files Inspector, Card Lab, Test Resources, Energy Lab.
- It runs Python inside the app (via Chaquopy) and shows the page in the app window.
- The page listens only on the phone itself (127.0.0.1, a random port) and needs a random key
  created each time the app starts, so other apps on the phone cannot use it.
- It starts in **Sandbox** mode with practice data. To use your server: **Connection** →
  *Private server admin API* (see `server-extension/sppdps/README.md`).
- It does not touch the game app. Publisher addresses are refused, as on the computer.

## Game detection and overlay (optional)

Tap **Game overlay…** at the top of the app.

1. **Usage access** – lets SPPD Modder notice when Phone Destroyer (`com.ubisoft.dragonfire`)
   is in front. Grant it in the Android screen that opens.
2. **Display over other apps** – lets it draw the menu button.
3. Tick **Show the SPPD Modder menu over Phone Destroyer**. A notification shows while it is
   watching; its *Turn off* button stops it.

While the game is in front, a yellow **SP** button floats over it:

- tap: open or close the menu panel (the plugin pages and sandbox, in compact form);
- drag: move it (the position is remembered);
- long-press: hide it until the game is opened again;
- in the panel: choose the page (remembered as the default), **Full app**, **✕** to close.

When you leave the game the button and panel disappear and the phone is back to normal.
Settings: open the panel straight away when the game starts, default page, reset position.

What it is and is not: the overlay is a separate window drawn by Android on top of the game.
It does not run inside the game, cannot read its screen or memory and changes nothing in it.
Plugins still act through the sandbox or your server's tester token. It is one front end; see
[HOST_API.md](HOST_API.md) and [INTEGRATION.md](INTEGRATION.md).

Reliability details:

- The button always stays on screen: positions saved in the other orientation are pulled back,
  and the panel resizes when the phone rotates. **Back** closes the panel.
- If a permission is withdrawn while it runs, nothing crashes: the notification says
  *Paused: …* and detection resumes when the permission is granted again.
- With the screen off, detection checks every 5 s instead of every 1.2 s to save battery.
- Switching the overlay off (in the app or the notification's *Turn off*) stops the background
  service completely.
- **Testing** section in *Game overlay…*: *Show the menu button now* (1-minute preview without
  the game) and what detection last saw. The step-by-step phone checklist is
  [TESTING.md](TESTING.md).

Tested with Robolectric (the Android framework running on a computer), not yet on a physical
phone. Some phone makers (e.g. Xiaomi "Display pop-up windows", battery savers) add their own
switches that can stop overlays or background services: allow them for SPPD Modder if the
button does not appear.

## Limits

- **Game Files Inspector:** Android does not let other apps read
  `Android/data/com.ubisoft.dragonfire`, so this plugin cannot read the game's files on the phone.
  Use it on a computer. UnityPy is not included in the app.
- **Your own plugins:** the app's plugin folder is replaced when the app is updated. To add a
  plugin permanently, put it in `plugins/` in this repository and rebuild the app.
- The APK in `apk/` is signed with a development (debug) key. Android treats an app signed with a
  different key as a different app: if you later build and sign it yourself, uninstall this one
  first (your settings in the app are lost).

## Build it yourself

Needs JDK 17+, the Android SDK (platform 35, build-tools 35) and Python 3.13.

```bash
cd android
```

```bash
./gradlew assembleDebug -PbuildPython=python3.13
```

The APK is written to `android/app/build/outputs/apk/debug/app-debug.apk`. The build packs
`canvas.py`, `canvas/` and `plugins/` from the repository root into the app, so any change there
is included automatically. Tests for the Android code (Robolectric, no emulator): `./gradlew testDebugUnitTest -PbuildPython=python3.13`.

The GitHub Actions workflow `.github/workflows/android.yml` builds the same APK on every push;
download it from the workflow run's *Artifacts*.
