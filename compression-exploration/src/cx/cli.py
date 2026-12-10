"""Command line: cx simulate | download | bench | summarize | sitedata."""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "data"


def describe(a: np.ndarray) -> dict:
    """Cheap statistics shown on the datasets page."""
    flat = a.ravel()
    fin = np.isfinite(flat) if a.dtype.kind == "f" else np.ones(flat.size, bool)
    f = flat[fin]
    sub = f[:: max(1, f.size // 1_000_000)]
    uniq = np.unique(sub)
    vals, counts = np.unique(sub, return_counts=True)
    p = counts / counts.sum()
    ent = float(-(p * np.log2(p)).sum())
    s = sub.astype(np.float64)
    ac = float(np.corrcoef(s[:-1], s[1:])[0, 1]) if s.size > 2 and s.std() > 0 else float("nan")
    return dict(
        shape=list(a.shape), dtype=str(a.dtype), nbytes=int(a.nbytes), nvalues=int(a.size),
        nan_fraction=float(1 - fin.mean()), min=float(f.min()) if f.size else None, max=float(f.max()) if f.size else None,
        mean=float(s.mean()) if s.size else None, std=float(s.std()) if s.size else None,
        distinct_in_sample=int(uniq.size), sample_entropy_bits=ent, lag1_autocorr=ac,
        zero_fraction=float((f == 0).mean()) if f.size else None,
    )


def save(name: str, a: np.ndarray, meta: dict, target: Path | None = None):
    target = target or DATA
    target.mkdir(parents=True, exist_ok=True)
    np.save(target / f"{name}.npy", np.ascontiguousarray(a))
    meta = dict(meta, name=name, stats=describe(a))
    (target / f"{name}.json").write_text(json.dumps(meta, indent=1, default=str))
    print(f"{name}: {a.dtype} {a.shape} {a.nbytes / 2**20:.1f} MiB")


def cmd_simulate(args):
    from .sim import SIMULATED

    for name, fn in SIMULATED.items():
        if args.only and name not in args.only:
            continue
        if (DATA / f"{name}.npy").exists() and not args.force:
            continue
        a, meta = fn()
        save(name, a, meta)


def cmd_download(args):
    from .real import LARGE, REAL

    target = DATA / "large" if args.large else DATA
    target.mkdir(parents=True, exist_ok=True)
    for name, fn in (LARGE if args.large else REAL).items():
        if args.only and name not in args.only:
            continue
        if (target / f"{name}.npy").exists() and not args.force:
            continue
        t0 = time.time()
        try:
            a, meta = fn()
        except Exception as e:
            print(f"{name}: FAILED {type(e).__name__}: {e}", file=sys.stderr)
            continue
        save(name, a, meta, target)
        print(f"  ({time.time() - t0:.0f} s)")


def _pin(cpu):
    try:
        os.sched_setaffinity(0, {cpu})
    except Exception:
        pass


def _bench_one(args_tuple):
    name, only, quick, cols, large = args_tuple
    from . import bench

    if large:
        bench.DATA = DATA / "large"
    t0 = time.time()
    try:
        bench.run_dataset(name, quick=quick, only=only, cols=cols, intersect=large)  # large: only listed rows x listed columns
        return name, time.time() - t0, None
    except Exception:
        import traceback

        return name, time.time() - t0, traceback.format_exc()


def _init_worker(q):
    _pin(q.get())


def cmd_bench(args):
    names = sorted(p.stem for p in (DATA / "large" if args.large else DATA).glob("*.npy"))
    if args.datasets:
        names = [n for n in names if n in args.datasets]
    only = set(args.only) if args.only else None
    if args.redo:
        from .bench import drop_records

        only = set(args.redo)
        for n in names:
            print(f"{n}: dropped {drop_records(n, only)} records involving {sorted(only)}")
    cols = set(args.cols) if args.cols else None
    jobs = [(n, only, args.quick, cols, args.large) for n in names]
    if args.workers == 1:
        _pin(args.first_cpu)
        for j in jobs:
            print(*_bench_one(j)[:2], flush=True)
        return
    import multiprocessing as mp
    from concurrent.futures import ProcessPoolExecutor

    # persistent workers, each pinned to its own core
    q = mp.Manager().Queue()
    for i in range(args.workers):
        q.put(args.first_cpu + i)
    with ProcessPoolExecutor(args.workers, initializer=_init_worker, initargs=(q,)) as ex:
        for name, dt, err in ex.map(_bench_one, jobs):
            print(f"{name}: {dt:.0f} s" + (f"\n{err}" if err else ""), flush=True)


def main(argv=None):
    os.environ.setdefault("OMP_NUM_THREADS", "1")
    os.environ.setdefault("NUMBA_NUM_THREADS", "1")
    ap = argparse.ArgumentParser(prog="cx")
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("simulate")
    s.add_argument("--only", nargs="*")
    s.add_argument("--force", action="store_true")
    s.set_defaults(fn=cmd_simulate)
    d = sub.add_parser("download")
    d.add_argument("--only", nargs="*")
    d.add_argument("--force", action="store_true")
    d.add_argument("--large", action="store_true", help="the checkpoint-4 large arrays, into data/large/")
    d.set_defaults(fn=cmd_download)
    b = sub.add_parser("bench")
    b.add_argument("--datasets", nargs="*")
    b.add_argument("--only", nargs="*", help="restrict to these codec keys")
    b.add_argument("--workers", type=int, default=1)
    b.add_argument("--first-cpu", type=int, default=0)
    b.add_argument("--quick", action="store_true")
    b.add_argument("--redo", nargs="*", help="drop existing records involving these keys, then re-run only them")
    b.add_argument("--cols", nargs="*", help="restrict the lossless columns used after lossy stages")
    b.add_argument("--large", action="store_true", help="run on data/large/ (checkpoint 4)")
    b.set_defaults(fn=cmd_bench)
    m = sub.add_parser("summarize")
    m.add_argument("--no-novel", action="store_true", help="leave out the new combinations (existing software only)")
    m.set_defaults(fn=lambda a: __import__("cx.summarize", fromlist=["main"]).main(no_novel=a.no_novel))
    args = ap.parse_args(argv)
    args.fn(args)


if __name__ == "__main__":
    main()
