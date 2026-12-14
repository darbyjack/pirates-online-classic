# Phase 5 — Android geometry and shader corrections (resolution)

Branch `feature/android`, on top of Phase 4 (`1d4ecc6f`).
See `docs/android-phase4-rendering.md` for the investigation and
`docs/phase5-evidence/` for the raw-GL verdict and shader
implementation report.

## Root cause classification (updated)

The raw-GLES2 separation test (standalone native app, no Panda)
**passes all cases** on the same emulator/driver, including the
exact connected multi-strip `glDrawElements(GL_TRIANGLE_STRIP)`
Panda issues (`docs/phase5-evidence/rawgl-conclusion.md`).
Classification: **Panda GL state triggers the drop on
gfxstream/SwiftShader**; the precise state was not identified
(data, uploads, draw calls and entry points were all verified
correct in Phase 4). The compatibility path below removes the
trigger rather than the unknown state. Whether unmodified Panda
would also fail on a physical GPU is therefore still open — but
the decomposed geometry renders correctly on every renderer
tested, so the fix is safe either way.

## Fix A — geometry decomposition (commit `6a200be0`, widened `efd72c77`)

The GLES2 geom munger now decomposes **every indexed
`GeomTristrips`** primitive to indexed `GeomTriangles` at
premunge/munge time (`GeomTristrips::decompose`):

- Multi-strip primitives lost all triangles past the first per
  strip; single-strip `[0,1,3,2]` cards (char_gui panels) and
  long single strips (sky dome bands) lost their second
  triangle. Both layouts are now covered.
- Vertex data is shared unchanged: winding (Panda's decompose
  alternation handling matches desktop strip rendering), shade
  model, normals, UVs, colors, animation and indexed reuse are
  preserved. Degenerate join triangles are dropped by decompose.
- Conversion happens once per geom at load/prepare (premunge) or
  first cull (munge, cached) — never per frame. Desktop and iOS
  paths are untouched (code is `#ifdef OPENGLES_2`).
- Gate: `poc-convert-indexed-tristrips` (default `#t`; legacy
  alias `poc-convert-multistrip-tristrips` also honored — either
  set to `#f` disables). `NT_uint32` prims are excluded because
  decompose produces uint16 indices (no game BAM uses uint32).
- Cost, measured on host over the heaviest census models
  (jail interior, avatars, terrains, ocean, sky, char_gui):
  +5.7% index entries (~11 KB per large model), ~0.3 s total
  conversion for all of them at load.

## Fix B — GLES2 legacy default shader (commit `436086e2`)

Rebase of the iOS GLES2 default-shader patch onto pinned Panda
1.11 (`android/patches/panda3d-gles2-legacy-shader.patch`,
applies after the base patch; see
`docs/phase5-evidence/shader-implementation.md` for the
per-file map). The ES2 default shader now provides:

- Up to 4 texture stages (cap queried from
  `GL_MAX_TEXTURE_IMAGE_UNITS`), each with its own texcoord set
  (`p3d_MultiTexCoord0..3`), texture matrix (`p3d_TextureMatrix[4]`,
  projective `.xyw` preserved) and sampler.
- Faithful per-stage combine RGB/alpha ops/sources/scales
  (encoded from the actual `TextureAttrib` via new
  `SMO_ffp_combine_{a,b,c}_i` inputs) — modulate/decal/replace/
  add/blend etc., not a modulate approximation. Census: BAM
  stages are modulate; runtime Python uses blend/decal/replace
  and explicit combine calls (Interpolate/Replace/Modulate/Add).
- Alpha-test `discard` from `AlphaTestAttrib` (game foliage
  `M_binary` arrives as alpha-test ≥ 0.5), with
  `SSD_alpha_test` state tracking for rebinding.
- Fog (linear/exp/exp2) via a view-depth varying.
- Guarded per-vertex diffuse lighting reusing existing
  `SMO_light_source_i`/material plumbing; identity output when
  no lights/normals are present (previous appearance preserved).

Desktop GL and ES1 shader strings are byte-identical.

## Verification (emulator, x86_64, SwiftShader)

Render-test app (`android/render_test.py`), scenes 1–3:
previously failing indexed multi-strip cells (0,0)/(1,0) and
the `[0,1,3,2]` panel-card cell now match host pixel-for-pixel
(magenta-background fractions identical to desktop);
multi-stage cells compose stage 2 (scene 1 checker-modulated
cell and the terrain-like luminance-alpha cell).

Game (dev server on this host, `android-dev` account), compared
with Phase 3/4 captures and desktop references:

- Avatar chooser: sky wedge gone, moon/sky smooth, banners and
  PLAY/OPTIONS/QUIT complete, face features visible.
- Creation page 1: panel complete (no black wedge), skin-tone
  swatches solid/correct, jail floor stone (no blue triangles),
  wall complete.
- Port Royal spawn: green textured terrain (was white "snow"),
  foliage canopies with alpha (no opaque rectangles), complete
  buildings/minimap/HUD.
- Inventory: ornate panel frame complete (Phase 3 build was a
  see-through triangle mess); interior is the dark empty-panel
  parchment for the itemless test avatar (no items to verify
  against — see limitations).
- Jail loading screen: complete textures/frame.

Not captured this phase (bounded effort; user deprioritized
desktop references): creation pages 2–5, daytime sky, docks/
ocean sailing, quest dialog close-up, world map, chat window
(IME text path still parked from Phase 3; window itself renders
in Phase 3 shots), face close-up beyond chooser distance.

Host tests: `tests/android` — 19 passed (in the Panda venv;
the suite needs `panda3d` importable).

## Deliverables (this build)

- ARM64 APK (phone build, server baked to this box's LAN IP —
  rebuild with your own `--server` for other hosts):
  `dist/android/pirates-online-classic-game-arm64-v8a.apk`
  337,784,629 B, SHA-256
  `12094deea61f8ecdd233d22858cda95f5c99d77a592085e1adf93916b6931d76`
- x86_64 emulator APK (server `10.0.2.2`):
  `dist/android/pirates-online-classic-game-x86_64.apk`
  340,504,163 B, SHA-256
  `40aaf277a333bba32c4eaf4277e0fc3de281acf7a02bf7f698800e8e8d5c8683`
- Both signed with the dev key (outside repo, unchanged).

## Testing on a physical phone (same Wi-Fi)

1. This box's dev server must be running and listening on the
   LAN: it binds `0.0.0.0:6667` (Astron clientagent; internal
   ports stay loopback). Start/stop with
   `/tmp/poc-android-evidence/start-dev-server.sh` (logs in
   `/tmp/poc-android-evidence/p5-*.log`). If a phone-side
   connection times out, the host firewall may be blocking
   6667: `sudo ufw allow 6667/tcp` on this box.
2. The ARM64 APK above has server `192.168.4.68` baked in
   (this box's `eno2` address). If the box's DHCP address
   changes, rebuild:
   `android/build-game.sh --abi arm64-v8a --server <new-ip> --panda-wheel ~/.cache/poc-android-classic/wheels/patched/<arm64-wheel>`
   (wheel from `android/build-engine.sh`).
3. Sideload: copy the APK to the phone (USB, LAN share, or
   `adb install -r` over Wi-Fi debugging), allow install from
   unknown sources for the installer app, install, launch.
   No Google Play services needed.
4. Login is prefilled for the dev account (`android-dev`);
   pick an avatar (Eric Dockfish spawns in Port Royal,
   Nate Pugrat in the tutorial area, Jeremiah Truemonger).
   Do not use real credentials against this dev server.

Physical-device checklist (S24 Ultra):
- [ ] Install + cold launch, no crash; chooser sky/moon/banners complete
- [ ] Character creation: panel complete, swatches solid, pages 2–5 navigate
- [ ] Port Royal: terrain textured (not white), foliage alpha correct, ocean/sky no wedges
- [ ] Inventory/skills/quest/chat panels readable, no triangular holes
- [ ] Face close-up features (eyes/brows) at close camera
- [ ] TouchControls: simultaneous move + camera + USE/DRAW; background→resume
- [ ] Chat keyboard appears (text round-trip still unverified, Phase 3)
- [ ] Frame rate / thermals over 5 min of walking (SwiftShader numbers do not transfer)

## Remaining uncertainty

- Exact Panda GL state that triggers the strip drop on
  gfxstream is unidentified; decomposition avoids it. If a
  future Panda/driver update fixes the state issue, the
  conversion can be disabled with
  `poc-convert-indexed-tristrips #f` (personal.prc) to compare.
- ARM64 execution is **build-verified only** (no physical
  device run yet). Emulator verification is x86_64/SwiftShader.
- Lighting in the new default shader is a guarded diffuse
  approximation of desktop FF lighting; scenes tuned spot-on
  desktop may differ slightly in shade. No dedicated lighting
  regression scene exists yet.
- Fragment uniform usage of the 4-stage shader is ~25 vec4s;
  ES2 minimum guarantee is 16 — devices reporting fewer would
  fail program link (mitigated by the 4-stage cap from
  `GL_MAX_TEXTURE_IMAGE_UNITS`, but uniform count is the
  binding constraint on exotic hardware).
