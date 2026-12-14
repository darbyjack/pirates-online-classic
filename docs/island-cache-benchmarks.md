# Island cache benchmarks (live)

Instrumentation: `pirates/world/IslandBench.py` (enabled with
`POC_ISLAND_BENCH=1`), driven by `tools/island_bench_driver.ps1`
(automated native client: PLAY, chat `~tp`, screenshots, wait-for-event)
and summarised by `tools/island_bench_summary.py`.

Raw recordings live in `bench/*.jsonl` (git-ignored). Machine: Ryzen 9
7900X, RTX 4070 Ti, 128 GB RAM. Client: 800×600 pandagl (game defaults).
Character `Peter Treasuredavis` on local Docker stack (Abassa).

## Baseline (original code, cache off) — bench/baseline{,2,3}.jsonl

Port Royal arrivals n=7 (5 teleports + 2 spawns), Tortuga n=5.

| Segment (seconds) | Port Royal p50 | Tortuga p50 |
|---|---|---|
| teleportOut → forceTeleportStart (anim+server) | 4.39 | 4.40 |
| forceTeleportStart → interest complete (incl. 1.0s scheduled delay) | 1.17 | 1.22 |
| Generation gap (interest → build start) | 16.8 | 16.8 |
| ↳ static `dynamic=0` dict loads (all islands) | 15.4 | 15.4 |
| ↳ other generation | 1.4 | 1.4 |
| Island build (`buildCacheData`) | 13.5 | 8.8 |
| `prepareScene` | 0.11 | 0.06 |
| **Player-visible total (teleportOut → interactive)** | **36.9** | **31.5** |
| Post-load frame p50 | 22.3 ms | 22.1 ms |
| Peak RSS (session, grows across teleports) | 4.82 GB | 4.67 GB |
| GPU mem used (system total, nvidia-smi) | ~2.2 GB | ~2.4 GB |

Root causes identified from this data:

1. Fork commit `a2db75ec` added full model loading to the `dynamic=0`
   static pass (`WorldCreator.is_static` → `staticRoot`), duplicating
   every prop/building load the dynamic pass then performs again.
   `flattenStaticGeometry()` is never called. ≈15.4 s per teleport.
2. Dynamic island build rebuilds from BAM files every visit
   (disk-cache reads gated off; pools GC’d on unload). 13.5 s Port Royal.
3. RSS climbs across teleports (1.56 GB after first Port Royal spawn →
   4.82 GB peak after 5 teleports): duplicated static geometry and
   retained pools/textures.

## Results by configuration

(live automated runs, same character/route; segments per summarizer)

| Config | Build/retrieve (PR) | Generation gap | Visible total (PR) | Peak RSS |
|---|---|---|---|---|
| Baseline (n=7 arrivals) | build 13.5 s | 16.8 s | 36.9 s | 4.82 GB |
| A: static-duplicate removed (n=2+2) | build 10.0 s | 1.0 s | 16.2 s (n=1) | 2.74 GB |
| B: + persistent BAM (disk hit) | retrieve 1.19 s | ~1.0 s | 7.83 s | 3.26 GB |
| D: + in-memory LRU (memory hit) | retrieve 0.032 s | ~1.0 s (in interest→complete 1.15 s) | 6.6 s | 3.33 GB plateau |

Tortuga equivalents: baseline build 8.8 s / visible 31.5 s → A build
6.0 s → B disk retrieve 0.81 s / visible 7.5 s → D memory retrieve
0.015 s / visible 6.5 s.

Remaining visible time in the combined config is dominated by the
preserved teleport-out animation (4.38 s) and the preserved 1 s
scheduled interest delay (1.07 s), both explicitly out of scope for
this phase. Island reconstruction itself (interest complete →
interactive) is 1.04–1.15 s median with memory hits (generation ~1 s
of it is distributed-object generation + metadata registration, not
geometry).

Post-load frame times (p50): baseline PR 22.3 ms → A 17.1 ms →
B/D 13.7–14.7 ms (duplicate static geometry gone from the render
graph; same spawn viewpoint).

Memory: baseline RSS climbed monotonically across teleports
(1.56 GB → 4.82 GB peak after 5 teleports). With A+B+D over 36
arrivals (30 scripted teleports, `bench/stepD2.jsonl`): Port Royal
visible p50 6.62 s / p95 6.90 s (n=17), memory retrieve p50 0.033 s
(n=18); Tortuga visible p50 6.59 s, memory retrieve p50 0.015 s
(n=18). RSS still creeps ~20 MB/teleport in the tail (first-5 median
3267 MB → last-5 median 3942 MB, peak 4.00 GB) — roughly 30× slower
than baseline growth (~650 MB/teleport initially) but **not fully
stabilised** within 30 transitions. Likely residual: every teleport
regenerates all island DOs in the world interest, retaining their
terrain/texture pool entries (pre-existing behaviour; the duplicate
static geometry that amplified it is gone). Tracked as a follow-up,
not a regression introduced here.

Independent configurations measured live:

- **Persistent only** (Step B code, disk on): PR disk retrieve 1.19 s,
  visible 7.83 s; Tortuga 0.81 s / 7.5 s.
- **In-memory only** (disk `#f`, memory default): builds on first
  visits (PR 9.98 s, Tortuga 6.01 s), memory hit on repeat
  (PR retrieve 0.032 s); `cache/` file count unchanged during the run
  (no writes with disk cache off).
- **Corrupt cache**: truncating Port Royal's 26 MB core cache file →
  snapshot rejected (`build-stale-or-missing-cache`), full rebuild,
  correct arrival and self-healing re-store.
- **Interiors/areas** (unaffected paths, regression-checked visually):
  Port Royal tavern interior and jungle area via `~areaTeleport`
  render correctly (lights, NPCs, collision terrain) with the
  static-pass fix in place.
