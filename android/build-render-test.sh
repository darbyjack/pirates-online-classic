#!/usr/bin/env bash
# Build the Phase 4 rendering regression APK (minimal Panda3D scenes
# from render_test.py) with a patched (or stock) Android wheel.
#
# Usage:
#   android/build-render-test.sh --abi x86_64|arm64-v8a
#                                [--panda-wheel FILE]
# Output: dist/android/render-test-<abi>.apk (signed dev key).
# The app renders the case grid, saves render-test.png into the app
# files dir after ~1.5 s, and exits.  Pull it with:
#   adb shell run-as online.piratesclassic.androiddev cp files/render-test.png /sdcard/
#   adb pull /sdcard/render-test.png
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
ABI="x86_64"
PANDA_WHEEL=""
while [[ $# -gt 0 ]]; do
    case "$1" in
        --abi) ABI="$2"; shift 2 ;;
        --panda-wheel) PANDA_WHEEL="$2"; shift 2 ;;
        *) echo "Unknown argument: $1" >&2; exit 2 ;;
    esac
done
case "$ABI" in
    arm64-v8a) WHEEL_NAME="panda3d-1.11.0-cp313-cp313-android_arm64.whl"
               WHEEL_SHA="7c72074c16224c1a9f3de8bdca10388ef5d573ae9b8bf368588d4bea1319fc03" ;;
    x86_64)    WHEEL_NAME="panda3d-1.11.0-cp313-cp313-android_x86_64.whl"
               WHEEL_SHA="98c76ea46bc44284896f4c042f0d1e7fb3b2de1ab2d921629dea3f7b4aa88d0a" ;;
    *) echo "Unsupported ABI: $ABI" >&2; exit 2 ;;
esac

ANDROID_SDK_ROOT="${ANDROID_SDK_ROOT:-${ANDROID_HOME:-$HOME/Android/Sdk}}"
if [[ -z "${JAVA_HOME:-}" ]] || ! "$JAVA_HOME/bin/java" -version 2>&1 | rg -q 'version "17\.'; then
    echo "Set JAVA_HOME to a JDK 17 installation." >&2
    exit 2
fi
export ANDROID_HOME="$ANDROID_SDK_ROOT"
export ANDROID_NDK_HOME="$ANDROID_SDK_ROOT/ndk/29.0.14206865"
export ANDROID_NDK_ROOT="$ANDROID_NDK_HOME"

CACHE="${POC_ANDROID_CACHE:-${HOME:?}/.cache/poc-android-classic}"
mkdir -p "$CACHE/wheels/stock" "$CACHE/wheels/patched" "$ROOT/dist/android"
if [[ -n "$PANDA_WHEEL" ]]; then
    SRC_WHEEL="$(realpath "$PANDA_WHEEL")"
    DST_WHEEL="$CACHE/wheels/patched/$WHEEL_NAME"
    if [[ "$SRC_WHEEL" != "$(realpath -m "$DST_WHEEL")" ]]; then
        cp -f "$SRC_WHEEL" "$DST_WHEEL"
    fi
    WHEELDIR="$CACHE/wheels/patched"
    echo "Using patched Panda wheel: $DST_WHEEL (sha256 $(sha256sum "$DST_WHEEL" | cut -d' ' -f1))"
else
    WHEEL="$CACHE/wheels/stock/$WHEEL_NAME"
    if [[ ! -f "$WHEEL" ]] || [[ "$(sha256sum "$WHEEL" | cut -d' ' -f1)" != "$WHEEL_SHA" ]]; then
        curl --fail --location --retry 3 "https://rdb.name/$WHEEL_NAME" -o "$WHEEL"
    fi
    echo "$WHEEL_SHA  $WHEEL" | sha256sum --check --status
    WHEELDIR="$CACHE/wheels/stock"
fi

REQUIREMENTS="$CACHE/requirements-render-test-$ABI.txt"
printf '%s\n' "--no-index" "--find-links=$WHEELDIR" 'panda3d==1.11.0' > "$REQUIREMENTS"
export POC_ANDROID_REQUIREMENTS_PATH="$REQUIREMENTS"
export POC_ANDROID_ABIS="$ABI"

STAGE_WORK="$CACHE/render-stage-$ABI"
rm -rf "$STAGE_WORK"
STAGE="$STAGE_WORK/stage"
mkdir -p "$STAGE"
cp "$ROOT/android/render_test.py" "$STAGE/render_test.py"
cp "$ROOT/android/setup-render-test.py" "$STAGE/setup.py"
cp "$ROOT/ios/game/AppIcon.png" "$STAGE/AppIcon.png"
sed -e 's/poc-android-smoke/poc_render_test/g' \
    -e 's/poc_android_smoke/poc_render_test/g' \
    "$ROOT/android/AndroidManifest.xml" > "$STAGE/AndroidManifest.xml"
cd "$STAGE"

BUILD_START="$(date +%s)"
uv run --python 3.13.15 --with-requirements "$ROOT/android/requirements-host.lock" \
    python setup.py bdist_apps
BUILD_END="$(date +%s)"

AAB_RAW="$(find "$STAGE/dist" -maxdepth 1 -name '*_android.aab' -print -quit)"
if [[ -z "$AAB_RAW" || ! -f "$AAB_RAW" ]]; then
    echo "Panda3D did not produce an Android App Bundle." >&2
    exit 1
fi
AAB="$STAGE/dist/fixed.aab"
python3 "$ROOT/android/fixup_aab.py" "$AAB_RAW" "$AAB"

BUNDLETOOL="$CACHE/bundletool-all-1.18.3.jar"
BUNDLETOOL_SHA=a099cfa1543f55593bc2ed16a70a7c67fe54b1747bb7301f37fdfd6d91028e29
if [[ ! -f "$BUNDLETOOL" ]] || [[ "$(sha256sum "$BUNDLETOOL" | cut -d' ' -f1)" != "$BUNDLETOOL_SHA" ]]; then
    curl --fail --location --retry 3 \
      https://github.com/google/bundletool/releases/download/1.18.3/bundletool-all-1.18.3.jar \
      -o "$BUNDLETOOL"
fi
echo "$BUNDLETOOL_SHA  $BUNDLETOOL" | sha256sum --check --status

KEYSTORE="$CACHE/android-dev.jks"
SAFE_ABI="${ABI//-/}"
APKS="$ROOT/dist/android/render-test-$ABI.apks"
APK="$ROOT/dist/android/render-test-$ABI.apk"
"$JAVA_HOME/bin/java" -jar "$BUNDLETOOL" build-apks \
    --bundle "$AAB" --output "$APKS" --mode universal --overwrite \
    --ks "$KEYSTORE" --ks-key-alias poc-android-dev \
    --ks-pass pass:poc-android-dev --key-pass pass:poc-android-dev
unzip -p "$APKS" universal.apk > "$APK"
"$ANDROID_SDK_ROOT/build-tools/36.0.0/apksigner" verify --verbose "$APK" >/dev/null

printf 'APK=%s\nAPK_SHA256=%s\nAPK_SIZE_BYTES=%s\nABI=%s\nBUILD_SECONDS=%s\n' \
    "$APK" "$(sha256sum "$APK" | cut -d' ' -f1)" "$(stat -c '%s' "$APK")" "$ABI" \
    "$((BUILD_END - BUILD_START))"
