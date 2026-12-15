"""Summarise IslandBench JSONL recordings into per-island segment stats.

Usage: python tools/island_bench_summary.py bench/baseline3.jsonl [more.jsonl ...]
Segments per arrival (loadZoneLevel0Complete):
  teleportOutStart -> forceTeleportStart        (anim + server dispatch)
  forceTeleportStart -> interestComplete        (1s scheduled delay + network)
  interestComplete -> buildCacheData start      (generation gap; broken into
                                                  static dynamic=0 dict loads,
                                                  dynamic=1 dict loads, other)
  buildCacheData / retrieveCacheData / prepareScene (timed durations)
  teleportOutStart -> complete                  (player-visible total, if present)
"""
import json
import statistics
import sys
from collections import defaultdict


def pct(vals, p):
    if not vals:
        return None
    s = sorted(vals)
    idx = min(len(s) - 1, int(p * len(s)))
    return round(s[idx], 3)


def fmt(vals):
    if not vals:
        return "n=0"
    return "n=%d p50=%s p95=%s min=%s max=%s" % (
        len(vals), pct(vals, 0.5), pct(vals, 0.95), round(min(vals), 3), round(max(vals), 3))


def main(paths):
    events = []
    for path in paths:
        with open(path) as f:
            for line in f:
                line = line.strip()
                if line:
                    try:
                        e = json.loads(line)
                    except ValueError:
                        continue
                    e['_file'] = path
                    events.append(e)
    # group consecutive events per pid then segment by arrivals
    by_pid = defaultdict(list)
    for e in events:
        by_pid[e.get('pid')].append(e)

    arrivals = []
    for pid, evs in by_pid.items():
        last_out = last_force = last_interest = None
        window_start = 0
        for i, e in enumerate(evs):
            kind = e['event']
            if kind == 'teleportOutStart':
                last_out = e['t']
            elif kind == 'forceTeleportStart':
                last_force = e['t']
            elif kind == 'teleportAddInterestComplete':
                last_interest = e['t']
            elif kind == 'loadZoneLevel0Complete':
                build = None
                retr = None
                prep = None
                for b in reversed(evs[window_start:i + 1]):
                    if b['event'] == 'buildCacheData' and build is None:
                        build = b
                    elif b['event'] == 'retrieveCacheData' and retr is None:
                        retr = b
                    elif b['event'] == 'prepareScene' and prep is None:
                        prep = b
                    if build and retr and prep:
                        break
                seg = {'island': e.get('island'), 'path': e.get('path'),
                       'rss_mb': e.get('rss_mb'), 'peak_rss_mb': e.get('peak_rss_mb'),
                       'gpu_mem_used_mb': e.get('gpu_mem_used_mb'), 'file': e['_file']}
                if last_out is not None and last_force is not None:
                    seg['out_to_force'] = round(last_force - last_out, 3)
                if last_force is not None and last_interest is not None:
                    seg['force_to_interest'] = round(last_interest - last_force, 3)
                if build is not None:
                    bstart = build['t'] - build.get('seconds', 0)
                    seg['build_seconds'] = build.get('seconds')
                    if last_interest is not None:
                        seg['generation_gap'] = round(bstart - last_interest, 3)
                        # break gap into dict loads between interest and build start
                        s0 = s1 = 0.0
                        for b in evs:
                            if last_interest <= b['t'] <= bstart and b['event'] == 'loadObjectDict':
                                if b.get('dynamic') == 0:
                                    s0 += b.get('seconds', 0)
                                elif b.get('dynamic') == 1:
                                    s1 += b.get('seconds', 0)
                        seg['gap_static_dict'] = round(s0, 3)
                        seg['gap_dynamic_dict'] = round(s1, 3)
                        seg['gap_other'] = round(seg['generation_gap'] - s0 - s1, 3)
                if retr is not None:
                    seg['retrieve_seconds'] = retr.get('seconds')
                if prep is not None:
                    seg['prepare_seconds'] = prep.get('seconds')
                if last_out is not None:
                    seg['visible_total'] = round(e['t'] - last_out, 3)
                if last_interest is not None:
                    seg['interest_to_complete'] = round(e['t'] - last_interest, 3)
                arrivals.append(seg)
                last_out = last_force = last_interest = None
                window_start = i + 1

    keys = ['out_to_force', 'force_to_interest', 'generation_gap', 'gap_static_dict',
            'gap_dynamic_dict', 'gap_other', 'build_seconds', 'retrieve_seconds',
            'prepare_seconds', 'visible_total', 'interest_to_complete']
    islands = sorted(set(a['island'] or '' for a in arrivals))
    for isl in islands:
        group = [a for a in arrivals if (a['island'] or '') == isl]
        print("\n== %s (n=%d, paths=%s) ==" % (isl or '(unnamed/tutorial)', len(group),
                                             sorted(set(str(a['path']) for a in group))))
        for k in keys:
            vals = [a[k] for a in group if a.get(k) is not None]
            if vals:
                print("  %-22s %s" % (k, fmt(vals)))
        rss = [a['rss_mb'] for a in group if a.get('rss_mb')]
        peak = [a['peak_rss_mb'] for a in group if a.get('peak_rss_mb')]
        gpu = [a['gpu_mem_used_mb'] for a in group if a.get('gpu_mem_used_mb')]
        if rss:
            print("  rss_mb                 p50=%s max=%s" % (pct(rss, 0.5), round(max(rss), 1)))
        if peak:
            print("  peak_rss_mb            max=%s" % round(max(peak), 1))
        if gpu:
            print("  gpu_mem_used_mb(total) p50=%s max=%s" % (pct(gpu, 0.5), round(max(gpu), 1)))

    frames = [e for e in events if e['event'] == 'frame_times']
    if frames:
        print("\n== post-load frame times ==")
        for isl in sorted(set(f.get('island') or '' for f in frames)):
            g = [f for f in frames if (f.get('island') or '') == isl]
            print("  %-20s n=%d p50_ms=%s p95_ms=%s" % (
                isl or '(unnamed)', len(g),
                pct([f['p50_ms'] for f in g], 0.5), pct([f['p95_ms'] for f in g], 0.5)))


if __name__ == '__main__':
    if len(sys.argv) < 2:
        print(__doc__)
        sys.exit(1)
    main(sys.argv[1:])
