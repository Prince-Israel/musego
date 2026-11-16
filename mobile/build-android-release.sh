#!/usr/bin/env bash
# Builds the signed Play Store bundle (.aab). First run creates your upload keystore. KEEP IT SAFE: losing it means you can't update the app.
set -e
cd "$(dirname "$0")/android"
export ANDROID_HOME="${ANDROID_HOME:-$HOME/Library/Android/sdk}"
if [ ! -f keystore.properties ]; then
  echo "Creating an upload keystore (musego-upload.jks). Choose a strong password and remember it."
  read -r -s -p "Keystore password: " PW; echo
  keytool -genkeypair -v -keystore musego-upload.jks -alias musego -keyalg RSA -keysize 2048 -validity 10000 -storepass "$PW" -keypass "$PW"
  printf 'storeFile=../musego-upload.jks\nstorePassword=%s\nkeyAlias=musego\nkeyPassword=%s\n' "$PW" "$PW" > keystore.properties
  chmod 600 keystore.properties
fi
./gradlew bundleRelease
echo "Upload this file to Play Console: $(pwd)/app/build/outputs/bundle/release/app-release.aab"
