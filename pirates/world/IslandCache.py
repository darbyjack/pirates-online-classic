# Persistent island BAM cache helpers.
#
# Kept free of game imports (panda3d.core only) so the keying and
# invalidation logic can be unit tested without a full client boot.
#
# Cache coherence rules:
#   * one snapshot = core + grid + large + anims (+ island terrain),
#     all stored under keys embedding format version, island uid,
#     component, server version, grid detail and terrain detail;
#   * a snapshot is usable only when every component record reports
#     hasData() (present *and* no registered dependent file is newer);
#   * dependents are registered as absolute paths, because Panda only
#     invalidates against dependents it can stat (verified empirically:
#     relative/unresolved dependents never invalidate).
import os
from collections import OrderedDict

from panda3d.core import Filename, VirtualFileSystem, getModelPath

# Bump whenever cached graph layout or key inputs change; legacy
# (pre-v2) entries live under different keys and are ignored.
ISLAND_CACHE_FORMAT = 2

COMPONENTS = ('core', 'grid', 'large', 'anims')
TERRAIN_COMPONENT = 'island'
TERRAIN_SUFFIXES = ('_terrain', '_terrain_detail', '_pier', '_nat_wall',
                    '_fort', '_tunnel', '_rocks', '_veg', '_caves')

WORLD_DATA_DIR = os.path.join('pirates', 'leveleditor', 'worldData')


def settings_suffix(server_version, grid_detail, terrain_detail):
    return '_v%d_%s_g%s_t%s' % (ISLAND_CACHE_FORMAT, server_version, grid_detail, terrain_detail)


def record_key(name, unique_id, component, suffix):
    return '/%s_%s_%s%s' % (name, unique_id, component, suffix)


def resolve_dependency(dep):
    """Resolve a dependency name to an absolute OS path, or None.

    Model files resolve through the model search path; world-data .py
    files resolve under the worldData directory. Anything unresolved
    returns None (registering it would silently never invalidate).
    """
    # fromOsSpecific handles both Panda-style relative names (forward
    # slashes) and absolute OS paths (backslashes on Windows), which a
    # plain Filename() constructor would misinterpret.
    depFilename = Filename.fromOsSpecific(dep)
    vfs = VirtualFileSystem.getGlobalPtr()
    # resolveFilename(filename, searchPath) -> bool, resolving in place.
    if vfs.resolveFilename(depFilename, getModelPath().getValue()):
        pass  # resolved in place
    elif dep.endswith('.py'):
        candidate = Filename.fromOsSpecific(os.path.join(WORLD_DATA_DIR, dep))
        if candidate.exists():
            depFilename = candidate
        else:
            return None
    else:
        return None
    return os.path.abspath(depFilename.toOsSpecific())


def register_dependencies(record, dependencies):
    """Register all resolvable dependencies on a BamCacheRecord.

    Returns the number of dependents actually registered.
    """
    registered = 0
    for dep in dependencies:
        resolved = resolve_dependency(dep)
        if resolved is None:
            continue
        record.addDependentFile(Filename.fromOsSpecific(resolved))
        registered += 1
    return registered


class IslandMemoryCache:
    """Bounded LRU of processed static island snapshots.

    Entries map a snapshot key (island uid + settings suffix) to a dict
    of component name -> detached PandaNode copy. Retained masters are
    never attached to the live scene; callers copy on return, so shared
    geometry/texture references cannot be mutated by gameplay code.
    """

    def __init__(self, capacity=2):
        self.capacity = max(0, int(capacity))
        self._entries = OrderedDict()

    def __len__(self):
        return len(self._entries)

    def get(self, key):
        entry = self._entries.get(key)
        if entry is not None:
            self._entries.move_to_end(key)
        return entry

    def put(self, key, components):
        """Store/merge component nodes for key; returns evicted keys."""
        if self.capacity <= 0:
            return []
        entry = self._entries.get(key)
        if entry is None:
            entry = {}
            self._entries[key] = entry
        entry.update(components)
        self._entries.move_to_end(key)
        evicted = []
        while len(self._entries) > self.capacity:
            evictedKey, _ = self._entries.popitem(last=False)
            evicted.append(evictedKey)
        return evicted

    def keys(self):
        return list(self._entries.keys())


def terrain_dependencies(model_path):
    if not model_path:
        return []
    islandBaseName = model_path.split('_zero')[0]
    return [islandBaseName + suffix + '.bam' for suffix in TERRAIN_SUFFIXES]
