# Island loading benchmark instrumentation.
#
# Zero-cost when disabled: enable by setting the environment variable
# POC_ISLAND_BENCH=1 (or config value island-load-bench #t) before launch.
# Writes one JSON object per line to the path in config
# island-load-bench-file (default: bench/island-load.jsonl). This module
# only observes; it never alters sequencing, timing, or gameplay.
import json
import os
import time

_enabled = None
_file = None
_start_wall = time.time()


def _check_enabled():
    global _enabled
    if _enabled is None:
        env = os.environ.get('POC_ISLAND_BENCH', '')
        _enabled = env not in ('', '0', 'false', 'False')
        if not _enabled:
            try:
                from panda3d.core import ConfigVariableBool
                _enabled = ConfigVariableBool('island-load-bench', False).getValue()
            except Exception:
                _enabled = False
    return _enabled


def enabled():
    return _check_enabled()


def now():
    return time.perf_counter()


class _Timer:
    def __init__(self, name, **fields):
        self.name = name
        self.fields = fields
        self.t0 = None

    def __enter__(self):
        if enabled():
            self.t0 = time.perf_counter()
        return self

    def __exit__(self, *exc):
        if self.t0 is not None:
            record(self.name, seconds=round(time.perf_counter() - self.t0, 4), **self.fields)
        return False


def timed(name, **fields):
    return _Timer(name, **fields)


class _PMC:
    pass


def _rss_mb():
    try:
        import ctypes

        class PROCESS_MEMORY_COUNTERS(ctypes.Structure):
            _fields_ = [
                ('cb', ctypes.c_uint32),
                ('PageFaultCount', ctypes.c_uint32),
                ('PeakWorkingSetSize', ctypes.c_size_t),
                ('WorkingSetSize', ctypes.c_size_t),
                ('QuotaPeakPagedPoolUsage', ctypes.c_size_t),
                ('QuotaPagedPoolUsage', ctypes.c_size_t),
                ('QuotaPeakNonPagedPoolUsage', ctypes.c_size_t),
                ('QuotaNonPagedPoolUsage', ctypes.c_size_t),
                ('PagefileUsage', ctypes.c_size_t),
                ('PeakPagefileUsage', ctypes.c_size_t),
            ]

        ctypes.windll.kernel32.GetCurrentProcess.restype = ctypes.c_void_p
        ctypes.windll.psapi.GetProcessMemoryInfo.argtypes = [
            ctypes.c_void_p, ctypes.POINTER(PROCESS_MEMORY_COUNTERS), ctypes.c_uint32]
        ctypes.windll.psapi.GetProcessMemoryInfo.restype = ctypes.c_int
        pmc = PROCESS_MEMORY_COUNTERS()
        pmc.cb = ctypes.sizeof(pmc)
        ok = ctypes.windll.psapi.GetProcessMemoryInfo(
            ctypes.windll.kernel32.GetCurrentProcess(), ctypes.byref(pmc), pmc.cb)
        if ok:
            return {
                'rss_mb': round(pmc.WorkingSetSize / 1e6, 1),
                'peak_rss_mb': round(pmc.PeakWorkingSetSize / 1e6, 1),
            }
    except Exception:
        pass
    return {}


def _vram_mb():
    try:
        import subprocess

        out = subprocess.run(
            ['nvidia-smi', '--query-compute-apps=pid,used_memory',
             '--format=csv,noheader,nounits'],
            capture_output=True, text=True, timeout=5).stdout
        for line in out.splitlines():
            parts = [p.strip() for p in line.split(',')]
            if len(parts) == 2 and parts[0] == str(os.getpid()) and parts[1] not in ('[N/A]', 'N/A'):
                return {'vram_mb': round(float(parts[1]), 1)}
        # WDDM often reports per-process VRAM as [N/A]; fall back to GPU total.
        out2 = subprocess.run(
            ['nvidia-smi', '--query-gpu=memory.used', '--format=csv,noheader,nounits'],
            capture_output=True, text=True, timeout=5).stdout.strip()
        if out2:
            return {'gpu_mem_used_mb': round(float(out2.splitlines()[0]), 1)}
    except Exception:
        pass
    return {}


def record(event, **fields):
    if not enabled():
        return
    global _file
    try:
        if _file is None:
            path = os.environ.get('POC_ISLAND_BENCH_FILE', 'bench/island-load.jsonl')
            try:
                from panda3d.core import ConfigVariableString
                path = ConfigVariableString('island-load-bench-file', path).getValue()
            except Exception:
                pass
            directory = os.path.dirname(path)
            if directory:
                os.makedirs(directory, exist_ok=True)
            _file = open(path, 'a', buffering=1)
        entry = {
            'event': event,
            't': round(time.time() - _start_wall, 3),
            'pid': os.getpid(),
        }
        entry.update(fields)
        _file.write(json.dumps(entry) + '\n')
    except Exception:
        pass


def record_with_memory(event, **fields):
    if not enabled():
        return
    fields.update(_rss_mb())
    fields.update(_vram_mb())
    record(event, **fields)


def sample_frames(frames, label, **fields):
    """Summarise a list of frame dt values (seconds) as one record."""
    if not enabled() or not frames:
        return
    ordered = sorted(frames)

    def pct(p):
        idx = min(len(ordered) - 1, int(p * len(ordered)))
        return round(ordered[idx] * 1000, 2)

    record('frame_times', label=label, n=len(frames),
           p50_ms=pct(0.50), p95_ms=pct(0.95), max_ms=round(ordered[-1] * 1000, 2),
           **fields)


def start_frame_sampler(label, duration=5.0, **fields):
    """Sample frame dts for `duration` seconds via a taskMgr task."""
    if not enabled():
        return
    try:
        from direct.showbase.ShowBaseGlobal import base
        task_manager = base.taskMgr
        clock = base.clock
    except Exception:
        return
    frames = []
    state = {'t': 0.0}

    def sampler(task):
        from direct.task.Task import Task as _Task
        dt = clock.getDt()
        if dt > 0:
            frames.append(dt)
        state['t'] += dt
        if state['t'] >= duration:
            sample_frames(frames, label, **fields)
            return _Task.done
        return _Task.cont

    task_manager.add(sampler, 'islandBenchFrameSampler')
