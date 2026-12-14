# P4 Source Audit — Patched Panda3D Android/GLES2 Rendering Path

**Scope:** read-only audit of the pinned engine tree at
`/home/glare/.cache/poc-android-engine4/panda3d` (HEAD `ec9ea0a93`, detached,
identical to `origin/master` locally), with the local Android/texture patch.
Symptoms to explain: **(a)** alternate triangles of textured quads missing or
wrong/black/blue in real BAM models but not in synthetic Panda geometry;
**(b)** second texture stage not applied on Android; **(c)** multi-stage
terrain washed white; **(d)** alpha-tested game foliage opaque rectangles
while a synthetic alpha-tested card renders fine.

All `file:line` citations are relative to the engine tree root unless noted.
Corroborating BAM facts are taken from the parent session's census in
`/tmp/poc-android-evidence/p4-census/census-summary.txt` and
`strips-and-baseline.log` (host Panda 1.10.16 reads of the same BAMs).

---

## 0. How `pandagles2` is assembled

- `panda/metalibs/pandagles2/CMakeLists.txt:10` — metalib components:
  `p3egldisplay_gles2 p3gles2gsg p3glstuff p3x11display`;
  `makepanda/makepanda.py:5043-5052` — Android build swaps in
  `p3androiddisplay_composite1` instead of egldisplay.
- `panda/src/gles2gsg/gles2gsg.h:52` — `#undef SUPPORT_FIXED_FUNCTION`;
  `:315` — `#undef SUPPORT_IMMEDIATE_MODE`. The GLES2 GSG therefore has **no
  fixed-function pipeline at all**; every draw goes through a GLSL program.
- `panda/src/gles2gsg/gles2gsg.cxx` is a one-liner including
  `glstuff_src.cxx`, i.e. the shared
  `panda/src/glstuff/glGraphicsStateGuardian_src.cxx` (17,044 lines) compiled
  with `OPENGLES`/`OPENGLES_2` defined (`gles2gsg.h:44-50`).
- Android GSG: `panda/src/androiddisplay/androidGraphicsStateGuardian.h:25`
  `AndroidGraphicsStateGuardian : public GLES2GraphicsStateGuardian`;
  ES2 context requested at
  `panda/src/androiddisplay/androidGraphicsStateGuardian.cxx:227-229`
  (`EGL_CONTEXT_CLIENT_VERSION, 2`); extension procs via
  `eglGetProcAddress` (`:375-378`). No draw-path overrides in the Android GSG.

---

## 1. Draw path: triangles / tristrips / fans, VBO vs client arrays, attribs

### 1.1 Primitive → GL translation

All polygon draws funnel through `reader->get_num_vertices()`, which for
indexed primitives is *index count* (`data_size_bytes / index_stride`,
`panda/src/gobj/geomPrimitive.I:558-570`). There is **no `count/3` or
`count*3` anywhere in the draw paths** — counts passed to GL are always index
counts (or vertex counts for `glDrawArrays`).

| Panda primitive | GSG entry | Indexed path | Non-indexed path |
|---|---|---|---|
| GeomTriangles | `draw_triangles` `glGraphicsStateGuardian_src.cxx:5507-5567` | `_glDrawRangeElements(GL_TRIANGLES, min, max, num_vertices, type, ptr)` `:5542-5547` | `glDrawArrays(GL_TRIANGLES, first_vertex, num_vertices)` `:5558-5560` |
| GeomTristrips | `draw_tristrips` `:5635-5755` | connected: one strip draw `:5667-5678`; separate: per-strip `ends[i]-start` `:5717-5728` | connected `:5689-5691`; separate `:5739-5745` |
| GeomTrifans | `draw_trifans` `:5883-5956` | per-fan `:5920-5930` | per-fan `:5941-5947` |
| Lines/strips/points | `:6060+`, `:6185+`, `:6417+` | analogous | analogous |

Details that matter:

- **Index type** comes from `get_numeric_type()` (`:10464-10520`):
  `NT_uint16→GL_UNSIGNED_SHORT` (`:10467-10468`),
  `NT_uint32→GL_UNSIGNED_INT` (`:10470-10472`, requires
  `OES_element_index_uint` on ES2), `NT_uint8/NT_packed_*→GL_UNSIGNED_BYTE`
  (`:10477-10480`, **not a legal ES2 index type** — see §6 refuted list).
- **`glDrawRangeElements` on ES2 is the null fallback.** It is only loaded
  for real when `is_at_least_gles_version(3,0)`
  (`:1189-1193`); otherwise it stays `null_glDrawRangeElements`
  (`:1185`), which forwards to `glDrawElements` ignoring start/end
  (`:128-134`). So min/max (`reader->get_min_vertex()/get_max_vertex()`,
  recomputed in `panda/src/gobj/geomPrimitive.cxx:1935+`) cannot clip
  anything on the ES2 emulator context.
- **Non-indexed offset**: `reader->get_first_vertex()` +
  `first_vertex + start` in strip/fan loops (`:5734`, `:5744`).
  For indexed primitives `get_first_vertex()` instead returns the *first
  index value* (`geomPrimitive.cxx:2297-2310`) and is unused by the indexed
  paths.
- **Separate-strip stepping**: indexed `start = ends[i] + 2` (`:5730`),
  non-indexed `start = ends[i] + 2` (`:5747`). This consumes the 2
  degenerate vertices `GeomTristrips` inserts between internal strips
  (`get_num_unused_vertices_per_primitive()==2`,
  `panda/src/gobj/geomTristrips.cxx:240-243`; written by
  `append_unused_vertices` `:483-507`). Trifans correctly use
  `start = ends[i]` (`:5932`, `:5949`, no unused verts).
- **Connected-strip path** (`connect_triangle_strips`, default `#t`,
  `panda/src/gobj/config_gobj.cxx:234-240`; game does not override it):
  one `GL_TRIANGLE_STRIP` draw over the whole index array including
  degenerates (`:5654-5693`). Wireframe disables it (`:5654`).

### 1.2 GeomQuads — does not exist in this tree

There is **no `GeomQuads` class and no `PT_quads`** in Panda 1.11:
`PrimitiveType` is only `{PT_none, PT_polygons, PT_lines, PT_points,
PT_patches}` (`panda/src/gobj/geomEnums.h:167-172`). Quads in BAMs arrive as
`GeomTriangles` or `GeomTristrips` (census: e.g. `mp_2000.bam` 129
GeomTriangles + 58 GeomTristrips; `navy_jail_interior.bam` 395 tristrips +
48 triangles; texture cards are indexed GeomTristrips, vertex list
`[0,1,3,2]`, vs synthetic CardMaker `[0,1,2,3]` non-indexed — census
`strips-and-baseline.log`). Decomposition to triangles
(`GeomTristrips::decompose_impl`, alternating-winding handling at
`geomTristrips.cxx:334-355`) is only invoked by the munger when the GSG
lacks a feature (`panda/src/display/standardMunger.cxx:183-218`); the GL GSG
advertises tristrips/fans/indexed/flat-last-vertex
(`glGraphicsStateGuardian_src.cxx:1043-1052`), and wireframe is *not*
advertised on ES (`:1054-1062`), so BAM tristrips are **not** decomposed on
Android — they reach `draw_tristrips` as-is.

### 1.3 Primitive restart / strip-cut

ES2: nothing. Strip-cut support is only advertised for GLES ≥ 3.0
(`:1137-1144`, `glEnable(GL_PRIMITIVE_RESTART_FIXED_INDEX)`), and the
strip-cut code paths exist only in the `*_adjacency` and line-strip draws
(`:5781-5821`, `:6182+`, `:6305+`) — all compiled out or unreachable on ES2
(`draw_tristrips_adj` is `#ifndef OPENGLES`, `:5760`). Census confirms BAM
index lists contain **no `0xFFFF` restart markers** (`restartFFFFcount=0`
everywhere) and use degenerate gaps instead.

### 1.4 VBO vs client arrays; `setup_primitive`

- `_supports_buffers = true` unconditionally for `OPENGLES_2`
  (`:1851-1857`, core `glGenBuffers` etc.).
- `setup_array_data` (`:7324-7380`): client-memory path (unbind
  `GL_ARRAY_BUFFER`, return host pointer) when `!vertex_buffers` or usage
  hint `< gl_min_buffer_usage_hint` (default `UH_stream`,
  `panda/src/glstuff/glmisc_src.cxx:139-140`); otherwise prepare VBO,
  `update_vertex_buffer`, bind, return `nullptr` as offset-0 pointer
  (`:7368-7379`). Stride over `_max_vertex_attrib_stride` aborts the geom
  (`:7350-7356`); the limit is queried only on GLES ≥ 3.1 (`:3837-3842`),
  otherwise guessed as 2048 on ES (`:3853-3857`) — BAM strides (20–52, census)
  are far below either limit, so this check cannot fire for game geometry.)
- `setup_primitive` (`:7569-7604`): client pointer if no buffers / UH_client
  / `!vertex_buffers`; else `prepare_now` + `apply_index_buffer`, then
  `client_pointer = nullptr` (`:7601-7603`) trusting the
  `GL_ELEMENT_ARRAY_BUFFER` binding set by `apply_index_buffer`.
- `apply_index_buffer` (`:7420-7472`) **early-returns without binding** when
  `reader->get_modified() == UpdateSeq::initial()` (`:7424-7427`). For BAM
  primitives this is refuted as a trigger: BAM fillin sets
  `_modified = Geom::get_next_modified()`
  (`panda/src/gobj/geomPrimitive.cxx:2248`). But the pattern is fragile:
  `setup_primitive` assumes the buffer is bound whenever it returns true.
  Same shape in `update_vertex_buffer` (`:7180-7183` early return), except
  vertex setup re-binds afterwards (`:7368-7375`) — index setup does not.
- Uploads: `update_vertex_buffer` `:7210-7216` (`glBufferData` on
  size/usage change, else `glBufferSubData`), `apply_index_buffer`
  `:7455-7462` likewise. Sizes are full client buffers
  (`reader->get_data_size_bytes()`), no sub-range uploads.

### 1.5 Vertex-attrib setup (the shader path actually used)

Fixed-function `update_standard_vertex_arrays` (`:5181-5357`) is compiled
out (`SUPPORT_FIXED_FUNCTION` undef). `begin_draw_primitives` therefore
always takes the shader branch (`:5120-5164`) → 
`CLP(ShaderContext)::update_shader_vertex_arrays`
(`panda/src/glstuff/glShaderContext_src.cxx:2503-2697`):

- Per `_var_spec` entry (only attribs the program declares): look up column
  by name via `get_array_info(name, …, normalized, start, stride, divisor,
  num_elements, element_stride)` (`:2600-2604`;
  `normalized = (contents == C_color)`,
  `panda/src/gobj/geomVertexData.cxx:2276`).
- `client_pointer += start` (`:2609`), then `glVertexAttribPointer(p,
  num_values, type, normalized, stride, client_pointer)` (`:2622-2623`),
  advancing by `element_stride` per element (`:2634-2635`). Stride/offset
  come straight from `GeomVertexColumn`/`GeomVertexArrayFormat` — no
  ES-specific recomputation.
- **Packed-color special case** (`:2615-2619`):
  `NT_packed_dabc` → `_glVertexAttribPointer(p, GL_BGRA, GL_UNSIGNED_BYTE,
  GL_TRUE, …)`. On ES2 `GL_BGRA` is macro-defined to `GL_BGRA_EXT`
  (`gles2gsg.h`, `#define GL_BGRA GL_BGRA_EXT`) and core ES2
  `glVertexAttribPointer` rejects size=`GL_BGRA_EXT` → the attrib pointer
  keeps its previous value (stale buffer/offset from an earlier geom).
  This branch is *supposed* to be unreachable on ES because
  `_supports_packed_dabc = false` for `OPENGLES` (`:1603-1605`) forces the
  munger to unpack (see §1.6) — but any geom that bypasses munging
  (premunged data, munger-less draw) hits it. The same pattern exists in
  `update_shader_vertex_format` (`:5474-5479`, only used with
  `gl-fixed-vertex-attrib-locations`, game sets it `#f`) and the FF path
  (`:5281-5283`, compiled out).
- Missing column → attrib disabled + constant: color ← scene-graph color
  (`:2641-2647`), transform_index ← `(0,1,2,3)` (`:2649-2651`),
  transform_weight ← `(0,0,0,1)` (`:2653-2656`). Leftover attribs ≥ max
  location disabled (`:2673-2677`).
- Attrib locations: `p3d_Vertex=0` always bound (`:3403-3404`),
  `p3d_Normal=2`, `p3d_Color=3` (`:3409-3410`); `p3d_MultiTexCoord0` gets
  the linker-chosen slot reported by `glGetActiveAttrib` (reflection at
  `:534-536`). `gl-fixed-vertex-attrib-locations` is `#f` in game config
  and engine-default false (`glmisc_src.cxx:278-279`).
- **Texcoord remap**: for `p3d_MultiTexCoord<i>`, `texslot=i` is resolved
  against `_state_texture->get_on_stage(i)` and the attrib name is replaced
  by that stage's texcoord name (`:2583-2592`). `_state_texture` is the
  *filtered* attrib (see §2.2).
- Divisor: `set_vertex_attrib_divisor` (`glGraphicsStateGuardian_src.I:314-322`)
  is a no-op unless instancing extensions loaded; BAM arrays are divisor 0.
- VAOs: `_supports_vao` may be true via `GL_OES_vertex_array_object`
  (`:1996-2004`) but a VAO is only bound for non-ES core profiles
  (`:4050-4060`). On ES2 everything uses VAO 0 / global state, reprogrammed
  per geom by the calls above. No VAO is ever created on this path.

### 1.6 Munging (format conversion before upload)

`CLP(GeomMunger)::munge_format_impl` (`glGeomMunger_src.cxx:86-299`):

- `NT_packed_dabc` color → 4×`NT_uint8` when unsupported (`:118-123`, again
  `:153-167`); on ES `_supports_packed_dabc=false` always (`:1603-1605`).
  `NT_packed_ufloat` → float32 (`:125-131`); `NT_float64` → float32 on ES
  (`:133-150`). BAMs are float32 (census), so only the packed-color
  conversion fires. Data conversion itself is `GeomVertexData::convert_to`
  (generic, platform-independent).
- Hardware skinning: `StandardMunger::munge_data_impl`
  (`panda/src/display/standardMunger.cxx:125-162`) picks `AT_hardware`
  when `hardware_animated_vertices` (game `#t`,
  `config/performance.prc:47`) and the blend table fits
  (`get_max_vertex_transforms()`), or when shader skinning is flagged
  (`:126-129`). The GL munger then *replaces* `transform_blend` with new
  `transform_weight`/`transform_index` arrays
  (`glGeomMunger_src.cxx:169-201`). Positions stay in bind pose;
  skinning is expected from the program.
- `gl_interleaved_arrays`/`gl_parallel_arrays` default false
  (`glmisc_src.cxx:118-131`); premunge (called by `flattenStrong` paths)
  always interleaves primary columns and only pulls in texcoords for
  stages present in the premunging state's TextureAttrib
  (`glGeomMunger_src.cxx:385-484`, used-stage filter `:424-461`).

---

## 2. GLES2 shader pipeline: what fixed-function state becomes

### 2.1 The default/fallback shader (the only shader in practice)

Created at `glGraphicsStateGuardian_src.cxx:2408-2421` whenever
`!has_fixed_function_pipeline()` — i.e. always on GLES2:
`_default_shader = Shader::make(SL_GLSL, default_vshader, default_fshader)`.
The game sets no custom `ShaderAttrib` anywhere (grep of `libpirates/` +
`otp/`: no `setShader`/`ShaderAttrib`), and auto-shader generation is
Cg-only: `ensure_generated_shader` is entirely inside `#ifdef HAVE_CG`
(`panda/src/display/graphicsStateGuardian.cxx:3993-3996`), and Cg is
excluded on ES (`glGraphicsStateGuardian_src.cxx:77`). So **every game geom
is drawn with this one program**:

Vertex (`:189-223`, ES branch `:202-215`): attribs `p3d_Vertex`,
`p3d_Color`, `p3d_MultiTexCoord0` only; uniforms
`p3d_ModelViewProjectionMatrix`, single `p3d_TextureMatrix` (mat4, `:217`),
`p3d_ColorScale`. `texcoord = (p3d_TextureMatrix * p3d_MultiTexCoord0).xyw`
(`:221`); `color = p3d_Color * p3d_ColorScale` (`:222`). **No normal attrib,
no lighting, no fog, no skinning attribs.**

Fragment (`:269-303`, ES branch `:281-302`): one sampler `p3d_Texture0`
(`:290`), `gl_FragColor = texture2DProj(p3d_Texture0, texcoord)`
(`:299`, projective divide by `.w`), `+= p3d_TexAlphaOnly` (`:300`, text
hack), `*= color` (`:301`). **No `discard`, no second sampler, no fog.**

### 2.2 Stage filtering makes it single-texture by construction

- `_max_texture_stages = 1` on ES2 (`:3820`); only raised for FF+multitexture
  (`:3821-3832`).
- For the default shader, `process_state` calls `determine_target_texture()`
  (`:12994-12997`), which does `_target_texture->filter_to_max(1)`
  (`panda/src/display/graphicsStateGuardian.cxx:3652-3677`).
  `filter_to_max` keeps the single highest-priority stage
  (`panda/src/pgraph/textureAttrib.cxx:295+`, priority/sort ordering).
- That stage's texture is bound to unit/`p3d_Texture0` via the generic
  `STO_stage_i` machinery (`glShaderContext_src.cxx:1012-1025`), and its
  texcoord name is what `p3d_MultiTexCoord0` gets bound to (§1.5).
- `p3d_TextureMatrix` is a single mat4 whose binding always fetches
  stage-0's matrix (`SMO_texmat_i`, `display/graphicsStateGuardian.cxx:1364-1380`;
  reflection `glShaderContext_src.cxx:939-952`).

**Confirmed:** exactly one texture stage, one texcoord set, one texture
matrix — everything else in Texture/TexGen/TexMatrix state is dropped.

### 2.3 Alpha test, fog, lighting — absent

- `do_issue_alpha_test` (+ `glAlphaFunc`) exists only under
  `SUPPORT_FIXED_FUNCTION` (`:9104-9129`), undefined on GLES2
  (`gles2gsg.h:52`). The alpha-test slot is only put in the care-mask for
  the FF pipeline (`:846-857`) and only issued under FF in `process_state`
  (`:12844-12859`). The default fragment shader has no `discard` (§2.1).
  → **Symptom (d) explained**: game foliage has `AlphaTestAttrib` in its
  BAM RenderState, which is silently ignored; the synthetic card "works"
  because it was presumably authored/verified without relying on discard
  (or its alpha is in the texture and it was checked on desktop FF).
  (Contrast: the Cg auto-shader *would* emit `discard`
  `panda/src/pgraphnodes/shaderGenerator.cxx:1770-1793` + fog `:1840-1858`,
  but it is unreachable here per §2.1.)
- Fog: `do_issue_fog` is FF-only (`:9186-9205`); the care-mask bit is
  FF-only (`:855`). No fog in default shader.
- Lighting/materials/shade-model/texgen: all FF-only care-mask bits
  (`:848-855`); default shader has no normal/lighting. Shade-model
  *geometry* rotation still happens in the munger (§1.2) but is invisible
  in this shader except through color interpolation.

### 2.4 Comparison with the iOS local patch

`ios/engine/patches/panda3d-gles2-default-shader.patch` (310 lines, 5 files)
in `/home/glare/dev/pirates-online-classic`:

| File | Change |
|---|---|
| `panda/src/display/graphicsStateGuardian.cxx` | `fetch_specified_part`: new `SMO_ffp_state` (alpha func/ref + fog mode) and `SMO_ffp_texmodes` (per-stage mode codes 0–5, max 4 stages) |
| `panda/src/glstuff/glGraphicsStateGuardian_src.cxx` | Rewrites ES `default_vshader`/`default_fshader`: attribs `p3d_MultiTexCoord0..3`, `p3d_TextureMatrix[4]`, varyings texcoord0–3 + fogdist, samplers `p3d_Texture0..3`, `apply_stage()` (modulate/decal/replace/add/blend), `alpha_passes()` discard, fog mix |
| `panda/src/glstuff/glShaderContext_src.cxx` | `reflect_uniform`: on `OPENGLES` query each array element location (`name[i]`) instead of assuming stride; bind `p3d_FFPState`/`p3d_FFPTexModes` to the new SMO inputs. `set_state_and_transform`: track `SSD_alpha_test` changes |
| `panda/src/gobj/shader.cxx` | `cp_dependency`: `SMO_ffp_state→SSD_alpha_test\|SSD_fog`, `SMO_ffp_texmodes→SSD_texture` |
| `panda/src/gobj/shader.h` | New `SMO_ffp_state`, `SMO_ffp_texmodes`; new `SSD_alpha_test = 0x4000` |

**None of it is in this tree**: `grep SMO_ffp|FFPTexModes|FFPState|SSD_alpha_test`
over those five files returns no hits (only unrelated `glMultiTexCoord1f`
entry points). Note also the patch base differs from current master
(patch assumes vec2 texcoord/no TextureMatrix; master already has vec3 +
single TextureMatrix + `texture2DProj`, §2.1), so it needs rebasing, but
the *architecture* (new SMO inputs + 4-stage default shader) ports directly.
Upstream `origin/ios` does **not** contain this either — its
`default_vshader` is the older vec2 version without TextureMatrix
(verified via `git show origin/ios:...`, see §5).

---

## 3. Texture upload audit

### 3.1 Local patch (already applied; `git diff` on the file)

In `glGraphicsStateGuardian_src.cxx` only:

1. `uchar_l_to_rgba`: alpha byte `1 → 255` (`:349`).
2. `get_external_image_format`: on `OPENGLES`, `F_rgba/F_rgba8/F_rgba12`
   → `GL_RGBA` always (`:11047-11051`, was `_supports_bgr ? GL_BGRA :
   GL_RGBA`); `F_luminance/F_luminance_alpha/F_luminance_alphamask/
   F_sluminance/F_sluminance_alpha` → `GL_RGBA` (`:11069-11096`, was
   `GL_LUMINANCE[_ALPHA]`).
3. `get_internal_image_format`: `F_rgba` on ES returns sized `GL_RGBA8`
   when `force_sized` (`:11592-11603`); `F_rgba8→GL_RGBA8_OES`,
   `F_rgba12→GL_RGBA8/GL_RGBA` (`:11619-11623`, BGRA branch removed);
   `F_luminance*→GL_RGBA8` unconditionally on ES (`:11816-11818`,
   `:11846-11849`); new ES cases `F_sluminance*→GL_RGBA8` (`:11889-11895`)
   instead of falling through to the `GL_RGB` default (`:11946`).

Conversion is driven by `fix_component_ordering` (`:652-665`, only for
external `GL_RGB`/`GL_RGBA`) → `copy_image` (`:517-639`): `GL_RGBA` case
handles 1-comp (`uchar_l_to_rgba` `:614-616`), 2-comp (`uchar_la_to_rgba`
`:618-621`), 4-comp BGR↔RGB swap (`:622-625`), 4-comp ushort
(`:626-631`). **`GL_RGBA` with `num_components==3` falls through to
`nassert_raise("Failed to convert image.")` (`:638`)** — latent edge if any
texture has format F_rgba-family but 3 components (none in census).

### 3.2 Remaining format paths on ES2 (post-patch)

External (`get_external_image_format:10774+`) → internal
(`get_internal_image_format:11131+`, uncompressed switch from `:11521`;
note the `return get_external_image_format` shortcut at `:11514-11519` is
Emscripten-only):

| Panda format (census BAMs) | External | Internal (force_sized / not) | ES2 risk |
|---|---|---|---|
| `F_rgb` (7) — most BAM textures | `GL_RGB` `:11036-11041` | `GL_RGB8` / `GL_RGB` `:11688-11689` (`GL_RGB8` macro→`GL_RGB8_OES`) | texStorage sized-RGB8 via `GL_EXT_texture_storage` only; plain `glTexImage2D(GL_RGB8_OES,…)` needs OES sized-texture support on some drivers |
| `F_rgba` (12) | `GL_RGBA` (patched) | `GL_RGBA8`/`GL_RGBA` (patched) `:11599-11602` | fixed by patch for texStorage path |
| `F_luminance` (18) — grass/palette | `GL_RGBA` (patched) | `GL_RGBA8` (patched) `:11818` | fixed; copy via `uchar_l_to_rgba` |
| `F_luminance_alpha` (19) | `GL_RGBA` (patched) | `GL_RGBA8` (patched) `:11849` | fixed; copy via `uchar_la_to_rgba` |
| `F_alpha` (6) | `GL_ALPHA` `:11013-11015` | `GL_ALPHA8`/`GL_ALPHA` `:11806-11807` (`GL_ALPHA8_OES`) | legal ES2 ext format |
| `F_red/green/blue` (3/4/5) | `GL_RED*` (`GL_RED_EXT` macro) `:11003-11006` | `GL_R8`(`GL_R8_EXT`)/`GL_RED` `:11800-11801` | needs `EXT_texture_rg`; not in census |
| `F_rg` | `GL_RG_EXT` `:11021-11024` | `GL_RG8_EXT`/`GL_RG` `:11879-11880` | same |
| `F_rgb5/F_rgba5/F_rgba4` | `GL_RGB`/`GL_RGBA` | `GL_RGB565_OES` `:11695`, `GL_RGB5_A1` `:11700`, `GL_RGBA4` `:11617` | legal ES2 sized formats |
| `F_srgb(_alpha)` | `GL_RGB`/`GL_RGBA` `:11033/:11060-11064` | `GL_SRGB8[_ALPHA8]` iff `_supports_texture_srgb` else `GL_RGB8/GL_RGBA8` `:11884-11887` | flag is GLES3-or-`GL_EXT_sRGB` only (`:1418-1420`) → false on ES2 context → safe RGBA8 fallbacks |
| `F_rgba16/F_rgb16/F_r32…` | `GL_RGBA`/`GL_RGB` | `GL_RGBA16F_EXT` `:11670-11671`, `GL_RGB16F` `:11708`, `GL_R32F_EXT`… | **invalid on most ES2** (needs half-float texture exts); not in census (all `T_unsigned_byte`) |
| `F_rgba32/16i/…` integer/float | integer ext formats `:11098-11115` | `GL_RGBA32F`, `*_UI` `:11675+`, `:11904+` | ES2-invalid; not in census |

### 3.3 texStorage / immutable gating

`force_sized = gl_immutable_texture_storage && _supports_tex_storage`
(`:14320-14321`) and `_immutable` is set at `:14569-14572` (or for async
PBO uploads at `:14605-14607`). `_supports_tex_storage` on ES requires
GLES ≥ 3.0 (`:1266`) or `GL_EXT_texture_storage` (`:1282-1289`, procs
`glTexStorage2DEXT`). Game sets `gl-immutable-texture-storage #t`
(`config/performance.prc:80`). The storage call is
`_glTexStorage2D(target, num_levels, internal_format, w, h)` (`:14834`),
after which data is sub-loaded (`upload_texture_level`, `glTexSubImage2D`
at `:15560`). **Every unsized/invalid internal format above therefore
fails at texStorage time and leaves an incomplete (black) texture** — the
patch fixes the luminance/BGRA cases it hit; `F_rgb→GL_RGB8_OES` and the
float/integer formats remain exposed if `EXT_texture_storage` is present
on the device (SwiftShader emulator: `EXT_texture_storage` was *not* in
the emulator's ES extension list in `emu-p4.log`, but that list is for the
translator's ES3 profile — verify on-device; see H6).

### 3.4 NPOT, mipmaps, completeness

- NPOT: `_supports_tex_non_pow2` = GLES3 or `OES_texture_npot` (`:1656-1658`).
  Census BAM textures are **all POT** (`NPOT=False` throughout), and the
  emulator advertises `OES_texture_npot`. Residual risk is only for
  file-loaded NPOT textures if `textures-auto-power-2` doesn't downscale
  them before first GSG creation (`graphicsEngine.cxx:2418-2430` logic;
  game sets `textures-power-2 down` + auto `#t` in `config/general.prc`).
- Mipmaps: `_supports_generate_mipmap = true` on all ES (`:1647-1648`).
  BAM textures carry 1 RAM image + `usesMipmaps` (minfilter enum 5 =
  linear-mipmap-linear), so upload chooses GPU generation:
  `num_levels = expected`, `_generate_mipmaps=true` (`:14519-14525`), then
  `glGenerateMipmap` after level-0 upload (`:15355-15364` sync path).
  On ES, sRGB internal formats block GPU generation (`:14482-14488`) and
  fall back to CPU RAM mipmaps (`:14509-14515`) — moot here since sRGB
  flag is false on ES2 (§3.2). `driver-generate-mipmaps #t` (game) keeps
  the GPU path. If texStorage was allocated with `num_levels` but
  `glGenerateMipmap` never runs (e.g. upload failure at level 0 sets
  `success=false`, `:15228-15231`), minification samples incomplete mips.
- Failure visibility: level-0 failure is logged as
  `"GL texture creation failed …"` only after the loop checks
  `gl_get_error()` (`:15238-15247`), and `gl-check-errors #f` +
  `gl-force-no-error #t` in game config suppress most other reporting
  (`report_my_gl_errors` honours `_force_no_error`).

### 3.5 Compressed (DXT) textures — latent ES bug, not the BAM case

- Enumeration bug: the `GL_COMPRESSED_RGBA_S3TC_DXT3_EXT` /
  `…DXT5_EXT` cases that set `CM_dxt3`/`CM_dxt5` bits are inside the
  `#else` (non-ES) branch (`:1525-1540` approx.; bits set at `:1528`,
  `:1532`). On ES those bits are **never set even if the driver lists
  DXT3/5**, while DXT1 (`:1515+`) is set unconditionally.
- Consequence for a pre-compressed DXT3/5 RAM image on ES:
  `get_supports_compressed_texture_format(CM_dxt5)` is false →
  `upload_texture` swaps to `get_uncompressed_ram_image()`
  (`:14307-14315`), which needs libsquish decompression on CPU; if that
  yields null, `nassertr(!image.is_null(), false)` (`:14314`) fails the
  upload wholesale. Generic `CM_on` compression on ES picks DXT1 if the
  bit is set (`:11183-11194`, `:11242-11244`) else ETC2/ETC1
  (`:11186-11188`, `:11245-11251`) — DXT internal formats on a
  non-S3TC ES2 driver would fail texImage/texStorage.
- **Not applicable to censused BAMs**: all textures are uncompressed
  (`compression=0`, `ramImg=1`), and `compressed-textures` defaults false
  (`panda/src/putil/config_putil.cxx:157-163`; game doesn't set it;
  `driver-compress-textures #t` in game config only affects in-memory
  compression decisions at `panda/src/gobj/texture.cxx:6029`).

---

## 4. GL state defaults in the GLES2 GSG

- **Scissor**: `gl-force-no-scissor` **does not exist in this tree** (no
  hits under `panda/src/`); the game-config line is a no-op warning.
  Scissor is driven by `DisplayRegion` (`begin_frame`:
  `glEnable(GL_SCISSOR_TEST)` iff `get_scissor_enabled()`, `:4284-4300`)
  and `ScissorAttrib` (`do_issue_scissor` `:16827-16884`, plain
  `glScissor` on ES). A wrong scissor rect clips rectangles, not alternate
  triangles — but verify `DisplayRegion` scissor isn't enabled by game
  code with a stale rect after Android resize.
- **Depth**: test/write issued from attribs for all pipelines
  (`do_issue_depth_test:9090-9102`, `do_issue_depth_write:9135-9154`,
  called from `process_state` `:12910-12924`). No ES divergence.
- **Blending**: `do_issue_blending` (`:9414+`) uses
  `glBlendFuncSeparate`/`glBlendEquationSeparate` function pointers, which
  on `OPENGLES_2` are direct core symbols (`:152-156`). Standard.
- **Cull face**: `glFrontFace(GL_CCW)` once at init (`:3658`);
  `do_issue_cull_face` (`:9160-9184`) maps effective mode →
  `glCullFace(GL_BACK)` for `M_cull_clockwise` (the default,
  `panda/src/pgraph/cullFaceAttrib.cxx:58`), `GL_FRONT` for
  `M_cull_counter_clockwise`, disable for none. Same code all platforms.
- **Polygon mode**: `glPolygonMode` is `#ifndef OPENGLES` (`:8930-8943`,
  `do_issue_render_mode:8922`) — wireframe render-mode is silently
  unimplemented on ES (also not advertised, §1.2). Fill is the ES default.
- **Count computations**: no `count/3`, `count*3`, or strip-count arithmetic
  in any draw path (grep-verified); all counts are
  `reader->get_num_vertices()` / `ends[i]-start` (§1.1). The one place a
  factor could hide is `get_num_vertices()` itself
  (`geomPrimitive.I:558-570`, `data_size / stride`) — correct for both
  uint16 (stride 2) and uint32 (stride 4) index formats.
- Antialias/multisample: `_supports_multisample=false` on ES (`:1637-1639`).

---

## 5. Git history (locally verifiable only)

- `HEAD == origin/master == ec9ea0a93` in this clone; `origin/ios` is
  *behind* master for the default shader (older vec2 version, no
  TextureMatrix) and contains no FFP/default-shader work. **No upstream fix
  for anything in §2/§3 exists in locally available history.**
- Recent glstuff history is cosmetic/robustness, e.g. `87c8aa8c9`
  "glgsg: Robustness and issue fixing around shader binding", `e661d0281`
  "glgsg: Fix sharing shaders between GSGs", `70775c349` null-properties
  robustness — none touches tristrip counting, the default shader stages,
  or ES texture formats. A large texture-upload refactor (`2a4782610`)
  predates the pinned tree (already included).
- Blame on the tristrip draw code is ancient/stable:
  `draw_tristrips` connected check `:5654` from 2005 (`01bd239ce73f`),
  separate-strip loop/`start = ends[i] + 2` from 2005 (`0c7e721e79c3`),
  instancing/`DrawRangeElements` plumbing 2009-2020. Nothing recently
  changed that would break BAMs only on Android.

---

## 6. Symptom mapping

### (b) Second texture stage not applied — CONFIRMED by construction

Single-stage chain in §2.2 (`_max_texture_stages=1` `:3820` →
`filter_to_max(1)` → only `p3d_Texture0` in the default fragment shader
`:290`). Synthetic two-stage test failing is exactly what the source
predicts. Fix requires the iOS-style patch (§2.4) or a custom shader.

### (c) Terrain washed white — explained

Census terrain state (e.g. `port_royal_terrain.bam` `townarea1`):
stage A `default[tc=texcoord]=grass.jpg` (**format 18 = F_luminance**,
1-component) modulated/blended with stage B
`layeredTexture4SG.tref2[tc=texcoord.hill]=port_royal_palette_3cmla_1.jpg`
by a luminance-alpha blend the FF pipeline would do per-stage. On ES2
only the priority-winning stage survives `filter_to_max(1)`; if that is
the luminance grass stage, the patched upload turns it into RGBA
luminance-replicated grey/green (`uchar_l_to_rgba` `:342-353`) with alpha
255, sampled with the grass texcoords and multiplied only by vertex color
— i.e. flat washed-out terrain, missing the palette/decal stage entirely.
Either surviving stage gives a wrong single-texture result; both are
consistent with "washed white" when the survivor is the luminance stage.

### (d) Foliage opaque rectangles — CONFIRMED

Alpha test is FF-only (§2.3): `do_issue_alpha_test:9109-9128` compiled out,
care-mask bit FF-only (`:849`), default fragment shader has no `discard`
(`:293-303`). Game foliage BAMs carry alpha-tested materials whose
`AlphaTestAttrib` is ignored → full quad drawn with texture alpha blended
or opaque per TransparencyAttrib. The synthetic card renders "fine"
because its correctness doesn't depend on discard on Android (desktop FF
comparison would pass it through `glAlphaFunc`).

### (a) Alternate triangles in BAMs but not synthetic geometry — ranked hypotheses

Constraints from evidence: BAMs are indexed uint16 GeomTriangles/
GeomTristrips (census, all files); synthetic indexed-uint16 triangles,
non-indexed, tristrips, connected tristrips, and a 78,400-vert uint32 grid
all pass on the same emulator. So the trigger must be a data/feature
combination present in BAMs and absent (or untested) synthetically.
BAM-vs-synthetic deltas (census): **(i)** indexed GeomTristrips with
*many internal strips per primitive* (4-vert strips + 2-vert degenerate
gaps; jail interior up to 114 internal strips/prim, terrain-detail
tristrips with hundreds of tris); **(ii)** `NT_packed_dabc` color column
(34–78% of geoms; synthetic baseline used `NT_uint8` color);
**(iii)** 2-array formats with `transform_blend` + `AT_panda` animation
(avatars; synthetic was `anim=none`, 1 array); **(iv)** 2–3 texcoord sets;
**(v)** BAM RenderState attribs (ColorAttrib vertex-color x432 in jail,
Transparency, DepthWrite off, CullBin); **(vi)** possibly different
`GeomVertexArrayData` usage hints (not recorded by census).

**H1 (top) — Indexed multi-strip GeomTristrips via the connected-strip
draw, VBO index path.** Code: `draw_tristrips:5654-5693` (one
`GL_TRIANGLE_STRIP` `glDrawElements` over the full index array including
degenerate gaps), `setup_primitive:7569-7604` (`client_pointer=nullptr`
trusting `apply_index_buffer:7431-7439` binding), early-return fragility
`:7424-7427`. This exact combination (indexed + multi-strip + VBO) is the
BAM norm (census `strips-and-baseline.log`: `x351 TristripsMulti` in jail,
`gapTotal>0` everywhere) and is the least certain to have been replicated
by synthetic tests (CardMaker = non-indexed single strip).
*Experiment:* synthetic indexed `GeomTristrips` cloning the jail
`doorframe` primitive (10 internal strips × 4 verts, stride-36
v3n3c4packed t2 format) and the `male_body` card (single strip, vl
`[0,1,3,2]`, stride-20 v3t2) on Android. Toggles that bisect:
`connect-triangle-strips #f` (forces separate-strip path `:5695-5750`),
`vertex-buffers #f` (forces client arrays `:7333-7346`/`:7578-7591`).
If symptom follows the connected+VBO combination, instrument
`apply_index_buffer`/`setup_primitive` binding state per draw.
*H1b sub-note:* the stride guard at `:7350-7356` uses a guessed limit of
2048 on ES2 (`:3853-3857`); BAM strides are ≤52, so it cannot explain (a)
— listed only to close the question.

**H2 — Packed_dabc color munging (`convert_to` unpack) on ES.** Code:
`_supports_packed_dabc=false` on ES (`:1603-1605`) →
`glGeomMunger_src.cxx:118-123,153-167` (munge) / `:335-340` (premunge) →
`GeomVertexData::convert_to`; un-munged fallback
`glShaderContext_src.cxx:2615-2619` (`GL_BGRA_EXT` size → ES2
`GL_INVALID_VALUE`, stale color attrib). Fit: wrong/quantum-swapped
vertex color multiplying the texture (black/blue tints) for the
packed-color geoms; synthetic used unpacked uint8 color so never
exercised it. Weakness: conversion is per-geom uniform, doesn't by itself
explain *alternate* triangles unless premunge/flatten interacts with
shared vertex data. *Experiment:* synthetic quad with BAM stride-36
packed_dabc format, with/without `flattenStrong()` (premunge), Android vs
desktop pixel comparison; `glGetError` check after draw (game config
suppresses it — set `gl-check-errors #t` in a test build).

**H3 — Cull-face winding vs BAM strip order.** Code: `glFrontFace(CCW)`
`:3658`, `do_issue_cull_face:9160-9184`, default
`M_cull_clockwise` (`cullFaceAttrib.cxx:58`). BAM cards use strip order
`[0,1,3,2]` where CardMaker uses `[0,1,2,3]` (different vertex labelling,
both correct on desktop). If cull state ever desyncs from Panda's
state mask (e.g. context/surface recreation in the patched Android
window, or a second GSG sharing the context), exactly one triangle of
each strip-pair is CW and gets culled → precise "alternate triangles
missing" pattern. Synthetic quads passing argues against a *global*
inversion (they'd half-vanish too), so this needs a BAM-specific trigger
(shared VData drawn under differing CullFace attribs, or state-mask
desync after `reset()`). *Experiment:* set
`CullFaceAttrib.make(CullFaceAttrib.M_cull_none)` on the broken BAM node
on Android — if quads complete, culling is implicated; log
`GL_CULL_FACE_MODE`/`GL_FRONT_FACE` per geom.

**H4 — Hardware-skinning munging with bind-pose vertices (avatars).**
Code: game `hardware-animated-vertices #t` + `matrix-palette #t`
(`performance.prc:47,62`) → `standardMunger.cxx:131-160` selects
`AT_hardware` → weight/index arrays added (`glGeomMunger_src.cxx:169-201`)
→ default shader declares neither attrib (§2.1), so positions remain bind
pose. Explains missing/wrong avatar parts, *not* static buildings/terrain
(`anim=none`). *Experiment:* `hardware-animated-vertices #f` toggle;
CPU-skinning path should restore posed avatars.

**H5 — Stage/texcoord-set remapping with multi-texcoord formats.**
Code: `filter_to_max(1)` stage choice (`textureAttrib.cxx:295+` via
`display/graphicsStateGuardian.cxx:3672`), remap
`glShaderContext_src.cxx:2583-2592`, `_state_texture` assignment
`:13014`. If the surviving stage's texcoord name differs from the
geometry's intended set (runtime-added tattoo/hair stages on multi-set
formats, census `texcoord.tattoomap` etc.), the quad samples a wrong
atlas region → solid wrong-color triangles. Per-geom uniform, so weaker
for alternation. *Experiment:* synthetic geom with 2 texcoord sets +
2 stages where stage-0 priority is the second set.

**H6 — Texture incompleteness from texStorage/sized formats (per-texture
black).** Code §3.3: `force_sized` `:14320`, texStorage `:14834`,
internal formats §3.2 (`F_rgb→GL_RGB8_OES` `:11689` is the main remaining
exposure; float formats if ever used). Explains whole-texture black/blue
(no texels) but not alternate triangles. *Experiment:*
`gl-immutable-texture-storage #f` toggle on Android; grep device log for
`"GL texture creation failed"` (`:15241-15246`).

**H7 — Client-array path via BAM usage hints.** Code:
`setup_array_data:7333-7346` (client if hint < `UH_stream`),
`setup_primitive:7578-7591` (client if `UH_client`). If BAM vertex/index
data carries low usage hints while synthetic defaults to `UH_static`
(VBO), Android would exercise ES2 client attribs + host pointers — legal
but a different gfxstream path. *Experiment:* print `getUsageHint()` for
BAM geoms vs synthetic; toggle `vertex-buffers #f` on both platforms.

**Refuted (checked in source):**
- GeomQuads decomposition — type doesn't exist (§1.2).
- Primitive restart / strip-cut (`0xFFFF`) — ES2-off (§1.3); census:
  zero restart markers in BAM index lists.
- uint32 index mishandling — census: all BAM indices `NT_uint16`; ES2
  `GL_UNSIGNED_SHORT` core-legal; synthetic uint32 grid passes anyway.
- `glDrawRangeElements` min/max clipping — ES2 uses null fallback (§1.1).
- Index-buffer never uploaded due to `modified==initial` — BAM fillin
  bumps modified (`geomPrimitive.cxx:2248`).
- NPOT incompleteness — census: all BAM textures POT; emulator has
  `OES_texture_npot` (`emu-p4.log`).
- Pre-compressed DXT BAM textures — census: all `CM_off` (§3.5; the ES
  DXT3/5 enumeration bug is real but latent).
- `count/3` truncation — no such arithmetic in draw paths (§4).

---

## 7. Recommended experiment matrix (Android, in order)

1. Synthetic indexed multi-strip GeomTristrips replica of a jail prim +
   `male_body` card → toggles `connect-triangle-strips #f`, then
   `vertex-buffers #f`. (H1)
2. Same replica with stride-36 `NT_packed_dabc` format, ± `flattenStrong`.
   (H2)
3. Broken BAM node + `CullFaceAttrib(M_cull_none)`. (H3)
4. `hardware-animated-vertices #f` (avatar only). (H4)
5. `gl-immutable-texture-storage #f`; check for texture-creation errors
   with `gl-check-errors #t`. (H6/§3.3)
6. Log `getUsageHint()` + munged format (`geom.getVertexData().getFormat()`
   after prepare) for one broken BAM geom on Android vs desktop. (H2/H7)

Definitive fixes regardless of (a)'s outcome: port the iOS FFP default
shader (§2.4) for (b)/(c)/(d); it also adds `p3d_MultiTexCoord1..3` attribs
and `TextureMatrix[4]`, removing the stage-filter guessing in H5.
