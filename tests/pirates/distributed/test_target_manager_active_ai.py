import builtins
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from panda3d.core import loadPrcFile, loadPrcFileData

loadPrcFile('config/dev.prc')
loadPrcFileData('', 'audio-library-name null')

if not hasattr(builtins, 'base'):
    from direct.showbase.ShowBase import ShowBase
    ShowBase(windowType='none')

with patch.object(builtins.loader, 'loadFont', Mock()):
    from pirates.distributed.TargetManagerAI import TargetManagerAI


class FakeTask:
    cont = 0


def makeManager():
    manager = TargetManagerAI.__new__(TargetManagerAI)
    manager.objectDict = {}
    manager.projectiles = {}
    manager._activeTargets = set()
    manager.air = SimpleNamespace(battleMgr=Mock(), doId2do={})
    return manager


def makeAvatar(doId):
    return SimpleNamespace(doId=doId, isNpc=False, b_setCurrentTarget=Mock())


class ActiveTargetsTests(unittest.TestCase):

    def setUp(self):
        self.manager = makeManager()
        self.target = makeAvatar(100)
        self.attacker = makeAvatar(200)
        self.manager.air.doId2do = {100: self.target, 200: self.attacker}
        self.manager.addTarget(self.target)

    def update(self):
        self.manager._TargetManagerAI__updateTargets(FakeTask())

    def test_idle_target_is_not_updated(self):
        self.update()
        self.manager.air.battleMgr.updateTarget.assert_not_called()

    def test_attacker_activates_then_deactivates_target(self):
        self.manager.addAttacker(self.attacker, self.target)
        self.assertEqual(self.manager._activeTargets, {100})

        self.update()
        self.manager.air.battleMgr.updateTarget.assert_called_once_with(100, [200])

        self.manager.removeAttacker(self.attacker, self.target)
        self.assertEqual(self.manager._activeTargets, set())
        self.manager.air.battleMgr.updateTarget.reset_mock()
        self.update()
        self.manager.air.battleMgr.updateTarget.assert_not_called()

    def test_clear_attacker_deactivates_emptied_targets(self):
        other = makeAvatar(300)
        self.manager.air.doId2do[300] = other
        self.manager.addTarget(other)
        self.manager.addAttacker(self.attacker, self.target)
        self.manager.addAttacker(self.attacker, other)

        self.manager.clearAttacker(self.attacker)
        self.assertEqual(self.manager._activeTargets, set())
        self.assertEqual(self.manager.objectDict[100], [])
        self.assertEqual(self.manager.objectDict[300], [])

    def test_clear_and_remove_target_deactivate(self):
        self.manager.addAttacker(self.attacker, self.target)
        self.manager.clearTarget(self.target)
        self.assertEqual(self.manager._activeTargets, set())

        self.manager.addAttacker(self.attacker, self.target)
        self.manager.removeTarget(self.target)
        self.assertEqual(self.manager._activeTargets, set())
        self.assertNotIn(100, self.manager.objectDict)

    def test_manager_assembled_without_init_still_works(self):
        # some test harnesses build the manager via __new__ and set only the
        # attributes __init__ would set from TargetManagerBase:
        manager = TargetManagerAI.__new__(TargetManagerAI)
        manager.objectDict = {}
        manager.projectiles = {}
        manager.air = SimpleNamespace(battleMgr=Mock(), doId2do={100: self.target, 200: self.attacker})
        manager.addTarget(self.target)
        manager.addAttacker(self.attacker, self.target)
        manager._TargetManagerAI__updateTargets(FakeTask())
        manager.air.battleMgr.updateTarget.assert_called_once_with(100, [200])
        manager.removeAttacker(self.attacker, self.target)
        manager._TargetManagerAI__updateTargets(FakeTask())
        manager.air.battleMgr.updateTarget.assert_called_once()

    def test_shared_attacker_updates_every_target_once(self):
        # one attacker in several target lists: iteration order (now a
        # set) must not change which targets get their per-step update...
        others = []
        for doId in (101, 102):
            other = makeAvatar(doId)
            self.manager.air.doId2do[doId] = other
            self.manager.addTarget(other)
            others.append(other)

        for target in [self.target] + others:
            self.manager.addAttacker(self.attacker, target)

        self.update()

        updated = [call.args[0] for call in
                   self.manager.air.battleMgr.updateTarget.call_args_list]
        self.assertEqual(sorted(updated), [100, 101, 102])

    def test_attacker_removed_during_update_does_not_skip_others(self):
        # updateTarget can remove the attacker from the target being
        # updated (out of range); the remaining targets must still be
        # updated this step, and the removed one deactivated...
        other = makeAvatar(101)
        self.manager.air.doId2do[101] = other
        self.manager.addTarget(other)
        self.manager.addAttacker(self.attacker, self.target)
        self.manager.addAttacker(self.attacker, other)

        updated = []

        def updateTarget(targetId, attackers):
            updated.append(targetId)
            if targetId == 100:
                self.manager.removeAttacker(self.attacker, self.target)

        self.manager.air.battleMgr.updateTarget.side_effect = updateTarget
        self.update()

        self.assertEqual(sorted(updated), [100, 101])
        self.assertEqual(self.manager._activeTargets, {101})

        self.manager.air.battleMgr.updateTarget.side_effect = None
        self.manager.air.battleMgr.updateTarget.reset_mock()
        self.update()
        self.manager.air.battleMgr.updateTarget.assert_called_once_with(101, [200])

    def test_update_drops_targets_no_longer_registered(self):
        self.manager.addAttacker(self.attacker, self.target)
        del self.manager.objectDict[100]

        self.update()

        self.manager.air.battleMgr.updateTarget.assert_not_called()
        self.assertEqual(self.manager._activeTargets, set())

    def test_second_attacker_keeps_target_active(self):
        second = makeAvatar(201)
        self.manager.air.doId2do[201] = second
        self.manager.addAttacker(self.attacker, self.target)
        self.manager.addAttacker(second, self.target)

        self.manager.removeAttacker(self.attacker, self.target)
        self.assertEqual(self.manager._activeTargets, {100})
        self.update()
        self.manager.air.battleMgr.updateTarget.assert_called_once_with(100, [201])


if __name__ == '__main__':
    unittest.main()
