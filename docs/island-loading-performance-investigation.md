# Island loading and teleport performance investigation

**Scope:** darbyjack fork / local `master`-equivalent branch (`local-dev`), native
desktop client. Research only — no code changes were made to the game. All
experiments were run in a throwaway headless harness (since deleted) against
the real game assets and world data, plus source inspection for sequencing
constants that a headless harness cannot reach.

**Verdict on the “10×” hypothesis, up front:** 10× is achievable for the
*island-rebuild computation* (measured ≈9× via the existing BAM disk cache,
≈100× via in-memory graph retention). It is **not** achievable for total
player-visible teleport time while preserving the existing teleport/door
animation feel: the measured combined improvement is ≈2–3× (≈5–6× only if
the cosmetic animations are also overlapped with loading). Details and
evidence below.

---

## 1. Environment and effective configuration

| Item | Value |
|---|---|
| Commit | `4285a8fcbbb85025df5b19d0e31b96d22c93a3af` (“pirates/ship: fix ship nametags…”, 2026-12-13) |
| Branch | `local-dev` |
| Panda3D | 1.10.16 |
| Python | 3.11.18 (`.venv`) |
| OS / CPU / RAM | Windows 10, AMD Ryzen 9 7900X (12c), 127 GB RAM |
| GPU | NVIDIA RTX 4070 Ti 12 GB, driver 621.01 |
| Renderer in game config | `load-display pandagl` (`config/general.prc:15`), 800×600 windowed |
| Effective local PRCs | `config/general.prc` + `config/dev.prc` + `config/performance.prc` (`pirates/piratesbase/PiratesStart.py:8-10`) |
| `want-disk-cache` effective | **`#f`** — `config/general.prc:27` and `config/dev.prc:13` both set `#f` |

### Configuration findings (verified in source and empirically)

1. **The game writes BAM caches it never reads.** `DistributedIsland.buildCacheData()`
   (`pirates/world/DistributedIsland.py:908-975`) unconditionally calls
   `base.bamCache.store(...)` for core/grid/anim/large caches, but
   `retrieveCacheData()` (`:1002-1005`) and `retrieveIslandTerrain()` (`:993`)
   refuse to read unless `want-disk-cache` is true. I verified empirically
   with a standalone `BamCache` under `want-disk-cache #f`: `store()` persists
   a file that a fresh `BamCache` instance can read back (`hasData() == True`).
   Corroboration in-repo: `cache/` already contains **42 files / 115 MB**
   written 2026-12-13 by normal local play. So today every island build pays
   the serialize-and-write cost and gets zero reuse.
2. **Production intent was cache-on.** `config/release/dist_prod.prc:261`
   sets `want-disk-cache 1` (though `:75` in the same file sets `#f`;
   the later line wins for single-valued variables). The original 2007
   client shipped with the cache path active; the retrieve code is original.
3. **`checkCacheValidity()` is dead code** — defined at
   `DistributedIsland.py:1046`, never called anywhere in the repo. There is
   no pre-warming or validation pass.
4. `DistributedIsland.buildCacheData():910` computes
   `dependencies = …getFilelistByUid(...)` and then **never uses it**
   (`setData(node, 0)` records zero dependencies on every cache record).

### Cache-key correctness problems (must fix before enabling reads)

| Cache | Key (`DistributedIsland.py`) | Problem |
|---|---|---|
| Core | `/{name}_{uniqueId}_core_{ServerVersion}_{gridDetail}` (`:1068`) | OK-ish, but `ServerVersion` is the constant string `pirates-dev` locally (`config/general.prc:52`, `otp/launcher/LauncherBase.py:169`) — never changes when assets change |
| Island terrain | `/{name}_{uniqueId}_island_{ServerVersion}_{gridDetail}` (`:1080`) | Same stale-version problem |
| Grid | `/{name}_{uniqueId}_grid_{gridDetail}` (`:1071`) | **No version at all** |
| Anims | `/{name}_{uniqueId}_anims_{gridDetail}` (`:1074`) | **No version at all** |
| Large objects | `/{name}_large_{gridDetail}` (`:1077`) | **No `uniqueId`, no version** — two same-named islands would collide; any asset edit silently serves stale geometry |

With zero recorded dependencies (`setData(…, 0)`), Panda’s BamCache
dependency-based invalidation can never fire. Enabling `want-disk-cache #t`
as-is would serve stale geometry after any model/world-data edit until the
user manually clears `cache/`. The existing 115 MB in `cache/` was written
by the current build, so a rollout must purge or re-key.

## 2. Method and limitations

A full live measurement (Astron + UberDOG + AI + GUI client, scripted
logins/teleports) was not available in this session: no server stack was
running and automating the GUI login/teleport flow would measure mostly
harness flakiness. Instead I benchmarked **the exact code paths that
dominate the transition**, headlessly, with real assets:

- Port Royal island objects (`pirates/leveleditor/worldData/PortRoyalIsland.py`:
  1,647 objects, 1,555 with a visual model, 214 unique models; harness loaded
  1,403 — the remainder are list-model/smiley placeholders and models outside
  the harness search path, so harness totals are a **lower bound** on the
  real build), Tortuga (756 objects), one tavern interior, one jungle area,
  one cave area.
- Per-object work replicated faithfully from `ClientArea.addChildObj`
  (`pirates/world/ClientArea.py:394` `loader.loadModelCopy`, reparent,
  Pos/Hpr/Scale) and `flattenObjNode` (`:699-717`, ending in `flattenStrong()`).
- Real `BamCache` store/retrieve, real `render.prepareScene` on a `pandagl`
  window, real `ModelPool`/`TexturePool.garbageCollect`, real
  `WorldCreatorBase.getObjectDataByUid` over real file dictionaries.
- Teleport/door sequencing constants read from source (they are compile-time
  waits, not measurements).

**Not measured** (marked “est.” where used): server interest round-trip and
distributed-object generation (NPCs/avatars), grid-node splitting and
`SceneGraphReducer` work inside `addChildObj`’s grid path, collision init,
radar-map load, first-frame cost at real resolution/shader settings, and
cold-disk reads after OS cache eviction. Rep counts are small (n=3–5);
medians and ranges are reported, p95 is not meaningful at this n and is not
fabricated.

## 3. Baseline timing breakdown (Port Royal, warm OS file cache)

Measured components (medians; see §4 for raw ranges):

| Stage | Medi | Reference |
|---|---|---|
| `loader.loadModelCopy` for all island objects (pools cold) | **2.77 s** | `ClientArea.py:394` |
| per-object `flattenStrong()` (`flattenObjNode`) | **2.88 s** | `ClientArea.py:717` |
| Island rebuild, load+flatten only (pools cold) | **≈5.8 s** | sum of above |
| Island rebuild, pools warm (no GC) | **≈5.3 s** | §4 |
| Whole-graph `flattenStrong` alternative | 5.54–5.85 s | worse than per-object sum |
| Re-`flattenStrong` an already-flat graph | 0.24 s | `parentGridNodes` redundancy probe |
| Terrain parts load (`_terrain` etc., first touch) | 0.18 s | `DistributedIsland.py:561ff` |
| `ModelPool.garbageCollect()` + `TexturePool.garbageCollect()` | 0.089 s (once, after freeing 208 models) | `ClientArea.py:1109-1111` |
| `render.prepareScene(gsg)` (320×240 pandagl window) | 0.06–0.08 s | `DistributedIsland.py:264-265` |
| First `renderFrame()` after arrival | 0.79 s | texture/shader upload, paid regardless of prepareScene |
| `getObjectDataByUid` ×206 lookups | 1.2 ms total | `WorldCreatorBase.py:143-161` |
| BAM cache retrieve, fresh process (lookup+getData+copySubgraph) | 0.57–0.99 s | §4 |
| In-memory `copySubgraph` of built+flattened island | **0.054 s** | §4 |

Player-visible timeline for a **repeated teleport** (Port Royal ⇄ Tortuga),
assembled from measured components + source constants. Sequencing:

1. **Teleport-out animation** — `LocalPirateGameFSM.enterTeleportOut`
   (`pirates/pirate/LocalPirateGameFSM.py:301-367`): twister effect +
   avatar fade; its parallel track ends with `fadeOut()` (0.5 s) + `Wait(0.5)`
   + loading-screen show (`:360`). ≈2–3 s cosmetic (exact teleport-anim
   duration unmeasured).
2. **Artificial 1 s delay** — `DistributedTeleportMgr.forceTeleportStart`
   (`pirates/instance/DistributedTeleportMgr.py:533-562`) calls
   `taskMgr.doMethodLater(1, fadeDone, …)`. The destination interest is not
   even requested until ≥1.0 s after `forceTeleportStart` arrives, and
   `fadeOut()` there uses the Panda default 0.5 s duration.
3. **Interest add + DO generation** — est. 0.1–0.5 s on a local server
   (unmeasured; includes NPC/avatar generation).
4. **Island build** — measured ≈5.8 s lower bound (excludes grid splitting,
   `SceneGraphReducer`, anim loading, collision/radar setup).
5. `prepareScene` 0.07 s; first frame ≈0.8 s (at test resolution; real
   800×600 with shaders will be higher).

**Baseline player-visible total ≈ 9–13 s** for a repeat teleport on this
machine. First-ever visit adds cold-process/cold-disk effects
(first Port Royal load measured 4.38 s for the load stage alone vs 2.77 s warm).

Other transitions, measured build stages:

| Transition | Build stage (load+flatten, pools cold) |
|---|---|
| Port Royal island | 5.79 s |
| Tortuga island | 4.09 s |
| Port Royal tavern interior | 0.53 s |
| Port Royal jungle area | 0.23 s |
| Port Royal cave area | 0.72 s |

Interiors are **sequencing-dominated**, not build-dominated: `DistributedDoorBase`
(`pirates/world/DistributedDoorBase.py:27,191-211`) runs
`fadeOut(0.5)` + door-open (0.5 s) + door-close (0.5 s), and only then calls
`loadOtherSide()` which requests the interior interest
(`DistributedBuildingDoor.py:60-87`); fade-in repeats another ≈1.5 s of
0.5 s steps. ≈2.5 s of fixed animation sequencing wraps a ≈0.5 s build.

## 4. Controlled experiments

All runs on the §1 machine. “Cold pools” = refs dropped +
`ModelPool.garbageCollect()` + `TexturePool.garbageCollect()` before each
rep (the current default behaviour on unload). OS file cache warm except
where noted.

### 4.1 Baseline rebuild (current behaviour)

Port Royal, load + per-object flatten, pools cold, n=3:
totals 6.04 / 5.58 / 5.79 s (**p50 5.79 s**); load-only component
4.38 / 2.83 / 2.77 s (**p50 2.83 s**); flatten component 2.85 / 2.88 / 2.99 s.
Tortuga: 4.58 / 4.09 / 3.79 s (p50 **4.09 s**).

### 4.2 `want-model-texture-cleanup #f` (warm pools)

Keeping pool references alive across builds: load stage 2.83 s → **2.00 s**
(−29%). With flattening included: 5.79 s → **5.35 s** (−8%).
Direct `garbageCollect()` cost itself is small (0.089 s, RSS −41 MB on
Port Royal, freeing 208 pooled models; textures measured 0 in the headless
no-window harness — with a window, freed textures also force re-upload on
next visit, which the harness cannot see).
**Verdict:** worth doing, but the win is “don’t throw away the pool”, not
“GC is slow”. Bounded by memory growth (§6).

### 4.3 `island-prepare-scene #f`

`render.prepareScene` on the assembled Port Royal graph: **0.059–0.075 s**
(n=3). Disabling it saves ≈70 ms of wall-clock but the first
`renderFrame()` after arrival still costs 0.79 s (texture/shader upload
happens either way — `prepareScene` only moves some of it earlier).
**Verdict:** negligible; keep or drop on live A/B. It is *not* a material
contributor, and disabling it risks converting a 70 ms pre-frame cost into
a first-frame hitch.

### 4.4 `want-disk-cache #t` (existing BAM path)

- Store (33.2 MB core-equivalent graph): **0.34 s** (n=1), after a one-time
  5.4 s whole-graph flatten in the harness (the game stores four component
  caches after per-object flattening instead — same order of magnitude).
- Retrieve in a **fresh process** (lookup + `getData` + `copySubgraph`):
  process 1: 0.99 / 0.58 / 0.70 s; process 2: 0.96 / 0.57 / 0.60 s.
  First-touch ≈0.97 s, steady-state ≈**0.6 s**, RSS ≈340 MB.
- Re-flattening the already-flat retrieved graph (what
  `parentGridNodes()` effectively redoes): 0.24 s — measurable but not dominant.

Against the 5.8 s rebuild, disk retrieve is a **≈6–9× speedup of the
island-build stage**. Caveats: the game retrieves four separate caches and
`stealChildren`s them into the live island node
(`DistributedIsland.py:1010-1036`), so the real figure is likely
0.8–1.5 s rather than 0.6 s; and every cache miss still pays full rebuild
**plus** store cost (first visit is slightly *slower* with the cache on —
but note §1: stores already happen today, so first-visit cost is unchanged
versus current behaviour; only repeat visits get faster).

### 4.5 In-memory retention of flattened graphs

`copySubgraph()` of the built, per-object-flattened Port Royal graph:
**0.053–0.059 s** (n=3). The flattened graph shares `GeomNode` data and
textures by reference, so a copy is mostly node-structure duplication.
Retaining one flattened graph per recent island (bounded LRU) reduces the
repeat-visit build stage from 5.8 s to ≈0.1–0.3 s including reparenting —
**≈20–100× on that stage**, and ≈10× faster than even disk retrieve.
This is the single largest lever measured. Memory: process RSS after a
Port Royal build ≈325–332 MB vs ≈82 MB for an empty/tavern-scale process;
a retained flattened graph’s *unique* footprint is far smaller than its
33 MB BAM (shared geoms/textures are refcounted), but the whole-graph
flatten transient peaked at ≈610 MB — retention must copy the
**per-object-flattened** graph, not re-flatten wholes.

### 4.6 Flattening strategy

- Per-object `flattenStrong` (current): 2.88 s.
- Whole-graph `flattenStrong` once: 5.54–5.85 s — **slower**, because it
  merges geometry across objects.
- Skip flatten entirely: saves the 2.88 s but leaves ~1,400 extra
  transform nodes in the render graph; frame-time cost unmeasured here and
  likely real. Not recommended as a standalone change; the disk/in-memory
  caches make flattening a one-time cost instead.

### 4.7 Indexed world-data lookups

206 real UIDs through `WorldCreatorBase.getObjectDataByUid`
(scan + `eval`): **1.19 ms** total. An indexed dict built once: **0.03 ms**
(≈40× faster, ≈1.2 ms saved per island load, equivalence verified 206/206).
**Verdict:** the scan+`eval` is ugly but is three orders of magnitude below
model loading. Index it opportunistically; do not expect visible gains.

### 4.8 Removing/overlapping artificial waits

- `forceTeleportStart`’s `doMethodLater(1, …)`: the interest request does
  not depend on the fade finishing. Sending it at fade start (and keeping
  the fade purely cosmetic) removes a hard **1.0 s** from every forced
  teleport. Zero risk to sequencing correctness *if* the avatar is already
  under the loading screen — the interest add proceeds server-side while
  the client plays the fade.
- Teleport-out animation (`LocalPirateGameFSM:346-367`) and door sequences
  (`DistributedDoorBase:203-211`): `loadOtherSide()`/interest requests
  currently fire **after** ≈1.0 s of door animation. Firing the interest
  request at interaction time and letting the animation play over the load
  removes ≈1.0 s from interior transitions without deleting any animation.

## 5. Ranked bottlenecks

1. **Full island rebuild on every visit** — `loadModelCopy` (2.8 s) +
   per-object `flattenStrong` (2.9 s), Port Royal. Root cause chain:
   disk-cache reads gated off (`DistributedIsland.py:993,1004`) while
   stores still run; pools GC’d on unload (`ClientArea.py:1109-1111`)
   so even model sources are re-read from BAM files.
2. **Serialised waits before loading even starts** — 1.0 s scheduled delay
   (`DistributedTeleportMgr.py:562`), teleport-out/door animation sequences
   that gate interest requests (`LocalPirateGameFSM.py:360`,
   `DistributedDoorBase.py:204`).
3. **First-frame GPU upload** (≈0.8 s at test resolution) — paid regardless;
   only `prepareScene` (§4.3) shifts a small part of it.
4. `parentGridNodes()`/`flattenGridNode()` re-flattening (≈0.24 s whole-graph
   probe) and `SceneGraphReducer` work in `flattenObjNode` — second-order.
5. `getObjectDataByUid` scan+eval — 1.2 ms per island load. Non-issue.
6. `render.prepareScene` — 70 ms. Non-issue.

## 6. Combined achievable speedup

Repeat teleport, Port Royal⇄Tortuga, warm pools/OS cache. “Computational”
= island-build stage only. “Player-visible” = full §3 timeline.

| Configuration | Build stage | Player-visible (est.) | vs baseline |
|---|---|---|---|
| Baseline (measured build 5.8 s) | 5.8 s | 9–13 s | 1× |
| + warm pools only | 5.3 s | 8.5–12 s | ~1.1× |
| + disk cache retrieve | 0.8–1.5 s (est. incl. 4-cache steal) | 5–7 s | ~1.8× |
| + disk cache + overlapped 1 s delay & door/teleport gating | 0.8–1.5 s | 4–6 s | ~2.2× |
| + in-memory retention (instead of disk) + overlapped waits | 0.1–0.3 s | 3.5–5 s | ~2.6× |
| + animations fully overlapped with load (interest fired at request time) | 0.1–0.3 s | 2–3.5 s | ~4× |

**10× verdict.** Computational speedup of the rebuild stage: **yes** —
disk ≈6–9×, in-memory ≈20–100×. Player-visible speedup: **no**, not under
“preserve gameplay/animation feel”. The remaining ≈3–5 s floor is cosmetic
animation (2–3 s), interest/DO generation, and first-frame GPU upload.
Reaching 10× *visible* would require deleting/shortening the teleport and
door animations themselves — a gameplay-feel change, not a performance fix.
The architectural change that gets the computational 10× is: **stop
rebuilding static island geometry per visit — prebuild flattened static
graphs once, persist them as BAM (with correct versioned keys), and retain
the most-recent one or two in memory.**

### Memory & correctness tradeoffs

- **Memory:** warm pools + retained graphs cost ≈40 MB per island freed-by-GC
  measurement, more with textures on a real window (unmeasured). Whole-graph
  flatten transient peaked ≈610 MB RSS — never flatten wholes just to cache.
  Bound retention (LRU = 2 islands, core+grid+large only, not anims) and
  keep `garbageCollect` for evicted entries.
- **Stale-cache correctness (blocking):** fix keys (§1 table) — add
  `uniqueId` + a real asset-version/build stamp to grid/anim/large keys;
  record real dependencies or version-stamp every record; purge the
  existing 115 MB `cache/` on rollout. `ServerVersion=pirates-dev` must not
  be the only version input locally.
- **Holiday objects:** build path unstashes (`:921`), retrieve stashes all
  (`:1044`) and re-`accept`s `HolidayStarted/Ended` (`:1041-42`). In-memory
  retention must snapshot only the quiesced, holiday-stashed state and must
  not accumulate duplicate messenger handlers across visits.
- **Transient state in cached graphs:** `buildCacheData` has to detach the
  local avatar, ship deployer, and quest indicator before storing
  (`:922-959`) — proof that naive graph retention captures junk. Retain
  only the static subgraphs after build quiescence.
- **Anims:** the anim cache exists because `Actor` state mutates; keep
  anims on the rebuild path initially, cache only core/grid/large.
- **Store cost on first visit:** ≈0.34 s per component graph; consider
  storing after `loadZoneLevel` completes/idle rather than inline, but note
  stores already run inline today.
- **`prepareScene` off** merely relocates ≈70 ms into the first frame;
  `Transitions.fadeIn` also calls `prepareScene` internally
  (Panda `Transitions.py:150`), so setting `island-prepare-scene #f` may
  save nothing end-to-end. Test live before adopting.

## 7. Recommended implementation sequence (not yet implemented)

1. **Fix cache keys + record a cache-format version; purge `cache/`;**
   enable `want-disk-cache #t` for core/grid/large (leave anims rebuilding
   initially). Expected: repeat-visit build 5.8 s → ~1 s. Validate the
   2007 retrieve path (`stealChildren` surgery, `:1010-1036`) against
   collision, LOD clip planes, and holiday stash before trusting it.
2. **Set `want-model-texture-cleanup #f`** with a bounded eviction
   (GC on eviction / memory-pressure threshold instead of every unload).
3. **Overlap the forced-teleport interest request** with the fade
   (remove/relocate the `doMethodLater(1, …)` gate), and fire door
   `loadOtherSide` interest at interaction time.
4. **In-memory LRU retention** of the flattened static subgraphs
   (copy-on-return via `copySubgraph`), falling back to disk cache, then
   rebuild. Bounded to 2 islands; evict + GC on overflow.
5. **Only then** micro-work: UID index (≈1 ms, hygiene), redundant
   re-flatten in `parentGridNodes` (≈0.2 s), `prepareScene` A/B live.

## 8. Proposed regression tests

- Cache correctness: build island → store → mutate a model asset →
  assert stale graph is *not* served (version/dependency invalidation);
  same-name-different-UID islands do not collide;
  `gridDetail` low/high produce distinct correct graphs.
- Revisit correctness: teleport A→B→A ×5; assert node counts, collision
  solids, spawn points, NPC count, and holiday stash state identical each
  visit; assert no duplicate `HolidayStarted` handlers; assert RSS plateaus
  (bounded retention) and post-load frame times match baseline (±10%).
- First-visit path unchanged: cold cache still builds correctly with
  cache on; corrupt/truncated cache file falls back to rebuild.
- Interior/door: repeated enter/exit tavern retains correct lighting,
  collision, and door state with overlapped interest requests.
- Sequencing: forced teleport with delay overlapped still lands at the
  correct spawn with loading screen shown/hidden exactly once.

## 9. Outstanding uncertainties

- End-to-end live timings (interest round-trip, DO/NPC generation, login
  arrival at Port Royal, sea→island return) were not measured; §3’s
  totals for those segments are estimates from source constants.
- Real-build cost exceeds the harness lower bound by the unmeasured grid
  splitting, `SceneGraphReducer`, anim loading, `handleSpecial`,
  `initBlockers`, and radar-map work in `loadZoneLevel` (`:248-269`).
- Texture/VRAM behaviour with a real window (GC-off growth, first-frame
  upload at 800×600+ with shaders/water) needs live measurement.
- Cold-disk performance after OS-cache eviction, and multi-island memory
  over a long session, are extrapolations from warm-cache data.
- Whether the original disk-retrieve path (`:1006-1038`) is still fully
  correct against 2026 assets (LOD tags, holiday objects, PVP islands)
  can only be settled by enabling it (§7 step 1) behind the tests in §8.
- Sample sizes are small (n=3–5 per configuration, single machine);
  treat ratios <1.2× as noise-level.

---

*Harness: standalone Python/ShowBase scripts run from the repo root with
`.venv` Python against `../resources` assets; removed after use. No game
code was modified (`git status` clean apart from a pre-existing
`docker/data.prc` modification that predates this investigation).*
