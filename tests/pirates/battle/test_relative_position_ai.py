import builtins
import unittest
from unittest.mock import Mock, patch

from panda3d.core import NodePath, loadPrcFile, loadPrcFileData

loadPrcFile('config/dev.prc')
loadPrcFileData('', 'audio-library-name null')

if not hasattr(builtins, 'base'):
    from direct.showbase.ShowBase import ShowBase
    ShowBase(windowType='none')

with patch.object(builtins.loader, 'loadFont', Mock()):
    from pirates.battle.BattleManagerAI import BattleManagerAI


class FakeAvatar(NodePath):

    def __init__(self, name, parent, pos, doId):
        NodePath.__init__(self, name)
        self.doId = doId
        self._parentObj = parent
        self.reparentTo(parent)
        self.setPos(*pos)

    def getParentObj(self):
        return self._parentObj


class RelativePositionTests(unittest.TestCase):

    def setUp(self):
        self.manager = BattleManagerAI.__new__(BattleManagerAI)
        self.area = NodePath('area')
        self.attacker = FakeAvatar('attacker', self.area, (3, 4, 0), 11)
        self.target = FakeAvatar('target', self.area, (0, 0, 0), 12)

    def test_shared_area_frame_distance(self):
        # both avatars under the target's parent: positions compared in that frame
        distance = self.manager.getRelativePosition(self.attacker, self.target)
        self.assertAlmostEqual(distance, 5.0)

    def test_nested_under_shared_area(self):
        deck = NodePath('deck')
        deck.reparentTo(self.area)
        deck.setPos(10, 0, 0)
        onDeck = FakeAvatar('onDeck', deck, (3, 4, 0), 13)
        # onDeck sits at (13, 4, 0) in the shared area frame: distance sqrt(185)
        self.assertAlmostEqual(
            self.manager.getRelativePosition(onDeck, self.target), 13.601470947265625)

    def test_rotated_translated_parent_preserves_distance(self):
        self.area.setPosHpr(100, 200, 50, 30, 0, 45)
        self.assertAlmostEqual(
            self.manager.getRelativePosition(self.attacker, self.target), 5.0, places=4)

    def test_scaled_parent_falls_back_to_world_distance(self):
        # getDistance measures in world space: a shared parent scaled by 2
        # doubles the old result, so the shortcut must not be taken...
        self.area.setScale(2)
        self.assertAlmostEqual(
            self.manager.getRelativePosition(self.attacker, self.target), 10.0)

    def test_nonuniformly_scaled_parent_falls_back(self):
        self.area.setScale(2, 1, 1)
        self.assertAlmostEqual(
            self.manager.getRelativePosition(self.attacker, self.target), 7.211102485656738)

    def test_scaled_ancestor_above_parent_falls_back(self):
        root = NodePath('root')
        root.setScale(3)
        self.area.reparentTo(root)
        self.assertAlmostEqual(
            self.manager.getRelativePosition(self.attacker, self.target), 15.0)

    def test_scaled_intermediate_below_parent_is_folded_in(self):
        # transforms between the shared parent and the avatars are part of
        # both positions, so scaling there needs no fallback...
        deck = NodePath('deck')
        deck.reparentTo(self.area)
        deck.setPos(10, 0, 0)
        deck.setScale(3)
        deck.setHpr(0, 0, 20)
        onDeck = FakeAvatar('onDeck', deck, (3, 4, 0), 13)
        onDeckTarget = FakeAvatar('onDeckTarget', deck, (0, 0, 0), 14)
        onDeckTarget._parentObj = self.area
        self.assertAlmostEqual(
            self.manager.getRelativePosition(onDeck, onDeckTarget), 15.0, places=4)

    def test_range_boundary_uses_world_distance_when_scaled(self):
        self.area.setScale(2)
        self.manager.getModifiedAttackRange = Mock(return_value=10)
        far = FakeAvatar('far', self.area, (6, 8, 0), 15)
        self.assertFalse(self.manager.getTargetInRange(far, self.target, 0, 0))
        edge = FakeAvatar('edge', self.area, (3, 4, 0), 16)
        self.assertTrue(self.manager.getTargetInRange(edge, self.target, 0, 0))

    def test_detached_target_parent_falls_back(self):
        detached = NodePath('detached')
        self.target._parentObj = detached
        distance = self.manager.getRelativePosition(self.attacker, self.target)
        self.assertAlmostEqual(distance, 5.0)

    def test_no_target_parent_is_zero(self):
        self.target._parentObj = None
        self.assertEqual(
            self.manager.getRelativePosition(self.attacker, self.target), 0)


if __name__ == '__main__':
    unittest.main()
