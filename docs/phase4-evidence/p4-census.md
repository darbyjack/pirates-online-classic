# Phase 4 asset-format census — real game BAMs vs synthetic Panda geometry

Read-only census. No repo or engine files were modified. Probe scripts and raw
outputs live in `/tmp/poc-android-evidence/p4-census/`:

- `census.py` → `census.json`, `census.log`, `census-summary.txt` (targeted per-class census)
- `probe_strips_and_baseline.py` → `strips-and-baseline.log` (multi-strip structure + synthetic baseline)
- `probe_cardmaker_indexed.py` → `cardmaker-indexed.log`
- `global_census.py` → `global.json`, `global.log` (all 3,113 BAMs)
- `summarize.py`

Host: `panda3d 1.10.16` from `/tmp/poc-venv/bin/python`, base-less loader
(`loadPrcFileData` model/texture-path + `Loader.loadSync`, `LoaderOptions` with
no-cache flags, `NodePath.findAllMatches('**/+GeomNode')`). No window was created.

Resources: only `/home/glare/.cache/poc-android-classic/game-stage-x86_64/stage/resources`
(`phase_2`…`phase_5`, 5,143 files, 3,113 `.bam`). **The repo root has no
`phase_*/resources` symlinks** (`find … -type l` in
`/home/glare/dev/pirates-online-classic` returned nothing).

Enum-code decoding used below (Panda 1.10.16 API returns ints):
vertex contents `1=C_point, 4=C_texcoord, 5=C_color, 6=C_index(transform_blend), 9=C_normal`;
numeric type `0=NT_uint8, 1=NT_uint16, 2=NT_uint32, 3=NT_packed_dcba, 4=NT_packed_dabc,
5=NT_float32`; texture format `7=F_rgb, 12=F_rgba, 18=F_luminance, 19=F_luminance_alpha,
6=F_alpha`; component type `0=T_unsigned_byte`; compression `0=CM_default`;
filters `1=FT_linear, 5=FT_linear_mipmap_linear`; wrap `0=WM_clamp, 1=WM_repeat`;
`TransparencyAttrib` mode `1=M_alpha, 5=M_binary`.

Terminology caveat: `Geom.getNumPrimitives()` counts primitive *wrapper objects*.
Every targeted (and, in aggregate, every global) Geom has exactly **one** wrapper;
that wrapper internally contains `getNumPrimitives()` triangles/strips, addressed by
`getPrimitiveStart(n)`/`getPrimitiveEnd(n)` in the wrapper's index list.
`getFirstVertex()` is merely the first index value in the list — **not** a base-vertex
offset — so it is not used as evidence below. For non-indexed primitives it does define
the vertex range start (all such targeted examples start at 0).

---

## 0. Global census (all 3,113 BAMs under `phase_*/models/**`)

| Metric | Value |
|---|---|
| Load failures | 0 |
| GeomNodes / Geoms / prim wrappers | 44,425 / 48,363 / 48,363 (1 wrapper per Geom) |
| Vertex rows total / max per Geom | 2,104,837 / **6,294** (`phase_4/models/char/serpent_hi.bam`); **no Geom > 65,535 rows anywhere** |
| Primitive classes | `GeomTristrips` 35,973 (74%), `GeomTriangles` 11,622, `GeomPoints` 768 (8 font files only), **`GeomQuads` 0** |
| Index types | **all 48,363 prims `NT_uint16`** (including non-indexed prims, which also report `NT_uint16` in 1.10); `NT_uint32` files: **0** |
| Indexed vs not | indexed 46,168; non-indexed 2,195 prims in 142 files (fonts, some `models/gui/*`, low-LOD avatar/sails) |
| Strip-cut index | `65535` on **every** prim (default), but **0 occurrences of value `0xFFFF` in any tristrips index list in all 3,113 files** (restart markers are never actually inserted) |
| Multi-strip wrappers | `GeomTristrips` wrappers with >1 internal strip: **20,701**; single-strip: 15,272 |
| Vertex formats (`anim`) | `none` 46,074 geoms; `panda` (skinned, +2nd array) 2,289 |
| Column numeric types (global, exhaustive) | `NT_float32` 144,011 cols, `NT_packed_dabc` 25,214, `NT_uint16` 2,289 (blend). **No other numeric type exists in any BAM column** — no `NT_uint8` colour, no float colour, no `NT_none` columns |
| Packed colour | `NT_packed_dabc` colour columns in **25,214 geoms (52%)** (`packed_dcba`: 0) |
| Texcoord sets per format | 0: 824 geoms, 1: 44,997, 2: 2,152, 3: 386, 4: 4 (`phase_3/models/shipparts/merchantL2-geometry_High/Med.bam`) |
| Dominant arr0 format strings | `ffffffIff` 23,484 (stride 36, packed colour), `ffffffff` 19,056 (stride 32), `fffff` 2,457 (stride 20 cards), `ffffffIffff` 1,358 (stride 44, packed+2tc), `ffffffffff` 794 (stride 40, 2tc), `ffffffIffffff` 350 (stride 52, packed+3tc), `fff` 769 (stride 12 points) |
| Texture stages per Geom (in BAM) | 0: 1,329, 1: 46,073, 2: 958, 3: 3 (`madre_del_fuego_terrain`, `pvpcove_terrain`, phase_5) |
| Transparency attribs in BAMs | `M_binary`(5) 7,803 geoms, `M_alpha`(1) 3,822; **`AlphaTestAttrib`: 0 geoms in all 48,363** |
| Textures (per-file deduped refs) | 3,719: `F_rgb` 2,602, `F_rgba` 848, `F_luminance_alpha` 163, `F_luminance` 104, `F_alpha` 2; all `T_unsigned_byte`; all `ramMipmapImages=1`; 159 refs with mipmaps off; **NPOT: 0; compressed (`hasCompression`): 0** |

### Synthetic baseline (freshly generated on host 1.10.16, same APIs)

- `CardMaker` quad: `GeomTristrips`, **non-indexed**, 4 rows, single internal strip,
  index/vertex list `[0,1,2,3]`, format stride 32 (`V3n3t2`: vertex/normal/texcoord float32),
  `anim=none`, 1 texcoord. (Its generation is the closest analogue to the reported
  “synthetic renders correctly” tests.)
- Hand-built `GeomTriangles` via `makeIndexed()`: indexed `NT_uint16` or `NT_uint32`
  both possible; non-indexed also reports `indexType=NT_uint16, stripCut=65535` (as in BAMs).
- Standard `getV3n3c4t2()` synthetic format: colour is `NT_uint8`×4 (C4ub, stride 36) —
  **not** `NT_packed_dabc`, and not float4.
- `GeomQuads` **does not exist** in Panda 1.10.16 (`hasattr(panda3d.core,'GeomQuads') == False`).
- A fresh `GeomTristrips` wrapper with two quads *can* be built (2 internal strips,
  2 degenerate gap indices) — so multi-strip wrappers are legal API objects, but they
  are not what CardMaker/auto-generated cards produce (single strip).

---

## 1. Avatar / character body geometry and texture cards

Avatar body geometry comes from `MasterHuman.generateBody()`
(`pirates/pirate/MasterHuman.py:716-741`): `models/char/mp_2000|1000|500.bam` /
`fp_*` plus runtime texture assignment from the `male_body/female_body` etc. cards.
The `models/misc/*_body|*_face|*_clothes.bam` files are **texture-card libraries**
(4-vertex cards whose textures code extracts by name), not the skinned body mesh.

| File | GeomNodes | Geoms | Rows (sum/max) | Prim wrappers | Stages/geom in BAM | Textures |
|---|---|---|---|---|---|---|
| `phase_2/models/char/mp_2000.bam` | 187 | 187 | 15,896 / 524 | Triangles 129, Tristrips 58 | 1 (all) | 41: RGB 36, RGBA 3, LUM 1, LUM_A 1 |
| `phase_2/models/char/fp_2000.bam` | 249 | 280 | 22,213 / 591 | Triangles 166, Tristrips 114 | 1 (all) | 39: RGB 34, RGBA 3, LUM 1, LUM_A 1 |
| `phase_2/models/char/mp_500.bam` | 135 | 135 | 6,996 / 261 | Triangles 102, Tristrips 33 | 1 (all) | 40: RGB 35, RGBA 3, LUM 1, LUM_A 1 |
| `phase_2/models/char/fp_500.bam` | 199 | 227 | 10,683 / 333 | Triangles 124, Tristrips 103 | 1 (all) | 39: RGB 34, RGBA 3, LUM 1, LUM_A 1 |

Shared facts for all four avatar-geometry BAMs:

- **Indexing:** every prim `NT_uint16`, `stripCut=65535`, **zero `0xFFFF` indices**.
  Only exceptions to “indexed”: 4 non-indexed prims in `mp_500`
  (`body_shoulder_left/right`, `body_collar_round`, one coat — 6/4 rows, list `[0..5]`/`[0..3]`)
  and 1 in `fp_500`. No geom anywhere near 64K rows (max 591).
- **Primitives per Geom:** exactly 1 wrapper per Geom, but wrappers contain many
  internal primitives (e.g. `gh_master_face` in `mp_2000`: 826 internal tris;
  internal-count distribution has ~90–100 distinct values per file).
- **All 58 `GeomTristrips` wrappers in `mp_2000` are multi-strip** (e.g.
  `acc_face_brow_ring_right`: 17 strips of 4 verts, starts `(0,4),(6,10),(12,16),…` —
  2 degenerate gap indices between strips). Same pattern in `fp_2000`/`*_500`.
- **Formats (all `anim=panda`, i.e. skinned):** arr0 float32 vertex+normal, plus:
  - stride 32 `ffffffff` (pos/normal/texcoord) — mp_2000 ×100, fp_2000 ×133;
  - stride 36 `ffffffIff` (**packed_dabc colour dword at offset 24**, texcoord at 28) — mp_2000 ×64, fp_2000 ×78;
  - stride 40 (pos/normal + **2 texcoord sets**: `texcoord`, `texcoord.tattoomap`) — mp_2000 ×22 (incl. `gh_master_face`, 524 rows), fp_2000 ×32;
  - stride 44/48/52 with **3 texcoord sets** (`…tattoomap`+`…necklace`, or hair
    `…HairX_Dark/…HairX_Light`) — fp_2000: 27 geoms with 3 sets, mp_2000: 1 (`body_neck`).
  - arr1 (always, skinned files): `transform_blend` `NT_uint16` ×1, stride 2.
- **Stages in BAM: exactly 1 (`default[texcoord]`) on every geom**, even where the
  format carries 2–3 texcoord sets. The extra sets are bound at runtime:
  face/body/eye textures via `MasterHuman.generateFaceTexture/generateSkinTexture`
  (`parts[i].setTexture(tex, 1)`, MasterHuman.py:564-586), tattoo stage on
  `texcoord.tattoomap` (`PirateMale.py:3038-3044`), hair dark/light stages.
- **Textures:** all power-of-two, `T_unsigned_byte`, uncompressed, mipmaps on
  (`usesMipmaps=True`, `ramImages=1`, minfilter `FT_linear_mipmap_linear`, magfilter linear).
  Sizes 32×32…1024×1024. Notable: `pirate_*_palette_1lmla_1` = **F_luminance**,
  `pirate_female_palette_2tmla_1` and `MP_Hair_Eyebrow.jpg` (128×32) =
  **F_luminance_alpha**, `pirate_*_palette_4amla_1` = F_rgba (256×512 m / 128×64 f).
  Body/face maps used for blank-face suspicion: `PM_mi_body_cauc.jpg` 512×512 F_rgb
  (22 geoms in mp_2000), `male_face_cauc_a.jpg` 512×512 F_rgb.
- Attribs: colour attrib (vertex colour) on packed-colour geoms (mp_2000 ×64,
  fp_2000 ×146); `TransparencyAttrib M_alpha` ×3 (mp) / ×49 (fp), `M_binary` ×4 each.

Texture-card BAMs (`phase_2/models/misc/…`): every card is a **4-row, indexed
`GeomTristrips` quad** (1 internal strip, index list `[0,1,3,2]`), format stride 20
(`fffff`: vertex+texcoord float32, `anim=none`, 1 texcoord), 1 stage, 1 texture:

| File | Cards | Textures | Notes |
|---|---|---|---|
| `male_body.bam` | 5 | 5× F_rgb 512×512 (`PM_{sf,tm,tp,mi}_body_cauc`, `zomb_a_body`) | **contrast: synthetic CardMaker = non-indexed `[0,1,2,3]`** |
| `female_body.bam` | 5 | 5× F_rgb 512×512 | |
| `male_face.bam` | 7 | 7× F_rgb 512×512 | |
| `female_face.bam` | 5 | 5× F_rgb 512×512 | |
| `male_clothes.bam` | 253 | 248 (RGB 236, RGBA 12) | `Transparency M_binary` ×3, `M_alpha` ×9 |
| `female_clothes.bam` | 258 | 254 (RGB 238, RGBA 16) | `M_binary` ×7, `M_alpha` ×9 |
| `tattoos.bam` | 145 | 145 (RGB 106, **LUM 39**) | mono tattoos are F_luminance JPEGs |
| `eye_iris.bam` | 6 | 6× F_rgba 32×32 | all `M_binary` |

## 2. Pirate-creation skin-tone swatches — there is no texture/model

The brief's `pirates/piratescreator/` path does not exist. The swatches are built in
**`pirates/makeapirate/BodyGUI.py:100-157` (`loadColorGUI`)**:

- 20 buttons (separate male/female frames), each a `DirectButton` with
  `relief=DGG.RAISED, frameSize=(-0.1,0.1,-0.1,0.1), frameColor=skinTone` where
  `skinTone = HumanDNA.skinColors[i] * (1,1,1) + alpha 1.0`.
- `HumanDNA.skinColors` (`pirates/pirate/HumanDNA.py:111-131`) is a plain list of
  20 `VBase4` RGBA tuples (e.g. `(229,186,142)/255 … (81,59,44)/255`). **No texture,
  no model, no NPOT question applies to the swatch itself** — it is a runtime-generated
  DirectGui quad coloured by `frameColor` (+ raised-relief shading). Colour changes go
  through `handleSetColor → setBodyColor/generateSkinColor` (BodyGUI.py:310-321;
  `MasterHuman.generateSkinColor` applies the same tuple as `setColorScale`).
- The only BAM involved is the parent frame image: `chargui_frame05` from
  `phase_2/models/gui/char_gui.bam` (loaded in `MakeAPirate.py:634`).

`char_gui.bam` census: 86 GeomNodes/geoms, all 4-row **indexed** `GeomTristrips`
single-strip quads (`[0,1,3,2]`), stride-20 `V3t2` format, `anim=none`;
single texture `phase_2/maps/gui_char_palette_4alla_1.jpg` 1024×1024 **F_rgba**,
`usesMipmaps=False` (the only targeted texture with mipmaps off; still `ramImages=1`,
minfilter `FT_linear`); all 86 geoms `TransparencyAttrib M_alpha`.
`chargui_frame05` verified directly: 4 rows, indexed tristrip, 1 internal strip.

Implication for the census: swatch alternate-triangle corruption cannot be caused by a
swatch texture/format in the BAM (there is none). If the parent `chargui_frame05` card
renders while the `frameColor` button quad does not, the difference is runtime quad
generation (DirectGui) vs indexed BAM cards — outside BAM-format scope, but the
indexed-vs-CardMaker-non-indexed contrast in §1 is the relevant BAM-side fact.

## 3. Jail interior and terrain (tutorial + Port Royal)

| File | GeomNodes | Geoms | Rows (sum/max) | Prim wrappers | Stages/geom | Textures |
|---|---|---|---|---|---|---|
| `phase_2/models/buildings/navy_jail_interior.bam` (749 KB) | 443 | 443 | 15,888 / 1,530 | Tristrips 395, Triangles 48 | 1 (all) | 3 |
| `phase_3/models/islands/rambleshack_terrain.bam` | 4 | 4 | 293 / 281 | Tristrips 3, Triangles 1 | 1×3, **2×1** | 5 |
| `phase_4/models/islands/port_royal_terrain.bam` | 5 | 5 | 625 / 486 | Tristrips 3, Triangles 2 | 1×3, **2×2** | 5 |
| `phase_4/models/islands/port_royal_terrain_detail.bam` | 21 | 33 | 8,922 / 1,436 | Triangles 26, Tristrips 7 | 1×24, **2×9** | 4 |
| `phase_4/models/islands/port_royal_lowend_terrain_detail.bam` | 13 | 25 | 1,681 / 512 | Triangles 16, Tristrips 9 | 1×24, 2×1 | 4 |
| `phase_4/models/islands/port_royal_low.bam` | 1 | 1 | 101 / 101 | Triangles 1 | 1 | 1 |

All: `NT_uint16` indexed, `stripCut=65535`, **zero `0xFFFF` indices**, no 64K-row geoms
(max 1,530 jail / 1,436 detail).

- **Jail interior:** formats stride 36 packed-colour ×345 (`ffffffIff`) + stride 32 ×98;
  1 texcoord everywhere; `anim=none`. **351 of 395 tristrips wrappers are multi-strip**
  (typical: 10 strips × 4 verts with 2-index degenerate gaps, e.g. `doorframe` index
  list `[0,1,3,2, 2,4, 4,5,7,6, 6,8, …]`); 44 tristrips are single 4-vert strips.
  The likely floor geom `pPlane64` is `GeomTriangles` (295 rows, 259 internal tris,
  777 indices); a second `pasted__pPlane64` is multi-strip tristrips (16 strips).
  Textures (all POT, mips on, uncompressed): `interior_jail_palette_3cmla_1.jpg`
  1024×1024 F_rgb (380 geoms), `…_4amla_1.jpg` 256×256 F_rgba (48), `jail_web_02.jpg`
  128×128 **F_luminance_alpha** (15). Attribs: vertex-colour ×432, `M_alpha` ×51,
  `M_binary` ×12, `DepthWrite off` ×25, `CullBin ground/shadow` ×5 each.
- **Main terrain meshes** (`island1` rambleshack; `townarea1`/`peninsula1` Port Royal):
  `GeomTriangles` single wrapper with hundreds of internal tris (487 / 858 / 197),
  stride 44 **`ffffffIffff` = packed_dabc colour + 2 texcoord sets**, `anim=none`.
  The 3 remaining tristrips in each file are single-strip 4-vert sandfloor/ocean-floor cards (stride 32).
- **Layered stages (terrain’s distinguishing feature):** the main terrain geoms carry
  **2 stages in the BAM** with non-default names and a second texcoord set, e.g.
  rambleshack `layeredTexture7SG[.tref1]` on `texcoord.dirt`= `dirt_08.jpg` (F_rgb 512²)
  + `layeredTexture7SG` on `texcoord.rambleshack_island` = `RMS_island_b.jpg` (F_rgb 512²);
  Port Royal `townarea1`: `default[texcoord]=grass.jpg` (**F_luminance**, 512², 1-comp JPEG)
  + `layeredTexture4SG.tref2[texcoord.hill]=port_royal_palette_3cmla_1.jpg` (F_rgb 1024×512);
  `peninsula1`: `default=hill_island_a1.jpg` + `…[texcoord.dirt]=grass.jpg` (luminance).
  Terrain-detail hills copy the same pattern (`layeredTexture2SG` + `texcoord.wholeHill`,
  9 geoms). Alpha-card geoms use `ramble_shack_alpha.jpg` (F_rgb 256²) /
  `port_royal_alpha.jpg` (**F_luminance** 256²). `CullBinAttrib bin=ground` on terrain geoms.
- Minority geoms in terrain-detail nodes have *different* formats per Geom within one
  GeomNode (e.g. `platform12`: geom0 stride 32 rows 18, geom1 stride 36 packed rows 99).

## 4. Ocean and sky

| File | Geoms | Rows (sum/max) | Prim wrappers | Stages | Textures |
|---|---|---|---|---|---|
| `phase_2/models/sky/PiratesSkyDome.bam` | 15 | 204 / 39 | Tristrips 13, Triangles 2 | **0×8, 1×7** | 1: `opaque.jpg` 4×4 F_luminance |
| `phase_2/models/sky/PiratesSkyDomeCards.bam` | 7 | 28 / 4 | Tristrips 7 (all single-strip 4-vert) | 1 | 7: LUM_A×5, LUM×1, RGBA×1 |
| `phase_2/models/sky/sun.bam` / `moon.bam` | 1 / 1 | 4 / 4 | Tristrips 1 each | 1 | F_rgb 64² / F_rgba 64² |
| `phase_2/models/sea/sea.bam` | 1 | 4 | Tristrips 1 | 1 | `sea2.jpg` F_rgb 256² |
| `phase_2/models/sea/SeaPatch34.bam` | 2 | 2,509 / 1,981 | Triangles 1, Tristrips 1 | 1 | `oceanWater2.jpg` F_rgb 128² |
| `phase_2/models/sea/SeaPatch31.bam` | 2 | 901 / 897 | Tristrips 2 | 1 | same |
| `phase_2/models/sea/ocean_color.bam` | 3 | 12 / 4 | Tristrips 3 | 1 | RGB×2 + `default_inv_alpha.jpg` F_luminance 32² |
| `phase_2/models/sea/oceanWater2-bb.bam` | 1 | 4 | Tristrips 1 | 1 | F_rgb 256² |
| `phase_2/models/sea/seapatch.bam` | 13 | 575 / 57 | Tristrips 11, Triangles 2 | 1 | F_rgb 256² ×2 |

- All indexed `NT_uint16`, `stripCut=65535`, zero `0xFFFF` indices, max rows 1,981.
- **SkyDome is the only targeted file with 0-texcoord geoms:** 8 star geoms are
  stride 24 pos+normal only (`ffffff`, no texcoord, no stage in BAM). Other SkyDome
  geoms: 2-texcoord (`texcoord`+`texcoord.map2`, stride 40/44, 2 packed-colour),
  1-texcoord stride 32/36. 4 of its tristrips wrappers are multi-strip (others single);
  formats per geom vary widely (5 distinct formats / 15 geoms). Runtime
  (`pirates/piratesbase/SkyGroup.py`) clears BAM texture attribs and assigns its own
  A–D stages, using texcoord name `''` or `'map2'`, projector nodes for clouds, plus
  `PiratesSkyDomeCards` textures (clouds_* = **F_luminance_alpha** 512², gradient
  F_luminance_alpha 32², stars F_rgba, opaque/transparent 4×4 luminance/lum-alpha).
- **Ocean geometry actually in-game** is `SeaPatch34/31` (`pirates/seapatch/SeaPatch.py:84-91`):
  `patchgeometry` stride 32 `V3n3t2`, 1 texcoord, 1 BAM stage. `SeaPatch34` geom0 is
  `GeomTriangles` with 2,376 internal tris (7,128 indices, 1,981 rows);
  geom1 is a **multi-strip `GeomTristrips` (24 strips × 22 verts, 2-index degenerate gaps)**.
  At runtime SeaPatch adds shader inputs / extra stages (`oceanWater2{,-d,-n,-bb,-low2}.jpg`,
  `loadRelated` InternalName stages) — none of that is in the BAM.
- `seapatch.bam` (13 geoms): **all 11 tristrips wrappers multi-strip**, stride 20 cards
  with vertex-colour attrib, `M_…` none; textures `sea2.jpg`/`sea2-beneath-small.jpg` F_rgb.

## 5. Foliage / palms

| File | Geoms | Rows (sum/max) | Prim wrappers | Stages | Textures |
|---|---|---|---|---|---|
| `phase_3/models/vegetation/palm_tree_a.bam` | 6 | 407 / 129 | Triangles 4, Tristrips 2 | 1 | 2 palettes |
| `palm_hi.bam` | 5 | 589 / 172 | Triangles 5 | 1 | 2 |
| `palm_low.bam` | 5 | 121 / 51 | Triangles 2, Tristrips 3 | 1 | 2 |
| `palm_leaf_a_hi.bam` | 1 | 129 | Triangles 1 | **0** | **0 in BAM** |
| `palm_static_sml_a.bam` | 27 | 346 / 43 | Triangles 24, Tristrips 3 | 1 | 2 |
| `phase_4/models/islands/port_royal_veg.bam` | 9 | 85 / 11 | Triangles 6, Tristrips 3 | 1 | 1 |

- All indexed `NT_uint16`, zero restart indices, rows ≤172. Primitives are mostly
  `GeomTriangles` (leaves/trunks as many internal tris); `palm_tree_a` low-LOD parts
  (`low_trunk_a`: 16 strips), all 3 tristrips in `palm_static_sml_a`, and all 3 in
  `palm_low` are multi-strip (degenerate gaps); `palm_hi` has no tristrips.
- Formats: stride 36 packed-colour (`ffffffIff`, vertex-colour on) for trunk/leaf-A geoms,
  stride 32 `V3n3t2` for others. `palm_hi/palm_low/palm_leaf_a_hi` are **`anim=panda`
  skinned** (arr1 `transform_blend` uint16); `palm_tree_a/palm_static_sml_a/port_royal_veg` are `anim=none`.
- **Alpha handling is `TransparencyAttrib M_binary` (mode 5), not `AlphaTestAttrib`:**
  leaf geoms ×3 in palm_tree_a/hi/low, ×24 in palm_static_sml_a, ×9 (all geoms) in
  port_royal_veg. **No `AlphaTestAttrib` exists in any targeted BAM** (globally 0/48,363;
  runtime code only adds it for shore-wave/ocean, `DistributedIsland.py:544`, `SeaPatch.py:181`).
- **Textures are not PNG** (there are no PNGs under `phase_*/maps/`): leaf/trunk palettes are
  JPEG + SGI alpha companions merged by the loader into F_rgba BAM textures —
  `vege_palm_gen_tree_b_palette_4amla_1.jpg` (JPEG 1024×512, 3-comp) +
  `…_4amla_1_a.rgb` (SGI RLE 1-channel alpha) ⇒ BAM texture **F_rgba 1024×512**;
  trunk palette `…_3cmla_1.jpg` ⇒ F_rgb. `port_royal_veg` uses `vege_jungle_palette_4amla_1.jpg` F_rgba.
  All POT, mips on, uncompressed, `FT_linear_mipmap_linear`.
- `palm_leaf_a_hi.bam` is a bare skinned leaf mesh (129 rows, stride 32 + blend array,
  `M_binary`, **no texture/stage in BAM** — texture is supplied by the palm-tree assembly).

---

## Flagged properties (ranked by contrast with synthetic geometry)

These are census facts that distinguish real BAMs from freshly generated test geometry;
they are candidates for the Android-only corruption, not proof of causation.

1. **Multi-strip `GeomTristrips` wrappers with degenerate gap indices.** 20,701 of
   35,973 tristrips wrappers globally; avatar tristrips (58/58 multi in mp_2000,
  111/114 in fp_2000, 31/33 in mp_500, 90/103 in fp_500), 351/395 jail tristrips,
   SeaPatch34’s patch, seapatch/ocean, SkyDome (4), palm low/static parts.
   Index lists contain 2 repeated-vertex indices between strips; strip boundaries exist
   only as `getPrimitiveStart/End` metadata. A backend that draws the index buffer as one
   strip (or mishandles the metadata/degenerates, or parity after them) corrupts exactly
   these meshes. CardMaker synthetics are single-strip. **No `0xFFFF` restart indices exist** —
   if a 1.11 GLES2 backend converts strips using primitive-restart (`stripCut=65535`
   is set on every prim) on a GLES2 context (no restart in core GLES2), this is the
   top suspect mechanism to test.
2. **Indexed texture-card quads `[0,1,3,2]`** (all `*_body/*_face/*_clothes/tattoos/char_gui`
   cards, SkyDomeCards, sun/moon/sea cards) vs synthetic CardMaker **non-indexed `[0,1,2,3]`**.
3. **`NT_packed_dabc` vertex colour** (4-byte dword, format char `I`, offset 24, texcoord
   shifted to 28) in 52% of all geoms — jail 345/443, terrain main meshes, avatar
   accessories/hair, palm trunks/leaves, SkyDome. Synthetic standard formats use float4 or ub8 colour.
4. **Multiple texcoord sets with too few BAM stages:** avatar 2–3 sets (tattoo/necklace/hair dark/light)
   with 1 BAM stage; terrain/SkyDome 2 sets with 2 named layered stages (`map2`, `*.dirt`, `*.hill`);
   runtime code binds the extra sets. Globally 2,552 geoms have ≥2 texcoord sets,
   958 geoms have 2 stages, 3 geoms have 3 stages. Blank faces / white terrain correlate
   with exactly these geoms.
5. **`F_luminance` / `F_luminance_alpha` textures** (104 + 163 refs globally): terrain `grass.jpg`
   (luminance, main Port Royal/rambleshack stage), sky clouds (lum-alpha), avatar
   palettes (`1lmla`=luminance, `2tmla`=lum-alpha, `MP_Hair_Eyebrow` lum-alpha),
   tattoos (39 mono), jail web, `opaque.jpg`. GLES2 has no luminance internal format;
   conversion is backend-side legacy-GL emulation.
6. **Alpha-tested foliage via `TransparencyAttrib M_binary` + F_rgba JPEG&SGI-alpha palettes**,
   with zero `AlphaTestAttrib` in any BAM. Matches “opaque-rectangle foliage” if binary
   transparency/alpha-test is dropped or mis-implemented in the patched GLES2 backend.
7. **Skinned formats (`anim=panda` + arr1 `transform_blend` uint16 stride 2)** on all avatar
   geometry and palm hi/low — synthetic static tests have a single array, `anim=none`.
8. **Layered multi-stage terrain** (named stages referencing second texcoord sets, above)
   and **0-texcoord geoms** (824 globally; SkyDome stars 8/15, runtime-retextured by SkyGroup).
9. Minor: non-indexed prims are rare (4.5%) and concentrated in fonts/low-LOD; `GeomPoints`
   only in fonts; morph columns in 36 geoms globally; multi-geom GeomNodes with
   heterogeneous per-geom formats (terrain detail, avatar hair).

### Explicit negatives (ruled out by census)

- `GeomQuads`: **0** (class absent in host 1.10.16; quads are tristrips/triangles).
- `NT_uint32` indices: **0** (all `NT_uint16`); geoms >65,535 rows: **0** (global max 6,294;
  targeted max 1,981 SeaPatch34, 1,530 jail).
- Primitive-restart `0xFFFF` values inside index lists: **0** in all 3,113 files.
- NPOT textures in targeted/global sets: **0** (every targeted size is POT, incl. 4×4, 128×32, 1024×512).
- Compressed textures: **0** (`CM_default`, `hasCompression=False`, component type unsigned-byte everywhere).
- `NT_none` / other column numeric types: none — columns are float32 / packed_dabc / uint16-blend only.
- 0-row GeomVertexData in targeted files: none. Every Geom has exactly one prim wrapper.
- Texture `ramMipmapImages` other than 1 in targeted set: none; char_gui palette is the sole
  targeted texture with `usesMipmaps=False`.
