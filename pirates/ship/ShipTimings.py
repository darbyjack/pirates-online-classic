from contextlib import contextmanager
from functools import wraps
import gc
import os
import sys
from threading import get_ident
from time import perf_counter

from panda3d.core import ConfigVariableBool, ConfigVariableDouble


Enabled = ConfigVariableBool('want-ship-timings', True)
SlowFrameMs = ConfigVariableDouble('ship-timing-frame-ms', 25)
_task = None
_threadId = None
_lastFrame = None
_lastUnattributed = float('-inf')
_totals = {}
_slowest = []
_children = []
_gcStarted = None
_phaseTasks = []
_phaseStarts = {}


def report(message):
    if Enabled.getValue():
        print('[ship-timing] ' + message)


def processMemoryMB():
    # Current resident memory, not peak RSS. Windows and Linux are the
    # development targets; unsupported platforms can omit this diagnostic.
    try:
        if sys.platform == 'win32':
            import ctypes
            from ctypes import wintypes

            class ProcessMemoryCounters(ctypes.Structure):
                _fields_ = [('cb', wintypes.DWORD), ('PageFaultCount', wintypes.DWORD)] + [
                    (name, ctypes.c_size_t) for name in (
                        'PeakWorkingSetSize', 'WorkingSetSize', 'QuotaPeakPagedPoolUsage',
                        'QuotaPagedPoolUsage', 'QuotaPeakNonPagedPoolUsage',
                        'QuotaNonPagedPoolUsage', 'PagefileUsage', 'PeakPagefileUsage')]
            counters = ProcessMemoryCounters()
            counters.cb = ctypes.sizeof(counters)
            getProcess = ctypes.windll.kernel32.GetCurrentProcess
            getProcess.restype = wintypes.HANDLE
            getMemory = ctypes.windll.psapi.GetProcessMemoryInfo
            getMemory.argtypes = (wintypes.HANDLE, ctypes.POINTER(ProcessMemoryCounters), wintypes.DWORD)
            if getMemory(getProcess(), ctypes.byref(counters), counters.cb):
                return round(counters.WorkingSetSize / 1048576, 1)
        elif sys.platform.startswith('linux'):
            with open('/proc/self/statm') as stat:
                return round(int(stat.read().split()[1]) * os.sysconf('SC_PAGE_SIZE') / 1048576, 1)
    except (OSError, AttributeError, ValueError):
        pass
    return None


def isActive():
    return _threadId == get_ident()


@contextmanager
def measure(stage, obj=None):
    if not isActive():
        yield
        return

    children = _children
    children.append(0.0)
    started = perf_counter()
    try:
        yield
    finally:
        elapsed = (perf_counter() - started) * 1000
        nested = children.pop()
        if children is _children:
            _record(stage, obj, elapsed, nested)


def _record(stage, obj, elapsed, nested=0.0):
    if _children:
        _children[-1] += elapsed
    if obj is not None:
        stage = '%s.%s' % (type(obj).__name__, stage)
    count, total, own = _totals.get(stage, (0, 0.0, 0.0))
    ownElapsed = max(0.0, elapsed - nested)
    _totals[stage] = count + 1, total + elapsed, own + ownElapsed
    objId = getattr(obj, 'doId', None)
    if objId is not None and (len(_slowest) < 6 or ownElapsed > _slowest[-1][0]):
        _slowest.append((ownElapsed, stage, objId))
        _slowest.sort(key=lambda sample: sample[0], reverse=True)
        del _slowest[6:]


def _timeCollection(phase, info):
    global _gcStarted
    if _threadId != get_ident():
        return
    if phase == 'start':
        _gcStarted = perf_counter()
    elif _gcStarted is not None:
        elapsed = (perf_counter() - _gcStarted) * 1000
        _gcStarted = None
        _record('gc.generation-%s' % info['generation'], None, elapsed)


def _startPhase(stage, task):
    _phaseStarts[stage] = perf_counter()
    return task.cont


def _endPhase(stage, task):
    started = _phaseStarts.pop(stage, None)
    if started is not None:
        _record(stage, None, (perf_counter() - started) * 1000)
    return task.cont


def timed(method):
    @wraps(method)
    def wrapped(self, *args, **kwargs):
        if _task is None:
            return method(self, *args, **kwargs)
        with measure(method.__name__, self):
            return method(self, *args, **kwargs)
    return wrapped


def _flushFrame(task):
    global _lastFrame, _lastUnattributed
    now = perf_counter()
    avatar = getattr(base, 'localAvatar', None)
    if _lastFrame is not None and getattr(avatar, 'ship', None):
        elapsed = (now - _lastFrame) * 1000
        if elapsed >= SlowFrameMs.getValue():
            if _totals:
                totals = sorted(_totals.items(), key=lambda item: item[1][2], reverse=True)
                stages = ', '.join('%s %.1f ms self / %.1f total x%d' % (stage, own, total, count)
                                   for stage, (count, total, own) in totals[:10])
                samples = ', '.join('%s#%s %.1f ms' % (stage, objId, ms)
                                    for ms, stage, objId in _slowest)
                report('frame %s %.1f ms | stages %s | slowest objects (self) %s' %
                       (globalClock.getFrameCount() - 1, elapsed, stages, samples or '-'))
            elif now - _lastUnattributed >= 1:
                _lastUnattributed = now
                report('frame %s %.1f ms | no timed ship work' %
                       (globalClock.getFrameCount() - 1, elapsed))
    _lastFrame = now
    _totals.clear()
    _slowest.clear()
    return task.cont


def start():
    global _task, _threadId
    if _task is None and Enabled.getValue():
        _threadId = get_ident()
        gc.callbacks.append(_timeCollection)
        _task = taskMgr.add(_flushFrame, 'ship-debug-frame-timings', sort=-100)
        # Bracket ShowBase's collisionLoop, igLoop and audioLoop sorts.
        for stage, sort in (('panda.collision', 30), ('panda.render', 50), ('panda.audio', 60)):
            _phaseTasks.append(taskMgr.add(_startPhase, 'ship-debug-start-' + stage,
                                          sort=sort - 1, extraArgs=[stage], appendTask=True))
            _phaseTasks.append(taskMgr.add(_endPhase, 'ship-debug-end-' + stage,
                                          sort=sort + 1, extraArgs=[stage], appendTask=True))


def stop():
    global _task, _threadId, _lastFrame, _lastUnattributed, _children, _gcStarted
    if _task is not None:
        _task.remove()
        _task = None
        gc.callbacks.remove(_timeCollection)
    for task in _phaseTasks:
        task.remove()
    _phaseTasks.clear()
    _phaseStarts.clear()
    _threadId = None
    _children = []
    _gcStarted = None
    _lastFrame = None
    _lastUnattributed = float('-inf')
    _totals.clear()
    _slowest.clear()
