"""Benchmark runner: every applicable pipeline on one dataset, appended to results/raw/<dataset>.jsonl (resumable)."""

from __future__ import annotations

import json
import math
import os
import statistics
import time
import traceback
from pathlib import Path

import numpy as np

from . import codecs as C

TOLS = [1e-2, 1e-3, 1e-4, 1e-5]  # max |error| <= tol * (finite data range)
ROOT = Path(__file__).resolve().parents[2]
RAW = ROOT / "results" / "raw"
DATA = ROOT / "data"


# ---------------------------------------------------------------------------------------------- timing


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


# ---------------------------------------------------------------------------------------------- errors


def errors(a: np.ndarray, b: np.ndarray, rng: float) -> dict:
    b = np.asarray(b).reshape(a.shape)
    out = {}
    if a.dtype.kind == "f":
        out["bitexact"] = bool(np.array_equal(a.view(f"u{a.itemsize}"), b.astype(a.dtype, copy=False).view(f"u{a.itemsize}")))
        fa, fb = np.isfinite(a), np.isfinite(b)
        out["nan_mismatch"] = int(np.count_nonzero(fa != fb))
        m = fa & fb
    else:
        out["bitexact"] = bool(np.array_equal(a, b))
        out["nan_mismatch"] = 0
        m = None
    if out["bitexact"]:
        out.update(maxabs=0.0, rmse=0.0, psnr=math.inf, rel_maxabs=0.0)
        return out
    x = a[m] if m is not None else a.ravel()
    y = b[m] if m is not None else b.ravel()
    if x.size == 0:
        out.update(maxabs=math.nan, rmse=math.nan, psnr=math.nan, rel_maxabs=math.nan)
        return out
    # float64 differences in chunks: keeps peak memory small on the large (>= 256 MB) datasets
    maxabs, sq, step = 0.0, 0.0, 1 << 24
    for i in range(0, x.size, step):
        d = y[i : i + step].astype(np.float64) - x[i : i + step].astype(np.float64)
        maxabs = max(maxabs, float(np.max(np.abs(d))))
        sq += float(np.dot(d, d))
    rmse = math.sqrt(sq / x.size)
    out.update(maxabs=maxabs, rmse=rmse, rel_maxabs=maxabs / rng if rng > 0 else math.inf,
               psnr=20 * math.log10(rng / rmse) if rmse > 0 and rng > 0 else math.inf)
    return out


# ---------------------------------------------------------------------------------------------- record helpers


class Writer:
    def __init__(self, dataset: str):
        RAW.mkdir(parents=True, exist_ok=True)
        self.path = RAW / f"{dataset}.jsonl"
        self.done = set()
        if self.path.exists():
            for line in self.path.read_text().splitlines():
                try:
                    r = json.loads(line)
                    self.done.add(r["id"])
                except Exception:
                    pass
        self.f = self.path.open("a")

    def has(self, rid):
        return rid in self.done

    def write(self, rec):
        rec = {k: (None if isinstance(v, float) and not math.isfinite(v) and k != "psnr" else v) for k, v in rec.items()}
        if isinstance(rec.get("psnr"), float) and math.isinf(rec["psnr"]):
            rec["psnr"] = "inf"
        self.f.write(json.dumps(rec, default=str) + "\n")
        self.f.flush()
        self.done.add(rec["id"])


def _fmt(p):
    return "" if p is None else (f"{p:.6g}" if isinstance(p, float) else str(p))


# ---------------------------------------------------------------------------------------------- pipelines


def run_lossless(a, ds, col: C.Lossless, level, w: Writer, rng, kind="lossless", row="none", row_param=None, extra=None, rid_prefix="",
                 nbytes_orig=None):
    """Lossless stage on `a` (the original array, or a lossy stage's output). Ratios are always relative to the
    original array: pass its size as nbytes_orig when `a` is a lossy stage's output of another dtype."""
    rid = f"{rid_prefix}{row}[{_fmt(row_param)}]|{col.key}[{_fmt(level)}]"
    if w.has(rid):
        return
    rec = dict(id=rid, dataset=ds, kind=kind, row=row, row_param=row_param, col=col.key, col_level=level, impl=col.impl,
               nbytes_in=int(nbytes_orig or a.nbytes), stage_nbytes=int(a.nbytes), nvalues=int(a.size))
    side = 0
    if extra:
        side = extra.pop("side_bytes", 0)
        rec.update(extra)
        if side:
            rec["side_bytes"] = side
    reason = col.accepts(a)
    if reason:
        rec["na"] = reason
        w.write(rec)
        return
    try:
        b, te = timed(col.enc, a, level)
        d, td = timed(col.dec, b, a.dtype, a.shape, level)
        exact = np.array_equal(np.asarray(d).reshape(a.shape).view(np.uint8), np.ascontiguousarray(a).view(np.uint8))
        rec.update(bytes=len(b) + side, t_enc=te, t_dec=td, stage_exact=bool(exact))
        if not exact:
            rec["error"] = "lossless stage did not round-trip exactly"
    except Exception as e:
        rec["error"] = f"{type(e).__name__}: {str(e)[:300]}"
    w.write(rec)
    return rec


def drop_records(name: str, keys: set[str]):
    """Remove records that involve any of `keys` (as lossless column, lossy row or native codec) so they are re-run."""
    p = RAW / f"{name}.jsonl"
    if not p.exists():
        return 0
    keep, n = [], 0
    for line in p.read_text().splitlines():
        try:
            r = json.loads(line)
        except Exception:
            continue
        # native/image records carry matrix-cell labels in row/col (e.g. native SZ3 sits in row "sz3-pred");
        # match those only on their own codec key, or a redo of a lossy stage would delete them
        hit = r.get("native") in keys if r.get("kind") in ("native", "image") else (r.get("col") in keys or r.get("row") in keys)
        if hit:
            n += 1
            continue
        keep.append(line)
    p.write_text("\n".join(keep) + ("\n" if keep else ""))
    return n


def run_dataset(name: str, quick: bool = False, only: set[str] | None = None, skip_slow: bool = False, novel: bool = True,
                cols: set[str] | None = None, intersect: bool = False):
    """only: keys to run. By default (redo semantics) a wanted lossy row runs against every column and every row runs
    against the wanted columns; intersect=True runs only wanted rows x wanted columns (reduced set for large arrays)."""
    meta = json.loads((DATA / f"{name}.json").read_text())
    a = np.load(DATA / f"{name}.npy", mmap_mode=None)
    rng = C.finite_range(a)
    w = Writer(name)
    L = C.build_lossless()
    R = C.build_lossy()
    N = C.build_native()
    IMG = C.build_lossy_image()

    def want(key):
        return only is None or key in only

    # 1) lossless-only row: every column, every level
    for col in L.values():
        if not want(col.key) or (skip_slow and col.key == "alp" and a.nbytes > (64 << 20)):
            continue
        for lvl in (col.levels if not quick else [col.default_level]):
            run_lossless(a, name, col, lvl, w, rng)

    # 2) lossy rows (array -> array) x CHAIN_COLUMNS
    for r in R.values():
        if intersect and not want(r.key):
            continue
        chain_cols = ([c for c in C.CHAIN_COLUMNS if want(c)] if intersect
                      else C.CHAIN_COLUMNS if want(r.key) else [c for c in C.CHAIN_COLUMNS if want(c)])
        if cols:
            chain_cols = [c for c in chain_cols if c in cols]
        if not chain_cols:
            continue
        reason = r.accepts(a)
        if reason:
            rid = f"{r.key}[]|*"
            if not w.has(rid):
                w.write(dict(id=rid, dataset=name, kind="chain", row=r.key, na=reason))
            continue
        params = select_params(a, r, rng)
        for p, tol_hits in params:
            try:
                (q, m), t_le = timed(r.enc, a, p)
                back, t_ld = timed(r.dec, q, m)
                err = errors(a, back, rng)
            except Exception as e:
                rid = f"{r.key}[{_fmt(p)}]|*"
                if not w.has(rid):
                    w.write(dict(id=rid, dataset=name, kind="chain", row=r.key, row_param=p, error=f"{type(e).__name__}: {e}"[:300]))
                continue
            extra = dict(t_lossy_enc=t_le, t_lossy_dec=t_ld, tol_hits=tol_hits, q_dtype=str(q.dtype), **err)
            if isinstance(m, dict):
                extra["row_meta"] = m
            for ck in chain_cols:
                col = L[ck]
                run_lossless(q, name, col, col.default_level, w, rng, kind="chain", row=r.key, row_param=p, extra=extra, nbytes_orig=a.nbytes)

    # 3) native integrated codecs
    for n in N.values():
        if not want(n.key):
            continue
        reason = n.accepts(a)
        if reason:
            rid = f"{n.key}[]|native"
            if not w.has(rid):
                w.write(dict(id=rid, dataset=name, kind="native", row=n.row, col=n.col, native=n.key, na=reason))
            continue
        if skip_slow and n.key in ("tthresh", "ebcc") and a.nbytes > (64 << 20):
            continue
        if n.abs_bound:
            plist = [(t * rng, [t]) for t in TOLS if t * rng > 0 and not (a.dtype.kind in "iu" and t * rng < 0.5)]
        else:
            plist = [(p, None) for p in n.grid(a)]
        for p, tol in plist:
            rid = f"{n.key}[{_fmt(p)}]|native"
            if w.has(rid):
                continue
            rec = dict(id=rid, dataset=name, kind="native", row=n.row, col=n.col, native=n.key, row_param=p, impl=n.impl,
                       nbytes_in=int(a.nbytes), nvalues=int(a.size), tol_target=tol)
            try:
                b, te = timed(n.enc, a, p)
                d, td = timed(n.dec, b, a.dtype, a.shape, p)
                rec.update(bytes=len(b), t_enc=te, t_dec=td, **errors(a, d, rng))
            except Exception as e:
                rec["error"] = f"{type(e).__name__}: {str(e)[:300]}"
            w.write(rec)

    # 3b) checkpoint 3: lossy stages from integrated codecs, re-implemented, x every chain column
    if novel:
        from . import novel as V

        V.warmup()
        for r in V.build_novel().values():
            if intersect and not want(r.key):
                continue
            chain_cols = ([c for c in C.CHAIN_COLUMNS if want(c)] if intersect
                          else C.CHAIN_COLUMNS if want(r.key) else [c for c in C.CHAIN_COLUMNS if want(c)])
            if cols:
                chain_cols = [c for c in chain_cols if c in cols]
            if not chain_cols:
                continue
            reason = r.accepts(a)
            if reason:
                rid = f"novel:{r.key}[]|*"
                if not w.has(rid):
                    w.write(dict(id=rid, dataset=name, kind="novel", row=r.key, na=reason))
                continue
            if r.abs_bound:
                params = select_params(a, r, rng)
            else:
                params = select_by_full(a, r, rng)
            for p, tol_hits in params:
                try:
                    (q, m), t_le = timed(r.enc, a, p)
                    back, t_ld = timed(r.dec, q, m)
                    err = errors(a, back, rng)
                except Exception as e:
                    rid = f"novel:{r.key}[{_fmt(p)}]|*"
                    if not w.has(rid):
                        w.write(dict(id=rid, dataset=name, kind="novel", row=r.key, row_param=p, error=f"{type(e).__name__}: {e}"[:300]))
                    continue
                for ck in chain_cols:
                    col = L[ck]
                    extra = dict(t_lossy_enc=t_le, t_lossy_dec=t_ld, tol_hits=tol_hits, q_dtype=str(q.dtype), side_bytes=len(m["side"]), **err)
                    run_lossless(q, name, col, col.default_level, w, rng, kind="novel", row=r.key, row_param=p, extra=extra, rid_prefix="novel:",
                                 nbytes_orig=a.nbytes)

    # 4) lossy image codecs on integer grids
    for key, (nm, impl, bits, grid, enc, dec, pdesc) in IMG.items():
        if not want(key):
            continue
        rid0 = f"{key}[]|native"
        if a.ndim < 2:
            if not w.has(rid0):
                w.write(dict(id=rid0, dataset=name, kind="image", native=key, row=key, col=key, na="1-D data is not an image"))
            continue
        if a.dtype.kind in "iu" and a.itemsize * 8 > bits and not (a.itemsize == 2 and bits >= 12):
            if not w.has(rid0):
                w.write(dict(id=rid0, dataset=name, kind="image", native=key, row=key, col=key, na=f"{a.dtype} does not fit a {bits}-bit image"))
            continue
        # integer grid: data already integer and fits -> use directly (after unsigned offset); else quantize to `bits`
        x2 = C.as_2d(a)
        if a.dtype.kind in "iu" and a.itemsize * 8 <= bits:
            img, back_meta = C.to_unsigned(x2)
            to_img_err = None
            step = 1.0
            lo = None
        else:
            fin = np.isfinite(x2) if x2.dtype.kind == "f" else np.ones(x2.shape, bool)
            lo, hi = float(np.min(x2[fin])), float(np.max(x2[fin]))
            levels = (1 << bits) - 1
            step = (hi - lo) / levels if hi > lo else 1.0
            q = np.rint((np.where(fin, x2, lo).astype(np.float64) - lo) / step)
            img = q.astype(np.uint8 if bits <= 8 else np.uint16)
            back_meta = None
        plist = grid
        if grid == "near":
            plist = []
            for t in TOLS:
                near = int(math.floor(t * rng / step - (0.5 if lo is not None else 0)))
                if 0 < near <= 255:
                    plist.append(near)
            plist = sorted(set(plist), reverse=True)
        for p in plist:
            rid = f"{key}[{_fmt(p)}]|native"
            if w.has(rid):
                continue
            rec = dict(id=rid, dataset=name, kind="image", row=key, col=key, native=key, row_param=p, impl=impl,
                       nbytes_in=int(a.nbytes), nvalues=int(a.size), grid_bits=bits)
            try:
                b, te = timed(enc, img, p)
                d, td = timed(dec, b)
                d = np.asarray(d).reshape(img.shape)
                if lo is None:
                    out = C.from_unsigned(d.astype(img.dtype), back_meta).reshape(a.shape)
                else:
                    out = (lo + d.astype(np.float64) * step).astype(a.dtype).reshape(a.shape)
                rec.update(bytes=len(b), t_enc=te, t_dec=td, **errors(a, out, rng))
            except Exception as e:
                rec["error"] = f"{type(e).__name__}: {str(e)[:300]}"
            w.write(rec)
    return w.path


def select_by_full(a, r, rng):
    """For non-bounded lossy stages: evaluate every grid value on the full array; keep, per tolerance, the lossiest one meeting it."""
    errs = {}
    for p in r.grid(a):
        try:
            q, m = r.enc(a, p)
            e = errors(a, r.dec(q, m), rng)
            errs[p] = e["rel_maxabs"] if e["nan_mismatch"] == 0 else math.inf
        except Exception:
            errs[p] = math.inf
    grid = r.grid(a)
    chosen = {}
    for t in TOLS:
        ok = [p for p in grid if errs[p] <= t * (1 + 1e-9)]
        if ok:
            chosen.setdefault(ok[0], []).append(t)
    return sorted(chosen.items(), key=lambda kv: grid.index(kv[0]))


def select_params(a, r: C.Lossy, rng: float):
    """For each tolerance, the lossiest parameter of row r whose own (lossy-stage) error meets it. Returns [(param, [tols])]."""
    if r.abs_bound:
        out = []
        for t in TOLS:
            eb = t * rng
            if eb <= 0 or (a.dtype.kind in "iu" and eb < 0.5):
                continue
            out.append((eb, [t]))
        return out
    grid = r.grid(a)
    if r.key in ("xbitinfo", "half"):
        return [(p, None) for p in grid]
    # sample for speed, then verify the chosen params on the full array during the run
    flat = a.ravel()
    sub = flat[:: max(1, flat.size // 2_000_000)]
    errs = {}
    for p in grid:
        try:
            q, m = r.enc(sub, p)
            e = errors(sub, r.dec(q, m), rng)
            errs[p] = e["maxabs"] if e["nan_mismatch"] == 0 else math.inf
        except Exception:
            errs[p] = math.inf
    chosen = {}
    for t in TOLS:
        ok = [p for p in grid if errs[p] <= t * rng]
        if ok:
            chosen.setdefault(ok[0], []).append(t)
    return sorted(chosen.items(), key=lambda kv: grid.index(kv[0]))
