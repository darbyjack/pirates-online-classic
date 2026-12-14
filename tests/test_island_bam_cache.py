"""Unit tests for pirates/world/IslandCache.py persistent-cache keying
and dependency invalidation. Uses a real BamCache in a temp dir; no
ShowBase or game bootstrap required.
"""
import os
import time

from panda3d.core import BamCache, Filename, NodePath, getModelPath, loadPrcFileData

from pirates.world import IslandCache

import pytest


@pytest.fixture(scope='module', autouse=True)
def _headless_showbase():
    # BamCache requires a minimal Panda application context; a windowless
    # ShowBase is sufficient and avoids any display dependency. Other
    # suites may already have created one in this process: reuse it.
    import direct.showbase.ShowBaseGlobal as showbase_global
    existing = getattr(showbase_global, 'base', None)
    if existing is not None:
        yield existing
        return
    loadPrcFileData('', 'window-type none')
    loadPrcFileData('', 'audio-library-name null')
    loadPrcFileData('', 'want-disk-cache #t')
    from direct.showbase.ShowBase import ShowBase
    yield ShowBase(windowType='none')


def _probe_node():
    node = NodePath('probeRoot')
    node.attachNewNode('child')
    return node


def _cache(root):
    bc = BamCache()
    bc.setRoot(Filename.fromOsSpecific(str(root)))
    return bc


def test_settings_suffix_includes_all_inputs():
    base = IslandCache.settings_suffix('pirates-dev', 'high', 0)
    assert '_v%d_' % IslandCache.ISLAND_CACHE_FORMAT in base
    assert 'pirates-dev' in base
    assert '_ghigh_' in base
    assert base.endswith('_t0')
    assert IslandCache.settings_suffix('other', 'high', 0) != base
    assert IslandCache.settings_suffix('pirates-dev', 'low', 0) != base
    assert IslandCache.settings_suffix('pirates-dev', 'high', 1) != base


def test_record_key_distinct_per_component_and_island():
    suffix = IslandCache.settings_suffix('v1', 'high', 0)
    keys = {
        IslandCache.record_key('Port Royal', 'uid1', comp, suffix)
        for comp in IslandCache.COMPONENTS + (IslandCache.TERRAIN_COMPONENT,)
    }
    assert len(keys) == 5
    assert IslandCache.record_key('Port Royal', 'uid2', 'core', suffix) not in keys
    assert IslandCache.record_key('Tortuga', 'uid1', 'core', suffix) not in keys
    for key in keys:
        assert 'uid1' in key


def test_terrain_dependencies_strips_zero_suffix():
    deps = IslandCache.terrain_dependencies('models/islands/port_royal_zero_hi')
    assert 'models/islands/port_royal_terrain.bam' in deps
    assert 'models/islands/port_royal_caves.bam' in deps
    assert IslandCache.terrain_dependencies(None) == []


def test_resolve_dependency_absolute_and_missing(tmp_path):
    dep = tmp_path / 'model.bam'
    dep.write_bytes(b'x')
    resolved = IslandCache.resolve_dependency(str(dep))
    assert resolved is not None and os.path.samefile(resolved, str(dep))
    assert IslandCache.resolve_dependency('definitely_not_here_xyz.bam') is None
    assert IslandCache.resolve_dependency('definitely_not_here_xyz.py') is None


def test_resolve_dependency_via_model_path(tmp_path):
    name = 'islandcachetest_model.bam'
    (tmp_path / name).write_bytes(b'x')
    getModelPath().appendDirectory(Filename.fromOsSpecific(str(tmp_path)))
    resolved = IslandCache.resolve_dependency(name)
    assert resolved is not None and resolved.endswith(name)


def test_resolve_dependency_world_data_py():
    resolved = IslandCache.resolve_dependency('PortRoyalIsland.py')
    assert resolved is not None
    assert resolved.endswith(os.path.join('worldData', 'PortRoyalIsland.py'))


def test_bamcache_dependency_invalidation(tmp_path):
    dep = tmp_path / 'dep.bam'
    dep.write_bytes(b'v1')
    cache_root = tmp_path / 'cache'
    cache_root.mkdir()
    key = '/TestIsland_uid_core_v-test'

    bc = _cache(cache_root)
    record = bc.lookup(Filename(key), '')
    registered = IslandCache.register_dependencies(record, [str(dep), 'missing_xyz.bam'])
    assert registered == 1  # unresolved deps are not registered
    probe = _probe_node()
    record.setData(probe.node(), 0)
    bc.store(record)
    bc.flushIndex()
    del probe

    fresh = _cache(cache_root)
    assert fresh.lookup(Filename(key), '').hasData()

    future = time.time() + 30
    os.utime(str(dep), (future, future))
    stale = _cache(cache_root)
    assert not stale.lookup(Filename(key), '').hasData()


def test_memory_cache_lru_eviction():
    cache = IslandCache.IslandMemoryCache(capacity=2)
    assert cache.put('a', {'core': object()}) == []
    assert cache.put('b', {'core': object()}) == []
    # touching 'a' makes 'b' the least recently used
    assert cache.get('a') is not None
    evicted = cache.put('c', {'core': object()})
    assert evicted == ['b']
    assert cache.get('b') is None
    assert len(cache) == 2
    assert set(cache.keys()) == {'a', 'c'}


def test_memory_cache_merges_components_and_zero_capacity():
    cache = IslandCache.IslandMemoryCache(capacity=2)
    cache.put('a', {'core': 1})
    cache.put('a', {'island': 2})
    entry = cache.get('a')
    assert entry == {'core': 1, 'island': 2}

    disabled = IslandCache.IslandMemoryCache(capacity=0)
    assert disabled.put('a', {'core': 1}) == []
    assert disabled.get('a') is None
    assert len(disabled) == 0


def test_bamcache_roundtrip_without_dependencies(tmp_path):
    cache_root = tmp_path / 'cache'
    cache_root.mkdir()
    bc = _cache(cache_root)
    record = bc.lookup(Filename('/TestIsland_uid_core_v-test'), '')
    probe = _probe_node()
    record.setData(probe.node(), 0)
    bc.store(record)
    bc.flushIndex()
    del probe

    fresh = _cache(cache_root)
    restored = fresh.lookup(Filename('/TestIsland_uid_core_v-test'), '')
    assert restored.hasData()
    data = restored.getData()
    assert data is not None
    assert data.getName() == 'probeRoot'
