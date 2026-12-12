"""Measure one reader: requests, bytes, CPU time and peak memory.

The reader runs once in the parent (warms caches / JIT, gives the result and the request log), then in a forked child
for the measurements: CPU time is the minimum over `reps` runs, memory is the growth of the child's peak RSS over
its RSS at start (the compressed object itself lives in the parent and stands in for the remote store).
"""

from __future__ import annotations

import gc
import os
import pickle
import resource
import time

from .store import RangeStore, model_time


def _rss_kb():
    with open("/proc/self/statm") as f:
        return int(f.read().split()[1]) * (os.sysconf("SC_PAGE_SIZE") // 1024)


def measure(fn, blob, reps=3):
    """fn(store) -> result.  Returns (result, metrics dict)."""
    store = RangeStore(blob)
    result = fn(store)
    m = dict(chunk_bytes=len(blob), bytes_read=store.bytes_read, requests=store.requests, rounds=store.rounds,
             t_in=model_time(store.log, "in-region"), t_remote=model_time(store.log, "remote"))
    gc.collect()
    r, w = os.pipe()
    pid = os.fork()
    if pid == 0:
        try:
            os.close(r)
            gc.collect()
            rss0 = _rss_kb()
            best = None
            peak = 0
            for i in range(reps):
                s = RangeStore(blob)
                t = time.process_time()
                out = fn(s)
                dt = time.process_time() - t
                if i == 0:
                    peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
                del out
                best = dt if best is None else min(best, dt)
            os.write(w, pickle.dumps((best, max(0, peak - rss0) / 1024)))
        finally:
            os._exit(0)
    os.close(w)
    buf = b""
    while True:
        chunk = os.read(r, 65536)
        if not chunk:
            break
        buf += chunk
    os.close(r)
    os.waitpid(pid, 0)
    cpu, mem = pickle.loads(buf) if buf else (float("nan"), float("nan"))
    m.update(cpu_s=cpu, mem_mb=mem)
    return result, m
