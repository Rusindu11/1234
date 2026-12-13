#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
TOOLS=${TOOLS:-${ANDROID_HOME:-}/build-tools/34.0.0}
JAR=${JAR:-${ANDROID_HOME:-}/platforms/android-34/android.jar}
export PATH="$TOOLS:$PATH"
mkdir -p build
rm -rf build/classes build/base.apk build/aligned.apk
mkdir build/classes
node --test tests/model.test.js
javac -encoding UTF-8 -d build src/Binance.java tests/Check.java
java -cp build lk.pulse.spot.Check
aapt2 compile --dir res -o build/res.zip
aapt2 link -I "$JAR" --manifest AndroidManifest.xml -A web -o build/base.apk build/res.zip
javac -encoding UTF-8 --release 8 -cp "$JAR" -d build/classes src/*.java
d8 --min-api 28 --lib "$JAR" --output build build/classes/lk/pulse/spot/*.class
zip -qj build/base.apk build/classes.dex
zipalign -f 4 build/base.apk build/aligned.apk
umask 077
if [ ! -s build/local.jks ]; then
  openssl rand -hex 24 > build/password
  keytool -genkeypair -keystore build/local.jks -storepass:file build/password -alias pulse -keyalg RSA -keysize 3072 -validity 10000 -dname 'CN=Pulse Local Build'
fi
apksigner sign --ks build/local.jks --ks-pass file:build/password --out Pulse.apk build/aligned.apk
apksigner verify --verbose Pulse.apk
chmod 644 Pulse.apk
sha256sum Pulse.apk
