#!/usr/bin/env bash
# Build static OpenSSL 3.5.10 (LTS) for one Android ABI and install
# libssl.a / libcrypto.a plus the matching headers into a Panda
# thirdparty openssl tree (used by the Panda C++ libraries).
#
# The upstream thirdparty-android.tar.gz ships OpenSSL 1.1.1m (EOL,
# Feb 2022) with x86-64 objects in *every* ABI directory, so both the
# libraries and the headers are replaced here.  (The separate prebuilt
# CPython tree, thirdparty/*/python, ships its own OpenSSL 3.0.15 and
# is not touched: it is linked into upstream's prebuilt libpython.)
#
# Usage: build-openssl.sh NAME OPENSSL_TARGET DEST_LIB_DIR
# e.g. build-openssl.sh arm64 android-arm64 .../android-libs-arm64/openssl/lib
set -euo pipefail

OPENSSL_VERSION="3.5.10"
OPENSSL_SHA256="809c73022dfbda5dc7c6c6908cb838d59cbbace61c02f4e6b5cbf0b3c456ca03"

NAME="$1"; TARGET="$2"; DEST="$3"
WORK="${POC_ENGINE_WORK:-$HOME/.cache/poc-android-engine}"
export ANDROID_NDK_HOME="${ANDROID_NDK_ROOT:?set ANDROID_NDK_ROOT}"
export PATH="$ANDROID_NDK_HOME/toolchains/llvm/prebuilt/linux-x86_64/bin:$PATH"

SRC_TARBALL="$WORK/openssl-$OPENSSL_VERSION.tar.gz"
if [[ ! -f "$SRC_TARBALL" ]] \
    || [[ "$(sha256sum "$SRC_TARBALL" | cut -d' ' -f1)" != "$OPENSSL_SHA256" ]]; then
    curl -fsSL --retry 3 "https://www.openssl.org/source/openssl-$OPENSSL_VERSION.tar.gz" \
        -o "$SRC_TARBALL"
fi
echo "$OPENSSL_SHA256  $SRC_TARBALL" | sha256sum --check --status

BUILD="$WORK/openssl-build-$NAME"
rm -rf "$BUILD" "$WORK/openssl-install-$NAME"
mkdir -p "$WORK/openssl-extract-$NAME"
tar xzf "$SRC_TARBALL" -C "$WORK/openssl-extract-$NAME"
mv "$WORK/openssl-extract-$NAME/openssl-$OPENSSL_VERSION" "$BUILD"

cd "$BUILD"
./Configure "$TARGET" -D__ANDROID_API__=34 \
    --prefix="$WORK/openssl-install-$NAME" -static no-shared no-tests
# Tolerate the final apps link step failing (no libdl on some NDK setups);
# the static libraries are what Panda links.
make -j"${OPENSSL_JOBS:-8}" build_sw || true
make install_sw || true
test -f "$WORK/openssl-install-$NAME/lib/libssl.a"
test -f "$WORK/openssl-install-$NAME/include/openssl/ssl.h"

mkdir -p "$DEST"
cp "$WORK/openssl-install-$NAME/lib/libssl.a" \
   "$WORK/openssl-install-$NAME/lib/libcrypto.a" "$DEST/"
# Headers must match the libraries: replace the shipped 1.1.1m headers
# in place so Panda compiles against the 3.5 API it links.
INCLUDE_DIR="$(dirname "$DEST")/include/openssl"
mkdir -p "$INCLUDE_DIR"
cp "$WORK/openssl-install-$NAME/include/openssl/"*.h "$INCLUDE_DIR/"
echo "openssl $OPENSSL_VERSION ($NAME) installed to $DEST + $INCLUDE_DIR"
