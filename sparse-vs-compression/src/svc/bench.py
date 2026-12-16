"""Benchmark runner: every representation and component on one dataset, appended to results/raw/<dataset>.jsonl (resumable).

`timed` and the JSONL `Writer` are vendored from compression-exploration/src/cx/bench.py.
"""

from __future__ import annotations

import json
import math
import os
import shutil
import statistics
import time
import traceback
from pathlib import Path

import numpy as np

from .common import gather, scatter, uview, value_mask, workdir
from .data import load

ROOT = Path(__file__).resolve().parents[2]
RAW = ROOT / "results" / "raw"


def timed(fn, *args, slow=0.1, budget=0.3, max_reps=3):
    """Return (result, seconds). Steps slower than `slow` are timed once; faster ones are timed as the median of up to
    `max_reps` repeats (within `budget` seconds) after the first call, which serves as a warm-up."""
    t0 = time.perf_counter()
    out = fn(*args)
    t = time.perf_counter() - t0
    if t > slow:
        return out, t
    times, total = [], 0.0
    while len(times) < max_reps and total < budget:
        t0 = time.perf_counter()
        fn(*args)
        dt = time.perf_counter() - t0
        times.append(dt)
        total += dt
    return out, statistics.median(times)


class Writer:
    def __init__(self, dataset: str):
        RAW.mkdir(parents=True, exist_ok=True)
        self.path = RAW / f"{dataset}.jsonl"
        self.done = set()
        if self.path.exists():
            for line in self.path.read_text().splitlines():
                try:
                    self.done.add(json.loads(line)["id"])
                except Exception:
                    pass
        self.f = self.path.open("a")

    def has(self, rid):
        return rid in self.done

    def write(self, rec):
        rec = {k: (None if isinstance(v, float) and not math.isfinite(v) else v) for k, v in rec.items()}
        self.f.write(json.dumps(rec, default=str) + "\n")
        self.f.flush()
        self.done.add(rec["id"])


def bits_equal(a, b) -> bool:
    b = np.asarray(b)
    if b.shape != a.shape:
        if b.size != a.size:
            return False
        b = b.reshape(a.shape)
    return bool(np.array_equal(uview(a), uview(b.astype(a.dtype, copy=False))))


def _clean():
    w = workdir()
    for p in w.iterdir():
        shutil.rmtree(p) if p.is_dir() else p.unlink()


def run_reps(name, a, bg, w: Writer, reps, raw):
    for key, r in reps.items():
        rid = f"rep:{key}"
        if w.has(rid):
            continue
        base = dict(id=rid, kind="rep", dataset=name, key=key, family=r.family, sparse=r.sparse)
        why = r.accepts(a, bg)
        if why:
            w.write(dict(base, na=why))
            continue
        try:
            e, te = timed(r.enc, a, bg)
            b, td = timed(r.dec, e, a.dtype, a.shape, bg)
            ok = bits_equal(a, b)
            rec = dict(base, bytes=int(e.size), ratio=raw / e.size, enc_s=te, dec_s=td, enc_mbps=raw / te / 1e6, dec_mbps=raw / td / 1e6,
                       bitexact=ok, parts=e.parts, extra=e.extra)
            if not ok:
                bb = np.asarray(b).reshape(a.shape).astype(a.dtype, copy=False)
                diff = uview(a) != uview(bb)
                rec["mismatch_cells"] = int(diff.sum())
            w.write(rec)
            print(f"  {name:28s} {key:26s} {raw / e.size:9.2f}x  enc {te:7.3f}s dec {td:7.3f}s {'' if ok else 'NOT BIT-EXACT'}", flush=True)
        except Exception as ex:
            w.write(dict(base, error=f"{type(ex).__name__}: {ex}"[:500], tb=traceback.format_exc()[-1500:]))
            print(f"  {name:28s} {key:26s} ERROR {type(ex).__name__}: {str(ex)[:120]}", flush=True)
        finally:
            _clean()


def run_components(name, a, bg, w: Writer, raw):
    from .components import build_positions, build_values
    from .novel import build_novel_positions

    (mask_idx, t_extract) = timed(lambda: (value_mask(a, bg), *gather(a, bg)))
    mask, idx, vals = mask_idx
    if not w.has("cmp:extract"):
        w.write(dict(id="cmp:extract", kind="component", part="extract", dataset=name, key="extract", enc_s=t_extract))
    _, t_scatter = timed(lambda: scatter(a.shape, a.dtype, bg, idx, vals))
    if not w.has("cmp:scatter"):
        w.write(dict(id="cmp:scatter", kind="component", part="scatter", dataset=name, key="scatter", dec_s=t_scatter))
    for c in build_positions() + build_novel_positions():
        rid = f"pos:{c.key}"
        if w.has(rid):
            continue
        base = dict(id=rid, kind="component", part="positions", dataset=name, key=c.key)
        why = c.accepts(mask)
        if why:
            w.write(dict(base, na=why))
            continue
        try:
            b, te = timed(c.enc, mask)
            m2, td = timed(c.dec, b, mask.shape)
            ok = bool(np.array_equal(np.asarray(m2).reshape(mask.shape), mask))
            w.write(dict(base, bytes=len(b), enc_s=te, dec_s=td, bitexact=ok))
            print(f"  {name:28s} pos:{c.key:22s} {len(b):12d} B  enc {te:7.3f}s dec {td:7.3f}s {'' if ok else 'MISMATCH'}", flush=True)
        except Exception as ex:
            w.write(dict(base, error=f"{type(ex).__name__}: {ex}"[:500], tb=traceback.format_exc()[-1500:]))
            print(f"  {name:28s} pos:{c.key:22s} ERROR {ex}", flush=True)
    for c in build_values():
        rid = f"val:{c.key}"
        if w.has(rid):
            continue
        base = dict(id=rid, kind="component", part="values", dataset=name, key=c.key)
        try:
            b, te = timed(c.enc, vals)
            v2, td = timed(c.dec, b, vals.dtype, vals.size)
            ok = bool(np.array_equal(uview(np.asarray(v2, vals.dtype).reshape(-1)), uview(vals)))
            w.write(dict(base, bytes=len(b), enc_s=te, dec_s=td, bitexact=ok))
            print(f"  {name:28s} val:{c.key:22s} {len(b):12d} B  enc {te:7.3f}s dec {td:7.3f}s {'' if ok else 'MISMATCH'}", flush=True)
        except Exception as ex:
            w.write(dict(base, error=f"{type(ex).__name__}: {ex}"[:500], tb=traceback.format_exc()[-1500:]))
            print(f"  {name:28s} val:{c.key:22s} ERROR {ex}", flush=True)


def run_dataset(name: str, only: set[str] | None = None, components: bool = True, extra_reps: dict | None = None):
    from .novel import build_novel
    from .reps import build_all

    a, meta = load(name)
    bg = meta["background"]
    bg = float("nan") if bg is None else bg
    raw = a.nbytes
    w = Writer(name)
    reps = {**build_all(), **build_novel(), **(extra_reps or {})}
    if only:
        reps = {k: v for k, v in reps.items() if k in only}
    run_reps(name, a, bg, w, reps, raw)
    if components and not only:
        run_components(name, a, bg, w, raw)


def pin(cpu: int | None):
    for v in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS", "NUMBA_NUM_THREADS", "BLOSC_NTHREADS"):
        os.environ.setdefault(v, "1")
    if cpu is not None:
        os.sched_setaffinity(0, {cpu})
