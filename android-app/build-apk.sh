#!/usr/bin/env bash
set -euo pipefail

# Build and sign the lightweight SDA Trusted Web Activity APK directly using
# Android SDK build tools (aapt2 + javac + d8 + zipalign + apksigner).
# Zero Maven/Gradle network downloads required.

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
SDK_ROOT="${ANDROID_HOME:-/opt/android-sdk}"
BUILD_TOOLS="${SDK_ROOT}/build-tools/35.0.0"
ANDROID_JAR="${SDK_ROOT}/platforms/android-35/android.jar"
OUT_DIR="${SCRIPT_DIR}/build/direct"
APP_MAIN="${SCRIPT_DIR}/app/src/main"
APK_NAME="SDA-Study-Discovery-AI.apk"

KEYSTORE_PATH="${SDA_KEYSTORE_PATH:-}"
STORE_PW="${SDA_STORE_PASSWORD:-}"
KEY_ALIAS="${SDA_KEY_ALIAS:-sda_release}"
KEY_PW="${SDA_KEY_PASSWORD:-$STORE_PW}"

if [[ -z "$KEYSTORE_PATH" || ! -f "$KEYSTORE_PATH" || -z "$STORE_PW" ]]; then
  echo "ERROR: Set SDA_KEYSTORE_PATH and SDA_STORE_PASSWORD before building release APK." >&2
  exit 1
fi

rm -rf "$OUT_DIR"
mkdir -p "$OUT_DIR/gen" "$OUT_DIR/classes" "$OUT_DIR/dex" "$OUT_DIR/compiled_res"

echo "1/6 Compiling resources with aapt2..."
"$BUILD_TOOLS/aapt2" compile --dir "$APP_MAIN/res" -o "$OUT_DIR/compiled_res/res.zip"

echo "2/6 Linking APK resources & generating R.java..."
"$BUILD_TOOLS/aapt2" link \
  -o "$OUT_DIR/unaligned.apk" \
  -I "$ANDROID_JAR" \
  --manifest "$APP_MAIN/AndroidManifest.xml" \
  --java "$OUT_DIR/gen" \
  --min-sdk-version 23 \
  --target-sdk-version 35 \
  "$OUT_DIR/compiled_res/res.zip"

echo "3/6 Compiling Java sources..."
javac -source 17 -target 17 \
  -classpath "$ANDROID_JAR" \
  -d "$OUT_DIR/classes" \
  "$OUT_DIR/gen/run/cloud/sda_kd/app/R.java" \
  "$APP_MAIN/java/run/cloud/sda_kd/app/MainActivity.java"

echo "4/6 Converting bytecode to classes.dex with d8..."
"$BUILD_TOOLS/d8" --release --min-api 23 --lib "$ANDROID_JAR" --output "$OUT_DIR/dex" \
  $(find "$OUT_DIR/classes" -name '*.class')

echo "5/6 Packaging & zipaligning APK..."
python3 - <<PY
import zipfile
with zipfile.ZipFile("${OUT_DIR}/unaligned.apk", "a", compression=zipfile.ZIP_DEFLATED) as zf:
    zf.write("${OUT_DIR}/dex/classes.dex", "classes.dex")
PY
"$BUILD_TOOLS/zipalign" -f -p 4 "$OUT_DIR/unaligned.apk" "$OUT_DIR/aligned.apk"

echo "6/6 Signing & verifying ${APK_NAME}..."
"$BUILD_TOOLS/apksigner" sign \
  --ks "$KEYSTORE_PATH" \
  --ks-key-alias "$KEY_ALIAS" \
  --ks-pass "pass:$STORE_PW" \
  --key-pass "pass:$KEY_PW" \
  --v1-signing-enabled true \
  --v2-signing-enabled true \
  --v3-signing-enabled true \
  --out "$OUT_DIR/$APK_NAME" \
  "$OUT_DIR/aligned.apk"

"$BUILD_TOOLS/apksigner" verify --print-certs "$OUT_DIR/$APK_NAME"
ls -lh "$OUT_DIR/$APK_NAME"
