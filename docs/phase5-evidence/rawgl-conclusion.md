# Raw GLES2 separation test — connected indexed tristrips (Phase 5)

## Verdict

**Panda-state bug, not a fundamental gfxstream/SwiftShader driver bug**
(in the binary classification used in `docs/android-phase4-rendering.md` §Remaining:
"If raw strip draws correctly → Panda state bug; if it also drops triangles →
gfxstream/SwiftShader bug").

The exact failing Panda draw — one connected index buffer
`[0,1,2,3, 3,4, 4,5,6,7]` drawn as a **single**
`glDrawElements(GL_TRIANGLE_STRIP, 10, GL_UNSIGNED_SHORT, 0)` — renders
**both triangles of both quads** in a standalone native app with no Python/Panda.
The two supplementary Panda-like variants (element-array-buffer indices,
and `glDrawRangeElements`, and both combined) also render correctly raw.

Caveat: this excludes a driver fault for the draw call/layout itself and for
the EBO/DrawRange variants tested. It does **not** exclude a driver fault
triggered only by some other element of Panda's full GL state (extra enabled
vertex attribs, packed-color/texcoord/normal attribs, textures/samplers,
framebuffer/depth state, longer strips, attrib strides/offsets). Phase 4
already reported (not retested here) that in Panda itself
`connect-triangle-strips #f`, `vertex-buffers #f`, cull-none, and forcing
`glDrawElements` instead of `glDrawRangeElements` all changed nothing, so the
trigger is some Panda state those toggles did not change. Next isolation step
would be bisecting Panda GL state in this raw harness (add attribs/textures/
longer strips one at a time), or logging the full GL state at the failing
Panda draw and replicating it raw.

## Environment

- Emulator: AVD `poc-android-api36-x86`, API 36, `emulator-5554`,
  `sys.boot_completed=1`, display override 1280x720 (app surface 1280x642).
- App: standalone Java `Activity`+`SurfaceView` + JNI/EGL/GLES2 thread
  (`src/MainActivity.java`, `native.c`), case selected by intent extra:
  `am start -n com.example.rawgl/.MainActivity --ei case N`.
- Context requested: `EGL_CONTEXT_CLIENT_VERSION=2`, RGBA8/depth.
  Driver reports (same in every case, see `logcat-excerpt.txt`):
  - EGL `1.4 Android META-EGL`, client APIs `OpenGL_ES`
  - `GL_VERSION=OpenGL ES 3.0 (OpenGL ES 3.0 SwiftShader 4.0.0.1)`
  - `GL_RENDERER=Android Emulator OpenGL ES Translator (Google SwiftShader)`
  - `GL_VENDOR=Google (Google Inc.)`, shading language `OpenGL ES GLSL ES 3.00`
    (i.e. the translator reports its 3.0 max version, `ANDROID_EMU_gles_max_version_3_0`,
    even for an ES2 request — the same >=3.0 situation Panda sees)
  - `GL_MAX_TEXTURE_IMAGE_UNITS=16`, `GL_MAX_TEXTURE_SIZE=8192`,
    `GL_MAX_VERTEX_ATTRIBS=16` (raw driver limits; Panda's ES2 software
    `_max_texture_stages=1` is an engine cap, not this)
  - `eglGetCurrentContext()` verified == created context before drawing
    (`CONTEXT_CHECK ... match=1` in every case)
  - Vertex/fragment `compile_status=1`, program `link_status=1` in every case
  - `glGetError()` checked after every draw call: `0x0` every time,
    zero `GL_ERROR` lines in any case log.
- Geometry: two non-overlapping NDC quads (left x -0.9..-0.1, right
  x 0.1..0.9, both y -0.6..0.6), vertex order TL-red, BL-blue, TR-green,
  BR-yellow per quad. Magenta `(255,0,255)` clear. Explicit state each frame:
  depth test/cull/blend/stencil/scissor/dither disabled, `glFrontFace(CCW)`.
- Verification is double: (a) on-device `glReadPixels` samples (16 points/case:
  4 corner-insets + 2 triangle centroids per quad, 4 background) logged in
  `logcat-case<N>.txt`; (b) independent host analysis of `adb screencap`
  pixels (`verify.py` -> `verify-results.txt`). Both agree (±1 LSB).

## Results per case (required cases 1-4, supplementary 5-7)

| Case | Draw | Expected | Readback | Screencap | Verdict |
|---|---|---|---|---|---|
| 1 | `STRIP,4` indices `[0,1,2,3]` (one quad) | left quad full, right magenta | 16/16 | 9/9 | **PASS** |
| 2 | `STRIP,10` one connected draw `[0,1,2,3,3,4,4,5,6,7]` (exact Panda path) | both quads full (both triangles each) | 16/16 | 9/9 | **PASS** |
| 3 | two calls `STRIP,4` offsets 0 and 6 indices (12 bytes) | both quads full | 16/16 | 9/9 | **PASS** |
| 4 | `TRIANGLES,12` expanded `[0,1,2, 1,3,2, 4,5,6, 5,7,6]` | both quads full | 16/16 | 9/9 | **PASS** |
| 5* | supp: case 2 with indices in `GL_ELEMENT_ARRAY_BUFFER` | both quads full | 16/16 | 9/9 | **PASS** |
| 6* | supp: `glDrawRangeElements(STRIP,0,7,10)` client indices (dlsym'd) | both quads full | 16/16 | 9/9 | **PASS** |
| 7* | supp: EBO + `glDrawRangeElements(STRIP,0,7,10)` | both quads full | 16/16 | 9/9 | **PASS** |

*Supplementary, beyond the required four, added because Panda uses an
element buffer and (believing GLES>=3.0) the real `glDrawRangeElements`.)

Key sample values (identical in cases 2-7, frame 1 readback):
per quad TL inset `(201,32,22)`, BL `(10,32,223)`, TR `(10,223,22)`,
BR yellow `(202,223,32)`, triangle-A centroid `(85,85,85)`,
triangle-B centroid `(85,170,85)`; all background `(255,0,255)`.
The BR-yellow inset and triangle-B centroid are exactly the pixels that
Phase 4 reports missing in Panda (second triangle of each strip) — they are
present here, in both quads, in the single connected draw of case 2.
Case 1 differs only in that quad 2 is correctly absent (magenta).

## Evidence in this directory

- Screenshots: `case1.png`..`case4.png` (required), `case5.png`..`case7.png`
  (supplementary); descriptive copies `case1-single-strip-quad.png`,
  `case2-connected-multistrip-one-draw.png`, `case3-two-strip-draws.png`,
  `case4-triangles-expanded.png`, `case5-supplementary-EBO-connected.png`,
  `case6-supplementary-DrawRangeElements-client.png`,
  `case7-supplementary-EBO-DrawRangeElements.png`.
- `logcat-excerpt.txt` — version/renderer/`GL_MAX_*`, shader compile/link,
  context check, draw calls, `glGetError`, frame-1 `SAMPLE` lines per case.
  Full logs: `logcat-case1.txt`..`logcat-case7.txt`, `logcat-rawgl-all.txt`.
- `verify-results.txt` — output of `verify.py` (readback + screencap checks,
  `OVERALL: ALL PASS`).
- Source/build: `native.c`, `src/MainActivity.java`, `AndroidManifest.xml`,
  `build.sh` (javac+d8+aapt2, NDK clang, zipalign+apksigner with the shared
  poc-android-dev keystore), `run_all.sh`, APK at `out/rawgl.apk`.
- Reproduce: `./build.sh && ./run_all.sh && python3 verify.py`
  (emulator must be booted; app is force-stopped/uninstalled afterwards
  by the run script / cleanup, emulator left running).
