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
is included automatically.

The GitHub Actions workflow `.github/workflows/android.yml` builds the same APK on every push;
download it from the workflow run's *Artifacts*.
