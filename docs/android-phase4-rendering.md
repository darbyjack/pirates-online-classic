# Phase 4 — Android rendering investigation (status: interrupted, handed to reviewer)

Branch `feature/android`, starting from Phase 3 head `d4e1b029`.
Goal: root-cause the triangular GUI/world corruption on the Android
(patched Panda3D 1.11 / GLES2) build and restore graphical fidelity.
Work stopped at user request before the final driver-vs-engine
separation test and before any engine fix was adopted.

## TL;DR

- **Confirmed trigger (reproduced in isolation):** indexed
  `GeomTristrips` with **more than one internal primitive/strip** —
  the dominant form of real game geometry (census: 20,701 of 35,973
  tristrip wrappers in all 3,113 BAMs are multi-strip; 96% of all
  primitives are indexed uint16). On the Android emulator
  (SwiftShader/gfxstream) each such strip draws **only its first
  triangle**; the alternate triangles of every quad are missing.
  This explains the skin-tone swatches, jail floor, ocean, sky,
  panel and banner wedges in the supplied screenshots.
- **Not yet proven:** whether the final dropped triangles are a
  gfxstream/SwiftShader driver bug or Panda state that the driver
  mishandles. Data, munged data, buffer uploads and draw-call
  parameters were all verified correct on-device. A raw-GLES2 test
  bypassing Panda was written but not yet run successfully
  (frozen-app `ctypes` import needs a fuller `_sysconfigdata` stub).
  Host-GPU/ANGLE emulator backends also could not be started in
  this environment, so cross-renderer classification per §7 is
  still open. **Do not conclude "fine on real hardware" yet.**
- **Separate confirmed shader defects** (source-proven, roadmap in
  the GSG audit): GLES2 `_max_texture_stages=1`, single-sampler
  default shader with no alpha-test discard and no fog/lighting.
  These explain washed-white terrain (luminance stage survives,
  blend stage filtered) and opaque foliage rectangles. The iOS
  `panda3d-gles2-default-shader.patch` (4-stage shader + alpha
  test) is entirely absent from the pinned 1.11 tree and needs
  rebasing onto master's vec3/TextureMatrix default shader.
  No part of it has been ported yet.
- **No engine fix from this phase is in the repo patch.** One
  candidate (force the `glDrawElements` fallback instead of the
  real `glDrawRangeElements`) was tested and **rejected** — it
  changes nothing. Instrumentation lives only in the local engine
  cache tree, not in `android/patches/`.

## Reproduction (scene 3 of `android/render_test.py`)

The app now has three scenes (timed screenshots):
1. basic geometry/texture paths (Phase 4 original grid);
2. 78,400-vertex uint32 grid vs uint16 halves;
3. real-BAM path replicas (added this phase):
   - (0,0) indexed multi-strip tristrips, exact BAM layout
     (degenerate gap indices + `setEnds`), float/ubyte color format;
   - (1,0) same with packed-color (`NT_packed_dabc`) format;
   - (2,0) packed-color indexed triangles;
   - (3,0) packed single-strip indexed tristrip card;
   - row 1: mipmapped luminance / NPOT / luminance-alpha textures,
     terrain-like RGB + luminance-alpha second stage;
   - row 2: solid `frameColor` DirectButtons (skin-swatch replica),
     textured button;
   - row 3: lit variants of the above.

Host (desktop Panda 1.10.16, llvmpipe) renders scene 3 correctly
except known construction artifacts in two cells. Android
(SwiftShader) renders (0,0) and (1,0) with exactly one triangle per
strip; everything else matches host except the known multi-stage
cell. Evidence PNGs: `/tmp/poc-android-evidence/p4-android-*.png`,
`p4-host-render3*.png` (not committed; regenerate with the commands
below).

Desktop reference captures of the real client (chooser, creation
page 1, jail, Port Royal spawn) are in
`/tmp/poc-android-evidence/p4-desktop-ref/` (`ref-*.png`,
`ref-notes.md`) — also uncommitted. They confirm the desktop
client is clean and give pixel-comparison targets.

## Asset census (all 3,113 BAMs)

Full report: `docs/phase4-evidence/p4-census.md`
(probes in the evidence dir originally). Headlines:

- Every prim `NT_uint16`; GeomTristrips 74% / GeomTriangles 26%;
  zero GeomQuads, zero uint32, zero `0xFFFF` restart indices,
  zero NPOT/compressed textures; max 6,294 rows/geom.
- 20,701 multi-strip tristrip wrappers (internal strips separated
  by 2 degenerate indices; ranges only in primitive start/end
  metadata), e.g. jail `doorframe` ranges `(0,4),(6,10),…`.
- `NT_packed_dabc` color in 52% of geoms; luminance /
  luminance-alpha textures pervasive (terrain grass, sky clouds,
  avatar palettes).
- Foliage: `TransparencyAttrib M_binary` (no AlphaTestAttrib
  anywhere in BAMs) over RGBA JPEG+alpha- companion textures.
- Skin swatches: no texture — `BodyGUI.py` builds
  `DirectButton(frameColor=HumanDNA.skinColors[i])`; corruption
  there points at runtime-generated indexed tristrip cards, which
  matches the confirmed trigger (DirectGUI cards are indexed
  tristrips in the game, unlike fresh CardMaker quads which are
  non-indexed single strips).

## GSG source audit

Full report: `docs/phase4-evidence/p4-gsg-audit.md`.
Confirmed by source in the pinned tree
(`~/.cache/poc-android-engine4/panda3d`, patch applied):

- `_max_texture_stages=1` on ES2 → one priority stage survives;
  default shader has one sampler, one texcoord set, one texture
  matrix, no fog/lighting, no alpha-test `discard`
  (`SUPPORT_FIXED_FUNCTION` undefined for GLES2).
- Auto-shader generation is Cg-only, unreachable on ES.
- iOS GLES2 default-shader patch is absent here and upstream.
- `glDrawRangeElements` on ES: real entry point when Panda
  believes GLES ≥ 3.0 (`is_at_least_gles_version(3,0)`), else null
  fallback to `glDrawElements`. On this emulator Panda reports
  the former (instrumented: `range_is_null=0` before forcing).
- No GeomQuads/restart/count÷3 issues; ancient tristrip code
  (blame 2005–2020), no upstream fix in local history.
- `gl-force-no-scissor` in `config/performance.prc` does not
  exist in this tree (no-op).

## Experiment matrix — what was tried and ruled out

All on the x86_64 emulator (API 36, SwiftShader, 1280×720),
render-test APK rebuilt per change; PRC toggles via a pushed
`files/render-test.prc` (loaded before GSG creation; values
verified at runtime via `ConfigVariableBool` prints):

| Experiment | Result |
|---|---|
| `connect-triangle-strips #f` (per-strip draw path) | identical pixels |
| `vertex-buffers #f` (client arrays) | identical pixels |
| both toggles together | identical pixels |
| `CullFaceAttrib.MCullNone` on scene root | identical pixels |
| Force null `glDrawRangeElements`→`glDrawElements` (engine rebuild) | identical pixels (verified `range_is_null=1`) |
| Python-side primitive dump on device | indices/ends correct |
| `prepareGeomNow` munged-prim dump on device | indices/ends/rows correct |
| Instrumented upload log (`apply_index_buffer`) | 44 bytes, correct indices |
| Instrumented connected draw log | count=22, indexed, ends=4 — correct |
| Host desktop (1.10.16 llvmpipe) same scenes | correct |

Each toggle run was verified fresh (screenshot mtime + `SAVED3`
log + runtime config print), ruling out stale-file false negatives.

## Remaining decisive experiments (for the reviewer)

1. **Raw GLES2 strip test bypassing Panda** (written in
   `render_test.py::_raw_gl_test`, scene at t≈7.2s): needs the
   frozen-app `ctypes` stub completed
   (`_sysconfigdata__android_*` needs `build_time_vars` etc.; last
   error: `no attribute 'build_time_vars'` — provide a fuller stub
   or copy the host `_sysconfigdata__linux_x86_64-linux-gnu.py`
   content under the Android name, as the game boot does).
   If raw strip draws correctly → Panda state bug; if it also
   drops triangles → gfxstream/SwiftShader bug.
2. **Cross-renderer:** `-gpu host` fails here
   (`freedreno/vulkan ... /dev/dri/renderD128` + "Could not start
   renderer"); `-gpu angle_indirect` was rejected as invalid for
   this emulator build. Try on a machine with a working host GPU
   path, or a physical device.
3. **Per-strip draw instrumentation with `connect #f`** (the
   per-strip loop was not separately logged): log `ends[i]-start`
   and `client_pointer+start*stride` per strip on device.
4. **Workaround candidate if driver-confirmed:** convert
   multi-strip indexed tristrips to triangles (or non-indexed
   strips — proven correct) in the ES munger/GSG prepare path,
   narrowly gated to GLES2. Previous synthetic evidence:
   non-indexed connected strips and indexed triangles all render
   correctly on the same driver.

## Shader workstream (independent of the strip bug)

Port the iOS 4-stage default shader + alpha-test tracking onto
master's default shader (`glGraphicsStateGuardian_src.cxx`
~`:189-303`, created ~`:2409-2421`):
- multi-stage texture combiners (terrain blends, face/tattoo
  overlays) — currently stage 2+ dropped;
- `discard` alpha test for `M_binary` foliage;
- fog and simple lighting to match desktop;
- `p3d_MultiTexCoord1..3` attribs + `TextureMatrix[4]`.
This is required for terrain/face/foliage fidelity regardless of
how the strip issue resolves. The audit (§2.4) maps the iOS patch
onto the new pipeline.

## Performance / config notes

- `config/performance.prc` inherited settings to re-audit once
  rendering is correct: `hardware-animated-vertices #t`,
  `matrix-palette #t`, `driver-compress-textures #t`,
  `driver-generate-mipmaps #t`, `gl-immutable-texture-storage #t`,
  `textures-power-2 down`. None were implicated in the strip bug
  (toggles above), but they were not individually A/B'd on the
  real client.
- `gl-check-errors` is compiled out under NDEBUG in this build;
  a debug engine build is needed for GL error capture.

## How to rebuild the evidence

```bash
# render-test APK (stock wheel = current Phase 3 engine)
export JAVA_HOME=/home/glare/.local/share/mise/installs/java/temurin-17.0.21.1+2
android/build-render-test.sh --abi x86_64 \
  --panda-wheel /tmp/panda3d-inspect2/panda3d-1.11.0-cp313-cp313-android_x86_64.whl
adb install -r dist/android/render-test-x86_64.apk
# optional config toggles without rebuild:
printf 'connect-triangle-strips #f\n' | base64 -w0  # → files/render-test.prc via run-as
adb shell am start -n online.piratesclassic.androiddev/org.panda3d.android.PythonActivity
adb exec-out run-as online.piratesclassic.androiddev cat files/render-test-real.png > scene3.png
# host baseline:
xvfb-run -a env POC_RENDER_TEST_OUT=/tmp/poc-android-evidence/p4-host-render3.png \
  /tmp/poc-venv/bin/python android/render_test.py
```

Engine instrumentation (not committed): prints were added in the
cache tree's `glGraphicsStateGuardian_src.cxx` (`draw_tristrips`,
`apply_index_buffer`) writing to `$POC_ANDROID_FILES_DIR/pocdraw.log`
for primitives ≤64 verts; rebuild with the same makepanda command
as `android/build-engine.sh` (x86_64 only is enough). The one
behavioural change tested there (force null `glDrawRangeElements`)
is **not** in `android/patches/` — do not carry it without new
evidence.

## Known limitations of this investigation

- Emulator-only (SwiftShader/gfxstream); no physical-device or
  host-GPU data. Classification of the strip defect is open.
- Desktop baseline is Panda 1.10.16, Android is patched 1.11 —
  version and platform are confounded (no desktop 1.11 build).
- Raw-GL separation test unfinished (`ctypes` stub incomplete).
- No engine patch adopted; no game-client visual verification of
  a fix yet (dev server + game APK flow from Phase 3 still works;
  desktop refs captured, Android before-shots from Phase 3 stand).
