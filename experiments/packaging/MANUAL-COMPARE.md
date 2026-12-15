# Manual gameplay comparison: Nuitka vs PBS builds

Two locally built Linux clients from the same source tree
(`experiments/alt-packaging` worktree; Nuitka build started from the
same tree before the final corrupt-bundle guard refinements to
`client_main` — behaviour-identical on the happy path, and the PBS
build includes the final guards):

- **Nuitka:** `/tmp/altpkg/manual-compare/nuitka-dist/PiratesOnlineClassic-linux/`
  (release layout: `game/` + `resources/*.mf`; launch via
  `./PiratesOnlineClassic.sh` at the release root or
  `./game/PiratesOnlineClassic`)
- **PBS:** `/tmp/altpkg/manual-compare/pbs/` (bundle: `game/` +
  `resources/*.mf` + embedded `python/` + `manifest.json`)

Transport tarballs (local only, not published):

- `nuitka-manual.tar.gz` — 284 MB, sha256 `a378dd77…eb021`
  (full: `a378dd7730379ec97cce608f829ca43943cacd2f16321d5891db698bd43eb021`)
- `pbs-manual.tar.gz` — 280 MB, sha256 `161718d1…69bc`
  (full: `161718d16b1248809547310b024b11e55d86b1a404790e5ddd06a6b499ee69bc`)

Both embed the same release configuration allowlist
(general/performance/dev prc, `release.env`, both `.dc` files) and
serve it from memory. Both are release-mode: they require a username
**and** token (from the launcher, `--username`/`--token`, or
`POC_USERNAME`/`POC_TOKEN`).

## Pre-flight (both, headless, ~1 s each)

```sh
POC_USERNAME=manualcompare POC_CRASH_REPORT_URL= \
  <dir>/game/PiratesOnlineClassic --check-startup   # Nuitka: adjust path
POC_USERNAME=manualcompare POC_CRASH_REPORT_URL= \
  <dir>/PiratesOnlineClassic --check-startup        # PBS
```

Expect `Panda3D startup imports OK` and exit 0 from both.
Hostile-env sanity (PBS launcher sanitises its environment; Nuitka
binary is a single process): prefix either command with
`PYTHONPATH=/tmp/evil PYTHONHOME=/nonexistent` — both should still pass.

## Graphical smoke test (the actual comparison)

For each build, from its own directory:

```sh
./PiratesOnlineClassic --username manualcompare --token dummy
# or, against a dev server you control:
./PiratesOnlineClassic --username manualcompare --token <token> --server <host>
```

Record for each (same machine, same server/credentials):

1. **Time to login screen** (process start → interactive login window).
2. **Window/title/icon**: correct title and game icon; no missing-texture
   pink/black geometry on the login background.
3. **Audio**: login music / UI sounds start (mp3 via p3ffmpeg + OpenAL).
4. **Input**: keyboard typing in the username field, mouse hover/click.
5. **Login attempt outcome** with dummy token: identical error dialog/
   message handling, no hangs or tracebacks to stderr.
6. **Quit**: clean exit via the UI; process terminates fully (PBS: check
   no orphan `python3.12` process remains — the shell launcher `exec`s,
   so there should be exactly one).
7. **Log file**: a log is written under the per-user state dir
   (`~/.local/state/Pirates Online Classic/...`); note its location and
   that the game folder/server line matches the build you launched.

If a dev server + valid token are available, continue: character
creation/selection → enter Port Royal → walk around, open inventory,
board a ship. Note any rendering, collision, or audio differences.
That step was **not** automated in this experiment.

## Behavioural checks specific to packaging

- **Config tamper resistance (both should ignore):** create
  `game/config/general.prc` in each install with a bogus
  `window-title` (or similar) value, relaunch, confirm the running
  client still uses the embedded configuration (title/banner
  unchanged). Delete the file afterwards.
- **Corrupt bundle (PBS only, demonstrates fail-closed):** on a *copy*
  of the PBS bundle, truncate `game/poc_client_files.pyc`; launching
  must print `could not verify its embedded release files` and exit 1
  (verified automatically during the experiment).
- **Signature:** with a real login, the server logs each client's
  signature (`OTPClientRepository.uberZoneInterestComplete`). Expect
  *different* values between the two builds (different binaries are
  hashed) — that part is intentional; what to compare is that both
  report a stable 64-hex value across relaunches of the same build.
- **Update payloads:** already measured with `build/make_update.py`
  (one-module change = 79,712 bytes for PBS); not part of manual test.

## Known intentional differences (not bugs)

- Process tree: PBS is shell launcher → bundled `python3.12`
  (`exec`, single process); Nuitka is one binary.
- File layout inside the install dir (PBS has `python/` +
  `manifest.json`; Nuitka dist has bundled libs next to the exe).
- PBS startup rebuilds no bytecode at runtime
  (`PYTHONDONTWRITEBYTECODE=1`, caches precompiled at build time);
  do not be alarmed by the absence of `__pycache__` appearing.
- Crash-report hook and release auth gating are active in both.
