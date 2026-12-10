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


def timed(fn, *args, budget=0.5, max_reps=3):
    """Return (result, median seconds). The first call is a warm-up unless it is slow (> budget/2)."""
    t0 = time.perf_counter()
    out = fn(*args)
    t = time.perf_counter() - t0
    if t > budget / 2:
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
    d = y.astype(np.float64) - x.astype(np.float64)
    if d.size == 0:
        out.update(maxabs=math.nan, rmse=math.nan, psnr=math.nan, rel_maxabs=math.nan)
        return out
    maxabs = float(np.max(np.abs(d)))
    rmse = float(np.sqrt(np.mean(d * d)))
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


def run_lossless(a, ds, col: C.Lossless, level, w: Writer, rng, kind="lossless", row="none", row_param=None, extra=None):
    rid = f"{row}[{_fmt(row_param)}]|{col.key}[{_fmt(level)}]"
    if w.has(rid):
        return
    rec = dict(id=rid, dataset=ds, kind=kind, row=row, row_param=row_param, col=col.key, col_level=level, impl=col.impl,
               nbytes_in=int(a.nbytes), nvalues=int(a.size))
    if extra:
        rec.update(extra)
    reason = col.accepts(a)
    if reason:
        rec["na"] = reason
        w.write(rec)
        return
    try:
        b, te = timed(col.enc, a, level)
        d, td = timed(col.dec, b, a.dtype, a.shape, level)
        exact = np.array_equal(np.asarray(d).reshape(a.shape).view(np.uint8), np.ascontiguousarray(a).view(np.uint8))
        rec.update(bytes=len(b), t_enc=te, t_dec=td, stage_exact=bool(exact))
        if not exact:
            rec["error"] = "lossless stage did not round-trip exactly"
    except Exception as e:
        rec["error"] = f"{type(e).__name__}: {str(e)[:300]}"
    w.write(rec)
    return rec


def run_dataset(name: str, quick: bool = False, only: set[str] | None = None, skip_slow: bool = False):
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
        if not want(r.key):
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
            for ck in C.CHAIN_COLUMNS:
                col = L[ck]
                run_lossless(q, name, col, col.default_level, w, rng, kind="chain", row=r.key, row_param=p, extra=extra)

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
