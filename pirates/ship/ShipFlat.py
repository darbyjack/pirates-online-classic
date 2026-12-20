from collections import OrderedDict
from time import perf_counter

from panda3d.core import ConfigVariableInt, Filename, GeomNode, ModelNode, ModelRoot, NodePath, PandaNode
from panda3d.core import TextureStage, Thread, VirtualFileSystem, getModelPath

from pirates.piratesbase import PiratesGlobals
from pirates.ship import ShipGlobals
from pirates.ship import ShipTimings
from pirates.shipparts import HullDNA, MastDNA


HiddenSails = {
    PiratesGlobals.PLAYER_TEAM: ('b', 'c'),
    PiratesGlobals.NAVY_TEAM: ('a', 'c'),
    PiratesGlobals.TRADING_CO_TEAM: ('a', 'b'),
}


def findMastLocator(locators, mastType, posIndex):
    category = ShipGlobals.getMastClassification(mastType)[0]
    if category == ShipGlobals.FOREMAST:
        return locators.find('**/location_foremast;+s')
    if category == ShipGlobals.AFTMAST:
        return locators.find('**/location_aftmast;+s')
    return locators.find('**/location_mainmast_%s;+s' % posIndex)


def hullTransform(modelClass):
    return (tuple(ShipGlobals.ShipFlatScales.get(modelClass, (1, 1, 1))),
            tuple(ShipGlobals.ShipFlatOffsets.get(modelClass, (0, 0, 0))))


def makeKey(root, modelClass, hullPrefix, hullPlacement, masts, team, siegeTeam, logo):
    if not hullPrefix or any(not prefix or locator.isEmpty()
                             for mastType, posIndex, prefix, height, locator in masts):
        return None

    # Use the actual locator transforms relative to the ship root. The authored
    # model alone does not describe the placement on a previously built ship.
    mastLayout = tuple((mastType, posIndex, prefix, height, locator.getTransform(root))
                       for mastType, posIndex, prefix, height, locator in masts)
    return (modelClass, hullPrefix, hullPlacement, mastLayout, team, siegeTeam, logo)


def addHull(flat, hull, placement):
    hull.reparentTo(flat)
    scale, pos = placement
    hull.setScale(*scale)
    hull.setPos(*pos)
    hull.findAllMatches('**/+GeomNode').wrtReparentTo(flat)
    hull.detachNode()


def addMast(flat, mast, locator, height, team, logo):
    mast.reparentTo(locator)
    if logo is not None:
        sails = mast.findAllMatches('**/*_a')
        sails.addPathsFrom(mast.findAllMatches('**/*_a_*'))
        stage = TextureStage('logo')
        stage.setTexcoordName('uvLogo')
        sails.setTexture(stage, logo)

    for suffix in HiddenSails.get(team, ()):
        mast.findAllMatches('**/*_%s' % suffix).detach()
        mast.findAllMatches('**/*_%s_*' % suffix).detach()

    for level in range(max(1, height), 4):
        mast.findAllMatches('**/*_%s*' % level).detach()

    mast.findAllMatches('**/+GeomNode').wrtReparentTo(flat)
    mast.detachNode()


def isVisualOnly(flat):
    # Reject specialized nodes (including Actor, collision and LOD nodes),
    # Python tags, and stashed subgraphs before retaining an asset.
    node = flat.node()
    return (type(node) in (PandaNode, ModelNode, GeomNode) and
            not node.getPythonTagKeys() and not node.getNumStashed() and
            all(isVisualOnly(child) for child in flat.getChildren()))


class ShipFlatCache:
    MaxTemplates = 32
    MaxPartModels = 384
    WarmShips = ((ShipGlobals.NAVY_PANTHER, PiratesGlobals.NAVY_TEAM),
                 (ShipGlobals.EITC_SEA_VIPER, PiratesGlobals.TRADING_CO_TEAM))

    def __init__(self):
        self._templates = OrderedDict()
        self._partPoolRefs = {}
        self._partsComplete = False
        self._warmingParts = False
        self._started = False
        self._task = None
        self._request = None
        self._requestStarted = None
        self._steps = None
        self._result = None
        self._warmModelClass = None
        self._lastMiss = float('-inf')

    def copyTo(self, key, parent):
        if key is not None and key in self._templates:
            self._templates.move_to_end(key)
            return self._templates[key].copyTo(parent)
        return None

    def store(self, key, flat):
        if key is None or not isVisualOnly(flat):
            return
        if flat.hasParent():
            flat = flat.copyTo(NodePath('ship-flat-template'))
            flat.detachNode()
        self._templates[key] = flat
        self._templates.move_to_end(key)
        if len(self._templates) > self.MaxTemplates:
            self._templates.popitem(last=False)

    def noteMiss(self, modelClass):
        self._lastMiss = globalClock.getRealTime()
        if modelClass == self._warmModelClass and self._steps is not None:
            # A visible ship can build immediately. Drop the current speculative
            # build if it may be reading or flattening the same assets.
            self._cancelStep()

    def startWarmup(self):
        preloadParts = config.GetBool('want-ship-part-preload', True)
        if (self._started or not Thread.isThreadingSupported() or
                ConfigVariableInt('loader-num-threads', 1).getValue() < 1 or
                not config.GetBool('support-threads', True) or
                config.GetBool('disable-ship-geom', False)):
            return

        self._warmShips = iter(self.WarmShips)
        self._started = True
        self._preloadParts = preloadParts
        if preloadParts:
            self._warmingParts = True
            self._steps = self._warmPartModels()
        self._task = taskMgr.add(self._advanceWarmup, 'warm-ship-flats', sort=40)
        ShipTimings.report('login warmup started (part assets %s)' % ('on' if preloadParts else 'off'))

    def _advanceWarmup(self, task):
        if self._request is not None or globalClock.getRealTime() - self._lastMiss < 0.25:
            return task.cont

        if self._steps is None:
            if self._preloadParts and not self._partsComplete:
                self._warmModelClass = None
                self._warmingParts = True
                self._steps = self._warmPartModels()
            else:
                recipe = next(self._warmShips, None)
                if recipe is None:
                    self._task = None
                    ShipTimings.report('login warmup complete | %s flat templates | %s part assets' %
                                       (len(self._templates), len(self._partPoolRefs)))
                    return task.done
                shipClass, team = recipe
                self._warmModelClass = ShipGlobals.getModelClass(shipClass)
                self._steps = self._buildWarmTemplate(shipClass, self._warmModelClass, team)

        try:
            with ShipTimings.measure('warmup.prepare-part' if self._warmingParts else 'warmup.prepare-flat'):
                work = self._steps.send(self._result)
        except StopIteration:
            self._steps = None
            if self._warmingParts:
                self._partsComplete = True
                self._warmingParts = False
        else:
            if isinstance(work, NodePath):
                # The worker flattens a copy of a detached graph. The main
                # thread leaves that graph alone while the request is pending.
                self._requestStarted = perf_counter(), 'flat flatten'
                with ShipTimings.measure('warmup.submit-flatten'):
                    self._request = loader.asyncFlattenStrong(work, inPlace=False, callback=self._warmReady)
            elif work is not None:
                self._requestStarted = perf_counter(), work
                with ShipTimings.measure('warmup.submit-read'):
                    self._request = loader.loadModel(work, allowInstance=self._warmingParts,
                                                     okMissing=True, priority=-10, callback=self._warmReady)
        self._result = None
        return task.cont

    def _warmReady(self, result):
        started, name = self._requestStarted
        elapsed = (perf_counter() - started) * 1000
        if elapsed >= 75:
            ShipTimings.report('async completion %s %.1f ms elapsed' % (name, elapsed))
        self._requestStarted = None
        self._request = None
        self._result = result

    def _warmPartModels(self):
        vfs = VirtualFileSystem.getGlobalPtr()
        mastPrefixes = tuple(sorted({prefix.rsplit('/', 1)[-1] for prefix in MastDNA.MastDict.values()}))
        riggingPrefixes = tuple(sorted({prefix.rsplit('/', 1)[-1] for prefix in MastDNA.RiggingDict.values()}))
        modelPath = getModelPath()
        seen = set(self._partPoolRefs)

        # Sails use these models directly when the ship enters their LOD.
        # Rigging and shared sail/mast cards are loaded when those parts are built.
        for path in ('models/textureCards/shipTextures',
                     'models/textureCards/mastTextures',
                     'models/textureCards/sailTextures',
                     'models/textureCards/sailLogo',
                     'models/effects/battleEffects'):
            if path in seen:
                continue
            if len(seen) >= self.MaxPartModels:
                return
            seen.add(path)
            model = yield path
            if model and isinstance(model.node(), ModelRoot):
                self._partPoolRefs[path] = model.node().makeCopy()

        # Hulls, cabins, wheels, cannon assets and bowsprits are in ship-parts.
        for directory, prefixes in (('models/char', mastPrefixes + riggingPrefixes),
                                    ('models/shipparts', ('',))):
            for i in range(modelPath.getNumDirectories()):
                yield
                files = vfs.scanDirectory(Filename(modelPath.getDirectory(i), directory))
                if files is None:
                    continue
                for file in files:
                    name = file.getFilename().getBasename()
                    if not name.endswith('.bam') or not name.startswith(prefixes):
                        continue
                    path = directory + '/' + name
                    if path in seen:
                        continue
                    if len(seen) >= self.MaxPartModels:
                        return
                    seen.add(path)
                    model = yield path
                    if model and isinstance(model.node(), ModelRoot):
                        # ModelPool collection counts ModelRoot copies. A shallow
                        # copy keeps the source resident without copying its graph.
                        self._partPoolRefs[path] = model.node().makeCopy()

    def _buildWarmTemplate(self, shipClass, modelClass, team):
        hullPrefix = HullDNA.HullFlatDict.get(modelClass)
        locatorPrefix = HullDNA.HullDict.get(modelClass)
        mastTypes = [(mastType, posIndex, MastDNA.MastFlatDict.get(mastType),
                      len(ShipGlobals.getMastStats(mastType)['maxArrayHp']))
                     for mastType, posIndex, _ in ShipGlobals.getMastInfo(shipClass)]
        if not hullPrefix or not locatorPrefix or any(not mast[2] for mast in mastTypes):
            return

        locators = yield locatorPrefix + '-locators'
        if not locators:
            return
        flat = NodePath('Flat')
        locators.reparentTo(flat)
        masts = [(*mast, findMastLocator(locators, mast[0], mast[1])) for mast in mastTypes]
        placement = hullTransform(modelClass)
        key = makeKey(flat, modelClass, hullPrefix, placement, masts, team, None, None)
        if key is None or key in self._templates:
            return

        hull = yield hullPrefix
        if not hull:
            return
        addHull(flat, hull, placement)
        for _, _, prefix, height, locator in masts:
            mast = yield prefix
            if not mast:
                return
            addMast(flat, mast, locator, height, team, None)

        locators.detachNode()
        yield
        if not isVisualOnly(flat):
            return
        result = yield flat
        if result:
            # Panda's async reducer may promote a GeomNode to the root.
            # Keep a plain node for each ship's Flat visibility controls.
            template = NodePath('Flat')
            result.reparentTo(template)
            self.store(key, template)

    def _cancelStep(self):
        if self._request is not None:
            self._request.cancel()
            self._request = None
        self._steps = None
        self._result = None
        self._requestStarted = None
        self._warmingParts = False

    def cancelTemplateBuild(self):
        # Raw part assets serve all zones and can finish after world entry.
        if self._warmModelClass is not None and self._steps is not None:
            self._cancelStep()

    def cancelWarmup(self):
        if self._task is not None:
            self._task.remove()
            self._task = None
        self._cancelStep()

    def clear(self):
        self.cancelWarmup()
        self._templates.clear()
        self._partPoolRefs.clear()
        self._partsComplete = False
        self._started = False
