"""Regression guard: the dynamic=0 (static) world pass must not load
prop/building models.

A fork change (a2db75ec) added an ``is_static`` branch in
``WorldCreator.createObject`` that called ``addChildObj`` (full model
load) during the static pass into a ``staticRoot``, duplicating every
model the dynamic pass then loaded again into the grid/LOD structure.
Live benchmarks measured the duplication at ~15 s per teleport across
all islands in the world. ``flattenStaticGeometry`` was never called.

The static pass should only register metadata (spawn/boot points,
cutscene origins, effect nodes); all prop geometry loads in the
dynamic pass.
"""
import pathlib

import pytest

ROOT = pathlib.Path(__file__).resolve().parent.parent
WORLD_CREATOR = ROOT / 'pirates' / 'world' / 'WorldCreator.py'


@pytest.fixture(scope='module')
def source():
    return WORLD_CREATOR.read_text(encoding='utf-8')


def test_no_static_model_loading_branch(source):
    assert 'is_static' not in source
    assert 'staticRoot' not in source
    assert 'flattenStaticGeometry' not in source
    assert 'getStaticRoot' not in source
    assert '.staticRoot' not in source


def test_static_pass_metadata_branches_remain(source):
    # Spawn/boot registration lives in the dynamic=0 pass and must stay.
    assert "objType == 'Player Spawn Node'" in source
    assert "objType == 'Player Boot Node'" in source
    assert 'addPlayerSpawnPt' in source
