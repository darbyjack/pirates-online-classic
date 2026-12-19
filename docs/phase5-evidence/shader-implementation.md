# P5 Workstream B — legacy (fixed-function) shader compatibility for GLES2

Engine tree edited: `/home/glare/.cache/poc-android-engine4/panda3d`
(already containing the Phase 2/3 local patch). No build was run (parent
integrates/builds). `panda/src/glstuff/glGeomMunger_src.*` was **not**
touched by this workstream (it shows modifications in `git status` from the
parent's concurrent Workstream A session).

Baseline references: `docs/phase4-evidence/p4-gsg-audit.md` §2 (lines
225–312), §1.5; `ios/engine/patches/panda3d-gles2-default-shader.patch`
(310 lines, 5 files); `docs/android-phase4-rendering.md` §"Shader workstream".

All line numbers below are current-tree lines in the edited files at the
time of writing (the tree also carries the pre-existing Phase 2/3 patch and
the parent's concurrent GeomMunger edits, so `git diff` for
`glGraphicsStateGuardian_src.cxx` mixes those hunks with mine — mine are the
shader strings, the `OPENGLES_2` blocks in `reset()`, and the
`set_state_and_transform()` block named below).

---

## 1. Game usage census (what the shader must implement)

### 1.1 Python (`pirates/`, `otp/`, `libpirates/` — grep counts)

`TextureStage.M*` mode setters (`.setMode(...)`, distinct call sites):

| Mode | Sites | Examples |
|---|---|---|
| `MModulate` | 7 | `Sail.py:153,419,467`, `SplattableObject.py:114,277,354`, `Window.py:80` |
| `MBlend` | 5 | `PirateMale.py:1253`, `PirateFemale.py:1273` (hair "light" stage), `SplattableObject.py:360`, `WorldCreator.py:390`, `EnvironmentEffects.py:310` |
| `MReplace` | 2 | `Water.py:115`, `StormEye.py:22` (see combine note below) |
| `MDecal` | 2 | `SplattableObject.py:112,166` (hole layers) |
| `MAdd` (TextureStage) | 0 in Python | `MAdd` grep hits (209) are almost all `ColorBlendAttrib.MAdd` — framebuffer blending, handled by `do_issue_blending()`, not texenv |

Combine API (`setCombineRgb`/`setCombineAlpha`, 31 calls total) is used
widely and is **load-bearing**, not decorative:

- Ops (counting `TextureStage.`/`TS.`/`ts.` spellings): `CMModulate` 13,
  `CMInterpolate` 8, `CMReplace` 8, `CMAdd` 2.
- Sources: `CSPrevious` and `CSTexture` dominate, then `CSConstant`,
  `CSPrimaryColor`; operands are almost always `COSrcColor` (RGB) /
  `COSrcAlpha` (alpha), with `CSPrimaryColor/COSrcAlpha` as the Interpolate
  factor in the lava flow (`DistributedIsland.py:1299`).
- Key users: sky dome stages (`SkyGroup.py:170-205`, Interpolate with an
  *animated* constant color via `setStageColor`), sails
  (`Sail.py:140-150`, `SplattableObject.py:334-338`), sea reflection
  (`SeaPatch.py:456-458`), lava (`DistributedIsland.py:1297-1306`),
  `StormEye.py:26-32`, `Boss.py:58-59` (Replace constant).

Conclusion: the iOS patch's mapping `M_combine → modulate` would be wrong
for Interpolate/Replace-constant stages (e.g. sky stage B/C with a black
constant would darken instead of no-op). This implementation therefore
extends the iOS encoding with a generic combine path (§3.3).

Alpha/fog/light usage:

- `AlphaTestAttrib.make(MAlways, 0)` ×3 (`SwampEffects.py:45`,
  `SeaPatch.py:181`, `DistributedIsland.py:544`) — i.e. explicitly *always*.
- Foliage does **not** carry `AlphaTestAttrib` in BAMs; it carries
  `TransparencyAttrib.M_binary`, which CullResult turns into
  `AlphaTestAttrib(M_greater_equal, 0.5)` at cull time
  (`panda/src/pgraph/cullResult.cxx:448`, `get_binary_state()`), and
  `M_alpha` objects get `AlphaTestAttrib(M_greater, 0.0)`
  (`cullResult.cxx:436`). So feeding the shader from `AlphaTestAttrib`
  (§3.4) covers foliage.
- Fog: `Fog()` objects + `setFog` in `TimeOfDayManager.py:41,499`,
  cutscene intervals; linear and exponential modes both occur in content.

### 1.2 BAM census (host Panda 1.10.16, all 3,113 BAMs)

Walked every GeomNode's geom states (per-geomstate counting, so shared
states are counted once per geom):

- On-stages per geom state: 1×46,073; 2×958; 3×3; 0×411. Max 3.
- Stage modes: **all 47,998 stage instances are mode 0 = `M_modulate`**
  (default stage; includes the 958 two-stage terrain cases).

So BAM content needs modulate + multi-stage plumbing; combine/blend/decal
arrive at runtime from Python (§1.1). Both are implemented.

---

## 2. Trunk reality checks that changed the rebase (vs. the iOS patch)

1. `determine_target_texture()` already filters to
   `get_max_texture_stages()` — `panda/src/display/graphicsStateGuardian.cxx:3796`
   (filter call at ~3816). There is **no hardcoded `filter_to_max(1)`** in
   this tree to remove; raising `_max_texture_stages` (§3.1) is sufficient
   and is the only change needed there.
2. `SSD_tex_gen = 0x4000` already exists (`panda/src/gobj/shader.h`), so
   the iOS `SSD_alpha_test = 0x4000` **collides**. I used `0x10000`
   (`shader.h:346`), the next free bit.
3. Trunk has no `SMP_row3` piece (the iOS patch used it); the single-vec4
  upload piece is `SMP_vec4` (`shader.h` ShaderMatPiece enum).
4. Trunk's default shader already uses `vec3` projective texcoords with a
   single `p3d_TextureMatrix` and `texture2DProj` — preserved per stage
   (`.xyw`), unlike the iOS vec2 rebase base.
5. `SMO_texcolor_i` already fetches per-stage `TextureStage::get_color()`
   from the unfiltered `_target_rs`
   (`graphicsStateGuardian.cxx` SMO_texcolor_i case) and its dependency
   includes `SSD_frame` (`shader.cxx:503`), so animated stage constants
   (SkyGroup) stay live if I bind a `p3d_TexColor[4]` uniform to it —
   no new fetcher needed for constants.
6. Texcoord-set binding is generic trunk machinery: `p3d_MultiTexCoord<i>`
   reflection sets `_append_uv = i`
   (`panda/src/glstuff/glShaderContext_src.cxx:534-536`), and
   `update_shader_vertex_arrays` resolves stage `i`'s texcoord name via
   `_state_texture->get_on_stage(texslot)`
   (`glShaderContext_src.cxx:2583-2592`). Stages 1..3 therefore bind their
   own texcoord sets with no new code (see caveat §5.2). Texture binding
   `STO_stage_i` (`graphicsStateGuardian.cxx` `fetch_specified_texture`)
   and the `SMO_texmat_i`/`SMO_texcolor_i` fetchers all use the
   **unfiltered** `_target_rs` attrib, first N stages in sort order — my
   new fetchers follow the same convention (§3.2), which is consistent for
   ≤4 stages (the overwhelmingly common case; BAM max is 3).

---

## 3. Changes per file

### 3.1 `panda/src/glstuff/glGraphicsStateGuardian_src.cxx`

Diff vs. pre-existing tree (excluding the pre-existing Phase 2/3 texture
-format hunks in the same file):

- **Default vertex shader** (`default_vshader`, ES2 branch at ~:231):
  attribs `p3d_MultiTexCoord0..3`, `p3d_Normal`; varyings
  `texcoord0..3` (vec3, conditional highp/mediump exactly like trunk's
  single-texcoord pattern), `color`, `fogdist`; uniforms
  `p3d_TextureMatrix[4]`, `p3d_ModelViewMatrix`, `p3d_NormalMatrix`,
  `p3d_FFPState`, `p3d_LightSource[4]` (struct with `diffuse`, `position`,
  `attenuation`, `spotDirection`, `spotCosCutoff`, `spotExponent` — member
  names/types exactly as trunk's `reflect_uniform` LightSource branch
  expects), `p3d_LightModel.ambient`, `p3d_Material.{ambient,diffuse,emission}`.
  Texcoords are `(p3d_TextureMatrix[i] * p3d_MultiTexCoord[i]).xyw`
  (projective, as trunk). Lighting is per-vertex and guarded (§4).
- **Default fragment shader** (`default_fshader`, ES2 branch at ~:395):
  samplers `p3d_Texture0..3`, uniforms `p3d_FFPState`, `p3d_FFPTexModes`,
  `p3d_FFPCombineA/B/C[4]`, `p3d_TexColor[4]`, `p3d_ColorScale`,
  `p3d_Fog` struct; `apply_stage()` + generic combine helpers
  (`pick_src/pick_rgb/pick_alpha/combine_rgb/combine_alpha`),
  `alpha_passes()` with `discard`, fog mix. Stage 0 keeps the
  `p3d_TexAlphaOnly` text hack. Desktop and `OPENGLES_1` branches of both
  strings are byte-identical to before (the shared tail was duplicated
  into each branch; `#else` is now GLES2-only).
- **`reset()` inv-state mask** (~:1092, `#ifdef OPENGLES_2`): clears the
  AlphaTest/Material/Light/Fog care bits for the non-FF pipeline, mirroring
  the FF list — these slots are now consumed as shader uniforms.
- **`reset()` max stages** (~:4075, `#ifdef OPENGLES_2`): queries
  `GL_MAX_TEXTURE_IMAGE_UNITS`, sets `_max_texture_stages = min(4, value)`
  (only when `!has_fixed_function_pipeline()`; FF path untouched). This is
  what lets `determine_target_texture()` keep up to 4 stages for the
  default shader.
- **`set_state_and_transform()`** (~:13363, `#ifdef OPENGLES_2`): after the
  shader context has been updated, sets the AlphaTest/Fog/Light/Material
  `_state_mask` bits so the state-equality early-out remains valid.

### 3.2 `panda/src/display/graphicsStateGuardian.cxx`

- `#include "alphaTestAttrib.h"` (:60).
- `ffp_combine_arg()` helper (:1162): encodes a combine argument as
  `source*10 + operand` (sources 0 texture, 1 constant, 2 primary,
  3 previous, 4 constant-color-scale, 5 last-saved; undefined → texture,
  matching `get_texture_src_type`).
- `SMO_ffp_state` fetcher (:1306): `(alpha_func, alpha_ref, fog_mode|-1,
  has_lights)` from `AlphaTestAttrib`/`FogAttrib`/`LightAttrib` in
  `_target_rs` (via `get_attrib_def`, like SMO_attr_fog).
- `SMO_ffp_texmodes` fetcher (:1323): per-stage codes 0 skip, 1 modulate
  (incl. modulate_glow/gloss), 2 decal, 3 replace, 4 add, 5 blend,
  6 blend-color-scale, 7 combine; capped at `min(4, get_max_texture_stages())`.
  Note `count` is 1 here (one vec4 holds all four codes) — do not cap by it.
- `SMO_ffp_combine_a_i/b_i/c_i` fetchers (:1371): per-stage
  (rgb_mode, alpha_mode, saved_flag, 0), rgb args 0–2 + alpha arg 0,
  alpha args 1–2 + rgb/alpha scale. Filled for *all* stages (saved-result
  bookkeeping applies to simple modes too).

### 3.3 `panda/src/gobj/shader.h` / `shader.cxx`

- New `SMO_ffp_state`, `SMO_ffp_texmodes`, `SMO_ffp_combine_a_i`,
  `SMO_ffp_combine_b_i`, `SMO_ffp_combine_c_i` (`shader.h:220-233`);
  `SSD_alpha_test = 0x10000` (`shader.h:346`, see §2.2).
- `cp_dependency()` (`shader.cxx:505`): `SMO_ffp_state →
  SSD_alpha_test|SSD_fog|SSD_light`; texmodes/combine → `SSD_texture`.
- `cp_size()` returns 1 for all five (`shader.cxx:555`).
- `cp_add_mat_spec()` array-part list extended with the three combine
  inputs (`shader.cxx:689`), required for `_index`/`_array_count` cache
  offset computation.

### 3.4 `panda/src/glstuff/glShaderContext_src.cxx`

- `#include "alphaTestAttrib.h"`, `#include <cstdio>` (:26, :30).
- **TextureMatrix array (OPENGLES_2 only, :954)**: when `param_size > 1`,
  queries `glGetUniformLocation("p3d_TextureMatrix[i]")` per element and
  emits one `SMP_mat4_whole` spec per element with `_index = i` (the iOS
  approach, adapted to trunk's spec/cache machinery). Non-ES2 paths keep
  the existing single `SMP_mat4_array` upload.
- **`p3d_FFPState`/`p3d_FFPTexModes`** reflection (:1522): vec4 →
  `SMO_ffp_state`/`SMO_ffp_texmodes`, piece `SMP_vec4`.
- **`p3d_FFPCombineA/B/C` + `p3d_TexColor`** reflection (:1539):
  vec4 arrays → `SMO_ffp_combine_{a,b,c}_i` / existing `SMO_texcolor_i`,
  piece `SMP_vec4_array`.
- **`set_state_and_transform()`** (:2363): `AlphaTestAttrib` changes set
  `SSD_alpha_test`, so `p3d_FFPState` rebinds when alpha-test state changes
  (Fog/Light/Material/Texture tracking already existed).

---

## 4. Lighting — implemented (cheap, no new plumbing)

Existing reflection/fetch plumbing was sufficient: `p3d_Normal` attrib
(generic), `p3d_NormalMatrix` (mat3, `SMO_apiview_to_model` transpose3x3),
`p3d_LightSource[i].*` (`SMO_light_source_i`), `p3d_LightModel.ambient`
(`SMO_light_ambient`), `p3d_Material.*` (`SMO_attr_material`). The vertex
shader computes, per vertex:

```
lit = ambient * mat_ambient + mat_diffuse * Σ diffuse_i + mat_emission
```

over up to 4 lights: directional (`position.w==0`, direction = normalized
`position.xyz`), point (view-space vector, attenuation
`1/(a0+a1·d+a2·d²)`), spot (cone factor from `spotCosCutoff`/
`spotExponent`, with a `pow(0,0)` guard). No specular, no per-fragment
lighting, no sphere-light radius softening.

**No-light / no-normal identity guarantees** (output identical to the old
unlit shader in these cases):

- `p3d_FFPState.w` (has-lights flag from `LightAttrib::has_any_on_light()
  && !has_all_off()`) is 0 ⇒ `lit = vec3(1)`.
- Missing normal column ⇒ attrib is disabled, generic value `(0,0,0,1)`
  ⇒ transformed normal ≈ 0 ⇒ `lit = vec3(1)`.
- The default filler light 0 has `diffuse = 0` (`fetch_specified_light`
  for an empty light), so even flag-on with no real lights adds nothing.

Caveats for the integrator: normals are bind-pose (the default shader has
never had skinning attribs — unchanged, out of scope); `_color_scale_via_
lighting` GSG logic is not replicated; materials with black ambient will
darken faces away from lights exactly as FF would (intended, but visually
new vs. the current Android build — compare against desktop).

---

## 5. Risks / unknowns for the integrator

1. **Not built.** Per instructions I did not run makepanda. I *did* verify
   the two ES2 shader strings standalone: extracted them verbatim from the
   edited file and compiled+linked them on a Mesa llvmpipe GLES2
   surfaceless EGL context (compile 1, link 1, empty logs), and enumerated
   active uniforms — all names/types match trunk reflection expectations
   (`LightSource[i].attenuation` vec3, `spotExponent` float, `Fog.*`,
   `Material.*`, `NormalMatrix` mat3, `TextureMatrix[0]` size 4). On Mesa,
   `p3d_TextureMatrix[1..3]` locations are 60/61/62 (not stride-4), which
   validates the per-element location query. C++ was only eyeballed —
   watch for: `snprintf` (added `<cstdio>` include), `std::min` usage
   (already used in both files), `LVecBase4` double→float conversions in
   the texmodes fetcher (same pattern as the iOS patch).
2. **>4 stages / filtered-vs-unfiltered mismatch (pre-existing trunk
   semantics).** Texture/texmat/combine/color fetchers use the unfiltered
   `_target_rs` (first 4 by sort); texcoord remap uses the filtered
   `_state_texture`. They agree iff ≤4 stages survive filtering (BAM max
   is 3; runtime Python stacks are ≤4 in the cases found). A >4-stage
   stack whose dropped stage is not the last by sort would misbind
   texcoords — same bug exists today for custom shaders; not addressed here.
3. **Premunge interaction (Workstream A).** `glGeomMunger_src.cxx:269-306`
   already pulls texcoord columns for *all* on-stages of the premunging
   state's TextureAttrib, so multi-set texcoords should be present in
   munged data. But the munger state's `_texture` may itself be filtered
   upstream (`stateMunger`/`standardMunger`, parent's files) — if premunge
   happens before GSG creation, `_max_texture_stages` is still the base
   default 1. Worth checking that munged formats retain `texcoord1..3`
   columns for 2-stage BAM terrain.
4. **Fragment uniform count.** The ES2 fragment shader uses ~25 vec4
   uniform slots (FFPState, FFPTexModes, CombineA/B/C×4, TexColor×4,
   TexAlphaOnly, ColorScale, Fog×5). ES 2.0 guarantees only 16
   (`GL_MAX_FRAGMENT_UNIFORM_VECTORS` minimum); Mesa/SwiftShader/real
   Android devices report ≥224, but a minimum-spec device could fail to
   link. If that ever matters, `p3d_TexColor` and the combine arrays are
   the ones to pack down.
5. **M_blend semantics.** I implemented Panda's own shader translation
   (`mix(prev, stageColor, tex.rgb)`, `shaderGenerator.cxx:1705`) rather
   than raw GL_BLEND (alpha-factor toward env color) and rather than the
   iOS patch's `prev*(1-tex.rgb)` (missing the stage-color term, which
   matters for hair tinting). For luminance/luminance-alpha mask textures
   `tex.rgb ≈ tex.a`, so the readings mostly coincide; verify hair
   visually against desktop.
6. **Combine edge semantics.** Dot3 RGB is implemented
   (`4·dot(a,b)` replicated); Dot3 RGBA alpha falls back to modulate.
   `CSConstantColorScale` multiplies by `p3d_ColorScale` in-shader
   (matches FF `involves_color_scale` handling). Saved-result tracking
   follows Panda's `last_stage`/`last_saved_result` model (a saved stage
   does not become "previous"); crossbar cases with interleaved saved
   stages are approximated by the single `saved` variable.
   Shader-only modes (`M_normal`, `M_glow`, …) map to code 0 (skip), as in
   the iOS patch — fine for the default shader, which cannot do normal
   mapping anyway.
7. **Alpha test now also discards for `M_alpha`** (alpha > 0, per
   CullResult composition) — this matches FF intent and should only prune
   zero-alpha fragments, but watch text rendering: glyphs rely on the
   `p3d_TexAlphaOnly` hack on stage 0, and alpha is evaluated after
   stages, so text should be unaffected. The 3 Python
   `AlphaTestAttrib.make(MAlways, 0)` sites pass through (`func > 7.5`).
8. **Fog `p3d_Fog.start` is optimized out** by the compiler (the shader
   uses `end`+`scale`, where scale = 1/(end−start) from `SMO_attr_fog`) —
   harmless; reflection simply never sees it.
9. **Devices reporting `GL_MAX_TEXTURE_IMAGE_UNITS < 4`** (ES 2.0 minimum
   is 2): stages are capped by that value in both the filter and my
   fetchers, and samplers 2/3 are then skipped by mode codes — graceful.
   Texture *units* assigned to samplers are by `STO_stage_i` order in
   `glShaderContext_src.cxx` (`p3d_TextureN` → sequential `_tex_spec`
   index), independent of the GL unit count, so no unit ≥ limit is bound
   for skipped stages... except the sampler *uniform values* for skipped
   stages still point at units 2/3 if a ≥3-stage state later appears with
   a lower cap — modes gate sampling, so this is inert.
10. **Lighting as a visual change.** Terrain/buildings will shade (and can
    go darker than today's unlit Android shots) wherever the scene graph
    has lights on and geometry has normals — that is the point, but
    expect screenshot diffs vs. Phase 3/4 captures. Nodes with
    `setLightOff()` (e.g. lava, `DistributedIsland.py:1277`) are handled
    by the has-lights flag.

---

## 6. Suggested integrator checks

1. Build x86_64 engine; confirm no compile errors in the 5 files.
2. `render_test.py` scene 3 multi-stage cell + real client: terrain
   (2-stage modulate), sky (combine Interpolate), hair (M_blend),
   foliage (discard), fog at distance, lit vs `setLightOff` geometry,
   GUI/text (no-normal, no-light identity cases).
3. Log `max texture stages` debug line at GSG creation on device
   (expect 4 on SwiftShader; Mesa desktop here reports
   `GL_MAX_TEXTURE_IMAGE_UNITS = 32`).
4. If the default shader fails to link on some device, Panda falls back
   to red/no shader (`do_issue_shader` validity check) — look for
   `GLCAT` shader compile errors naming `p3d_FFP*` uniforms first.

Files changed by this workstream (5):

```
panda/src/gobj/shader.h                          +20
panda/src/gobj/shader.cxx                        +15
panda/src/display/graphicsStateGuardian.cxx      +144
panda/src/glstuff/glShaderContext_src.cxx        +78
panda/src/glstuff/glGraphicsStateGuardian_src.cxx (shader strings + 3 OPENGLES_2 blocks; file also contains pre-existing Phase 2/3 hunks)
```
