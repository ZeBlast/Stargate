#!/bin/sh
# Builds Stargate.apk without Gradle: aapt2, javac, dx, zipalign, apksigner.
#   ANDROID_JAR   android.jar for API 34 (from the SDK platform, or Robolectric's android-all-14 jar)
#   BUILD_TOOLS   folder with aapt2, dx (or d8), zipalign, apksigner
#   KEYSTORE      signing keystore (made on first run if missing), KEY_PASS its password
set -e
cd "$(dirname "$0")"
: "${ANDROID_JAR:?set ANDROID_JAR to android.jar for API 34}"
BT=${BUILD_TOOLS:-/usr/lib/android-sdk/build-tools/29.0.3}
KEYSTORE=${KEYSTORE:-build/stargate-release.jks}
KEY_PASS=${KEY_PASS:-change-me}
rm -rf build/out && mkdir -p build/out/classes build/out/gen
aapt2 compile --dir res -o build/out/res.zip
aapt2 link -I "$ANDROID_JAR" --manifest AndroidManifest.xml --java build/out/gen -o build/out/base.apk build/out/res.zip \
  --min-sdk-version 26 --target-sdk-version 34
javac -nowarn --release 8 -encoding UTF-8 -cp "$ANDROID_JAR" -d build/out/classes $(find src build/out/gen -name '*.java')
if [ -x "$BT/d8" ]; then
  "$BT/d8" --min-api 26 --lib "$ANDROID_JAR" --output build/out $(find build/out/classes -name '*.class')
else
  "$BT/dx" --dex --min-sdk-version=26 --output=build/out/classes.dex build/out/classes 2>/dev/null \
    || "$BT/dx" --dex --min-api 26 --output=build/out/classes.dex build/out/classes
fi
cp build/out/base.apk build/out/unsigned.apk
(cd build/out && zip -q -j unsigned.apk classes.dex)
zipalign -p -f 4 build/out/unsigned.apk build/out/aligned.apk
if [ ! -f "$KEYSTORE" ]; then
  keytool -genkeypair -keystore "$KEYSTORE" -storepass "$KEY_PASS" -keypass "$KEY_PASS" -alias stargate \
    -keyalg EC -groupname secp256r1 -validity 10000 -dname "CN=Stargate (sideloaded)" >/dev/null
fi
apksigner sign --ks "$KEYSTORE" --ks-pass "pass:$KEY_PASS" --key-pass "pass:$KEY_PASS" --out build/Stargate.apk build/out/aligned.apk
apksigner verify --print-certs build/Stargate.apk | head -3
echo "Built build/Stargate.apk"
