# Android port build work

Phase 2 delivered a signed APK containing the actual game (original Python
client + expanded resources) that boots on Android, logs in to an isolated
development server, creates a pirate, and enters Port Royal. Phase 3
hardens the packaging (verified inputs, crash-safe asset upgrades),
fixes OpenGL ES texture rendering defects, and adds native integration
(soft-keyboard IME, WindowInsets safe areas, OpenAL + audio focus).
The renderer smoke app (`build-smoke.sh`) remains as a minimal engine
sanity check.

## Engine wheels (patched Panda3D)

`android/build-engine.sh` builds patched Panda3D Android wheels
(arm64-v8a for the physical-device deliverable, x86_64 for the emulator)
from Panda3D master at the commit pinned in `dependencies.lock`, applying
`android/patches/panda3d-android-multitouch.patch`. See
[engine-patches.md](engine-patches.md) for what the patch does and why.
The script also works around two upstream packaging bugs (x86_64 OpenSSL
objects shipped in every thirdparty ABI directory; AppleDouble files in
the thirdparty tarball): OpenSSL 3.5.10 LTS is built per ABI by
`build-openssl.sh` (the tarball's EOL 1.1.1m headers/libs are replaced).
All download inputs (thirdparty tarball, patchelf, OpenSSL source) are
SHA-256 verified against `dependencies.lock`. Outputs land in
`~/.cache/poc-android-classic/wheels/patched/` — kept strictly separate
from stock rdb.name wheels in `wheels/stock/` (smoke/default builds) so
a patched wheel can never silently replace a stock one.

A clean build needs only: Python 3.13 (via uv), JDK 17
(`JAVA_HOME`, javac must not be >17), Android SDK platform 34 + NDK 29,
and network access for the pinned inputs. Set
`POC_ENGINE_WORK` to a fresh directory for a from-scratch workspace;
downloaded tarballs are hash-verified and reused when valid.

## Game APK

```sh
export ANDROID_SDK_ROOT="$HOME/Android/Sdk"
export JAVA_HOME=/path/to/jdk-17
# patched wheels from build-engine.sh (recommended):
android/build-game.sh --abi x86_64 --server 10.0.2.2 \
    --panda-wheel ~/.cache/poc-android-classic/wheels/patched/panda3d-1.11.0-cp313-cp313-android_x86_64.whl
# stock upstream wheels (smoke-level engine, no multitouch patch):
android/build-game.sh --abi arm64-v8a --server 192.168.4.68
# variants: --tutorial keeps the stock tutorial flow for new avatars;
# --username NAME bakes a different developer-login username.
```

`build-game.sh` stages the game with `prepare_game.py` (original code
symlinked/copied into a staging tree outside the repo, expanded resources
copied in, dev-server host baked into `android_client.json`, tutorial
skipping enabled for dev builds unless `--tutorial`), freezes it with
Panda's `bdist_apps`, renames CPython extension libraries whose ABI
suffix Android's `findLibrary` cannot resolve (`fixup_aab.py`), and
produces a signed APK in `dist/android/` via bundletool. Pure-Python
dependencies (requests stack, semidbm) are pinned with hashes in
`requirements-game.lock`, pre-downloaded into `wheels/pure/`, and
resolved offline at packaging time. Signing keys, wheels, staging trees
and resources stay outside git under `~/.cache/poc-android-classic`.

On launch the boot entry (`android_game_boot.py`) maintains the bundled
`resources/`, `config/` and `astron/dclass/` trees in app-private
storage against the packaged `extract-manifest.json`: every file is
size-verified on each boot, missing/changed files are rewritten
atomically (temp file + rename, so a crash cannot leave a truncated
file), stale bundled files are pruned from the resources/dclass trees,
and config defaults plus the CA bundle are refreshed when an APK
upgrade changes them — while the player's `config/personal.prc` is
never touched. The manifest carries a content_id (SHA-256 over its
entries) recorded in `.poc-assets-state.json` after full verification;
upgrades are detected by content, not by a bumped marker name. The boot
then installs the bundled CA file for verified TLS (`verify-ssl 1` is
asserted in the log every launch), sets the VFS working directory to
the game folder (Panda's VFS cwd is captured at engine init), installs
the Android host bridges (IME keyboard, insets, audio focus), and runs
the game's own `build/client_main.py`. No gameplay logic lives in the
boot.

## Native integration

- **Soft keyboard**: a proxy `EditText` in the decor frame owns the
  IME; committed-text snapshots (never composition previews) cross
  JNI to `android_game_keyboard.py`, which diffs them into the
  focused `DirectEntry` as synthetic keystrokes (same proven design
  as the iOS bridge). While a session is active the engine drops raw
  key events (`poc-android-ime-active`) so hardware keyboards cannot
  double-type. `windowSoftInputMode="adjustNothing"` keeps the
  surface fullscreen; the IME bottom inset lifts the HUD instead.
- **WindowInsets/safe areas**: the Java host reports system-bar,
  cutout and IME insets as fractions; `SafeArea` consumes them via
  `base.androidSafeAreaFractions()` and re-applies live on
  `poc-insets-changed`.
- **Audio**: `p3openal_audio` is the configured library; app
  pause/resume and Android audio-focus events map onto ShowBase's
  `disableAllAudio()/enableAllAudio()` (deduplicated). Run the
  emulator WITHOUT `-no-audio` or the guest audio HAL is disabled
  and Panda falls back to the null manager.
- **Lifecycle**: pause/resume events fire on both focus and
  PAUSE/RESUME commands; touches are cancelled (outside-window
  release) on pause, focus loss and surface teardown.

## Development server

The APK talks plain TCP to Astron on port 6667 (the game's developer
account login; no website, no production server, no real credentials).
TLS verification applies to the client's HTTP fetches (bundled Mozilla
CA, `verify-ssl 1`); the Astron game socket itself is plain TCP on the
isolated dev server. From an emulator, `10.0.2.2` reaches host
loopback.

For a **physical device** on the same LAN: bind the staged Astron
ClientAgent to all interfaces (`bind: 0.0.0.0:6667` in the staged
`astrond.yml`; loopback-only is the default), allow port 6667 through
the host firewall, build with `--server <host LAN IP>`, install the
ARM64 APK, and log in with the baked developer username.

```sh
# astrond binary (gitignored): build the pirates-og docker image and copy
# the binary out, or build Astron from source.
docker build -f /home/glare/dev/pirates-og/deploy/Dockerfile.astron \
    /home/glare/dev/pirates-og -t poc-astron
docker create --name poc-astron-x poc-astron
docker cp poc-astron-x:/usr/local/bin/astrond astron/astrond
docker rm poc-astron-x

# server python env (repo requirements pin panda3d 1.10.x server-side)
uv venv --python 3.11 /tmp/poc-venv
uv pip install --python /tmp/poc-venv/bin/python -r requirements.txt

# stage + run loopback-only cluster (Astron + UberDOG + AI)
export PATH=/tmp/poc-venv/bin:$PATH PYTHONPATH="$PWD"
ios/game/run-local-server.sh /tmp/poc-server-test /path/to/poc-resources
```

Login uses the fixed developer username baked into the APK
(`android-dev`); the developer account DB accepts it without a
password. For magic-word access on the dev server, start it with
`want-dev-access #t` in the staged `dev.prc` and log in once with a
username that has never been used (access is granted at account
creation). To run new avatars through the tutorial on the server
side, keep `skip-tutorial #f` in the staged configs (and build the
client with `--tutorial`).

## Emulator verification

Standard SDK emulator workflow (no T3 Device panel dependency):

```sh
avdmanager create avd -n poc-android-api36-x86 \
  -k 'system-images;android-36;google_apis;x86_64' --abi x86_64 --device pixel_9
emulator -avd poc-android-api36-x86 -no-window -gpu swiftshader_indirect
adb install -r dist/android/pirates-online-classic-game-x86_64.apk
adb shell am start -n online.piratesclassic.androiddev/org.panda3d.android.PythonActivity
```

Phase 2 verified on the x86_64 emulator (API 36, KVM): cold boot to
login, developer login, avatar chooser, character creation (all
pages), tutorial jail → island → cabin → sea-chest/journal steps, and
Port Royal spawn with touch movement, camera look, USE/DRAW/JUMP
buttons, NPC quest dialog, HUD and inventory/journal opening.

Phase 3 adds: clean engine rebuild in a fresh workspace, clean
install + in-place upgrade (`adb install -r`) including a
Phase-2→Phase-3 upgrade preserving `personal.prc`, before/after
rendering comparisons for the ES texture fixes, soft-keyboard entry
into chat/DirectEntry fields, insets-driven HUD placement, OpenAL
(without `-no-audio`), TLS positive/negative probes against a local
fixture, and gameplay beyond Port Royal arrival (tutorial completion,
combat, inventory/equipment, ship). See `docs/android-architecture.md`
for the verification ledger and remaining limitations, including the
physical Galaxy S24 Ultra checklist (no physical run is claimed
without a device).
