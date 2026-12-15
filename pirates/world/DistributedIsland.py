import os
import random
import re
from panda3d.core import *
from direct.actor import *
from direct.distributed import DistributedCartesianGrid
from direct.task import Task
from direct.showbase.PythonUtil import report
from direct.interval.IntervalGlobal import *
from direct.gui.OnscreenText import OnscreenText
from otp.otpbase import OTPGlobals
from otp.otpbase import OTPRender
from pirates.piratesbase import PiratesGlobals
from pirates.piratesbase import PLocalizer
from pirates.effects.LanternGlow import LanternGlow
from pirates.effects import Grass
from pirates.effects.BlackSmoke import BlackSmoke
from pirates.effects.VolcanoEffect import VolcanoEffect
from pirates.effects.FeastFire import FeastFire
from pirates.world import ZoneLOD
from pirates.world import WorldGlobals
from pirates.world import DistributedGameArea
from pirates.world import ClientArea
from pirates.world import IslandBench
from pirates.world import IslandCache
from pirates.distributed import DistributedInteractive
from pirates.piratesgui import PiratesGuiGlobals, RadarGui
from pirates.seapatch.Water import IslandWaterParameters
from pirates.swamp.Swamp import Swamp
from pirates.seapatch.Reflection import Reflection
from pirates.piratesbase import TODGlobals
from pirates.quest.QuestConstants import LocationIds
from pirates.pvp import PVPGlobals
from direct.gui import DirectGuiGlobals
from pirates.battle.Teamable import Teamable
from libotp import *

class DistributedIsland(DistributedGameArea.DistributedGameArea, DistributedCartesianGrid.DistributedCartesianGrid, ZoneLOD.ZoneLOD, ClientArea.ClientArea, Teamable):

    MusicNames = {
        'Port Royal': 'island-port-royal',
        'Tortuga': 'island-tortuga',
        'Cuba': 'island-cuba',
        'Padres Del Fuego': 'island-padre-del-fuego',
        "Devil's Anvil": 'island-devils-anvil',
        'Driftwood Island': 'island-driftwood',
        'Kingshead': 'island-kingshead',
        'Outcast Isle': 'island-outcast',
        'Isla Perdida': 'island-perdida',
        "Rumrunner's Isle": 'island-rumrunner',
        'Isla Tormenta': 'island-tormenta',
        'Isla Cangrejos': 'island-cangrejos',
        'Cutthroat Isle': 'island-cutthroat',
        'Bilgewater': 'island-bilgewater'}

    MusicDefault = 'island-general'
    ISLAND_CACHE_FORMAT = IslandCache.ISLAND_CACHE_FORMAT
    SiegeIcon = None
    notify = directNotify.newCategory('DistributedIsland')

    def __init__(self, cr):
        DistributedGameArea.DistributedGameArea.__init__(self, cr)
        DistributedCartesianGrid.DistributedCartesianGrid.__init__(self, cr)
        ClientArea.ClientArea.__init__(self)
        Teamable.__init__(self)
        self.gridNodes = {}
        self.islandObjectsLoaded = False
        self.animControls = None
        self.sphereRadii = [
            1000,
            2000,
            3000,
            100000]
        self.sphereCenter = [
            0,
            0]
        ZoneLOD.ZoneLOD.__init__(self, self.uniqueName)
        self.parentWorld = None
        self.gridSphere = None
        self.GridLOD = {}
        self.nameText = None
        islandLOD = FadeLODNode('islandLOD')
        islandLOD.addSwitch(10000, 0)
        islandLOD.addSwitch(20000, 10000)
        islandLOD.setFadeTime(0.5)
        lodnp = NodePath(islandLOD)
        lodnp.reparentTo(self.allDetails)
        lodnp.showThrough(OTPRender.ReflectionCameraBitmask)
        self.geomLOD = lodnp
        self.highDetail = lodnp.attachNewNode('highDetail')
        self.lowDetail = lodnp.attachNewNode('lowDetail')
        self.geom = None
        self.playerBarrierNP = None
        self.islandLowLod = None
        self.gold = 0
        self.islandTunnel = []
        self.hasTunnelsOnRadar = False
        self.name = 'Island Name'
        self.nametag = None
        self.nametag3d = None
        self.grass = None
        self.volcanoEffect = None
        self.feastFireEnabled = False
        self.feastFireEffect = None
        self.islandMapModelPath = None
        self.mapName = None
        self.objsCached = False
        self.oceanVisEnabled = base.config.GetBool('ocean-visibility', False)
        self.flatShipsOnIsland = base.config.GetBool('flat-ships-on-island', True)
        self.visTable = {}
        self.locationSphereName = ''
        self.SiegeIcons = []
        if not DistributedIsland.SiegeIcon and launcher.getPhaseComplete(3):
            logos = loader.loadModel('models/textureCards/sailLogo')
            if logos:
                DistributedIsland.SiegeIcon = [logos.find('**/logo_french_flag'), logos.find('**/logo_spanish_flag')]

    def announceGenerate(self):
        IslandBench.record('announceGenerateStart', island=self.name, uid=str(self.uniqueId))
        print ('announceGenerate', self, self.doId, self.name)
        DistributedGameArea.DistributedGameArea.announceGenerate(self)
        DistributedCartesianGrid.DistributedCartesianGrid.announceGenerate(self)
        gridSphereName = self.uniqueName('GridSphere')
        self.gridSphereEnterEvent = 'enter' + gridSphereName
        self.gridSphereExitEvent = 'exit' + gridSphereName
        self.setLodCollideMask(self.getLodCollideMask() | PiratesGlobals.ShipCollideBitmask)
        self.setZoneRadii(self.sphereRadii, self.sphereCenter)
        self.cr.distributedDistrict.worldCreator.loadObjectsByUid(self, self.uniqueId, dynamic = 0)
        self.setupLODs()
        self.parentWorld.islands[self.doId] = self
        self.initializeNametag3d()
        self.setName(self.name)
        self.addActive()
        self.understandable = 1
        self.setPlayerType(NametagGroup.CCNormal)
        self.placeOnMap()

    def disable(self):
        self.removeFromMap()
        self.turnOff()
        ZoneLOD.ZoneLOD.cleanup(self)
        DistributedGameArea.DistributedGameArea.disable(self)
        DistributedCartesianGrid.DistributedCartesianGrid.disable(self)
        self.deleteZoneCollisions()
        if hasattr(self.parentWorld, 'islands') and self.parentWorld.islands != None:
            self.parentWorld.islands.pop(self.doId, None)
        
        self.parentWorld = None
        self.removeActive()
        self.deleteNametag3d()
        if self.grass:
            self.grass.destroy()

        self.stopCustomEffects()

    def delete(self):
        self.clearAnims()
        DistributedGameArea.DistributedGameArea.delete(self)
        DistributedCartesianGrid.DistributedCartesianGrid.delete(self)
        ZoneLOD.ZoneLOD.delete(self)
        ClientArea.ClientArea.delete(self)
        self.unloadIslandShoreWave()
        self.unloadPlayerBarrier()
        for node in list(self.GridLOD.values()):
            node.cleanup()

        del self.GridLOD
        self.removeNode()
        while len(self.SiegeIcons):
            icon = self.SiegeIcons.pop()
            icon.removeNode()
            icon = None

    def turnOff(self, cache = False):
        self.stopCustomEffects()
        if not cache:
            self.setZoneLevelOuter()
        elif self.lastZoneLevel == 0:
            self.removeIslandGridSphere()
            if self.hasTunnelsOnRadar:
                self.handleTunnelsOnRadar(False)

        DistributedGameArea.DistributedGameArea.turnOff(self)
        DistributedCartesianGrid.DistributedCartesianGrid.turnOff(self)
        ZoneLOD.ZoneLOD.turnOff(self)

    @report(types=['frameCount', 'args'], dConfigParam=['want-connector-report', 'want-death-debug'])
    def turnOn(self, av = None):

        self.startCustomEffects()
        if self.lastZoneLevel == 0:
            if not self.gridSphere:
                self.setupIslandGridSphere()

            if not self.hasTunnelsOnRadar:
                self.handleTunnelsOnRadar(True)

        if base.shipsVisibleFromIsland:
            self.parentWorld.worldGrid.startProcessVisibility(localAvatar)

        if av:
            self.addObjectToGrid(av)
            self.setZoneLevel(0)
            self.loadConnectors()

        DistributedGameArea.DistributedGameArea.turnOn(self)
        DistributedCartesianGrid.DistributedCartesianGrid.turnOn(self, av)
        ZoneLOD.ZoneLOD.turnOn(self)

    def isGridParent(self):
        return 1

    @report(types=['frameCount', 'args'], dConfigParam=['want-connector-report', 'want-death-debug'])
    def addObjectToGrid(self, av):
        DistributedCartesianGrid.DistributedCartesianGrid.addObjectToGrid(self, av)
        if av.isLocal():
            self.updateAvReturnLocation(av)
            self.startProcessVisibility(av)

    def setLocation(self, parentId, zoneId):
        DistributedGameArea.DistributedGameArea.setLocation(self, parentId, zoneId)
        world = self.cr.doId2do.get(parentId)
        if parentId not in (0, self.cr.getGameDoId()):
            pass
        if world:
            self.reparentTo(world)
            self.parentWorld = world

    def setZoneSphereSize(self, rad0, rad1, rad2):
        self.sphereRadii = [
            rad0,
            rad1,
            rad2,
            100000]

    def getZoneSphereSize(self):
        return self.sphereRadii

    def setZoneSphereCenter(self, x, y):
        self.sphereCenter = [
            x,
            y]

    def getZoneSphereCenter(self):
        return self.sphereCenter

    def getMusicName(self):
        islandName = self.getName()
        musicName = self.MusicNames.get(islandName, self.MusicDefault)
        return musicName

    @report(types=['frameCount', 'args'], dConfigParam=['want-connector-report', 'want-jail-report', 'want-island-report'])
    def loadZoneLevel(self, level):
        if level == 0:
            self.islandObjectsLoaded = True
            with IslandBench.timed('retrieveCacheData', island=self.name, uid=str(self.uniqueId)):
                self.retrieveCacheData()
            IslandBench.record('cachePath', island=self.name, uid=str(self.uniqueId),
                                 path=getattr(self, '_benchCachePath', 'unknown'))
            self.playAnims()
            self.loadConnectors()
            self.listenForLocationSphere()
            self.setupIslandGridSphere()
            base.musicMgr.request(self.getMusicName(), priority = -1, volume = 0.6)
            self.startCustomEffects()
            self.hideName()
            base.localAvatar.guiMgr.radarGui.loadMap(self.geom)
            if not self.hasTunnelsOnRadar:
                self.handleTunnelsOnRadar(True)

            self.setIslandWaterParameters(True)
            if base.config.GetBool('island-prepare-scene', 1) and base.win.getGsg():
                with IslandBench.timed('prepareScene', island=self.name):
                    render.prepareScene(base.win.getGsg())

            self.initBlockers(self.staticGridRoot)
            self.checkForHolidayObjects()
            self.handleEnterGameArea()
            IslandBench.record_with_memory('loadZoneLevel0Complete', island=self.name,
                                           uid=str(self.uniqueId),
                                           path=getattr(self, '_benchCachePath', 'unknown'))
            IslandBench.start_frame_sampler('post-load', island=self.name)
        elif level == 1:
            localAvatar.setInterest(self.doId, PiratesGlobals.IslandShipDeployerZone, ['ShipDeployer'])
            self.showName()
            self.setIslandWaterParameters(True)
            if not self.undockable:
                localAvatar.setPort(self.doId)
            else:
                localAvatar.guiMgr.createWarning(PLocalizer.HeavyFogWarning, PiratesGuiGlobals.TextFG6, duration=6.0)
        elif level == 2:
            self.unloadIslandLowLod()
            self.retrieveIslandTerrain()
            self.setupIslandGeom()
            self.setIslandWaterParameters(True)
            self.addToOceanSeapatch()
        elif level == 3:
            self.allEnabled = False
            self.loadIslandLowLod()
            self.showName()
        elif level == 4:
            pass

        self.updateCustomEffects(level)

    @report(types=['frameCount', 'args'], dConfigParam=['want-connector-report', 'want-jail-report', 'want-island-report'])
    def unloadZoneLevel(self, level):
        if level == 0:
            self.islandObjectsLoaded = False
            self.handleExitGameArea()
            self.unloadConnectors()
            self.cleanupIslandData()
            self.stopListenForLocationSphere()
            self.removeIslandGridSphere()
            base.localAvatar.guiMgr.radarGui.unloadMap()
            if self.hasTunnelsOnRadar:
                self.handleTunnelsOnRadar(False)

            base.musicMgr.requestFadeOut(self.getMusicName())
        elif level == 1:
            localAvatar.clearInterestNamed(None, ['ShipDeployer'])
            localAvatar.clearPort(self.doId)
        elif level == 2:
            self.showName()
            self.removeFromOceanSeapatch()
            self.setIslandWaterParameters(False)
            self.cleanupTerrain()
            self.loadIslandLowLod()
        elif level == 3:
            self.unloadIslandLowLod()
            self.hideName()
        elif level == 4:
            pass

        self.updateCustomEffects(level + 1)

    def handleChildArrive(self, child, zoneId):
        DistributedGameArea.DistributedGameArea.handleChildArrive(self, child, zoneId)
        if child.isLocal():
            self.accept('ship_vis_change', self.shipVisibilityChanged)
            if not base.cr.config.GetBool('remove-island-barriers', 0):
                self.setupPlayerBarrier()

            if not base.shipsVisibleFromIsland:
                self.parentWorld.worldGrid.stopProcessVisibility()
            else:
                self.parentWorld.worldGrid.startProcessVisibility(localAvatar)
            base.hideShipNametags = True
            messenger.send('hide-ship-nametags')
            if base.shipsVisibleFromIsland == 1:
                base.showShipFlats = True
                messenger.send('far-ships')
            else:
                base.showShipFlats = False
                messenger.send('normal-ships')
            self.setZoneLevel(0)

    def handleChildLeave(self, child, zoneId):
        if child.isLocal():
            self.ignore('ship_vis_change')
            self.unloadPlayerBarrier()
            messenger.send('normal-ships')
            base.showShipFlats = False
            base.hideShipNametags = False
            messenger.send('show-ship-nametags')

        DistributedGameArea.DistributedGameArea.handleChildLeave(self, child, zoneId)

    def handleEnterGameArea(self, collEntry = None):

        if self.uniqueId == LocationIds.KINGSHEAD_ISLAND:
            self.accept(PiratesGlobals.EVENT_SPHERE_SNEAK + PiratesGlobals.SPHERE_ENTER_SUFFIX, self._handleSneakIntoKingshead)

        DistributedGameArea.DistributedGameArea.handleEnterGameArea(self, collEntry)

    def handleExitGameArea(self, collEntry = None):
        if self.uniqueId == LocationIds.KINGSHEAD_ISLAND:
            self.ignore(PiratesGlobals.EVENT_SPHERE_SNEAK + PiratesGlobals.SPHERE_ENTER_SUFFIX)

        DistributedGameArea.DistributedGameArea.handleExitGameArea(self, collEntry)

    def setupIslandGridSphere(self):
        gridSphereRadius = (self.gridSize - self.viewingRadius) * self.cellWidth / 2.0
        self.gridSphere = CollisionSphere(self.zoneCenter[0], self.zoneCenter[1], 0.0, gridSphereRadius)
        self.gridSphere.setTangible(0)
        gridSphereName = self.uniqueName('GridSphere')
        cSphereNode = CollisionNode(gridSphereName)
        cSphereNode.setFromCollideMask(BitMask32.allOff())
        cSphereNode.setIntoCollideMask(OTPGlobals.WallBitmask | PiratesGlobals.GoldBitmask | OTPGlobals.GhostBitmask | PiratesGlobals.ShipCollideBitmask)
        cSphereNode.addSolid(self.gridSphere)
        self.gridSphereNodePath = self.attachNewNode(cSphereNode)
        self.accept(self.gridSphereEnterEvent, self.addIslandToOcean)
        self.accept(self.gridSphereExitEvent, self.removeIslandFromOcean)

    def _handleSneakIntoKingshead(self, msgName, avId):
        if avId == localAvatar.doId:
            if base.cr.isPaid() != OTPGlobals.AccessFull:
                self.deniedEntryToIsland()
            else:
                localAvatar.motionFSM.off()
                self.sendUpdate('requestEntryToIsland')
                if self.uniqueId == LocationIds.KINGSHEAD_ISLAND:
                    localAvatar.guiMgr.messageStack.addTextMessage(PLocalizer.EnterKingsheadMessage)

    def deniedEntryToIsland(self):
        if self.uniqueId == LocationIds.KINGSHEAD_ISLAND:
            localAvatar.guiMgr.messageStack.addTextMessage(PLocalizer.EnterKingsheadWarning)

    def removeIslandGridSphere(self):
        self.ignore(self.gridSphereEnterEvent)
        self.ignore(self.gridSphereExitEvent)
        self.gridSphereNodePath.removeNode()
        self.gridSphere = None

    @report(types=['frameCount', 'args'], dConfigParam=['want-jail-report', 'want-teleport-report'])
    def setupPlayerBarrier(self):
        if not self.playerBarrierNP:
            playerBarrier = CollisionInvSphere(self.zoneCenter[0], self.zoneCenter[1], 0, self.zoneRadii[0] * 0.95)
            playerBarrier.setTangible(1)
            cName = self.uniqueName('PlayerBarrier')
            cSphereNode = CollisionNode(cName)
            cSphereNode.setIntoCollideMask(OTPGlobals.WallBitmask | OTPGlobals.GhostBitmask)
            cSphereNode.addSolid(playerBarrier)
            self.playerBarrierNP = self.attachNewNode(cSphereNode)
            self.accept('enter' + self.uniqueName('PlayerBarrier'), self.enteredPlayerBarrier)
            self.accept('islandPlayerBarrier', self.setPlayerBarrier)

        self.setPlayerBarrier(1)

    @report(types=['frameCount', 'args'], dConfigParam=['want-jail-report', 'want-teleport-report'])
    def enteredPlayerBarrier(self, *args):
        localAvatar.guiMgr.createWarning(PLocalizer.IslandPlayerBarrierWarning, PiratesGuiGlobals.TextFG6)

    @report(types=['frameCount', 'args'], dConfigParam=['want-jail-report', 'want-teleport-report'])
    def unloadPlayerBarrier(self):
        self.ignore('enter' + self.uniqueName('PlayerBarrier'))
        self.ignore('islandPlayerBarrier')
        if self.playerBarrierNP:
            self.playerBarrierNP.removeNode()
            self.playerBarrierNP = None

    @report(types=['frameCount', 'args'], dConfigParam=['want-jail-report', 'want-teleport-report'])
    def setPlayerBarrier(self, isOn):
        if self.playerBarrierNP:
            if isOn:
                self.playerBarrierNP.unstash()
            else:
                self.playerBarrierNP.stash()

    def addIslandToOcean(self, event):
        if self.parentWorld.worldGrid:
            self.parentWorld.worldGrid.addIslandGrid(self)
        else:
            self.notify.error('worldGrid is none for %s %s' % (self.parentWorld, self))

    def removeIslandFromOcean(self, event):
        if self.parentWorld:
            self.parentWorld.worldGrid.removeIslandGrid(self)

    @report(types=['frameCount', 'args'], dConfigParam=['want-jail-report'])
    def setLinks(self, links):
        DistributedGameArea.DistributedGameArea.setLinks(self, links)
        if self.lastZoneLevel == 0:
            self.loadConnectors()

    def setModelPath(self, modelPath):
        self.modelPath = modelPath

    def loadIslandLowLod(self):
        flatName = self.modelPath.split('_zero')
        if not self.islandLowLod:
            try:
                self.islandLowLod = loader.loadModelCopy(flatName[0] + '_low')
            except:
                self.islandLowLod = None # could not load pearl_island_low

            if self.islandLowLod and not self.islandLowLod.isEmpty():
                self.islandLowLodFog = self.islandLowLod.find('**/fog')
                if not self.islandLowLodFog.isEmpty():
                    self.islandLowLodFog.setDepthWrite(0)
                    todMgr = base.cr.timeOfDayManager
                    if todMgr:
                        self.islandLowLodFog.setColorScale(todMgr.fog.getColor() / 3.0 + Vec4(0, 0, 0, 1))

                self.islandLowLod.flattenStrong()

        if self.islandLowLod and not self.islandLowLod.isEmpty():
            self.islandLowLod.reparentTo(self)

    def unloadIslandLowLod(self):
        if self.islandLowLod:
            self.islandLowLod.removeNode()

        self.islandLowLod = None

    def loadIslandMapModel(self):
        if not self.islandMapModelPath:
            mapModelName = self.modelPath.split('_zero')
            self.islandMapModelPath = mapModelName[0] + '_worldmap'

    @report(types=['frameCount', 'args'], dConfigParam='want-map-report')
    def placeOnMap(self):
        self.loadIslandMapModel()
        if not self.mapName and self.islandMapModelPath:
            mapPage = localAvatar.guiMgr.mapPage
            self.mapName = mapPage.addIsland(self.name, self.uniqueId, self.islandMapModelPath, self.getPos(), self.getH())

    @report(types=['frameCount', 'args'], dConfigParam='want-map-report')
    def removeFromMap(self):
        if self.mapName:
            mapPage = localAvatar.guiMgr.mapPage
            mapPage.removeIsland(self.mapName)

        self.mapName = None

    def loadIslandShoreWave(self, parent):
        if hasattr(self, 'islandShoreWave'):
            self.islandShoreWave.reparentTo(parent)
            return

        lowend = ''
        if base.options.terrain_detail_level == 0:
            lowend = '_lowend'

        islandBaseName = self.modelPath.split('_zero')[0]
        waveModel = loader.loadModelCopy(islandBaseName + lowend + '_wave_none')
        if lowend != '' and not waveModel:
            lowend = ''
            waveModel = loader.loadModelCopy(islandBaseName + lowend + '_wave_none')

        if waveModel:
            self.islandShoreWave = Actor.Actor(waveModel)
            self.islandShoreWave.loadAnims({
                'idle': islandBaseName + lowend + '_wave_idle'})
            self.islandShoreWave.reparentTo(parent)
            self.islandShoreWave.loop('idle')
            meshes = self.islandShoreWave.findAllMatches('**/mesh_tide1')
            if not meshes.isEmpty():
                mesh = meshes[0]
                joint = self.islandShoreWave.findAllMatches('**/uvj_WakeWhiteTide1')[0]
                try:
                    mesh.setTexProjector(mesh.findTextureStage('default'), joint, parent)
                except:
                    self.notify.warning('Failed to set wave texture stage')

            meshes = self.islandShoreWave.findAllMatches('**/mesh_tide2')
            if not meshes.isEmpty():
                mesh = meshes[0]
                joint = self.islandShoreWave.findAllMatches('**/uvj_WakeWhiteTide2')[0]
                try:
                    mesh.setTexProjector(mesh.findTextureStage('default'), joint, parent)
                except:
                    self.notify.warning('Failed to set wave texture stage')

            self.islandShoreWave.setPlayRate(0.8, 'idle')
            OTPRender.renderReflection(False, self.islandShoreWave, 'p_island_shore', None)
            alpha_test_attrib = AlphaTestAttrib.make(RenderAttrib.MAlways, 0)
            self.islandShoreWave.setAttrib(alpha_test_attrib, 100)
            self.islandShoreWave.setTwoSided(1, 100)
            self.islandShoreWave.setDepthWrite(0, 100)

    def unloadIslandShoreWave(self):
        if hasattr(self, 'islandShoreWave'):
            self.islandShoreWave.delete()
            del self.islandShoreWave

    def foo(self):
        collNodes = self.geom.findAllMatches('**/+CollisionNode')
        for collNode in collNodes:
            curMask = collNode.node().getIntoCollideMask()
            if curMask.hasBitsInCommon(OTPGlobals.FloorBitmask):
                self.setupCannonballLandColl(collNode, PiratesGlobals.TargetBitmask | curMask, 0)

    def loadIslandParts(self):
        loaderOptions = LoaderOptions(LoaderOptions.LFSearch)
        islandBaseName = self.modelPath.split('_zero')[0]
        lowend = ''
        if base.options.terrain_detail_level == 0:
            lowend = '_lowend'

        terrainModel = loader.loadModelCopy(islandBaseName + '_terrain', loaderOptions)
        if terrainModel:
            self.geom = terrainModel
        else:
            self.geom = loader.loadModelCopy(islandBaseName)
            return
        collNode = self.geom.find('**/cannoncol*')
        if collNode != collNode.notFound():
            collNode.node().setIntoCollideMask(collNode.node().getIntoCollideMask() | PiratesGlobals.TargetBitmask)
            collNode.setTag('objType', str(PiratesGlobals.COLL_BLOCKER))

        terrainDetailModel = loader.loadModelCopy(islandBaseName + lowend + '_terrain_detail', loaderOptions)
        if lowend != '' and not terrainDetailModel:
            terrainDetailModel = loader.loadModelCopy(islandBaseName + '_terrain_detail', loaderOptions)

        if terrainDetailModel:
            terrainDetailModel.getChild(0).reparentTo(self.geom)

        pierModel = loader.loadModelCopy(islandBaseName + lowend + '_pier', loaderOptions)
        if lowend != '' and not pierModel:
            pierModel = loader.loadModelCopy(islandBaseName + '_pier', loaderOptions)

        if pierModel:
            pierModel.getChild(0).reparentTo(self.geom)

        vegeWallModel = loader.loadModelCopy(islandBaseName + lowend + '_nat_wall', loaderOptions)
        if lowend != '' and not vegeWallModel:
            vegeWallModel = loader.loadModelCopy(islandBaseName + '_nat_wall', loaderOptions)

        if vegeWallModel:
            vegeWallModel.getChild(0).reparentTo(self.geom)

        fortModel = loader.loadModelCopy(islandBaseName + lowend + '_fort', loaderOptions)
        if lowend != '' and not fortModel:
            fortModel = loader.loadModelCopy(islandBaseName + '_fort', loaderOptions)

        if fortModel:
            fortModel.getChild(0).reparentTo(self.geom)

        tunnelModel = loader.loadModelCopy(islandBaseName + lowend + '_tunnel', loaderOptions)
        if lowend != '' and not tunnelModel:
            tunnelModel = loader.loadModelCopy(islandBaseName + '_tunnel', loaderOptions)

        if tunnelModel:
            tunnelModel.getChild(0).reparentTo(self.geom)

        rocksModel = loader.loadModelCopy(islandBaseName + lowend + '_rocks', loaderOptions)
        if lowend != '' and not rocksModel:
            rocksModel = loader.loadModelCopy(islandBaseName + '_rocks', loaderOptions)

        if rocksModel:
            rocksModel.getChild(0).reparentTo(self.geom)

        logsModel = loader.loadModelCopy(islandBaseName + lowend + '_logs', loaderOptions)
        if lowend != '' and not logsModel:
            logsModel = loader.loadModelCopy(islandBaseName + '_logs', loaderOptions)

        if logsModel:
            logsModel.getChild(0).reparentTo(self.geom)

    def addToOceanSeapatch(self):
        if self.parentWorld and self.parentWorld.getWater():
            self.parentWorld.getWater().patch.addFlatWell(self.uniqueName('flatWell'), self, self.zoneCenter[0], self.zoneCenter[1], self.zoneRadii[0], self.zoneRadii[0] + 100)

    def removeFromOceanSeapatch(self):
        if self.parentWorld.getWater():
            if 0 and self.portCollisionSpheres:
                for (x, pcs) in enumerate(self.portCollisionSpheres):
                    self.parentWorld.getWater().patch.removeFlatWell(self.uniqueName('island-%d' % x))

            else:
                self.parentWorld.getWater().patch.removeFlatWell(self.uniqueName('flatWell'))

    def setupIslandGeom(self):
        self.allDetails.unstash()
        self.loadIslandShoreWave(self.geom)
        if base.config.GetBool('want-grass', 0) and Grass.HasGrass(self.modelPath):
            self.grass = Grass.Grass(self)
            self.grass.reparentTo(self.highDetail)

        self.ground = {}
        self.ground[0] = self.geom.find('**/island')
        collNodes = self.geom.findAllMatches('**/+CollisionNode')
        for collNode in collNodes:
            curMask = collNode.node().getIntoCollideMask()
            if curMask.hasBitsInCommon(OTPGlobals.FloorBitmask):
                self.setupCannonballLandColl(collNode, PiratesGlobals.TargetBitmask | curMask, 0)

        shipWall = self.geom.find('**/collision_ship*')
        if not shipWall.isEmpty():
            shipWall.setTag('objType', str(PiratesGlobals.COLL_SHIP))

        self.initializeIslandWaterParameters()

    def loadIslandStuff(self):
        self.largeObjects = self.geom.findAllMatches('**/*bldg*')
        for b in self.largeObjects:
            b.wrtReparentTo(self.largeObjectsHigh)
            wallGeom = b.find('**/wall*_n_window*')
            roofGeom = b.find('**/roof')
            for c in [
                wallGeom,
                roofGeom]:
                self.setupCannonballBldgColl(c, PiratesGlobals.TargetBitmask)

        details = [
            self.geom.find('**/barrels'),
            self.geom.find('**/crates'),
            self.geom.find('**/canopys'),
            self.geom.find('**/bushes')]
        for detail in details:
            if not detail.isEmpty():
                detail.wrtReparentTo(self.smallObjectsHigh)
                detail.flattenLight()

        self.smallObjects = details
        del details
        details = [
            self.geom.find('**/palmtrees'),
            self.geom.find('**/pier')]
        for detail in details:
            if not detail.isEmpty():
                detail.wrtReparentTo(self.medObjectsHigh)
                detail.flattenLight()

        self.mediumObjects = details

    def setName(self, name):
        self.name = name
        if not self.nametag:
            self.createNametag(self.name)
        else:
            self.nametag.setName(name)
        self.nametag.setDisplayName('        ')
        if self.nameText:
            self.nameText['text'] = name
            siegeTeam = self.getSiegeTeam()
            if siegeTeam and self.SiegeIcon:
                color = VBase4(PVPGlobals.getSiegeColor(siegeTeam))
                color.setW(0.7)
                icon = self.SiegeIcon[siegeTeam - 1].copyTo(NodePath('siegeIcons'))
                icon.reparentTo(self.nameText)
                self.SiegeIcons.append(icon)
                icon.setZ(1.5)
                icon.setScale(0.75)
            else:
                color = Vec4(0.6, 0.6, 1, 0.4)
            self.nameText['fg'] = color

    def setDisplayName(self, str):
        self.nametag.setDisplayName(str)

    def getName(self):
        return self.name

    def getNameVisible(self):
        return self.__nameVisible

    def setNameVisible(self, bool):
        self.__nameVisible = bool
        if bool:
            self.showName()

        if not bool:
            self.hideName()

    def hideName(self):
        self.nametag.getNametag3d().setContents(Nametag.CSpeech | Nametag.CThought)

    def showName(self):
        if self.__nameVisible:
            self.nametag.getNametag3d().setContents(Nametag.CName | Nametag.CSpeech | Nametag.CThought)

    def hideNametag2d(self):
        self.nametag2dContents = 0
        self.nametag.getNametag2d().setContents(self.nametag2dContents & self.nametag2dDist)

    def showNametag2d(self):
        self.nametag2dContents = self.nametag2dNormalContents
        self.nametag2dContents = Nametag.CSpeech
        self.nametag.getNametag2d().setContents(self.nametag2dContents & self.nametag2dDist)

    def hideNametag3d(self):
        self.nametag.getNametag3d().setContents(0)

    def showNametag3d(self):
        if self.__nameVisible:
            self.nametag.getNametag3d().setContents(Nametag.CName | Nametag.CSpeech | Nametag.CThought)
        else:
            self.nametag.getNametag3d().setContents(0)

    def setPickable(self, flag):
        self.nametag.setActive(flag)

    def clickedNametag(self):
        if self.nametag.isActive():
            messenger.send('clickedNametag', [self])

    def initializeNametag3d(self):
        self.deleteNametag3d()
        self.nametag.setFont(PiratesGlobals.getPirateFont())
        nametagNode = self.nametag.getNametag3d().upcastToPandaNode()
        self.nametag3d.attachNewNode(nametagNode)
        self.nametag3d.setFogOff()
        self.nametag3d.setLightOff()
        self.nametag3d.setColorScaleOff(100)
        self.nametag3d.setDepthWrite(0)
        self.iconNodePath = self.nametag.getNameIcon()
        if self.iconNodePath.isEmpty():
            self.notify.warning('empty iconNodePath in initializeNametag3d')
            return 0

        if not self.nameText:
            self.nameText = OnscreenText(fg = Vec4(1, 1, 1, 1), bg = Vec4(0, 0, 0, 0), scale = 1.1, align = TextNode.ACenter, mayChange = 1, font = PiratesGlobals.getPirateBoldOutlineFont())
            self.nameText.setDepthWrite(0)
            self.nameText.reparentTo(self.iconNodePath)
            self.nameText.setColorScaleOff(100)
            self.nameText.setLightOff()
            self.nameText.setFogOff()

    def deleteNametag3d(self):
        children = self.nametag3d.getChildren()
        for i in range(children.getNumPaths()):
            children[i].removeNode()

    def addActive(self):
        if base.wantNametags:
            self.nametag.manage(base.marginManager)
            self.accept(self.nametag.getUniqueId(), self.clickedNametag)

    def removeActive(self):
        if base.wantNametags and self.nametag:
            self.nametag.unmanage(base.marginManager)
            self.ignore(self.nametag.getUniqueId())

    def createNametag(self, name):
        self.__nameVisible = 1
        self.nametag = NametagGroup()
        self.nametag.setAvatar(self)
        self.nametag.setFont(PiratesGlobals.getPirateFont())
        self.nametag2dContents = Nametag.CName
        self.nametag2dDist = Nametag.CName
        self.nametag2dNormalContents = Nametag.CName
        self.nametag3d = self.attachNewNode('nametag3d')
        self.nametag3d.setTag('cam', 'nametag')
        self.nametag.setName(name)
        self.nametag.setNameWordwrap(PiratesGlobals.NAMETAG_WORDWRAP)
        OTPRender.renderReflection(False, self.nametag3d, 'p_island_nametag', None)
        self.nametag3d.setPos(0, 0, WorldGlobals.getNametagHeight(self.name))
        self.setNametagScale(WorldGlobals.getNametagScale(self.name))
        self.nametag3d.setFogOff()
        self.setPickable(0)
        self.nametag.setColorCode(1)

    def getNametagScale(self):
        return self.nametagScale

    def setNametagScale(self, scale):
        self.nametagScale = scale
        self.nametag3d.setScale(scale)

    def setPlayerType(self, playerType):
        self.playerType = playerType
        self.nametag.setColorCode(self.playerType)

    def setIslandWaterParameters(self, use_alpha_map):
        if self.islandWaterParameters:
            if self.parentWorld:
                self.islandWaterParameters.setIslandWaterParameters(self.parentWorld.getWater(), use_alpha_map)

    def setX(self, *args, **kwargs):
        DistributedGameArea.DistributedGameArea.setX(self, *args, **kwargs)
        mapPage = base.localAvatar.guiMgr.mapPage
        mapPage.updateIsland(self.mapName, worldPos = self.getPos())

    def setY(self, *args, **kwargs):
        DistributedGameArea.DistributedGameArea.setY(self, *args, **kwargs)
        mapPage = base.localAvatar.guiMgr.mapPage
        mapPage.updateIsland(self.mapName, worldPos = self.getPos())

    def setH(self, *args, **kwargs):
        DistributedGameArea.DistributedGameArea.setH(self, *args, **kwargs)
        mapPage = base.localAvatar.guiMgr.mapPage
        mapPage.updateIsland(self.mapName, rotation = self.getH())

    def getTeam(self):
        return PiratesGlobals.ISLAND_TEAM

    def updateAvReturnLocation(self, av):
        av.d_requestReturnLocation(self.doId)

    def updateAvIsland(self, av):
        av.d_requestCurrentIsland(self.doId)

    def startFloatables(self):
        world = base.cr.getActiveWorld()
        if world:
            water = world.getWater()
            if water:
                for (uid, obj) in self.floatables.items():
                    water.addFloatable(uid, obj, mass = 5)

    def stopFloatables(self):
        world = base.cr.getActiveWorld()
        if world:
            water = world.getWater()
            if water:
                for uid in self.floatables:
                    water.removeFloatable(uid)

    @report(types=['frameCount', 'args'], dConfigParam='want-connector-report')
    def setOceanVisEnabled(self, enabled):
        self.oceanVisEnabled = enabled
        if self.lastZoneLevel == 0:
            if not self.oceanVisEnabled:
                self.parentWorld.worldGrid.stopProcessVisibility()
            else:
                self.parentWorld.worldGrid.startProcessVisibility(localAvatar)

    def setFlatShips(self, value):
        self.flatShipsOnIsland = value
        if self.lastZoneLevel == 0:
            if self.flatShipsOnIsland:
                messenger.send('far-ships')
                base.showShipFlats = True
            else:
                messenger.send('normal-ships')
                base.showShipFlats = False

    def listenForLocationSphere(self):
        self.locationSphereName = self.cr.activeWorld.uniqueName('locSphere')
        msgName = PiratesGlobals.LOCATION_SPHERE
        self.accept('enter' + self.locationSphereName, self.cr.getActiveWorld().enteredSphere, extraArgs = [[msgName]])
        self.accept('exit' + self.locationSphereName, self.cr.getActiveWorld().exitedSphere, extraArgs = [[msgName]])

    def stopListenForLocationSphere(self):
        if self.locationSphereName:
            self.ignore('enter' + self.locationSphereName)
            self.ignore('exit' + self.locationSphereName)

    def buildCacheData(self):
        _benchT0 = IslandBench.now() if IslandBench.enabled() else None
        coreCache = self.getCoreCache()
        if self.playerBarrierNP:
            self.playerBarrierNP.detachNode()

        if self.geom:
            self.geom.detachNode()

        gridGeomCache = self.getGridCache()
        largeGeomCache = self.getLargeObjectsCache()
        animCache = self.getAnimCache()
        self.loadZoneObjects(-1)
        self.findAllMatches('**/=Holiday;+s').unstash()
        avatarParent = localAvatar.getParent()
        localAvatar.detachNode()
        largeObjectsLOD = self.largeObjectsHigh.getParent()
        largeGeomCache.setData(largeObjectsLOD.node(), 0)
        self._storeCacheRecord(largeGeomCache)
        # Capture the large-objects snapshot now, before High/Low are
        # detached below (retaining later would copy an empty LOD node).
        _memLargeCopy = largeObjectsLOD.node().copySubgraph() if self._memoryCacheEnabled() else None
        objectsHighParent = self.largeObjectsHigh.getParent()
        self.largeObjectsHigh.detachNode()
        objectsLowParent = self.largeObjectsLow.getParent()
        self.largeObjectsLow.detachNode()
        gridGeomCache.setData(self.staticGridRoot.node(), 0)
        self._storeCacheRecord(gridGeomCache)
        animCache.setData(self.animNode.node(), 0)
        self._storeCacheRecord(animCache)
        allDetailsParent = self.allDetails.getParent()
        self.allDetails.detachNode()
        for sphere in self.zoneSphere:
            sphere.detachNode()

        nametagParent = self.nametag3d.getParent()
        self.nametag3d.detachNode()
        animNodeParent = self.animNode.getParent()
        self.animNode.detachNode()
        staticGridParent = self.staticGridRoot.getParent()
        self.staticGridRoot.detachNode()
        if localAvatar.questStep and localAvatar.questStep.getStepDoId() == self.doId:
            localAvatar.questIndicator.indicatorNode.detachNode()

        shipDeployer = self.find('ShipDeployer')
        if not shipDeployer.isEmpty():
            shipDeployer.detachNode()

        # Dynamic lights are Python objects (flicker intervals, turnOn/Off);
        # keep them out of the BAM snapshot and recreate them on restore.
        detachedLights = []
        for lightNP in self.findAllMatches('**/+PolylightNode'):
            detachedLights.append((lightNP, lightNP.getParent()))
            lightNP.detachNode()

        coreCache.setData(self.node(), 0)
        self._storeCacheRecord(coreCache)
        for lightNP, lightParent in detachedLights:
            if lightParent and not lightParent.isEmpty():
                lightNP.reparentTo(lightParent)
            else:
                lightNP.reparentTo(self)

        if self._memoryCacheEnabled():
            self._retainMemorySnapshot({
                'core': self.node(),
                'grid': self.staticGridRoot.node(),
                'large': _memLargeCopy if _memLargeCopy is not None else largeObjectsLOD.node(),
                'anims': self.animNode.node(),
                })
        if not shipDeployer.isEmpty():
            shipDeployer.reparentTo(self)

        if localAvatar.questStep and localAvatar.questStep.getStepDoId() == self.doId:
            localAvatar.questIndicator.indicatorNode.reparentTo(self)

        self.animNode.reparentTo(animNodeParent)
        self.staticGridRoot.reparentTo(staticGridParent)
        self.allDetails.reparentTo(allDetailsParent)
        self.largeObjectsHigh.reparentTo(objectsHighParent)
        self.largeObjectsLow.reparentTo(objectsLowParent)
        self.nametag3d.reparentTo(nametagParent)
        if self.geom:
            self.geom.reparentTo(self)

        for sphere in self.zoneSphere:
            sphere.reparentTo(self)

        localAvatar.reparentTo(avatarParent)
        if self.playerBarrierNP:
            self.playerBarrierNP.reparentTo(self)
        if _benchT0 is not None:
            IslandBench.record('buildCacheData', island=self.name, uid=str(self.uniqueId),
                                 seconds=round(IslandBench.now() - _benchT0, 4))

    def buildIslandTerrain(self):
        islandGeomCache = self.getIslandCache()
        self.loadIslandParts()
        if self.geom:
            flat = self.geom.find('**/island_flat_lod')
            if not flat.isEmpty():
                flat.removeNode()

            islandGeomCache.setData(self.geom.node(), 0)
            self._storeCacheRecord(islandGeomCache)
            if self._memoryCacheEnabled():
                self._retainMemorySnapshot({'island': self.geom.node()})
        else:
            self.geom = NodePath('bad island')
            self.notify.warning('Island %s,%s terrain failed to load!' % (self.doId, self.name))

    def retrieveIslandTerrain(self):
        _benchT0 = IslandBench.now() if IslandBench.enabled() else None
        islandGeomCache = self.getIslandCache()
        restored = False
        if self._memoryCacheEnabled():
            snapshot = self._getMemoryCache().get(self._memorySnapshotKey())
            if snapshot and IslandCache.TERRAIN_COMPONENT in snapshot:
                try:
                    self.geom = NodePath(snapshot[IslandCache.TERRAIN_COMPONENT].copySubgraph())
                    restored = True
                    self._benchTerrainPath = 'memory-cache'
                except Exception as err:
                    self.notify.warning('Island terrain memory-cache restore failed (%s); rebuilding' % err)

        if not restored and self._islandCacheEnabled() and islandGeomCache.hasData():
            try:
                data = islandGeomCache.getData()
                if data is not None:
                    master = data.copySubgraph()
                    if self._memoryCacheEnabled():
                        self._getMemoryCache().put(self._memorySnapshotKey(),
                                                    {'island': master})
                    self.geom = NodePath(master.copySubgraph())
                    restored = True
                    self._benchTerrainPath = 'disk-cache'
            except Exception as err:
                self.notify.warning('Island terrain cache restore failed (%s); rebuilding' % err)

        if not restored:
            self._benchTerrainPath = 'build'
            self.buildIslandTerrain()
        self.geom.reparentTo(self)
        if _benchT0 is not None:
            IslandBench.record('retrieveIslandTerrain', island=self.name, uid=str(self.uniqueId),
                                 path=getattr(self, '_benchTerrainPath', 'unknown'),
                                 seconds=round(IslandBench.now() - _benchT0, 4))

    @report(types=['frameCount', 'args'], dConfigParam=['want-island-report'])
    def retrieveCacheData(self):
        restored = False
        if self._memoryCacheEnabled():
            snapshot = self._getMemoryCache().get(self._memorySnapshotKey())
            if snapshot and all(c in snapshot for c in IslandCache.COMPONENTS):
                try:
                    prepared = {
                        c: snapshot[c].copySubgraph() for c in IslandCache.COMPONENTS
                        }
                    self._applyPreparedSnapshot(prepared)
                    self._benchCachePath = 'memory-cache'
                    restored = True
                    IslandBench.record('memoryCacheHit', island=self.name, uid=str(self.uniqueId))
                except Exception as err:
                    self.notify.warning('Island memory-cache restore failed at %s (%s); trying disk cache' % (getattr(self, '_benchRestoreStage', '?'), err))
                    self._benchCachePath = 'build-corrupt-memory-cache'
                    try:
                        self.cleanupIslandData()
                    except Exception:
                        pass

        if not restored and not self._islandCacheEnabled():
            self._benchCachePath = 'build-no-cache'
        elif not restored:
            records = self._validCacheSnapshot()
            if records is None:
                if getattr(self, '_benchCachePath', None) != 'build-corrupt-memory-cache':
                    self._benchCachePath = 'build-stale-or-missing-cache'
            else:
                try:
                    prepared = self._prepareFromRecords(records)
                    self._retainPreparedToMemory(prepared)
                    self._applyPreparedSnapshot(prepared)
                    self._benchCachePath = 'disk-cache'
                    restored = True
                except Exception as err:
                    self.notify.warning('Island cache restore failed at %s (%s); rebuilding' % (getattr(self, '_benchRestoreStage', '?'), err))
                    self._benchCachePath = 'build-corrupt-cache'
                    try:
                        self.cleanupIslandData()
                    except Exception:
                        pass

        if not restored:
            self.buildCacheData()
        holidayObjects = self.findAllMatches('**/=Holiday;+s')
        if holidayObjects.getNumPaths():
            self.accept('HolidayStarted', self.unstashHolidayObjects)
            self.accept('HolidayEnded', self.stashHolidayObjects)

        holidayObjects.stash()

    def _validCacheSnapshot(self):
        # All components must be present and fresh (Panda's hasData()
        # also checks registered dependent-file timestamps). A partial
        # snapshot is never mixed with freshly built components.
        records = {
            'core': self.getCoreCache(),
            'grid': self.getGridCache(),
            'large': self.getLargeObjectsCache(),
            'anims': self.getAnimCache(),
            }
        for record in records.values():
            if not record.hasData():
                return None
        return records

    def _prepareFromRecords(self, records):
        prepared = {}
        for component, record in records.items():
            data = record.getData()
            if data is None:
                raise ValueError('missing cache data for %s' % component)
            prepared[component] = data.copySubgraph()
        return prepared

    def _restoreCacheSnapshot(self, records):
        # Prepare every component before mutating the live graph, so a
        # corrupt entry cannot leave a half-restored island behind.
        self._applyPreparedSnapshot(self._prepareFromRecords(records))

    def _retainPreparedToMemory(self, prepared):
        if not self._memoryCacheEnabled():
            return
        snapshot = {
            component: node.copySubgraph()
            for component, node in prepared.items()
            }
        evicted = self._getMemoryCache().put(self._memorySnapshotKey(), snapshot)
        IslandBench.record('memoryCachePut', island=self.name, uid=str(self.uniqueId),
                             entries=len(self._getMemoryCache()))
        for evictedKey in evicted:
            self._onMemoryCacheEvict(evictedKey)

    def _applyPreparedSnapshot(self, prepared):
        self._benchRestoreStage = 'core'
        newData = prepared['core']
        self.collisions.removeNode()
        self.node().stealChildren(newData)
        self.node().copyTags(newData)
        self.collisions = self.find('collisions')
        self._benchRestoreStage = 'grid'
        newData = prepared['grid']
        self.staticGridRoot.node().stealChildren(newData)
        self.staticGridRoot.node().copyTags(newData)
        self.staticGridRoot.setClipPlane(base.farCull)
        self._benchRestoreStage = 'large'
        newData = prepared['large']
        largeObjects = NodePath(newData)
        largeObjects.reparentTo(self.allDetails)
        self.largeObjectsHigh.node().stealChildren(newData.getChild(0))
        self.largeObjectsHigh.node().copyTags(newData)
        self.largeObjectsLow.node().stealChildren(newData.getChild(1))
        self.largeObjectsLow.node().copyTags(newData)
        for np in self.largeObjectsHigh.findAllMatches('**/+LODNode'):
            np.setClipPlane(base.farCull)

        self._benchRestoreStage = 'anims'
        newData = prepared['anims']
        self.animNode.node().stealChildren(newData)
        self.animNode.node().copyTags(newData)
        self._registerRestoredMetadata()

    def _registerRestoredMetadata(self):
        # The dynamic build pass registers Python-side state that BAM
        # cannot store: uid->node mappings, location-sphere info, event
        # sphere listeners, SFX playback and dynamic lights. Recreate
        # those registrations from world data / restored tags without
        # loading any models. (Dynamic-light nodes were excluded from
        # the snapshot at store time and are recreated here for real.)
        tagged = self.findAllMatches('**/=uid')
        for np in tagged:
            uid = np.getTag('uid')
            if uid:
                base.cr.uidMgr.uid2obj[uid] = np
        IslandBench.record('restoreMetadataUidTags', island=self.name, uid=str(self.uniqueId),
                             count=tagged.getNumPaths())
        worldCreator = self.cr.distributedDistrict.worldCreator
        objectInfo = worldCreator.getObjectDataByUid(self.uniqueId)
        if not objectInfo:
            return
        objectDicts = []
        if objectInfo.get('Objects'):
            objectDicts.append(objectInfo['Objects'])
        for currFile in objectInfo.get('AdditionalData', []) or []:
            fileData = worldCreator.fileDicts.get(currFile + '.py')
            if fileData:
                altParentUid = list(fileData['Objects'].keys())[0]
                addObjDict = fileData['Objects'][altParentUid].get('Objects')
                if addObjDict:
                    objectDicts.append(addObjDict)
        for objects in objectDicts:
            self._registerMetadataObjects(objects)

    def _registerMetadataObjects(self, objects):
        worldCreator = self.cr.distributedDistrict.worldCreator
        for uid, data in objects.items():
            if not isinstance(data, dict):
                continue
            objType = data.get('Type')
            try:
                if objType == 'Location Sphere':
                    self.addLocationSphere(uid, data['Pos'], data['Scale'][0], data.get('Area Name', ''))
                elif objType == 'Event Sphere':
                    worldCreator.addEventSphere(data, self)
                elif objType == 'SFX Node':
                    self.loadSFXNode(data, self, uid)
                elif objType == 'Light - Dynamic':
                    light = worldCreator.createDynamicLight(data, self)
                    if light:
                        base.cr.uidMgr.uid2obj[uid] = light
                        self.addLight(light)
                        OTPRender.renderReflection(False, light, 'p_light', None)
            except Exception as err:
                self.notify.warning('Cache restore metadata %s (%s) failed: %s' % (uid, objType, err))

    def checkCacheValidity(self):
        if base.launcher.isDownloadComplete():
            coreCache = self.getCoreCache()
            if not coreCache.hasData():
                self.buildCacheData()
                self.buildIslandTerrain()
                self.cleanupIslandData()
                self.cleanupTerrain()

    def cleanupIslandData(self):
        self.clearAnims()
        self.unloadZoneObjects()
        self.staticGridRoot.get_children().detach()
        self.largeObjectsHigh.get_children().detach()
        self.largeObjectsLow.get_children().detach()
        self.animNode.get_children().detach()

    def cleanupTerrain(self):
        self.geom.removeNode()
        self.geom = None

    _memoryCache = None

    def _getMemoryCache(self):
        if DistributedIsland._memoryCache is None:
            capacity = base.config.GetInt('island-memory-cache-size', 2)
            DistributedIsland._memoryCache = IslandCache.IslandMemoryCache(capacity)
        return DistributedIsland._memoryCache

    def _memoryCacheEnabled(self):
        return self._getMemoryCache().capacity > 0

    def _memorySnapshotKey(self):
        return (str(self.uniqueId), self._cacheSettingsSuffix())

    def _retainMemorySnapshot(self, sourceNodes):
        cache = self._getMemoryCache()
        if cache.capacity <= 0:
            return
        snapshot = {
            component: node.copySubgraph()
            for component, node in sourceNodes.items()
            }
        if 'core' in snapshot:
            # Match the disk snapshot: dynamic lights are recreated on
            # restore, never shared from a retained master.
            coreNP = NodePath(snapshot['core'])
            for lightNP in coreNP.findAllMatches('**/+PolylightNode'):
                lightNP.removeNode()
        evicted = cache.put(self._memorySnapshotKey(), snapshot)
        IslandBench.record('memoryCachePut', island=self.name, uid=str(self.uniqueId), entries=len(cache))
        for evictedKey in evicted:
            self._onMemoryCacheEvict(evictedKey)

    def _onMemoryCacheEvict(self, evictedKey):
        IslandBench.record_with_memory('memoryCacheEvict', evictedUid=str(evictedKey[0]),
                                       entries=len(self._getMemoryCache()))
        # Coordinate pool cleanup with eviction: references held by the
        # live scene and by surviving snapshots keep their assets alive;
        # only the evicted snapshot's unique assets become collectable.
        if base.config.GetBool('want-model-texture-cleanup', 1):
            ModelPool.garbageCollect()
            TexturePool.garbageCollect()

    def _islandCacheEnabled(self):
        return base.config.GetBool('want-disk-cache', 0)

    def _cacheSettingsSuffix(self):
        # Every input that changes the baked graph must change the key:
        # cache format, server/resource version, grid detail (LOD column
        # removal is baked in) and terrain detail (low-end part set).
        terrainDetail = 0
        try:
            terrainDetail = int(base.options.terrain_detail_level)
        except Exception:
            pass
        serverVersion = 'noversion'
        try:
            serverVersion = base.launcher.ServerVersion
        except Exception:
            pass
        return IslandCache.settings_suffix(serverVersion, base.gridDetail, terrainDetail)

    def _cacheRecord(self, component):
        key = IslandCache.record_key(self.name, self.uniqueId, component, self._cacheSettingsSuffix())
        return base.bamCache.lookup(Filename(key), '')

    def _storeCacheRecord(self, record):
        # No writes at all when caching is disabled (the old code stored
        # unconditionally and threw the result away behind the read gate).
        if not self._islandCacheEnabled():
            return
        self._registerCacheDependencies(record)
        base.bamCache.store(record)

    def _registerCacheDependencies(self, record):
        # Register every asset/world-data file the cached graph was built
        # from, as absolute paths: Panda only invalidates a record when a
        # dependent's timestamp is newer, and unresolved (relative or
        # missing) dependents silently never invalidate.
        dependencies = set()
        worldCreator = self.cr.distributedDistrict.worldCreator
        try:
            dependencies.update(worldCreator.getFilelistByUid(self.uniqueId))
        except Exception:
            pass
        for fileName, fileData in getattr(worldCreator, 'fileDicts', {}).items():
            try:
                if self.uniqueId in fileData.get('ObjectIds', {}):
                    dependencies.add(fileName)
            except Exception:
                pass
        dependencies.update(IslandCache.terrain_dependencies(getattr(self, 'modelPath', None)))
        registered = IslandCache.register_dependencies(record, dependencies)
        IslandBench.record('cacheDependencies', island=self.name, uid=str(self.uniqueId), count=registered)

    def getCoreCache(self):
        return self._cacheRecord('core')

    def getGridCache(self):
        return self._cacheRecord('grid')

    def getAnimCache(self):
        return self._cacheRecord('anims')

    def getLargeObjectsCache(self):
        return self._cacheRecord('large')

    def getIslandCache(self):
        return self._cacheRecord('island')

    def getSiegeTeam(self):
        return base.cr.distributedDistrict.worldCreator.getPvpIslandTeam(self.uniqueId)

    def setUndockable(self, undockable):
        self.undockable = undockable

    def shipVisibilityChanged(self, value):
        if value == 0:
            self.parentWorld.worldGrid.stopProcessVisibility()
        elif value == 1:
            self.parentWorld.worldGrid.startProcessVisibility(localAvatar)
            base.showShipFlats = True
            messenger.send('far-ships')
        elif value == 2:
            self.parentWorld.worldGrid.startProcessVisibility(localAvatar)
            base.showShipFlats = False
            messenger.send('normal-ships')

    def handleTunnelsOnRadar(self, show = True):
        self.hasTunnelsOnRadar = show
        portalNPs = self.findAllMatches('**/portal_exterior*')
        for i in range(0, portalNPs.getNumPaths()):
            pe = portalNPs[i]
            if show:
                localAvatar.guiMgr.radarGui.addRadarObjectAtLoc(pe.getPos(render), objType = RadarGui.RADAR_OBJ_TYPE_EXIT, targetObjId = 'exit-' + str(i))
            else:
                localAvatar.guiMgr.radarGui.removeRadarObject('exit-' + str(i))

    if __dev__:

        @report(types=['frameCount', 'args'], dConfigParam=['want-connector-report', 'want-jail-report', 'want-island-report'])
        def setZoneLevel(self, *args, **kw):
            ZoneLOD.ZoneLOD.setZoneLevel(self, *args, **kw)

    def getIslandTransform(self):
        return (self.getX(), self.getY(), self.getZ(), self.getH())

    def setIslandTransform(self, x, y, z, h):
        self.setXYZH(x, y, z, h)

    def buildGridTable(self):
        nodes = self.staticGridRoot.findAllMatches('Grid*')
        for i in range(nodes.getNumPaths()):
            node = nodes[i]
            gridNum = int(re.search('Grid-([0-9]+)Node', node.getName()).groups()[0])
            self.gridNodes[gridNum] = node
            node.hide()

    def handleAvatarZoneChangeNew(self, av, zoneId):
        if av.isLocal():
            if not self.gridNodes:
                self.buildGridTable()

            zonesNew = None
            zonesOld = None
            if self.visTable:
                zonesNew = self.visTable.get(zoneId)

            if not zonesNew:
                zonesNew = set(self.getConcentricZones(zoneId, 3) + self.getConcentricZones(zoneId, 2) + self.getConcentricZones(zoneId, 1))

            zonesNew.add(zoneId)
            if self.visTable:
                zonesOld = self.visTable.get(av.zoneId)

            if not zonesOld:
                zonesOld = set(self.getConcentricZones(av.zoneId, 3) + self.getConcentricZones(av.zoneId, 2) + self.getConcentricZones(av.zoneId, 1))

            zonesOld.add(av.zoneId)
            for zone in zonesOld:
                gridZone = self.gridNodes.get(zone)
                if gridZone:
                    gridZone.hide()

            for zone in zonesNew:
                gridZone = self.gridNodes.get(zone)
                if gridZone:
                    gridZone.show()
                    gridZone.setColor(0, 1, 0, 1)

        DistributedCartesianGrid.DistributedCartesianGrid.handleAvatarZoneChange(self, av, zoneId)

    def startCustomEffects(self, interior = False):
        DistributedGameArea.DistributedGameArea.startCustomEffects(self, interior = False)
        if self.grass:
            self.grass.start()

        if self.uniqueId == '1142018473.22dxschafe':
            if not self.volcanoEffect:
                self.volcanoEffect = VolcanoEffect()

        if self.uniqueId == '1156207188.95dzlu':
            if not self.feastFireEffect and self.getFeastFireEnabled():
                self.startFeastEffects()

        self.updateCustomEffects(self.lastZoneLevel)
        base.cr.timeOfDayManager.setEnvironment(TODGlobals.ENV_DEFAULT)
        self.resumeSFX()

    def updateCustomEffects(self, level):
        if self.uniqueId == '1142018473.22dxschafe':
            if not self.volcanoEffect:
                self.volcanoEffect = VolcanoEffect()

            if level == 0:
                self.startPadresBasicEffects()
                self.startPadresAdvancedEffects()
            elif level == 1:
                self.startPadresBasicEffects()
                self.startPadresAdvancedEffects()
                self.adjustPadresEffectsParentAndPos(self.geom, Vec3(-40, 75, 600))
            elif level == 2:
                self.startPadresBasicEffects()
                self.stopPadresAdvancedEffects()
                self.adjustPadresEffectsParentAndPos(self.geom, Vec3(-40, 75, 600))
            elif level == 3:
                self.startPadresBasicEffects()
                self.stopPadresAdvancedEffects()
                self.adjustPadresEffectsParentAndPos(self.islandLowLod, Vec3(-40, 75, 600))

        if self.uniqueId == '1156207188.95dzlu':
            if not self.feastFireEffect and self.getFeastFireEnabled():
                self.startFeastEffects()

            if level == 0:
                if self.feastFireEffect:
                    self.feastFireEffect.reparentTo(self.geom)
                    self.feastFireEffect.setPos(-65, -238.5, 2.5)
                    self.feastFireEffect.startMainEffects()
                    self.feastFireEffect.stopFarEffects()

            if level == 1 or level == 2:
                if self.feastFireEffect:
                    self.feastFireEffect.reparentTo(self.geom)
                    self.feastFireEffect.setPos(-65, -238.5, 20)
                    self.feastFireEffect.stopMainEffects()
                    self.feastFireEffect.startFarEffects()

            if level == 3:
                if self.feastFireEffect:
                    self.feastFireEffect.stopMainEffects()
                    self.feastFireEffect.startFarEffects()
                    if self.islandLowLod:
                        self.feastFireEffect.reparentTo(self.islandLowLod)
                        self.feastFireEffect.setPos(-65, -238.5, 20)

    def stopCustomEffects(self):
        DistributedGameArea.DistributedGameArea.stopCustomEffects(self)
        if self.grass:
            self.grass.stop()

        if self.volcanoEffect:
            self.stopPadresBasicEffects()
            self.stopPadresAdvancedEffects()

        if self.feastFireEffect:
            self.feastFireEffect.stopMainEffects()
            self.feastFireEffect.stopFarEffects()

        self.pauseSFX()

    def startPadresBasicEffects(self):
        if self.volcanoEffect:
            self.volcanoEffect.enableSmoke()
            self.volcanoEffect.accelerateSmoke(time = 90)

    def stopPadresBasicEffects(self):
        if self.volcanoEffect:
            self.volcanoEffect.disableSmoke()

    def startPadresAdvancedEffects(self):
        if self.volcanoEffect:
            self.volcanoEffect.enableFogSmoke()
            if not self.volcanoEffect.isPlaying():
                self.volcanoEffect.start()

        self.startLavaFlow()

    def stopPadresAdvancedEffects(self):
        if self.volcanoEffect:
            self.volcanoEffect.stop()
            self.volcanoEffect.disableFogSmoke()
            self.volcanoEffect.disableRest()

        self.stopLavaFlow()

    def adjustPadresEffectsParentAndPos(self, parent, pos):
        if self.volcanoEffect:
            self.volcanoEffect.reparentTo(parent)
            self.volcanoEffect.setPos(pos)

    def startLavaFlow(self):
        self.stopLavaFlow()
        lavaGeom = self.geom.find('**/lava')
        if not lavaGeom.isEmpty():
            lavaGeom.setLightOff()
            if base.main_rtt:
                lavaGeom.setFogOff()
                lavaGeom.showThrough(OTPRender.GlowCameraBitmask)

            tex = None
            if not lavaGeom.findTextureStage('VertexColor'):
                ts = TextureStage('VertexColor')
                ts.setSort(30)
                tex = lavaGeom.findTexture('*')
                if tex:
                    lavaGeom.setTexture(ts, tex)

            tsSet = lavaGeom.findAllTextureStages()
            tsSet = [tsSet[x] for x in range(tsSet.getNumTextureStages())]
            tsSet.sort(key = lambda x: x.getSort())
            if not tsSet:
                return

            TS = TextureStage
            tsSet[0].setCombineRgb(TS.CMReplace, TS.CSTexture, TS.COSrcColor)
            tsSet[1].setCombineRgb(TS.CMAdd, TS.CSTexture, TS.COSrcColor, TS.CSPrevious, TS.COSrcColor)
            tsSet[2].setCombineRgb(TS.CMInterpolate, TS.CSTexture, TS.COSrcColor, TS.CSPrevious, TS.COSrcColor, TS.CSPrimaryColor, TS.COSrcAlpha)
            lavaSpeed = {
                0: 0.04,
                1: 0.02,
                2: 0.01}
            if tex:
                tsSet[3].setCombineRgb(TS.CMModulate, TS.CSPrevious, TS.COSrcColor, TS.CSPrimaryColor, TS.COSrcColor)
                tsSet[3].setCombineAlpha(TS.CMReplace, TS.CSConstant, TS.COSrcAlpha)
                tsSet[3].setColor(Vec4(1))
                lavaSpeed[3] = 0.0

            def flowLava(task):
                dt = globalClock.getDt()
                for key in list(lavaSpeed.keys()):
                    offset = lavaGeom.getTexOffset(tsSet[key])[0]
                    offset -= lavaSpeed[key] * dt
                    offset %= 1.0
                    lavaGeom.setTexOffset(tsSet[key], offset, 0)

                return Task.cont

            taskMgr.add(flowLava, self.uniqueName('flowLava'))

    def stopLavaFlow(self):
        if self.geom and not self.geom.isEmpty():
            lavaGeom = self.geom.find('**/lava_red*')
            if lavaGeom and not lavaGeom.isEmpty():
                lavaGeom.clearLight()
                lavaGeom.clearFog()

        taskMgr.remove(self.uniqueName('flowLava'))

    def setFeastFireEnabled(self, value):
        if self.feastFireEnabled == value:
            return

        self.feastFireEnabled = value
        if self.feastFireEnabled:
            self.startFeastEffects()
            self.updateCustomEffects(self.lastZoneLevel)
        else:
            self.stopFeastEffects()

    def getFeastFireEnabled(self):
        return self.feastFireEnabled

    def startFeastEffects(self):
        if not self.feastFireEffect and self.getFeastFireEnabled():
            self.feastFireEffect = FeastFire()
            self.feastFireEffect.setCustomSettings()

    def stopFeastEffects(self):
        if self.feastFireEffect:
            self.feastFireEffect.stopLoop()
            self.feastFireEffect = None
