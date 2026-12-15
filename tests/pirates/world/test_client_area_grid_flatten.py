import builtins
import unittest
from types import SimpleNamespace

from panda3d.core import NodePath, loadPrcFile, loadPrcFileData

loadPrcFile('config/general.prc')
loadPrcFile('config/dev.prc')
loadPrcFileData('', 'audio-library-name null')

if not hasattr(builtins, 'base'):
    from direct.showbase.ShowBase import ShowBase
    ShowBase(windowType='none')

# the client area stack must be imported through LocalPirate first
# (the same order the game uses; importing it directly is circular)...
from pirates.pirate.LocalPirate import LocalPirate  # noqa: F401
from pirates.world.ClientArea import ClientArea


class ParentGridNodesTests(unittest.TestCase):

    def test_grid_node_is_flattened_before_parenting(self):
        # flattenGridNode already ends with gridNode.flattenStrong(), so
        # parentGridNodes must not need a second one: the nested grid
        # transforms arrive baked into the grid node itself...
        area = ClientArea.__new__(ClientArea)
        gridNode = NodePath('grid')
        mid = NodePath('mid')
        mid.setPos(5, 0, 0)
        mid.reparentTo(gridNode)
        leaf = NodePath('leaf')
        leaf.setPos(0, 3, 0)
        leaf.reparentTo(mid)
        area.GridLOD = {0: SimpleNamespace(
            gridNode=gridNode, children=[None, None, NodePath('drain')])}
        area.staticGridRoot = NodePath('staticGridRoot')

        area.parentGridNodes()

        self.assertEqual(gridNode.getParent(), area.staticGridRoot)
        # flattened by flattenGridNode's own flattenStrong: the nested
        # mid/leaf transforms merged into a single child node...
        self.assertEqual(gridNode.getNumChildren(), 1)
        self.assertEqual(gridNode.getChild(0).getNumChildren(), 0)


if __name__ == '__main__':
    unittest.main()
