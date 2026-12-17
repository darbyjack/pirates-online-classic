import faulthandler
import gc
import hashlib
import os
import random
import re
import time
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
        self._stopIslandLoadProbe()
        self._stopIslandReveal()
        self._stopIslandChunkInstall()
        self._releaseIslandCacheRecords()
        if getattr(self, 'nametag', None):
            self.nametag.dispose()
            self.nametag = None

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

    # Island-approach freeze diagnostics (fix/island-approach-freeze):
    # opt-in timing via `island-load-timing #t` in config. When the flag is
    # off these helpers call through with no logging and no behavior change.
    # Remove the flag/helpers (and the _timedIslandCall wrappers) once the
    # deferred-loading fix lands. Level 1 (setPort / ShipDeployer) is
    # deliberately not timed internally and must stay unchanged. The
    # getattr()s below guard partially-built instances (e.g. tests).
    def _islandLoadTimingEnabled(self):
        try:
            return base.config.GetBool('island-load-timing', False)
        except Exception:
            return False

    def _timedIslandCall(self, label, level, func, *args, **kwargs):
        if not self._islandLoadTimingEnabled():
            return func(*args, **kwargs)

        start = time.time()
        try:
            return func(*args, **kwargs)
        finally:
            elapsedMs = (time.time() - start) * 1000.0
            self.notify.info('[island-load-timing] load level=%s island=%s doId=%s %s=%.1fms' % (level, getattr(self, 'name', '<unnamed>'), getattr(self, 'doId', '?'), label, elapsedMs))

    # Round-2 diagnostics (same flag): scene-graph child counts across
    # load/unload cycles (reload-accumulation check) and a post-load
    # frame-time probe (stalls after loadZoneLevel returns).
    def _logIslandChildCounts(self, tag):
        try:
            gridNames = ','.join([child.getName() for child in list(self.staticGridRoot.get_children())[:8]])
            self.notify.info('[island-load-timing] %s island=%s children island=%d grid=%d largeHigh=%d largeLow=%d anim=%d gridSample=%s' % (
                tag, getattr(self, 'name', '<unnamed>'),
                len(self.get_children()), len(self.staticGridRoot.get_children()),
                len(self.largeObjectsHigh.get_children()), len(self.largeObjectsLow.get_children()),
                len(self.animNode.get_children()), gridNames))
        except Exception:
            pass

    def _islandLoadProbeName(self):
        return 'islandLoadProbe-%s' % getattr(self, 'doId', '?')

    def _stopIslandLoadProbe(self):
        try:
            faulthandler.cancel_dump_traceback_later()
        except Exception:
            pass
        if getattr(self, '_islandLoadProbeState', None) is not None:
            self._islandLoadProbeState = None
            try:
                base.taskMgr.remove(self._islandLoadProbeName())
            except Exception:
                pass

    def _startIslandLoadProbe(self):
        self._stopIslandLoadProbe()
        try:
            gcStart = [stat['collections'] for stat in gc.get_stats()]
        except Exception:
            gcStart = None
        self._islandLoadProbeState = {'frames': 0, 'maxMs': 0.0, 'totalMs': 0.0, 'last': time.time(), 'slow': [], 'slowCount': 0, 'objectsStart': self._probeObjectCount(), 'objectsFrame10': None, 'gcStart': gcStart}
        base.taskMgr.add(self._islandLoadProbeTask, self._islandLoadProbeName())
        # If the post-load stall frame is still running 2s from now,
        # dump the Python stack so the culprit task/code path is visible
        # in the log. Cancelled when the probe finishes/stops.
        try:
            faulthandler.dump_traceback_later(2.0, repeat=False)
        except Exception:
            pass

    def _probeObjectCount(self):
        try:
            return len(base.cr.doId2do)
        except Exception:
            return -1

    def _islandLoadProbeTask(self, task):
        state = getattr(self, '_islandLoadProbeState', None)
        if state is None:
            return Task.done

        now = time.time()
        dtMs = (now - state['last']) * 1000.0
        state['last'] = now
        state['frames'] += 1
        state['totalMs'] += dtMs
        if dtMs > state['maxMs']:
            state['maxMs'] = dtMs
        if dtMs > 50.0:
            state['slowCount'] += 1
            if len(state['slow']) < 50:
                state['slow'].append((state['frames'], round(dtMs)))
        if state['frames'] == 10:
            state['objectsFrame10'] = self._probeObjectCount()

        if state['frames'] >= 240:
            gcDelta = None
            if state.get('gcStart') is not None:
                try:
                    gcDelta = [stat['collections'] - start for stat, start in zip(gc.get_stats(), state['gcStart'])]
                except Exception:
                    gcDelta = None
            self.notify.info('[island-load-timing] post-load probe island=%s doId=%s frames=%d maxFrameMs=%.1f avgFrameMs=%.1f slowFrames=%d slowest=%s objectsStart=%d objectsFrame10=%s objectsEnd=%d gcCollectionsDelta=%s' % (
                getattr(self, 'name', '<unnamed>'), getattr(self, 'doId', '?'),
                state['frames'], state['maxMs'], state['totalMs'] / state['frames'],
                state['slowCount'], state['slow'][:10],
                state['objectsStart'], state['objectsFrame10'], self._probeObjectCount(), gcDelta))
            self._islandLoadProbeState = None
            try:
                faulthandler.cancel_dump_traceback_later()
            except Exception:
                pass
            return Task.done

        return Task.cont

    # Island cache prefetch/retention (fix/island-approach-freeze):
    # BamCache records loaded by retrieveCacheData are re-read from disk
    # on every Level-0 entry (nearly all of its cost). With
    # `island-cache-prefetch #t`, records are retained on the instance
    # and their data is loaded spread over frames starting at Level 2,
    # so Level 0 hits memory instead of disk. Off by default; when off,
    # record handling is exactly as before.
    def _islandCachePrefetchEnabled(self):
        try:
            return base.config.GetBool('island-cache-prefetch', False)
        except Exception:
            return False

    def _islandCacheGetters(self):
        return {'core': self.getCoreCache, 'grid': self.getGridCache, 'large': self.getLargeObjectsCache, 'anim': self.getAnimCache}

    def _ensureIslandCacheRecord(self, kind):
        records = getattr(self, '_islandCacheRecords', None)
        if records is None:
            records = {}
            self._islandCacheRecords = records
        if kind not in records:
            try:
                records[kind] = self._islandCacheGetters()[kind]()
            except Exception:
                pass
        return records.get(kind)

    def _ensureIslandCacheRecords(self):
        records = getattr(self, '_islandCacheRecords', None)
        if records is None:
            records = {}
            self._islandCacheRecords = records
        for kind in ('core', 'grid', 'large', 'anim'):
            self._ensureIslandCacheRecord(kind)
        return records

    def _getIslandCacheRecord(self, kind):
        if self._islandCachePrefetchEnabled():
            record = self._ensureIslandCacheRecord(kind)
            if record is not None:
                return record
        return self._islandCacheGetters()[kind]()

    def _islandCachePrefetchName(self):
        return 'islandCachePrefetch-%s' % getattr(self, 'doId', '?')

    def _stopIslandCachePrefetch(self):
        # Bump generation so late async callbacks are ignored, cancel
        # outstanding loader requests, and stop the sync fallback task.
        # Already-completed prefetched data is kept for retrieveCacheData.
        self._islandPrefetchGeneration = getattr(self, '_islandPrefetchGeneration', 0) + 1
        requests = getattr(self, '_islandPrefetchRequests', None) or {}
        for request in list(requests.values()):
            try:
                base.loader.cancelRequest(request)
            except Exception:
                pass
        self._islandPrefetchRequests = {}
        if getattr(self, '_islandPrefetchPending', None) is not None:
            self._islandPrefetchPending = None
            try:
                base.taskMgr.remove(self._islandCachePrefetchName())
            except Exception:
                pass

    def _releaseIslandCacheRecords(self):
        self._stopIslandCachePrefetch()
        self._islandCacheRecords = {}
        self._prefetchedCacheData = {}
        hardlinks = getattr(self, '_islandPrefetchHardlinks', None) or {}
        for dstOs in list(hardlinks.values()):
            try:
                os.unlink(dstOs)
            except Exception:
                pass
        self._islandPrefetchHardlinks = {}

    def _islandCacheLogicalName(self, kind):
        # Mirrors the Filename arguments of get*Cache below. BamCache
        # stores payloads as md5(logical name) files under its root;
        # that is what lets us async-load without a blocking lookup().
        if kind == 'core':
            return '/%s_%s_core_%s_%s' % (self.name, self.uniqueId, base.launcher.ServerVersion, base.gridDetail)
        elif kind == 'grid':
            return '/%s_%s_grid_%s' % (self.name, self.uniqueId, base.gridDetail)
        elif kind == 'anim':
            return '/%s_%s_anims_%s' % (self.name, self.uniqueId, base.gridDetail)
        elif kind == 'large':
            return '/%s_large_%s' % (self.name, base.gridDetail)
        return None

    def _islandCacheDataFor(self, kind):
        if self._islandCachePrefetchEnabled():
            prefetched = getattr(self, '_prefetchedCacheData', None)
            if prefetched and kind in prefetched:
                return prefetched[kind]
        return self._getIslandCacheRecord(kind).getData()

    def _islandCacheHasData(self, kind, record):
        if self._islandCachePrefetchEnabled():
            prefetched = getattr(self, '_prefetchedCacheData', None)
            if prefetched and kind in prefetched:
                return True
        if record is None:
            return False
        return record.hasData()

    def _islandCacheRecordForRetrieve(self, kind):
        # retrieveCacheData must not lookup() records whose payloads
        # were async-prefetched: lookup loads the payload synchronously
        # from disk, which is exactly the cost prefetch exists to avoid.
        if self._islandCachePrefetchEnabled():
            prefetched = getattr(self, '_prefetchedCacheData', None)
            if prefetched and kind in prefetched:
                return None
        return self._getIslandCacheRecord(kind)

    def _islandCachePrefetchCanDeferRetrieve(self):
        """Whether every cache chunk is already loading or ready.

        A spawn can cross Levels 2, 1, and 0 in a short burst. In that
        case retrieveCacheData must not call BamCache.lookup() while the
        native async loads are still running; lookup would synchronously
        reread the same multi-megabyte payloads on the main thread.
        """
        if not self._islandCachePrefetchEnabled():
            return False
        try:
            if not base.config.GetBool('want-disk-cache', 0):
                return False
        except Exception:
            return False
        ready = set((getattr(self, '_prefetchedCacheData', None) or {}).keys())
        loading = set((getattr(self, '_islandPrefetchRequests', None) or {}).keys())
        fallback = set(getattr(self, '_islandPrefetchPending', None) or [])
        covered = ready | loading | fallback
        return bool(loading or fallback) and set(('core', 'grid', 'large', 'anim')).issubset(covered)

    def _issueIslandCacheAsyncLoad(self, kind, generation):
        # Returns True if issued to the native async loader, False to
        # fall back to the sync task queue, or None when there is no
        # cache file to load (cache miss; L0 build path handles it).
        try:
            logical = self._islandCacheLogicalName(kind)
            if logical is None:
                return None
            hashName = hashlib.md5(logical.encode('utf-8')).hexdigest()
            root = base.bamCache.getRoot()
            src = Filename(root.getFullpath() + '/' + hashName)
            if not src.exists():
                return None
            srcOs = src.toOsSpecific()
            dstOs = srcOs + '.bam'
            if not os.path.exists(dstOs):
                try:
                    os.link(srcOs, dstOs)
                except OSError:
                    try:
                        os.symlink(srcOs, dstOs)
                    except Exception:
                        return False
            if getattr(self, '_islandPrefetchHardlinks', None) is None:
                self._islandPrefetchHardlinks = {}
            self._islandPrefetchHardlinks[kind] = dstOs
            if getattr(self, '_islandPrefetchIssueTimes', None) is None:
                self._islandPrefetchIssueTimes = {}
            self._islandPrefetchIssueTimes[kind] = time.time()
            dst = Filename.fromOsSpecific(os.path.abspath(dstOs))
            # TFPreload: decode texture images on the loader thread now,
            # instead of on first draw (multi-second frame-2 stall).
            loaderOptions = LoaderOptions()
            loaderOptions.setTextureFlags(loaderOptions.getTextureFlags() | LoaderOptions.TFPreload)
            request = base.loader.loadModel(dst, loaderOptions=loaderOptions, callback=self._islandCachePrefetchCallback, extraArgs=[kind, generation], okMissing=True)
            self._islandPrefetchRequests[kind] = request
            return True
        except Exception:
            return False

    def _islandCachePrefetchCallback(self, nodePath, kind, generation):
        if generation != getattr(self, '_islandPrefetchGeneration', None):
            return
        requests = getattr(self, '_islandPrefetchRequests', None)
        if requests is not None:
            requests.pop(kind, None)
        issueTimes = getattr(self, '_islandPrefetchIssueTimes', None) or {}
        start = issueTimes.pop(kind, None)
        elapsedMs = (time.time() - start) * 1000.0 if start is not None else -1.0
        if nodePath is not None:
            prefetched = getattr(self, '_prefetchedCacheData', None)
            if prefetched is None:
                prefetched = {}
                self._prefetchedCacheData = prefetched
            prefetched[kind] = nodePath.node()
            if self._islandLoadTimingEnabled():
                self.notify.info('[island-cache-prefetch] loaded kind=%s island=%s doId=%s %.1fms remaining=%d' % (kind, getattr(self, 'name', '<unnamed>'), getattr(self, 'doId', '?'), elapsedMs, len(getattr(self, '_islandPrefetchRequests', {}))))
        else:
            if self._islandLoadTimingEnabled():
                self.notify.info('[island-cache-prefetch] FAILED kind=%s island=%s doId=%s %.1fms (sync fallback)' % (kind, getattr(self, 'name', '<unnamed>'), getattr(self, 'doId', '?'), elapsedMs))
            self._queueIslandCacheSyncPrefetch(kind)
        hardlinks = getattr(self, '_islandPrefetchHardlinks', None) or {}
        dstOs = hardlinks.pop(kind, None)
        if dstOs is not None:
            try:
                os.unlink(dstOs)
            except Exception:
                pass

    def _queueIslandCacheSyncPrefetch(self, kind):
        prefetched = getattr(self, '_prefetchedCacheData', None)
        if prefetched and kind in prefetched:
            return
        if getattr(self, '_islandPrefetchPending', None) is None:
            self._islandPrefetchPending = []
            base.taskMgr.add(self._islandCachePrefetchTask, self._islandCachePrefetchName())
        if kind not in self._islandPrefetchPending:
            self._islandPrefetchPending.append(kind)

    def _startIslandCachePrefetch(self):
        if not self._islandCachePrefetchEnabled():
            return
        self._stopIslandCachePrefetch()
        generation = getattr(self, '_islandPrefetchGeneration', 0)
        if getattr(self, '_prefetchedCacheData', None) is None:
            self._prefetchedCacheData = {}
        self._islandPrefetchRequests = {}
        self._islandPrefetchIssueTimes = {}
        try:
            threadingOk = Thread.isThreadingSupported()
        except Exception:
            threadingOk = False
        for kind in ('core', 'anim', 'large', 'grid'):
            if kind in self._prefetchedCacheData:
                continue
            issued = self._issueIslandCacheAsyncLoad(kind, generation) if threadingOk else False
            if issued is None:
                continue
            elif not issued:
                self._queueIslandCacheSyncPrefetch(kind)
        if self._islandLoadTimingEnabled():
            self.notify.info('[island-cache-prefetch] start island=%s doId=%s async=%s syncPending=%s already=%s' % (
                getattr(self, 'name', '<unnamed>'), getattr(self, 'doId', '?'),
                list(getattr(self, '_islandPrefetchRequests', {}).keys()),
                list(getattr(self, '_islandPrefetchPending', None) or []),
                list(self._prefetchedCacheData.keys())))

    def _islandCachePrefetchTask(self, task):
        # Sync fallback for kinds the async loader could not take.
        pending = getattr(self, '_islandPrefetchPending', None)
        if not pending:
            return Task.done
        start = time.time()
        while pending and (time.time() - start) * 1000.0 < 8.0:
            kind = pending.pop(0)
            chunkStart = time.time()
            record = self._ensureIslandCacheRecord(kind)
            if record is None:
                continue
            try:
                data = record.getData()
            except Exception:
                data = None
            if data is not None:
                prefetched = getattr(self, '_prefetchedCacheData', None)
                if prefetched is None:
                    prefetched = {}
                    self._prefetchedCacheData = prefetched
                prefetched[kind] = data
            if self._islandLoadTimingEnabled():
                self.notify.info('[island-cache-prefetch] loaded-sync kind=%s island=%s doId=%s %.1fms remaining=%d' % (kind, getattr(self, 'name', '<unnamed>'), getattr(self, 'doId', '?'), (time.time() - chunkStart) * 1000.0, len(pending)))
        if not pending:
            self._islandPrefetchPending = None
            if self._islandLoadTimingEnabled():
                self.notify.info('[island-cache-prefetch] done island=%s doId=%s' % (getattr(self, 'name', '<unnamed>'), getattr(self, 'doId', '?')))
            return Task.done
        return Task.cont

    # Early chunk install (fix/island-approach-freeze): start installing
    # prefetched cache chunks right after the synchronous Level-1 gate,
    # spread over approach frames, so first-draw costs land during the
    # Level-1->0 sail instead of in one frame after Level 0. Level 0
    # finishes any missing chunks synchronously via retrieveCacheData.
    def _islandChunkInstallName(self):
        return 'islandChunkInstall-%s' % getattr(self, 'doId', '?')

    def _stopIslandChunkInstall(self, cleanup=False):
        pending = getattr(self, '_islandChunkInstallPending', None)
        if pending is not None:
            self._islandChunkInstallPending = None
            try:
                base.taskMgr.remove(self._islandChunkInstallName())
            except Exception:
                pass
        if cleanup and (getattr(self, '_islandInstalledChunks', None) or getattr(self, '_islandRevealPending', None) is not None):
            self._islandLevel0FinalizePending = False
            try:
                self._stopIslandReveal()
            except Exception:
                pass
            try:
                self.cleanupIslandData()
            except Exception:
                pass

    def _startIslandChunkInstall(self):
        if not self._islandCachePrefetchEnabled():
            return
        try:
            if not base.config.GetBool('want-disk-cache', 0):
                return
        except Exception:
            return
        if getattr(self, '_islandChunkInstallPending', None) is not None:
            return
        pending = [kind for kind in ('core', 'anim', 'large', 'grid') if not self._islandChunkInstalled(kind)]
        if not pending:
            self._retrieveHolidayScan()
            return
        self._islandChunkInstallPending = pending
        base.taskMgr.add(self._islandChunkInstallTask, self._islandChunkInstallName())
        if self._islandLoadTimingEnabled():
            self.notify.info('[island-load-timing] chunk install start island=%s doId=%s pending=%s' % (getattr(self, 'name', '<unnamed>'), getattr(self, 'doId', '?'), pending))

    def _islandChunkInstallTask(self, task):
        pending = getattr(self, '_islandChunkInstallPending', None)
        if not pending:
            return Task.done
        prefetched = getattr(self, '_prefetchedCacheData', None) or {}
        chunkMap = {'core': self._retrieveCoreChunk, 'anim': self._retrieveAnimChunk, 'large': self._retrieveLargeChunk, 'grid': self._retrieveGridChunk}
        start = time.time()
        while pending and (time.time() - start) * 1000.0 < 8.0:
            kind = pending[0]
            if kind not in prefetched:
                break
            pending.pop(0)
            self._timedIslandCall('install' + kind + 'Chunk', '-', chunkMap[kind])
            if kind == 'grid':
                self._beginIslandReveal()
        if not pending:
            self._retrieveHolidayScan()
            self._islandChunkInstallPending = None
            if getattr(self, '_islandLevel0FinalizePending', False):
                self._islandLevel0FinalizePending = False
                self._finishIslandLevel0Load()
            if self._islandLoadTimingEnabled():
                self.notify.info('[island-load-timing] chunk install done island=%s doId=%s installed=%s' % (getattr(self, 'name', '<unnamed>'), getattr(self, 'doId', '?'), sorted(getattr(self, '_islandInstalledChunks', set()))))
            return Task.done
        return Task.cont

    # Progressive grid-cell reveal (fix/island-approach-freeze): the
    # first draw of a freshly installed island stalls for seconds in
    # renderFrame (texture/shader materialization). With prefetch on,
    # stash grid cells at Level-0 install and unstash nearest-first
    # over frames (with per-cell prepareScene), bounding per-frame cost.
    def _islandRevealName(self):
        return 'islandReveal-%s' % getattr(self, 'doId', '?')

    def _stopIslandReveal(self):
        self._islandRevealCompleted = False
        pending = getattr(self, '_islandRevealPending', None)
        if pending is not None:
            self._islandRevealPending = None
            for cell in pending:
                try:
                    cell.unstash()
                except Exception:
                    pass
            try:
                base.taskMgr.remove(self._islandRevealName())
            except Exception:
                pass

    def _beginIslandReveal(self):
        if not self._islandCachePrefetchEnabled():
            return
        if getattr(self, '_islandRevealPending', None) is not None or getattr(self, '_islandRevealCompleted', False):
            return
        self._stopIslandReveal()
        try:
            cells = list(self.staticGridRoot.get_children())
        except Exception:
            return
        if not cells:
            return
        try:
            avatarPos = localAvatar.getPos()
        except Exception:
            avatarPos = None

        def _dist2(cell):
            try:
                if avatarPos is None:
                    return 0.0
                return (cell.getPos(render) - avatarPos).lengthSquared()
            except Exception:
                return 0.0

        cells.sort(key=_dist2)
        for cell in cells:
            try:
                cell.stash()
            except Exception:
                pass
        self._islandRevealPending = cells
        base.taskMgr.add(self._islandRevealTask, self._islandRevealName())
        if self._islandLoadTimingEnabled():
            self.notify.info('[island-load-timing] reveal start island=%s cells=%d' % (getattr(self, 'name', '<unnamed>'), len(cells)))

    def _islandRevealTask(self, task):
        pending = getattr(self, '_islandRevealPending', None)
        if not pending:
            return Task.done
        gsg = None
        try:
            if base.win:
                gsg = base.win.getGsg()
        except Exception:
            gsg = None
        start = time.time()
        while pending and (time.time() - start) * 1000.0 < 6.0:
            cell = pending.pop(0)
            try:
                if gsg:
                    cell.prepareScene(gsg)
                cell.unstash()
            except Exception:
                pass
        if not pending:
            self._islandRevealPending = None
            self._islandRevealCompleted = True
            if self._islandLoadTimingEnabled():
                self.notify.info('[island-load-timing] reveal done island=%s doId=%s' % (getattr(self, 'name', '<unnamed>'), getattr(self, 'doId', '?')))
            return Task.done
        return Task.cont

    def _finishIslandLevel0Load(self):
        """Run Level-0 work that depends on the island cache hierarchy."""
        level = 0
        self._beginIslandReveal()
        self._timedIslandCall('playAnims', level, self.playAnims)
        self._timedIslandCall('loadConnectors', level, self.loadConnectors)
        self._timedIslandCall('listenForLocationSphere', level, self.listenForLocationSphere)
        self._timedIslandCall('setupIslandGridSphere', level, self.setupIslandGridSphere)
        self._timedIslandCall('musicMgr.request', level, base.musicMgr.request, self.getMusicName(), priority = -1, volume = 0.6)
        self._timedIslandCall('startCustomEffects', level, self.startCustomEffects)
        self.hideName()
        self._timedIslandCall('radarGui.loadMap', level, base.localAvatar.guiMgr.radarGui.loadMap, self.geom)
        if not self.hasTunnelsOnRadar:
            self._timedIslandCall('handleTunnelsOnRadar(True)', level, self.handleTunnelsOnRadar, True)

        self._timedIslandCall('setIslandWaterParameters(True)', level, self.setIslandWaterParameters, True)
        if base.config.GetBool('island-prepare-scene', 1) and base.win.getGsg():
            self._timedIslandCall('render.prepareScene', level, render.prepareScene, base.win.getGsg())

        self._timedIslandCall('initBlockers', level, self.initBlockers, self.staticGridRoot)
        self._timedIslandCall('checkForHolidayObjects', level, self.checkForHolidayObjects)
        self._timedIslandCall('handleEnterGameArea', level, self.handleEnterGameArea)

    @report(types=['frameCount', 'args'], dConfigParam=['want-connector-report', 'want-jail-report', 'want-island-report'])
    def loadZoneLevel(self, level):
        _timingStart = time.time() if self._islandLoadTimingEnabled() else None
        if _timingStart is not None:
            self.notify.info('[island-load-timing] loadZoneLevel start level=%s island=%s doId=%s' % (level, getattr(self, 'name', '<unnamed>'), getattr(self, 'doId', '?')))

        if level == 0:
            self.islandObjectsLoaded = True
            if self._islandCachePrefetchCanDeferRetrieve():
                self._islandLevel0FinalizePending = True
                if self._islandLoadTimingEnabled():
                    self.notify.info('[island-load-timing] defer level-0 cache install island=%s ready=%s loading=%s fallback=%s' % (
                        getattr(self, 'name', '<unnamed>'),
                        sorted((getattr(self, '_prefetchedCacheData', None) or {}).keys()),
                        sorted((getattr(self, '_islandPrefetchRequests', None) or {}).keys()),
                        sorted(getattr(self, '_islandPrefetchPending', None) or [])))
            else:
                self._timedIslandCall('retrieveCacheData', level, self.retrieveCacheData)
                self._finishIslandLevel0Load()
        elif level == 1:
            localAvatar.setInterest(self.doId, PiratesGlobals.IslandShipDeployerZone, ['ShipDeployer'])
            self.showName()
            self.setIslandWaterParameters(True)
            if not self.undockable:
                localAvatar.setPort(self.doId)
            else:
                localAvatar.guiMgr.createWarning(PLocalizer.HeavyFogWarning, PiratesGuiGlobals.TextFG6, duration=6.0)
            self._startIslandChunkInstall()
        elif level == 2:
            self._timedIslandCall('unloadIslandLowLod', level, self.unloadIslandLowLod)
            self._timedIslandCall('retrieveIslandTerrain', level, self.retrieveIslandTerrain)
            self._timedIslandCall('setupIslandGeom', level, self.setupIslandGeom)
            self._timedIslandCall('setIslandWaterParameters(True)', level, self.setIslandWaterParameters, True)
            self._timedIslandCall('addToOceanSeapatch', level, self.addToOceanSeapatch)
            self._startIslandCachePrefetch()
        elif level == 3:
            self.allEnabled = False
            self.loadIslandLowLod()
            self.showName()
        elif level == 4:
            pass

        self.updateCustomEffects(level)
        if _timingStart is not None:
            self.notify.info('[island-load-timing] loadZoneLevel done level=%s island=%s doId=%s total=%.1fms' % (level, getattr(self, 'name', '<unnamed>'), getattr(self, 'doId', '?'), (time.time() - _timingStart) * 1000.0))
            if level == 0:
                self._logIslandChildCounts('load0-done')
                self._startIslandLoadProbe()

    @report(types=['frameCount', 'args'], dConfigParam=['want-connector-report', 'want-jail-report', 'want-island-report'])
    def unloadZoneLevel(self, level):
        _timingStart = time.time() if self._islandLoadTimingEnabled() else None
        if _timingStart is not None:
            self.notify.info('[island-load-timing] unloadZoneLevel start level=%s island=%s doId=%s' % (level, getattr(self, 'name', '<unnamed>'), getattr(self, 'doId', '?')))

        if level == 0:
            self.islandObjectsLoaded = False
            self._islandLevel0FinalizePending = False
            self._stopIslandReveal()
            self._timedIslandCall('handleExitGameArea', level, self.handleExitGameArea)
            self._timedIslandCall('unloadConnectors', level, self.unloadConnectors)
            self._timedIslandCall('cleanupIslandData', level, self.cleanupIslandData)
            self._timedIslandCall('stopListenForLocationSphere', level, self.stopListenForLocationSphere)
            self._timedIslandCall('removeIslandGridSphere', level, self.removeIslandGridSphere)
            self._timedIslandCall('radarGui.unloadMap', level, base.localAvatar.guiMgr.radarGui.unloadMap)
            if self.hasTunnelsOnRadar:
                self._timedIslandCall('handleTunnelsOnRadar(False)', level, self.handleTunnelsOnRadar, False)

            self._timedIslandCall('musicMgr.requestFadeOut', level, base.musicMgr.requestFadeOut, self.getMusicName())
        elif level == 1:
            self._stopIslandChunkInstall(cleanup=True)
            localAvatar.clearInterestNamed(None, ['ShipDeployer'])
            localAvatar.clearPort(self.doId)
        elif level == 2:
            self.showName()
            self._timedIslandCall('removeFromOceanSeapatch', level, self.removeFromOceanSeapatch)
            self._timedIslandCall('setIslandWaterParameters(False)', level, self.setIslandWaterParameters, False)
            self._timedIslandCall('cleanupTerrain', level, self.cleanupTerrain)
            self._timedIslandCall('loadIslandLowLod', level, self.loadIslandLowLod)
            self._releaseIslandCacheRecords()
        elif level == 3:
            self.unloadIslandLowLod()
            self.hideName()
        elif level == 4:
            pass

        self.updateCustomEffects(level + 1)
        if _timingStart is not None:
            self.notify.info('[island-load-timing] unloadZoneLevel done level=%s island=%s doId=%s total=%.1fms' % (level, getattr(self, 'name', '<unnamed>'), getattr(self, 'doId', '?'), (time.time() - _timingStart) * 1000.0))
            if level == 0:
                self._logIslandChildCounts('unload0-done')
                self._stopIslandLoadProbe()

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
        _timing = self._islandLoadTimingEnabled()
        _t0 = time.time() if _timing else None
        if self.parentWorld.worldGrid:
            self.parentWorld.worldGrid.addIslandGrid(self)
        else:
            self.notify.error('worldGrid is none for %s %s' % (self.parentWorld, self))
        if _timing:
            self.notify.info('[island-load-timing] addIslandToOcean island=%s %.1fms' % (getattr(self, 'name', '<unnamed>'), (time.time() - _t0) * 1000.0))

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
        # with the disk cache off there is no record to fill: skip the
        # lookups (and the setData payloads) entirely, not just the stores
        wantDiskCache = base.config.GetBool('want-disk-cache', 0)
        coreCache = self.getCoreCache() if wantDiskCache else None
        if self.playerBarrierNP:
            self.playerBarrierNP.detachNode()

        if self.geom:
            self.geom.detachNode()

        gridGeomCache = self.getGridCache() if wantDiskCache else None
        largeGeomCache = self.getLargeObjectsCache() if wantDiskCache else None
        animCache = self.getAnimCache() if wantDiskCache else None
        self.loadZoneObjects(-1)
        self.findAllMatches('**/=Holiday;+s').unstash()
        avatarParent = localAvatar.getParent()
        localAvatar.detachNode()
        largeObjectsLOD = self.largeObjectsHigh.getParent()
        if largeGeomCache is not None:
            largeGeomCache.setData(largeObjectsLOD.node(), 0)
            base.bamCache.store(largeGeomCache)
        objectsHighParent = self.largeObjectsHigh.getParent()
        self.largeObjectsHigh.detachNode()
        objectsLowParent = self.largeObjectsLow.getParent()
        self.largeObjectsLow.detachNode()
        if gridGeomCache is not None:
            gridGeomCache.setData(self.staticGridRoot.node(), 0)
            base.bamCache.store(gridGeomCache)

        if animCache is not None:
            animCache.setData(self.animNode.node(), 0)
            base.bamCache.store(animCache)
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

        if coreCache is not None:
            coreCache.setData(self.node(), 0)
            base.bamCache.store(coreCache)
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

    def buildIslandTerrain(self):
        islandGeomCache = self.getIslandCache() \
            if base.config.GetBool('want-disk-cache', 0) else None
        self.loadIslandParts()
        if self.geom:
            flat = self.geom.find('**/island_flat_lod')
            if not flat.isEmpty():
                flat.removeNode()

            if islandGeomCache is not None:
                islandGeomCache.setData(self.geom.node(), 0)
                base.bamCache.store(islandGeomCache)
        else:
            self.geom = NodePath('bad island')
            self.notify.warning('Island %s,%s terrain failed to load!' % (self.doId, self.name))

    def retrieveIslandTerrain(self):
        if not base.config.GetBool('want-disk-cache', 0):
            self._timedIslandCall('buildIslandTerrain', '-', self.buildIslandTerrain)
        else:
            islandGeomCache = self.getIslandCache()
            if not islandGeomCache.hasData():
                self._timedIslandCall('buildIslandTerrain', '-', self.buildIslandTerrain)
            else:
                data = islandGeomCache.getData()
                newData = data.copySubgraph()
                self.geom = NodePath(newData)
        self.geom.reparentTo(self)

    @report(types=['frameCount', 'args'], dConfigParam=['want-island-report'])
    def retrieveCacheData(self):
        _precheckTiming = self._islandLoadTimingEnabled()
        _precheckStart = time.time() if _precheckTiming else None
        if not base.config.GetBool('want-disk-cache', 0):
            self._timedIslandCall('buildCacheData', '-', self.buildCacheData)
        else:
            if self._islandCachePrefetchEnabled():
                self._stopIslandCachePrefetch()
                self._stopIslandChunkInstall()
            coreCache = self._islandCacheRecordForRetrieve('core')
            if not self._islandCacheHasData('core', coreCache):
                self._timedIslandCall('buildCacheData', '-', self.buildCacheData)
            else:
                gridGeomCache = self._islandCacheRecordForRetrieve('grid')
                largeGeomCache = self._islandCacheRecordForRetrieve('large')
                animCache = self._islandCacheRecordForRetrieve('anim')
                if _precheckTiming:
                    self.notify.info('[island-load-timing] retrievePrecheck island=%s %.1fms' % (getattr(self, 'name', '<unnamed>'), (time.time() - _precheckStart) * 1000.0))
                if self._islandCacheHasData('grid', gridGeomCache) and self._islandCacheHasData('large', largeGeomCache) and self._islandCacheHasData('anim', animCache):
                    if not self._islandChunkInstalled('core'):
                        self._timedIslandCall('retrieveCoreChunk', '-', self._retrieveCoreChunk)
                    if not self._islandChunkInstalled('grid'):
                        self._timedIslandCall('retrieveGridChunk', '-', self._retrieveGridChunk)
                    if not self._islandChunkInstalled('large'):
                        self._timedIslandCall('retrieveLargeChunk', '-', self._retrieveLargeChunk)
                    if not self._islandChunkInstalled('anim'):
                        self._timedIslandCall('retrieveAnimChunk', '-', self._retrieveAnimChunk)
                else:
                    self._timedIslandCall('buildCacheData', '-', self.buildCacheData)
        self._retrieveHolidayScan()

    def _retrieveHolidayScan(self):
        if getattr(self, '_islandHolidayScanned', False):
            return
        _holidayTiming = self._islandLoadTimingEnabled()
        _holidayStart = time.time() if _holidayTiming else None
        holidayObjects = self.findAllMatches('**/=Holiday;+s')
        if holidayObjects.getNumPaths():
            self.accept('HolidayStarted', self.unstashHolidayObjects)
            self.accept('HolidayEnded', self.stashHolidayObjects)

        holidayObjects.stash()
        self._islandHolidayScanned = True
        if _holidayTiming:
            self.notify.info('[island-load-timing] retrieveHolidayScan island=%s paths=%d %.1fms' % (getattr(self, 'name', '<unnamed>'), holidayObjects.getNumPaths(), (time.time() - _holidayStart) * 1000.0))

    def _noteIslandChunkInstalled(self, kind):
        installed = getattr(self, '_islandInstalledChunks', None)
        if installed is None:
            installed = set()
            self._islandInstalledChunks = installed
        installed.add(kind)

    def _islandChunkInstalled(self, kind):
        return kind in (getattr(self, '_islandInstalledChunks', None) or set())

    # Cache-hit retrieve chunks, split out of retrieveCacheData so each
    # subgraph copy can be timed (and later deferred) independently.
    # Bodies are verbatim from the original retrieveCacheData.
    def _retrieveCoreChunk(self):
        _timing = self._islandLoadTimingEnabled()
        _t0 = time.time() if _timing else None
        data = self._islandCacheDataFor('core')
        if _timing:
            self.notify.info('[island-load-timing] retrieveCoreChunk.getData island=%s %.1fms' % (getattr(self, 'name', '<unnamed>'), (time.time() - _t0) * 1000.0))
            _t0 = time.time()
        newData = data.copySubgraph()
        if _timing:
            self.notify.info('[island-load-timing] retrieveCoreChunk.copySubgraph island=%s %.1fms' % (getattr(self, 'name', '<unnamed>'), (time.time() - _t0) * 1000.0))
            _t0 = time.time()
        self.collisions.removeNode()
        self.node().stealChildren(newData)
        self.node().copyTags(newData)
        self.collisions = self.find('collisions')
        if _timing:
            self.notify.info('[island-load-timing] retrieveCoreChunk.steal island=%s %.1fms' % (getattr(self, 'name', '<unnamed>'), (time.time() - _t0) * 1000.0))
        self._noteIslandChunkInstalled('core')

    def _retrieveGridChunk(self):
        _timing = self._islandLoadTimingEnabled()
        _t0 = time.time() if _timing else None
        data = self._islandCacheDataFor('grid')
        if _timing:
            self.notify.info('[island-load-timing] retrieveGridChunk.getData island=%s %.1fms' % (getattr(self, 'name', '<unnamed>'), (time.time() - _t0) * 1000.0))
            _t0 = time.time()
        newData = data.copySubgraph()
        if _timing:
            self.notify.info('[island-load-timing] retrieveGridChunk.copySubgraph island=%s %.1fms' % (getattr(self, 'name', '<unnamed>'), (time.time() - _t0) * 1000.0))
            _t0 = time.time()
        self.staticGridRoot.node().stealChildren(newData)
        self.staticGridRoot.node().copyTags(newData)
        self.staticGridRoot.setClipPlane(base.farCull)
        if _timing:
            self.notify.info('[island-load-timing] retrieveGridChunk.steal island=%s %.1fms' % (getattr(self, 'name', '<unnamed>'), (time.time() - _t0) * 1000.0))
        self._noteIslandChunkInstalled('grid')

    def _retrieveLargeChunk(self):
        data = self._islandCacheDataFor('large')
        newData = data.copySubgraph()
        largeObjects = NodePath(newData)
        largeObjects.reparentTo(self.allDetails)
        self.largeObjectsHigh.node().stealChildren(newData.getChild(0))
        self.largeObjectsHigh.node().copyTags(newData)
        self.largeObjectsLow.node().stealChildren(newData.getChild(1))
        self.largeObjectsLow.node().copyTags(newData)
        for np in self.largeObjectsHigh.findAllMatches('**/+LODNode'):
            np.setClipPlane(base.farCull)
        self._noteIslandChunkInstalled('large')

    def _retrieveAnimChunk(self):
        data = self._islandCacheDataFor('anim')
        newData = data.copySubgraph()
        self.animNode.node().stealChildren(newData)
        self.animNode.node().copyTags(newData)
        self._noteIslandChunkInstalled('anim')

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
        self._islandInstalledChunks = set()
        self._islandHolidayScanned = False

    def cleanupTerrain(self):
        self.geom.removeNode()
        self.geom = None

    def getCoreCache(self):
        return base.bamCache.lookup(Filename('/%s_%s_core_%s_%s' % (self.name, self.uniqueId, base.launcher.ServerVersion, base.gridDetail)), '')

    def getGridCache(self):
        return base.bamCache.lookup(Filename('/%s_%s_grid_%s' % (self.name, self.uniqueId, base.gridDetail)), '')

    def getAnimCache(self):
        return base.bamCache.lookup(Filename('/%s_%s_anims_%s' % (self.name, self.uniqueId, base.gridDetail)), '')

    def getLargeObjectsCache(self):
        return base.bamCache.lookup(Filename('/%s_large_%s' % (self.name, base.gridDetail)), '')

    def getIslandCache(self):
        return base.bamCache.lookup(Filename('/%s_%s_island_%s_%s' % (self.name, self.uniqueId, base.launcher.ServerVersion, base.gridDetail)), '')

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
        self._timedIslandCall('handleAvatarZoneChangeNew', '-', self._handleAvatarZoneChangeNewImpl, av, zoneId)

    def _handleAvatarZoneChangeNewImpl(self, av, zoneId):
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
        _timing = self._islandLoadTimingEnabled()
        _t0 = time.time() if _timing else None
        DistributedGameArea.DistributedGameArea.startCustomEffects(self, interior = False)
        if _timing:
            self.notify.info('[island-load-timing] startCustomEffects.envEffects island=%s %.1fms' % (getattr(self, 'name', '<unnamed>'), (time.time() - _t0) * 1000.0))
            _t0 = time.time()
        if self.grass:
            self.grass.start()
        if _timing:
            self.notify.info('[island-load-timing] startCustomEffects.grass.start island=%s %.1fms' % (getattr(self, 'name', '<unnamed>'), (time.time() - _t0) * 1000.0))
            _t0 = time.time()

        if self.uniqueId == '1142018473.22dxschafe':
            if not self.volcanoEffect:
                self.volcanoEffect = VolcanoEffect()

        if self.uniqueId == '1156207188.95dzlu':
            if not self.feastFireEffect and self.getFeastFireEnabled():
                self.startFeastEffects()

        self.updateCustomEffects(self.lastZoneLevel)
        base.cr.timeOfDayManager.setEnvironment(TODGlobals.ENV_DEFAULT)
        self.resumeSFX()
        if _timing:
            self.notify.info('[island-load-timing] startCustomEffects.tail island=%s %.1fms' % (getattr(self, 'name', '<unnamed>'), (time.time() - _t0) * 1000.0))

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
