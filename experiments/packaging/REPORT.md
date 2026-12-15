# Alternative desktop packaging experiments — results

Local-first evaluation on Linux against the optimized Nuitka baseline
(fork PR #3, commit `01d08a83`). No GitHub Actions were triggered for
these experiments; all builds ran locally. Identical source revision
(`01d08a83` plus the one-line `bundled_root` fallback noted below),
identical resources checkout, and the same mini/full entry points were
used across candidates.

Candidates:

- **A — Panda3D `build_apps`/`bdist_apps`** (`panda_setup.py`): Panda's
  own freezer (`direct.dist.commands`, setuptools commands), console
  mini-app and full GUI app (`build/client_main.py`), manylinux2014
  platform, wheels downloaded by Panda into a wheel cache.
- **B — python-build-standalone bundle** (`build_pbs_bundle.py`):
  official Astral PBS `cpython-3.12.16+20261215` install-only tarball
  (58 MB, sha256 prefix `bcf13b51a5db1de9`) + runtime deps copied from a
  prepared venv + game closure (via `build/collect_modules.py`, server
  modules excluded, `worldData` included) compiled to sourceless `.pyc`
  at optimisation level 0 + loose `config/*.prc` and `.dc` files +
  multifile resources via the existing `lay_out_resources` + a 4-line
  POSIX shell launcher. No Rust/C launcher was needed on Linux.
- **C — selective native compilation** (Cython / Nuitka module mode /
  PyO3 for hot modules): **eliminated without a build**, justification
  under "Candidate C" below.

## Measured comparison (Linux, this machine)

Warm-cache process times are medians of 3 runs. "Startup" for the full
client is `client_main.py --check-startup` (headless: `window-type
none`, imports `PiratesBase`/`PiratesClientRepository`, prints
`Panda3D startup imports OK`). It reuses the existing packaged-client
test harness (`POC_STARTUP_TEST_EXE=...`), which passes for B.

| | Nuitka (baseline, PR #3 evidence) | A: Panda build_apps | B: PBS bundle |
|---|---|---|---|
| Cold full build (code, excl. common mf packing) | 12–20 min C compile (CI, clang/gcc); local mini-builds 155–281 s | **17.2 s** full freeze (236 MB peak RSS) | **7.7 s** code-only (95 MB peak RSS); 16–18 s incl. mf packing |
| Warm/incremental rebuild | Build step 3m31s (analysis+C-gen floor ~2.5–3.5 min even at 1297/1298 hits) | 17 s re-freeze | 7.7 s full recompile of closure (builder recompiles all; per-file incremental pyc build is trivial future work) |
| Code artifact size (excl. 214 MB resources mf, common to all) | Fork artifact zip 301 MB incl. mf; mini dist (225 modules) 161 MB unpacked — full dist not locally re-measured | **95 MB unpacked / 29.3 MB gz** (single 30 MB stub exe + loose libs/config/dc) | 359 MB unpacked (python 328 MB + game 31 MB) / 109.8 MB gz code-only |
| Mini-entry startup (QuestDB+NPCList+localizers) | n/a (mini binaries omit localizers and fail fast — not comparable) | 249–256 ms | 239–246 ms (source: 244 ms) |
| Full `--check-startup` | ~1 s step on CI runners | ~625 ms | 615–628 ms (source: 612 ms) |
| Island data import (`worldData.Bilgewater`, module-level only) | bytecode in baseline (by design) | not separately measured (frozen pyc) | 27–28 ms internal (source: ~26 ms warm) |
| Launcher-update payload for a 1-module change | replace dist binary/libs (100 MBs) | replace stub exe + libs (~29 MB gz bundle) | **changed `.pyc` only** (e.g. QuestDB.pyc 412 KB raw / 121 KB gz) |
| Code protection | Compiled C for most modules; QuestDB/NPCList/worldData bytecode (PR #3) | Frozen `.pyc` inside stub+libs (extractable) | Sourceless `.pyc` tree (trivially decompilable/inspectable) |
| Config/.dc tamper resistance | Embedded in binary, served from memory | Loose files copied into bundle | Loose files in `game/` |

Frame times and visual island loading were **not** measured: they
require a graphical client, a display, and gameplay/manual testing.
No numbers are invented for them; see Candidate C for why that blocks
justifying selective native compilation.

## Candidate findings

### A — Panda3D build_apps: works for full client, with significant defects

Mini app and full client both build and pass `--check-startup`
(after the fixes below). Defects found, in the order
they surfaced:

1. **Freezer misses dynamic modules.** Localizer/string modules are
   loaded by name at runtime (`PLocalizerEnglish`, `OTPLocalizerEnglish`,
   `PQuestStringsEnglish`, `PGreetingStringsEnglish`) and are invisible
   to static analysis. Fixed by enumerating them in `include_modules`
   (exactly the list `collect_modules.localizer_modules` computes), plus
   lazily-imported `pstats`/`profile` (needed by `quickProfile`).
2. **`__debug__` freeze incompatibility (systemic).** Panda freezes at
   optimisation level 1–2, which folds `__debug__` to False. `direct`'s
   `PythonUtil` only defines `exceptionLogged`, `quickProfile`,
   `traceFunctionCall`, `profiled`, `printStack`, … under
   `if __debug__:`, while game modules import/decorate with them at
   import time (13+ modules import `quickProfile`; `QuestReward` uses
   `@exceptionLogged()`). Workaround used: monkeypatch
   `FreezeTool.Freezer` to `optimize=0` in `setup.py`. This must be
   maintained against Panda upgrades — fragile.
3. **Frozen `__main__` has no `__file__`.** `client_main.bundled_root()`
   crashed. One-line fallback to `sys.argv[0]` (kept in this branch;
   also harmless under Nuitka/source).
4. **Incomplete native dependency walk.** `libssl.so.3`/`libcrypto.so.3`
   are *not* bundled (warnings in build log), so `_ssl`/`hashlib` would
   fail on a host without OpenSSL 3 — HTTPS (auth/launcher `requests`
   traffic) is at risk. `_tkinter`/Pmw also missing, but the baseline
   excludes those too and startup passes without them.
5. **Build-time downloads.** `build_apps` downloads optimized wheels
   from `panda3d.org` + PyPI into a wheel cache on every cold build:
   supply-chain pinning and offline reproducibility need vendoring.
6. Loose `config/*.prc` and `.dc` files in the bundle (tamperable),
   unlike Nuitka's embedded serving. Only 2 `.dc` files exist in the
   repo (`astron/dclass/{otp,pirates}.dc`); both were copied — DC
   completeness is otherwise not exercised by `--check-startup`
   (DC classes load at login; graphical/manual check still needed).

Upside: by far the smallest code artifact, and this is the same
`bdist_apps` machinery the fork's Android port already uses
(`feature/android`: `android/prepare_game.py` stages the game for
`setup.py bdist_apps`, signed APK boots the real game) — desktop A and
Android would share one deployment pipeline/staging transforms.

### B — PBS bundle: works for full client, fastest build, weakest protection

Full bundle passes `--check-startup` and the existing
`test_packaged_client_startup` harness (`POC_STARTUP_TEST_EXE` → shell
launcher) in 0.63 s. Startup is identical to source (same interpreter
semantics, optimisation level 0). Findings:

1. **Closure must include `worldData`.** First build omitted it
   (not in the static startup closure) and island imports failed —
   caught by the island-import probe, fixed in the builder
   (`world_data_modules` minus `collect_modules.WORLD_DATA_SKIP`);
   verified: 372 worldData modules present, `dataToText*` absent,
   sampled server-only modules (`otp.ai.*`) absent.
2. **`pandac` is a runtime dependency** (`from pandac.PandaModules
   import *` in game code) — easy to miss from `requirements.txt`
   alone; it ships inside the panda3d wheel's site-packages.
3. Size is the weak point: full PBS stdlib + panda libs = 328 MB
   unpacked python tree (test/idle already pruned; pip/tkinter/venv
   pruning and `--stripped` PBS variants can cut more, unmeasured).
   Nuitka's `nofollow` trimming is much leaner.
4. Protection is the weakest of the three: sourceless `.pyc` is
   decompilable with standard tools, config/dc are loose and editable,
   the whole interpreter is user-present. (The server never trusts the
   client, so this is an IP/obfuscation regression, not an auth one.)
5. Windows/macOS: PBS publishes `pc-windows-msvc` and
   `apple-darwin` install-only tarballs for 3.12 (verified in the
   20261215 release listing), but a shippable product needs a real
   launcher stub on Windows (not a shell script) and an `.app`
   bundle + signing/notarisation on macOS. No PBS Android/iOS assets
   exist in the latest release — mobile would need the custom
   CPython cross-builds the fork already has (`android/build-engine.sh`,
   `ios/engine/`), though this builder's closure/mf/config staging is
   reusable there.

Upside: build in seconds at ~95 MB RSS, trivial incremental updates
(per-file `.pyc`), startup/frame behaviour identical to source for all
Python-level code, and no freezer/debug-semantics surprises. A future
builder must verify the PBS tarball checksum and pin the version
(this PoC downloaded `cpython-3.12.16+20261215`, sha256 prefix
`bcf13b51a5db1de9`).

### C — Selective native compilation: eliminated, no deficit to justify it

Headless profiling shows no Python-level deficit to attack: mini-entry
and full `--check-startup` times are indistinguishable across source,
Panda-frozen, and PBS (≤5% spread, all ≈0.6 s full startup), and
`-X importtime` on the source client is dominated by `panda3d.core`
(native) and `direct` module imports common to every candidate.
Frame times — the only place Cython/PyO3 could plausibly pay off —
cannot be measured without a graphical client, and are dominated by
Panda's C++ renderer in all candidates. Cythonising the big data
modules would recreate exactly the single-translation-unit pathology
PR #3 removed (QuestDB/NPCList). Revisit only if graphical profiling
later attributes a meaningful frame-time share to specific Python
tasks; then target those modules only.

## Platform feasibility matrix

| Platform | Nuitka (baseline) | A: Panda build_apps | B: PBS bundle |
|---|---|---|---|
| Linux | Proven (fork runs 1–6) | **Proven here** (with fixes above) | **Proven here** |
| Windows | Proven (fork runs) | Feasible (`win_amd64` platform default; needs MSVC wheels + installer/signing work) | Feasible (PBS windows tarballs exist; needs stub launcher + signing) |
| macOS | Deferred (runner shortages, PR #3) | Feasible (`macosx` platform default; `.app` via stub, signing TBD) | Feasible (PBS darwin tarballs exist; `.app` + signing/notarisation TBD) |
| Android | N/A | **Proven in fork** (`feature/android` bdist_apps APK) — shared infra with desktop A | No PBS Android asset; custom cross-build required (already exists in fork) |
| iOS | N/A | Not used by fork iOS port (custom engine/`prepare.py` staging) | No PBS iOS asset; custom cross-build required (already exists in fork) |

## Ranked recommendation

1. **Keep optimized Nuitka as the desktop release baseline.** It is the
   only candidate with compiled-code protection and embedded,
   tamper-resistant config/dc serving, it is proven on Windows/Linux
   with warm jobs of 5–10 min, and neither alternative beats it on
   startup or compatibility. Its costs (cold compile minutes, large
   update payloads) are now bounded by PR #3.
2. **Adopt B (PBS bundle) first if build speed / update size become the
   priority.** It is the simplest viable replacement: ~8 s code builds,
   per-file updates, identical runtime behaviour, existing test harness
   passes. Budget for: stdlib pruning, Windows stub launcher, macOS
   signing, tarball checksum pinning, and accepting weaker code
   protection + loose config.
3. **Adopt A (Panda build_apps) only if consolidating desktop+Android
   on one Panda deployment pipeline is a strategic goal.** Smallest
   artifact and shared Android staging are real advantages, but the
   SSL-bundling defect, `__debug__` freezer patch, dynamic-module
   enumeration, and build-time wheel downloads make it the highest
   maintenance risk of the three on desktop.
4. **Do not pursue C** (selective Cython/PyO3/Nuitka-module) without
   graphical frame-time profiling evidence.

## Migration requirements (if B or A is pursued)

Shared: reuse `collect_modules` closure (incl. `worldData`), exclude
server modules, reuse `lay_out_resources` multifiles, keep
`client_main` credential/config discovery semantics, keep the
`--check-startup` harness as the packaging smoke test, and add a
graphical/manual login + island-load test (not done here).

B-specific: pin+verify PBS tarball; prune stdlib (pip/tkinter/venv/test)
and measure again; write a Windows stub launcher (small C launcher is
enough; the Linux PoC proves no Rust is needed on Linux) and a macOS
`.app` wrapper with signing/notarisation; add a per-file update
manifest with hashes if delta updates are wanted; decide config/dc
integrity policy (loose like dev, or hash-check at startup).

A-specific: maintain the `FreezeTool` optimize=0 patch (or upstream it);
bundle OpenSSL explicitly and verify `_ssl` on a clean machine;
auto-enumerate dynamic modules from `collect_modules` into
`include_modules`; vendor the wheel cache for offline/reproducible
builds; evaluate `bdist_apps` installers + Panda's patch system for
updates; decide config/dc embedding.

## Iteration 2 (PBS focus): release-configuration embedding, pinning, pruning, updates

Hardening pass on candidate B only (Panda/selective-native experiments
not expanded). Code changes are confined to this experiment branch:
`build/client_main.py` (embedded-mode detection + signature fallback),
`build/nuitka_build.py` (generated-module `EMBEDDED` marker), and the
builder.

**Release configuration allowlist & embedding.** The builder no longer
copies loose `config/*.prc`. It reuses the Nuitka build's own
generation (`nuitka_build.write_embedded_module` over
`CONFIG_FILES` + `DC_FILES` + `PANDA_PRC_FILES`) and ships the result
sourceless as `game/poc_client_files.pyc`. Embedded game files are
exactly: `config/general.prc`, `config/performance.prc`,
`config/dev.prc` (from `build/release.prc`), `config/release.env`,
`astron/dclass/otp.dc`, `astron/dclass/pirates.dc`. Verified by
inspection of the bundle: no `server.prc`, no `production.prc`, no
loose `config/` directory at all, and no development credentials.

**Release behaviour independent of `__compiled__`.** `embedded_files()`
now also activates when the generated module carries `EMBEDDED = True`
(written by `write_embedded_module`), and `is_release()` is defined as
"carrying embedded files" instead of the Nuitka-only marker. Measured
in the bundle with a clean environment (`env -i`, bundle interpreter
directly): embedded files present with exactly the six allowlisted
keys; `is_release()` true; username-only auth rejected, username+token
accepted (release requires both); crash reporting installs its hook
with the embedded `CLIENT_VERSION`; `executable_signature()` returns a
stable 64-hex digest over the bundled interpreter plus
`client_main.pyc`/`poc_client_files.pyc` in non-compiled mode (the
server only logs signatures — see `client_main` docstring — but note
the value population changes vs Nuitka and does not cover arbitrary
game-module edits). Source-checkout behaviour is unchanged: the
existing `test_build_client_startup` + `test_make_update` suites pass
(12 tests, 2 env-dependent skips) and a source `--check-startup` still
passes. Residual hazard: a leftover generated `build/poc_client_files.py`
in a developer checkout would flip source runs into release mode; the
builder deletes the generated source after compiling it, and fresh CI
checkouts never have it.

**Pinning & verification.** The builder requires the PBS tarball's
SHA-256 to match a pinned constant by default (stripped CPython
3.12.16 `20261215`, `482ab7e3…04609aad`; downloads are 31 MB stripped
vs 59.8 MB unstripped) and refuses to extract on mismatch. It records
dependency versions in `manifest.json` (panda3d/direct/pandac 1.10.16 —
the latter two ship inside the panda3d wheel — requests 2.34.2,
urllib3 2.8.1, certifi 2026.11.20, idna 3.22, charset-normalizer 3.5.3,
semidbm 0.5.1) and asserts the panda3d version. Dependencies are still
copied from a prepared venv rather than downloaded by the builder;
a production version should vendor pinned wheels with hashes.

**Safe pruning (359 MB → 229 MB code unpacked; python tree 328 MB →
198 MB).** Using the stripped PBS tarball plus pruning: pip/ensurepip,
idle/test/turtledemo, tkinter + Tcl/Tk libs, lib2to3, pydoc_data, venv,
C headers, `pandac/input` build tools, shipped `__pycache__`, and
`libp3assimp` (already excluded by the Nuitka baseline as unused).
Code-only compressed size fell 109.8 MB → **73.1 MB** (gz). Every
pruned item was validated by re-running `--check-startup`, the mini
benchmark, the packaged-startup test, and an HTTPS probe. Tkinter's
only game importers are dev tools the baseline already `nofollow`s.
Remaining bulk is irreducible runtime weight also present in the
baseline: Panda native libs (~110 MB in site-packages) and the CPython
binary/stdlib.

**Native completeness & HTTPS (clean environment).** `ldd` over every
`.so` in the bundle: zero "not found" entries (contrast candidate A,
whose walker misses libssl/libcrypto). PBS links `_ssl` statically
(OpenSSL 3.5.10): an `env -i` run with only the bundle interpreter
fetched `https://pypi.org/` with certificate verification (HTTP 200).
`PandaSystem.getVersionString()` reports 1.10.16 in the same clean env.

**Incremental launcher updates (existing tooling).** Using the repo's
own `build/make_update.py` (per-file bz2 packs + sha256 manifest) on
two bundles differing by one module (`QuestDB.py` comment edit →
rebuilt `QuestDB.pyc`): 4513 files per manifest, exactly one changed
entry, **incremental payload 79,712 bytes** vs 283 MB full pack /
451 MB unpacked. A config change touches only `poc_client_files.pyc`
in this layout. By contrast any code change in a single-binary
architecture replaces the whole binary (Panda stub exe alone is 30 MB
raw; even the 225-module Nuitka mini binary is 22 MB raw).
`make_update` itself took ~36 s per full bundle (bz2-9 over all files)
— build-side cost, not player-side.

**Tests re-run.** Packaged-startup harness against the v2 launcher:
OK (0.64 s). Full `--check-startup`: OK (~630 ms warm). Source suites:
12 OK / 2 skipped. Mini entry fingerprints unchanged.

**Remaining limitations of B.** Weakest code protection of the three
candidates (sourceless `.pyc`, no embedded-config advantage beyond
the allowlist serving now implemented — config/dc are served from
memory exactly as in Nuitka, but the `.pyc` extracting them is plain);
signature semantics differ from Nuitka (see above); no Windows stub
launcher or macOS signing yet (Linux-only experiment); dependency
*download* pinning is by version+manifest, not yet by vendored wheel
hashes at build time; gameplay/frame-time equivalence remains
unmeasured (graphical client required) and is not claimed.

## Iteration 3 (production feasibility, PBS only)

- **Fail-closed release detection.** `client_main` now refuses to
  start (clean message + exit 1, before any fallback to loose files)
  when a packaged build's embedded module is present but unimportable
  (corrupt/truncated — guarded against all exception types, not just
  `ImportError`), or when its payload is incomplete/invalid (missing
  any of the six allowlisted game files, empty values, no
  `CLIENT_VERSION`, or no Panda PRC). Both variants were probed on
  copies of the bundle: truncated `poc_client_files.pyc` and a stub
  module returning `{}` files both fail closed; the intact bundle
  passes. A leftover generated `poc_client_files.py` in a source
  checkout no longer flips dev runs to release mode: non-compiled
  embedded mode additionally requires the sourceless `.pyc` file
  (source suites pass with the leftover present).
- **Runtime isolation.** The launcher sanitises the environment
  (`env -u PYTHONHOME/PYTHONSTARTUP/PYTHONUSERBASE/PYTHONEXECUTABLE/
  PYTHONSAFEPATH`, pins `PYTHONPATH` to the bundle's `game/`, sets
  `PYTHONNOUSERSITE=1 PYTHONDONTWRITEBYTECODE=1`). Proven with a
  hostile environment (shadow `json.py`, bogus `PYTHONHOME`/
  `PYTHONSTARTUP`): bundle startup passes while a direct interpreter
  call under the same env fails. `-I` is deliberately not used — it
  removes the script directory that the top-level
  `import poc_client_files` relies on.
- **Generation outside the checkout.** Embedded-module generation is
  retargeted into `<out>/.embedded-stage/` (cleaned up afterwards);
  the builder asserts `build/poc_client_files.py` was not created in
  the source tree. All other writes already went to `--out`.
- **Deterministic bytecode.** Game/client/embedded `.pyc` are compiled
  hash-based (`CHECKED_HASH`, no source mtimes) with repo-relative
  `co_filename`s. Verified: building from a second checkout at a
  different path produces **byte-identical hashes for all 1432 game
  `.pyc`** (including `poc_client_files.pyc`). Dependency/stdlib
  precompiled caches use the same mode.
- **Hash-verified dependency locking.** Default mode downloads seven
  pinned wheels (exact filename + SHA-256 + URL table in the builder),
  verifies each before unpacking, caches by hash; `manifest.json`
  records versions and `deps_mode`. Copy-from-venv remains only as an
  explicitly warned, unverified fallback.
- **Pruning follow-through.** Wheel-installed `panda3d_tools` (29 MB)
  and `deploy_libs` (7.7 MB) are pruned at build time; stdlib+deps are
  precompiled at build time so the no-write launcher still starts in
  ~640 ms (was 895 ms before stdlib precompilation, 630 ms in v2 when
  runtime writes were allowed). Code-only size: 73.1 MB gz.
- **Clean Ubuntu 22.04.** In a stock `ubuntu:22.04` Docker container
  (+ `ca-certificates` only), with `env -i`: `--check-startup` passes
  (embedded release.env live: server from embedded config) and an
  HTTPS GET returns 200 with verification. No other packages needed
  (the base image already carries libstdc++).
- **Manual-comparison builds prepared.** Full Nuitka linux build
  (clang, `--lto=no`, jobs=12, version 1.0.0.0, same resources) and
  the PBS bundle (same version string) side by side under
  `/tmp/altpkg/manual-compare/`, both passing `--check-startup`;
  tarballs `nuitka-manual.tar.gz` (284 MB, sha256 `a378dd77…`) and
  `pbs-manual.tar.gz` (280 MB, sha256 `161718d1…`) — near-identical
  totals because the common 214 MB resources dominate. Nuitka's
  single binary is 120 MB; its build started from the same tree
  before the final corrupt-guard refinements (happy-path identical).
  Instructions: `MANUAL-COMPARE.md`. Gameplay equivalence remains
  unmeasured until a human runs it.

## Remaining risks / not measured

- Frame times, visual island loading, real login/auth against a server,
  audio, and DC-driven gameplay: require a graphical client and manual
  testing — **not measured here** and not claimed.
- macOS/Windows builds for A and B: feasibility assessed from official
  platform/wheel availability, not executed (Linux-only experiment).
- A `_ssl` behaviour on a machine without system OpenSSL 3: unmeasured
  (B needs no system OpenSSL — statically linked, verified in clean
  Ubuntu 22.04).
- All measurements are single-machine, single-run medians of 3 for
  startup; build times include warm download caches where noted.
