from contextlib import contextmanager
from functools import wraps
from time import perf_counter

from panda3d.core import ConfigVariableBool, ConfigVariableDouble


Enabled = ConfigVariableBool('want-ship-timings', True)
SlowFrameMs = ConfigVariableDouble('ship-timing-frame-ms', 25)
_task = None
_lastFrame = None
_lastUnattributed = float('-inf')
_totals = {}
_slowest = []


def report(message):
    if Enabled.getValue():
        print('[ship-timing] ' + message)


@contextmanager
def measure(stage, obj=None):
    if _task is None:
        yield
        return

    started = perf_counter()
    try:
        yield
    finally:
        elapsed = (perf_counter() - started) * 1000
        if obj is not None:
            stage = '%s.%s' % (type(obj).__name__, stage)
        count, total = _totals.get(stage, (0, 0.0))
        _totals[stage] = count + 1, total + elapsed
        if len(_slowest) < 6 or elapsed > _slowest[-1][0]:
            objId = getattr(obj, 'doId', None)
            _slowest.append((elapsed, stage, objId))
            _slowest.sort(key=lambda sample: sample[0], reverse=True)
            del _slowest[6:]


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
                totals = sorted(_totals.items(), key=lambda item: item[1][1], reverse=True)
                stages = ', '.join('%s %.1f ms x%d' % (stage, total, count)
                                   for stage, (count, total) in totals[:8])
                samples = ', '.join('%s#%s %.1f ms' % (stage, objId, ms)
                                    for ms, stage, objId in _slowest if objId is not None)
                report('frame %s %.1f ms | inclusive stages %s | slowest objects %s' %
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
    global _task
    if _task is None and Enabled.getValue():
        _task = taskMgr.add(_flushFrame, 'ship-debug-frame-timings', sort=-100)


def stop():
    global _task, _lastFrame, _lastUnattributed
    if _task is not None:
        _task.remove()
        _task = None
    _lastFrame = None
    _lastUnattributed = float('-inf')
    _totals.clear()
    _slowest.clear()
