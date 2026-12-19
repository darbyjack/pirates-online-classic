#!/usr/bin/env bash
# Build patched Panda3D Android wheels (arm64 + x86_64) from source.
#
# Reproduces the wheels used for the Phase 2/3 game APKs (plus the
# Phase 5 rendering fixes, in android/patches/):
#   panda/src/androiddisplay   multitouch poc-touch-* contract, stable
#                              primary-pointer tracking, cancel semantics,
#                              final-coordinate correction on primary
#                              release, POC_ANDROID_FILES_DIR before
#                              Python starts
#   panda/src/downloader       getaddrinfo flags that bionic accepts
#   panda/src/glstuff          luminance/BGRA textures upload as RGBA on ES;
#                              GLES2 munger decomposes indexed multi-strip
#                              tristrips to triangles (driver drops them)
#   pandatool/src/deploy-stub  files-dir env + no detach abort on exit
#   panda3d-gles2-legacy-shader.patch (applied second)
#                              multi-stage textures with faithful combine
#                              ops, alpha-test discard, fog, guarded
#                              lighting in the GLES2 default shader
#
# Inputs (all public, SHA-256 verified, cached under $POC_ENGINE_WORK):
#   Panda3D source at PANDA_COMMIT, thirdparty-android.tar.gz (rdb.name),
#   OpenSSL 3.5.10 LTS source (openssl.org, see build-openssl.sh),
#   patchelf 0.18.0 (GitHub release).
# Host requirements: Python 3.13, JDK 17, Android SDK platform 34 +
# NDK 29 (or edit ANDROID_NDK_ROOT / --target), 12+ cores recommended.
# Outputs: panda3d-1.11.0-cp313-cp313-android_{arm64,x86_64}.whl in
# $POC_ANDROID_CACHE/wheels/patched (kept separate from the stock
# rdb.name wheels in wheels/stock so the two can never be confused;
# feed the path to build-game.sh --panda-wheel).
set -euo pipefail

PANDA_COMMIT="${PANDA_COMMIT:-ec9ea0a93a7de249efea3f41b4fdf878f5e1650b}"
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
CACHE="${POC_ANDROID_CACHE:-${HOME:?}/.cache/poc-android-classic}"
WORK="${POC_ENGINE_WORK:-$HOME/.cache/poc-android-engine}"
PATCHED="$CACHE/wheels/patched"
SRC="$WORK/panda3d"
mkdir -p "$WORK" "$PATCHED"

# Pinned, verified build-input hashes (see android/dependencies.lock).
PATCHELF_URL="https://github.com/NixOS/patchelf/releases/download/0.18.0/patchelf-0.18.0-x86_64.tar.gz"
PATCHELF_SHA256="ce84f2447fb7a8679e58bc54a20dc2b01b37b5802e12c57eece772a6f14bf3f0"
THIRDPARTY_URL="https://rdb.name/thirdparty-android.tar.gz"
THIRDPARTY_SHA256="844bd6f77391bb3c1b85209493568764fdf259c5c30a16e96c7414ff62006b7a"

verify_or_download() {
    # verify_or_download URL FILE SHA256
    local url="$1" file="$2" sha="$3"
    if [[ ! -f "$file" ]] || [[ "$(sha256sum "$file" | cut -d' ' -f1)" != "$sha" ]]; then
        curl -fsSL --retry 3 "$url" -o "$file"
    fi
    echo "$sha  $file" | sha256sum --check --status
}

export ANDROID_SDK_ROOT="${ANDROID_SDK_ROOT:-$HOME/Android/Sdk}"
export ANDROID_HOME="$ANDROID_SDK_ROOT"
export ANDROID_NDK_ROOT="${ANDROID_NDK_ROOT:-$ANDROID_SDK_ROOT/ndk/29.0.14206865}"
if [[ -z "${JAVA_HOME:-}" ]] || ! "$JAVA_HOME/bin/java" -version 2>&1 | rg -q 'version "17\.'; then
    echo "Set JAVA_HOME to a JDK 17 installation (javac must not be >17: d8 rejects newer class files)." >&2
    exit 2
fi
PY313="$(uv python find 3.13 || true)"
if [[ -z "$PY313" ]]; then
    echo "Python 3.13 not found via uv (uv python install 3.13)." >&2
    exit 2
fi
# NDK clang must be first (makepanda invokes bare clang++/clang by name)
# and JDK 17 javac must precede any newer JDK on PATH.
export PATH="$JAVA_HOME/bin:$ANDROID_NDK_ROOT/toolchains/llvm/prebuilt/linux-x86_64/bin:$PATH"
export CXXFLAGS="${CXXFLAGS:-} -Wno-error=register"

# --- patchelf (makepanda --wheel requires it) -------------------------------
PATCHELF_DIR="$WORK/patchelf-bin"
if [[ ! -x "$PATCHELF_DIR/bin/patchelf" ]]; then
    verify_or_download "$PATCHELF_URL" "$WORK/patchelf-0.18.0-x86_64.tar.gz" "$PATCHELF_SHA256"
    rm -rf "$PATCHELF_DIR"
    mkdir -p "$PATCHELF_DIR"
    tar xzf "$WORK/patchelf-0.18.0-x86_64.tar.gz" -C "$PATCHELF_DIR"
fi
export PATH="$PATCHELF_DIR/bin:$PATH"

# --- Panda source + patch ----------------------------------------------------
if [[ ! -d "$SRC/.git" ]]; then
    git clone --filter=blob:none --no-checkout \
        https://github.com/panda3d/panda3d "$SRC"
fi
git -C "$SRC" fetch -q origin "$PANDA_COMMIT" || true
git -C "$SRC" checkout -q "$PANDA_COMMIT"
git -C "$SRC" checkout HEAD -- panda/src/android panda/src/androiddisplay \
    panda/src/downloader pandatool/src/deploy-stub panda/src/glstuff \
    panda/src/display/graphicsStateGuardian.cxx \
    panda/src/gobj/shader.cxx panda/src/gobj/shader.h \
    makepanda/makepanda.py || true
# The patch adds new POC*.java files; remove leftovers from a previous
# run so git apply does not fail with "already exists".
rm -f "$SRC"/panda/src/android/POC*.java
git -C "$SRC" apply "$ROOT/android/patches/panda3d-android-multitouch.patch"
# Phase 5: legacy fixed-function default shader for GLES2 (multi-stage
# textures, alpha-test discard, fog, guarded lighting).  Applies on
# top of the base patch; its hunks are disjoint from the base patch's.
git -C "$SRC" apply "$ROOT/android/patches/panda3d-gles2-legacy-shader.patch"

# --- thirdparty (fix two upstream packaging bugs) ----------------------------
if [[ ! -d "$SRC/thirdparty" ]]; then
    verify_or_download "$THIRDPARTY_URL" "$WORK/thirdparty-android.tar.gz" "$THIRDPARTY_SHA256"
    mkdir -p "$SRC/thirdparty"
    tar xzf "$WORK/thirdparty-android.tar.gz" -C "$SRC/thirdparty" \
        --strip-components=1
    # AppleDouble files from the macOS-created tarball break makepanda's
    # wheel dependency scan.
    find "$SRC/thirdparty" -name '._*' -delete
fi

# The tarball ships x86_64 OpenSSL 1.1.1m objects in every ABI
# directory; replace libraries and headers with locally built
# OpenSSL 3.5.10 LTS for the right arch (see build-openssl.sh).  Runs
# whenever the installed headers are not the pinned version, so a
# reused thirdparty tree from an older build cannot silently keep
# the 1.1.1m headers or wrong-arch libraries.
OPENSSL_HEADER="$SRC/thirdparty/android-libs-arm64/openssl/include/openssl/opensslv.h"
if ! grep -q 'OpenSSL 3\.5\.10' "$OPENSSL_HEADER" 2>/dev/null; then
    for spec in "arm64 android-arm64" "x86_64 android-x86_64"; do
        set -- $spec
        ANDROID_NDK_HOME="$ANDROID_NDK_ROOT" ANDROID_NDK_ROOT="$ANDROID_NDK_ROOT" \
        "$ROOT/android/build-openssl.sh" "$1" "$2" "$SRC/thirdparty/android-libs-$1/openssl/lib"
    done
fi

# --- build wheels --------------------------------------------------------------
# makepanda must run from the Panda tree root ("Current directory is
# not the root of the panda tree" otherwise).
cd "$SRC"
for arch in arm64 x86_64; do
    "$PY313" "$SRC/makepanda/makepanda.py" --everything \
        --outputdir "$SRC/built-droid-$arch" --arch "$arch" \
        --target android-34 --threads "${MAKEPANDA_THREADS:-8}" --wheel
    cp "$SRC/panda3d-1.11.0-cp313-cp313-android_${arch}.whl" "$PATCHED/"
    sha256sum "$PATCHED/panda3d-1.11.0-cp313-cp313-android_${arch}.whl"
done
echo "Patched wheels in $PATCHED (stock wheels live in $CACHE/wheels/stock)"
