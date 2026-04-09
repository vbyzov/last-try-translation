#!/bin/bash
set -e

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
SDK="/opt/homebrew/share/android-commandlinetools"
PLATFORM="$SDK/platforms/android-32/android.jar"
BUILD_TOOLS="$SDK/build-tools/35.0.1"
SIGNING_DIR="$SCRIPT_DIR/../signing"
KEYSTORE="$SIGNING_DIR/debug.keystore"

export JAVA_HOME="/opt/homebrew/opt/openjdk"
export PATH="$JAVA_HOME/bin:$BUILD_TOOLS:$PATH"

cd "$SCRIPT_DIR"

echo "=== Compiling Java ==="
mkdir -p build/classes
javac -source 11 -target 11 \
    -classpath "$PLATFORM" \
    -d build/classes \
    src/com/zeekr/langset/MainActivity.java

echo "=== Converting to DEX ==="
mkdir -p build/dex
d8 --output build/dex \
    --min-api 32 \
    build/classes/com/zeekr/langset/*.class

echo "=== Creating APK ==="
aapt2 link \
    -o build/langset-unsigned.apk \
    --manifest AndroidManifest.xml \
    -I "$PLATFORM" \
    --min-sdk-version 32 \
    --target-sdk-version 32 \
    -v

# Add DEX to APK
cd build
cp langset-unsigned.apk langset-withdex.apk
# Use jar to add dex
cp dex/classes.dex .
jar uf langset-withdex.apk classes.dex
rm classes.dex
cd ..

echo "=== Aligning ==="
zipalign -f 4 build/langset-withdex.apk build/langset-aligned.apk

echo "=== Signing ==="
apksigner sign \
    --ks "$KEYSTORE" \
    --ks-pass pass:android \
    --ks-key-alias androiddebugkey \
    --key-pass pass:android \
    --out build/langset.apk \
    build/langset-aligned.apk

echo "=== Done ==="
echo "APK: build/langset.apk"
ls -la build/langset.apk
