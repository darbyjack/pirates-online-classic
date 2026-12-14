# Island static-scene cache architecture

How island geometry loading works after the island-cache performance
work, and how to operate/invalidate the caches safely.

## Layers (checked in order on every island load)

1. **In-memory snapshot** (`IslandMemoryCache`, capacity
   `island-memory-cache-size`, default **2** islands) — detached
   `copySubgraph` masters of the four static components plus terrain.
   Copy-on-return: masters are never attached to the live scene, so
   gameplay mutation cannot contaminate later visits.
2. **Persistent BAM snapshot** (`BamCache` under `cache/`, enabled by
   `want-disk-cache #t`) — same components serialised to disk, restored
   into a retained in-memory snapshot on first use.
3. **Conventional rebuild** (`buildCacheData`) — full `loadZoneObjects`
   pass; stores to both layers above when enabled.

## Snapshot components (all-or-nothing)

`core` (island node incl. collisions/tags), `grid` (static grid root),
`large` (large-object LODs), `anims` (animation node) and `island`
(terrain). A snapshot is used only when **every** component is present
and fresh — partial generations are never mixed.

Dynamic lights (`PolylightNode`s) are deliberately excluded from the
core snapshot at store time and recreated on restore (they are Python
objects with flicker behaviour). On restore, the client also
re-registers the Python-side state a BAM cannot store: `uid2obj`
mappings from `uid` tags, location-sphere info (`namedAreas`), event
sphere listeners, SFX nodes and dynamic lights — via a metadata walk
over world data that loads no models.

## Keys and invalidation

Key = `/{name}_{uniqueId}_{component}_v{format}_{ServerVersion}_g{gridDetail}_t{terrainDetail}`

- `format` (`IslandCache.ISLAND_CACHE_FORMAT`, currently 2) namespaces
  away all pre-existing legacy entries, which are ignored.
- Every component record registers **absolute-path dependents** for all
  model files and world-data files it was built from
  (`WorldCreatorBase.getFilelistByUid` + island terrain parts + the
  `.py` files defining the island). Panda invalidates a record when a
  dependent's timestamp is newer than the cache file. Unresolvable
  dependents are skipped (they would silently never invalidate).
- Changing grid detail or terrain detail level changes the key.
- No cache writes happen at all when `want-disk-cache #f` (the old code
  stored unconditionally and discarded the result behind the read gate).

To force a clean rebuild: delete `cache/` (all entries) or bump
`ISLAND_CACHE_FORMAT`. Individual islands can be invalidated by
touching any of their source assets (timestamp-based).

## In-memory eviction and pools

Capacity is in islands (default 2; `0` disables). Eviction is LRU.
When a snapshot is evicted, model/texture pool garbage collection runs
if `want-model-texture-cleanup #t` (default): assets referenced by the
live scene or surviving snapshots stay alive; only the evicted
snapshot's unique assets become collectable. Retained masters share
geometry/texture data by reference with live graphs (`copySubgraph`
shares `Geom` handles), so retention overhead is mostly node structure,
not duplicated texture memory.

## Configuration

| Variable | Default | Effect |
|---|---|---|
| `want-disk-cache` | `#f` (general/dev PRC) | persistent BAM layer read+write |
| `island-memory-cache-size` | `2` | in-memory islands retained; `0` disables |
| `want-model-texture-cleanup` | `#t` | pool GC on unload; also run on memory eviction |
| `island-prepare-scene` | `#t` | `render.prepareScene` on island load (unchanged) |

## Known limitations

- Animation *contents* are cached (anim node), bound afresh by
  `playAnims()`/`autoBind` from restored bundles.
- Event-sphere collision nodes from a previous generation remain in
  the restored graph as inert duplicates (fresh nodes + listeners are
  created by the metadata walk); two overlapping spheres is harmless.
- Invalidation is timestamp-based: editing an asset and preserving its
  timestamp (e.g. some VCS checkouts, `touch -r`) can serve a stale
  snapshot until the format version is bumped.
- Terrain detail and grid detail are the only graphics settings baked
  into snapshots; other settings (shaders, water, shadows) apply at
  render time and do not affect cached graphs.
