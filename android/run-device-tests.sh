#!/usr/bin/env bash
# Runs the game-host device tests on a connected Android device or emulator (adb devices).
# Builds and installs both test games and SPPD Modder from this checkout, so all three are
# signed with the same debug key, then runs GameHostDeviceTest. Results:
#   app/build/outputs/androidTest-results/connected/  and  app/build/reports/androidTests/
#
#   ./run-device-tests.sh                 # all device tests
#   ./run-device-tests.sh --orchard-3     # also install a Pocket Orchard 3.0.0 build afterwards,
#                                         # for the manual "unsupported version" check
set -euo pipefail
cd "$(dirname "$0")"
ADB="${ANDROID_HOME:-/opt/android-sdk}/platform-tools/adb"
if ! "$ADB" get-state >/dev/null 2>&1; then
  echo "No device or emulator connected (adb get-state failed). Nothing was tested." >&2
  exit 2
fi
./gradlew --no-daemon :testgame:installDebug :orchard:installDebug
./gradlew --no-daemon :app:connectedDebugAndroidTest \
  -Pandroid.testInstrumentationRunnerArguments.class=io.github.sppdmodder.GameHostDeviceTest
# connectedDebugAndroidTest uninstalls SPPD Modder afterwards; put it back for the manual checklist.
./gradlew --no-daemon :app:installDebug
if [[ "${1:-}" == "--orchard-3" ]]; then
  ./gradlew --no-daemon :orchard:installDebug -PorchardVersion=3.0.0
fi
echo "Device tests finished. Continue with the manual checklist in docs/DEVICE_TESTING.md."
