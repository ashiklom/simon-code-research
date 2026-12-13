"""Ideas from the literature review: four more formats / baselines and four more analyses.

Formats
  co-msb    leading-bit bins + inverted index (ALACRITY, positional SMAs)             -> co/msb.py
  co-wbp    wavelet sub-bands x bit planes with an error table (idx2, progressive MGARD) -> co/wbp.py
  co-zpyr   co-block with a min/max pyramid and tile-major layout (idx2, SMAs)         -> co/zpyr.py
  zlib-idx  stock zlib with full-flush restart points + sidecar index (Penard et al.) -> probes/zlibidx.py

Analyses (all on the request log of the instrumented store; nothing here touches a network)
  agg        aggregates with predicates (count / sum where value in [a, b]) from summaries, with bounds (SMAs)
  zpyr       value filters that drill down a zone-map pyramid vs one flat block index
  zlib       sub-chunk windows from a stock codec
  planner    error-target planner from header metadata (progressive MGARD) + rate-distortion ladders
  tasks      task error vs bytes for resolution, precision and mixed reads (Hoang et al. 2019)
  placement  table of contents at the front, at the end, or in a sidecar (Parquet, seekable zstd, chunk indexes)

Writes results/lit.json (and the site copy).
"""

from __future__ import annotations

import json
import time
import warnings
import zlib
from pathlib import Path

import numpy as np

from . import data
from .co import block, hist, msb, planes, wavelet, wbp, zpyr
from .probes import zlibidx
from .store import RangeStore, Reader, model_time
from .util import Container

ROOT = Path(__file__).resolve().parents[2]
RES = ROOT / "results"
SITE = ROOT / "site" / "public" / "data"
FIRST = 16384


def frange(a):
    x = a.astype(np.float64)
    f = x[np.isfinite(x)]
    return float(f.max() - f.min()) if f.size else 1.0


def run(blob, fn, first=FIRST):
    s = RangeStore(blob)
    out = fn(Reader(s, first=first))
    return out, metrics(s.log, len(blob), s)


def metrics(log, size, s=None):
    return dict(chunk_bytes=size, bytes_read=sum(n for _, n, _ in log), requests=len(log), rounds=len({r for _, _, r in log}),
                t_in=model_time(log, "in-region"), t_remote=model_time(log, "remote"))


def queries(a):
    x = a.astype(np.float64)
    fin = x[np.isfinite(x)]
    if a.dtype == np.uint8:
        vals, cnt = np.unique(a, return_counts=True)
        o = np.argsort(cnt)
        pick = [vals[o[-1]], vals[o[len(o) // 2]], vals[o[0]]]
        return [(f"= class {int(v)} ({['common', 'median', 'rarest'][i]})", float(v), float(v)) for i, v in enumerate(pick)]
    q = lambda p: float(np.quantile(fin, p))
    return [(">= q99.9", q(0.999), np.inf), (">= q99", q(0.99), np.inf), (">= q90", q(0.9), np.inf), ("q25 to q75", q(0.25), q(0.75)), ("<= q1", -np.inf, q(0.01))]


# ------------------------------------------------------------------------------------------------ table helpers


def _table_est(lo, hi, cnt, sm, valid, a, b):
    """Bounds and uniform-spread estimate of count and sum in [a, b] from per-bin lo, hi, count, sum."""
    ok = valid & (lo <= b) & (hi >= a)
    inside = ok & (lo >= a) & (hi <= b)
    edge = ok & ~inside
    n0, s0 = float(cnt[inside].sum()), float(sm[inside].sum())
    ne = cnt[edge].astype(np.float64)
    elo, ehi = np.maximum(lo[edge], a), np.minimum(hi[edge], b)
    width = hi[edge] - lo[edge]
    with np.errstate(invalid="ignore", divide="ignore"):
        frac = np.where(width > 0, (ehi - elo) / width, 1.0)
    return dict(n_lo=n0, n_hi=n0 + ne.sum(), s_lo=s0 + float((ne * np.minimum(0.0, elo)).sum()), s_hi=s0 + float((ne * np.maximum(0.0, ehi)).sum()),
                n_est=n0 + float((ne * frac).sum()), s_est=s0 + float((ne * frac * (elo + ehi) / 2).sum()), edge_bins=int(edge.sum()), bins=int(valid.sum()))


def hist_table(reader, a, b):
    t = hist.Table(Container(reader))
    return _table_est(t.lo, t.hi, t.cnt, t.sum, t.valid, a, b)


def msb_table(reader, a, b):
    t = msb.Table(reader)
    return _table_est(t.lo, t.hi, t.cnt, t.sum, t.valid, a, b)


def block_agg(reader, a, b, exact=True):
    """Small-materialized-aggregate logic on co-block's front index: blocks wholly inside the range contribute their
    valid count and mean, blocks that straddle it are read (exact=True) or bounded."""
    f = block.Front(reader, means=True)
    lo, hi = f.bounds()
    mean = f.block_means()
    nv = f.nvalid.astype(np.float64)
    ok = (nv > 0) & (lo <= b) & (hi >= a)
    inside = ok & (lo >= a) & (hi <= b)
    edge = np.flatnonzero(ok & ~inside)
    n, s = float(nv[inside].sum()), float((mean[inside] * nv[inside]).sum())
    out = dict(n_lo=n, n_hi=n + float(nv[edge].sum()), blocks=int((nv > 0).sum()), edge_blocks=int(edge.size), inside_blocks=int(inside.sum()))
    if not exact:
        return out
    v = f.to_value(f.read_blocks(edge)).astype(np.float64)
    valid = np.ones(v.shape, bool)
    if f.m["has_nan"] and edge.size:
        f.c.fetch(["mask"])
        H, W = f.m["shape"]
        from .util import zd

        mask = np.unpackbits(np.frombuffer(zd(f.c.get("mask")), np.uint8))[: H * W].astype(bool).reshape(H, W)
        valid = ~block._blocks(mask)[edge]
    k = (v >= a) & (v <= b) & valid
    out.update(n=n + float(k.sum()), s=s + float(v[k].sum()))
    return out


# ------------------------------------------------------------------------------------------------ formats + agg


def run_agg(name, a, out_formats, out_agg):
    raw = a.nbytes
    t = time.process_time()
    blobs = {}
    for key, enc in [("co-msb", lambda: msb.encode(a)), ("co-msb-256", lambda: msb.encode(a, 256)), ("co-hist", lambda: hist.encode(a)), ("co-block", lambda: block.encode(a, 0.0))]:
        t = time.process_time()
        blobs[key] = enc()
        out_formats.append(dict(dataset=name, format=key, bytes=len(blobs[key]), raw=raw, enc_s=time.process_time() - t))
    d = msb.decode(Reader(RangeStore(blobs["co-msb"])))
    assert np.array_equal(d, a, equal_nan=True)
    x = a.astype(np.float64)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        for qname, lo, hi in queries(a):
            k = (x >= lo) & (x <= hi)
            n_true, s_true = float(k.sum()), float(x[k].sum())
            base = dict(dataset=name, query=qname, n_true=n_true, s_true=s_true, raw=raw, n_valid=float(np.isfinite(x).sum()))

            def rec(method, key, m, **kw):
                out_agg.append(dict(base, method=method, format=key, **m, **kw))

            for key in ("co-msb", "co-msb-256", "co-hist"):
                fn = msb_table if key.startswith("co-msb") else hist_table
                r, m = run(blobs[key], lambda rd, fn=fn: fn(rd, lo, hi))
                tol = 1e-9 * max(abs(s_true), 1.0)
                assert r["n_lo"] <= n_true <= r["n_hi"] and r["s_lo"] - tol <= s_true <= r["s_hi"] + tol, (name, qname, key, r, n_true, s_true)
                rec("table only (bounds + estimate)", key, m, **r)
            for key in ("co-msb", "co-msb-256"):
                (n, s), m = run(blobs[key], lambda rd: msb.aggregate(rd, lo, hi))
                assert n == n_true, (name, qname, n, n_true)
                rec("table + low bits of edge bins (exact)", key, m, n=n, s=s)
                p, m = run(blobs[key], lambda rd: msb.where(rd, lo, hi))
                assert p.size == n_true
                rec("positions of matches (exact)", key, m, n=float(p.size))
            r, m = run(blobs["co-block"], lambda rd: block_agg(rd, lo, hi, exact=False))
            assert r["n_lo"] <= n_true <= r["n_hi"]
            rec("front index only (bounds)", "co-block", m, **r)
            r, m = run(blobs["co-block"], lambda rd: block_agg(rd, lo, hi))
            assert r["n"] == n_true, (name, qname, r["n"], n_true)
            rec("front index + edge blocks", "co-block", m, **r)
            for key in ("co-hist", "co-block", "co-msb"):
                m = metrics([(0, len(blobs[key]), 1)], len(blobs[key]))
                rec("full read", key, m, n=n_true, s=s_true)


# ------------------------------------------------------------------------------------------------ zone-map pyramid


def run_zpyr(name, a, size, out_formats, out_z):
    raw = a.nbytes
    x = a.astype(np.float64)
    blobs = {"co-block": block.encode(a, 0.0)}
    tiles = [t for t in (32, 64, 128) if a.shape[0] % t == 0 and a.shape[1] % t == 0]  # shapes are multiples of 64
    for tile in tiles:
        t = time.process_time()
        blobs[f"co-zpyr-{tile}"] = zpyr.encode(a, 0.0, tile)
        out_formats.append(dict(dataset=name, size=size, format=f"co-zpyr-{tile}", bytes=len(blobs[f"co-zpyr-{tile}"]), raw=raw, enc_s=time.process_time() - t,
                                ref_bytes=len(blobs["co-block"])))
    xb = block._blocks(np.where(np.isfinite(x), x, np.nan))
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        for qname, lo, hi in queries(a):
            k = (x >= lo) & (x <= hi)
            n_true = int(k.sum())
            hit_blocks = int(((xb >= lo) & (xb <= hi)).any(1).sum())
            base = dict(dataset=name, size=size, query=qname, n_true=n_true, hit_blocks=hit_blocks, n_blocks=int(xb.shape[0]), raw=raw)
            (n, cand, need), m = run(blobs["co-block"], lambda rd: block.find(rd, lo, hi))
            assert n == n_true or block.Front(Reader(RangeStore(blobs["co-block"]))).m["has_nan"]
            out_z.append(dict(base, format="co-block", method="flat index, min + width bounds", blocks_cand=cand, blocks_read=need, **m))
            for tile in tiles:
                key = f"co-zpyr-{tile}"
                for lv, label in ((("chunk", "tile", "block"), "pyramid: chunk, tile, block"), (("chunk", "block"), "flat index, exact min/max")):
                    if lv == ("chunk", "block") and tile != 64:
                        continue
                    (n, info), m = run(blobs[key], lambda rd: zpyr.count(rd, lo, hi, lv))
                    assert n == n_true, (name, qname, key, n, n_true)
                    out_z.append(dict(base, format=key, method=label, **info, **m))


# ------------------------------------------------------------------------------------------------ zlib restart points


def run_zlib(name, a, size, out_z):
    raw = a.nbytes
    H, W = a.shape
    plain = zlib.compress(a.tobytes(), 6)
    cb = block.encode(a, 0.0)
    for shuffle in (False, True):
        for rows in (0, 16, 64, 256):
            t = time.process_time()
            blob, side, meta = zlibidx.encode(a, rows, shuffle)
            te = time.process_time() - t
            rec = dict(dataset=name, size=size, shuffle=shuffle, rows=rows, bytes=len(blob), side_bytes=len(side), plain_bytes=len(plain), raw=raw, enc_s=te)
            if rows:
                # zran-style alternative: keep the stream as is and store the 32 KB window before each access point
                rb = a.tobytes() if not shuffle else None
                if rb is not None:
                    pts = [y * a[0].nbytes for y in range(rows, H, rows)]
                    rec["zran_side_bytes"] = int(sum(len(zlib.compress(rb[max(0, p - 32768) : p], 6)) + 16 for p in pts))
            for wname, (y0, h) in (("64-row band", (H // 2, 64)), ("128 x 128 window", (H // 2, 128))):
                if not rows:
                    m = metrics([(0, len(blob), 1)], len(blob))
                    rec[wname] = dict(cached=m, cold=m)
                    continue
                sd, ss = RangeStore(blob), RangeStore(side)
                xw = zlibidx.window_rows(Reader(sd, first=0), Reader(ss, first=0), meta, y0, h)
                assert np.array_equal(xw, a[y0 : y0 + h], equal_nan=a.dtype.kind == "f")
                md = metrics(sd.log, len(blob))
                cold = dict(md)
                for kk, v in metrics(ss.log, len(side)).items():
                    if kk != "chunk_bytes":
                        cold[kk] = cold[kk] + v
                rec[wname] = dict(cached=md, cold=cold)
            out_z.append(rec)
    for wname, (y0, h, w) in (("64-row band", (H // 2, 64, W)), ("128 x 128 window", (H // 2, 128, 128))):
        xw, m = run(cb, lambda rd: block.window(rd, y0, (W - w) // 2, h, w))
        out_z.append(dict(dataset=name, size=size, format="co-block", window=wname, bytes=len(cb), raw=raw, **m))


# ------------------------------------------------------------------------------------------------ planner + tasks


def task_errors(xh, a, rng):
    x = a.astype(np.float64)
    out = dict(rmse=float(np.sqrt(np.mean((xh - x) ** 2)) / rng), maxerr=float(np.abs(xh - x).max() / rng))
    lo, hi = float(x.min()), float(x.max())
    edges = np.linspace(lo, hi, 65)
    p = np.histogram(x, edges)[0] / x.size
    q = np.histogram(np.clip(xh, lo, hi), edges)[0] / x.size
    out["hist"] = float(0.5 * np.abs(p - q).sum())
    gy, gx = np.gradient(x)
    g = np.hypot(gx, gy)
    hy, hx = np.gradient(xh)
    out["grad"] = float(np.sqrt(np.mean((np.hypot(hx, hy) - g) ** 2)) / max(np.sqrt(np.mean(g * g)), 1e-30))
    thr = float(np.median(x))
    out["contour"] = float(np.mean((x > thr) != (xh > thr)))
    H, W = x.shape
    r = lambda v: v.reshape(H // 32, 32, W // 32, 32).mean((1, 3))
    out["regional"] = float(np.sqrt(np.mean((r(xh) - r(x)) ** 2)) / rng)
    return out


PLAN_DS = ["sim_temp_f32", "sim_precip_f32", "real_era5_t2m_f32", "real_era5_tp_f32", "real_dem_f32", "wc_fronts_f32", "sim_photon_u16", "sim_reflectance_u16",
           "real_s2_b04_u16", "real_goes_rad_i16"]
RMSE_T = [3e-2, 1e-2, 3e-3, 1e-3, 3e-4, 1e-4]
MAX_T = [1e-1, 3e-2, 1e-2, 3e-3, 1e-3]
REL_EB = 1e-5


def run_planner(name, a, out_plan, out_curves):
    raw = a.nbytes
    rng = frange(a)
    isf = a.dtype.kind == "f"
    eb = REL_EB * rng if isf else 0.0
    ref = {}
    for kern in ("haar", "53"):
        t = time.process_time()
        b = wbp.encode(a, eb, kern)
        te = time.process_time() - t
        ref[kern] = len(wavelet.encode(a, eb, kern))
        w = wbp.WBP(Reader(RangeStore(b)))
        full = {k: 0 for k in range(1, w.K + 1)}
        none = {k: w.P[k] for k in range(1, w.K + 1)}
        base = dict(dataset=name, kernel=kern, raw=raw, bytes=len(b), co_wavelet_bytes=ref[kern], enc_s=te, eb_rel=eb / rng)

        def point(cut, ladder, label, pred=None):
            xh = w.decode(cut)
            e = task_errors(xh, a, rng)
            pr = w.predict(cut)
            out_curves.append(dict(base, ladder=ladder, label=label, read=w.nbytes(cut) / raw, pred_rmse=pr[0] / rng, pred_max=pr[1] / rng, **e))
            return e

        res = []
        for L in range(w.K, -1, -1):  # resolution only: levels finer than L not read, others in full
            cut = {k: (0 if k > L else w.P[k]) for k in range(1, w.K + 1)}
            res.append((cut, point(cut, "resolution", f"{2**L}x overview")))
        prec = []
        for t_ in range(max(w.P.values()), -1, -1):  # precision only: the same number of planes dropped everywhere
            cut = {k: min(t_, w.P[k]) for k in range(1, w.K + 1)}
            prec.append((cut, point(cut, "precision (wavelet planes)", f"{t_} planes dropped")))
        _, steps = w.plan(0.0)
        pick = np.unique(np.geomspace(1, len(steps), 24).astype(int) - 1)
        for i in pick:
            point(steps[i][3], "mixed (greedy planner)", f"step {i}")
        # planner at targets: what the header predicts, what is read, what comes out
        for kind, targets in (("rmse", RMSE_T), ("max", MAX_T)):
            for tg in targets:
                s = RangeStore(b)
                ww = wbp.WBP(Reader(s))
                cut, _ = ww.plan(tg * rng, kind)
                xh = ww.decode(cut)
                act = (float(np.sqrt(np.mean((xh - a) ** 2))), float(np.abs(xh - a).max()))
                pr = ww.predict(cut)
                m = metrics(s.log, len(b))

                def oracle(ladder):
                    ok = [w.nbytes(c) for c, e in ladder if e[kind if kind == "rmse" else "maxerr"] <= tg]
                    return min(ok) / raw if ok else None

                out_plan.append(dict(base, kind=kind, target=tg, pred=pr[0 if kind == "rmse" else 1] / rng, actual=act[0 if kind == "rmse" else 1] / rng,
                                     actual_rmse=act[0] / rng, actual_max=act[1] / rng, met=bool(act[0 if kind == "rmse" else 1] <= tg * rng * (1 + 1e-9)),
                                     read=m["bytes_read"] / raw, rounds=m["rounds"], t_remote=m["t_remote"], oracle_resolution=oracle(res), oracle_precision=oracle(prec),
                                     full=w.nbytes(full) / raw))
    # co-planes (4-bit planes of the raw values, lossless file): precision ladder on the original bits
    b = planes.encode(a, 4)
    c = Container(Reader(RangeStore(b)))
    for k in range(1, c.meta["nplanes"] + 1):
        xh = planes.decode(Reader(RangeStore(b)), k).astype(np.float64)
        e = task_errors(xh, a, rng)
        nb = c.base + sum(c.index[f"plane{j}"][1] for j in range(k))
        out_curves.append(dict(dataset=name, kernel="", raw=raw, bytes=len(b), ladder="precision (co-planes, 4-bit)", label=f"{4 * k} bits", read=nb / raw, **e))


# ------------------------------------------------------------------------------------------------ index placement


class RecReader(Reader):
    def __init__(self, store, first=FIRST):
        self.calls = []
        super().__init__(store, first)

    def fetch_many(self, ranges):
        self.calls.append([(int(o), int(n)) for o, n in ranges])
        super().fetch_many(ranges)


def _split_by_section(o, n, secs):
    out = []
    for name, so, sn in secs:
        a0, a1 = max(o, so), min(o + n, so + sn)
        if a1 > a0:
            out.append((name, a0 - so, a1 - a0))
    return out


def replay(calls, blob_len, base, secs, layout, S=FIRST):
    """Replay a reader's logical accesses with the table of contents (the container header) elsewhere.
    secs: [(name, absolute offset in the front layout, length)].  Returns metrics."""
    L = blob_len - base  # bytes of sections
    order = secs if layout != "footer-rev" else secs[::-1]
    newoff, p = {}, 0
    for name, _, n in order:
        newoff[name] = p
        p += n
    body_calls = []
    for call in calls:
        rs = []
        for o, n in call:
            if o + n <= base:
                continue  # header bytes: acquired by the layout's own first step
            for name, off, ln in _split_by_section(max(o, base), o + n - max(o, base), secs):
                rs.append((newoff[name] + off, ln))
        if rs:
            body_calls.append(rs)
    if layout == "front":
        s = RangeStore(bytes(blob_len))
        r = Reader(s, first=S)
        if base > S:
            r.read(0, base)
        for rs in body_calls:
            r.fetch_many([(o + base, n) for o, n in rs])
        return metrics(s.log, blob_len)
    if layout in ("footer", "footer-rev"):
        size = blob_len + 8
        s = RangeStore(bytes(size))
        r = Reader(s, first=0)
        k = min(S, size)
        r._add(size - k, s.get(size - k, k))  # suffix range request: no need to know the size
        if base + 8 > k:
            r.read(L, base + 8)
        for rs in body_calls:
            r.fetch_many(rs)
        return metrics(s.log, size)
    if layout in ("sidecar", "sidecar-cached"):
        s = RangeStore(bytes(L))
        r = Reader(s, first=0)
        for rs in body_calls:
            r.fetch_many(rs)
        log = list(s.log)
        if layout == "sidecar":
            log = [(0, base, 1)] + [(o, n, rr + 1) for o, n, rr in log]
        return metrics(log, L)
    raise ValueError(layout)


PLACE_DS = ["sim_temp_f32", "real_era5_t2m_f32", "real_era5_tp_f32", "real_dem_f32", "real_s2_b04_u16", "real_goes_rad_i16"]
LAYOUTS = ["front", "footer", "footer-rev", "sidecar", "sidecar-cached"]


def run_placement(name, a, size, out_p):
    rng = frange(a)
    isf = a.dtype.kind == "f"
    eb = 1e-3 * rng if isf else 0.0
    H, W = a.shape
    x = a.astype(np.float64)
    q999 = float(np.quantile(x[np.isfinite(x)], 0.999))
    q99 = float(np.quantile(x[np.isfinite(x)], 0.99))
    cases = [
        ("co-planes", lambda: planes.encode(a, 8), "reduced precision (top byte plane)", lambda r: planes.decode(r, 1)),
        ("co-hist", lambda: hist.encode(a), "statistics (bin table)", lambda r: hist.stats(r)),
        ("co-block", lambda: block.encode(a, 0.0), "statistics (front index)", lambda r: block.stats(r)),
        ("co-block", None, "8x overview (block means)", lambda r: block.overview(r, 8)),
        ("co-block", None, "128 x 128 window", lambda r: block.window(r, H // 2, W // 2, 128, 128)),
        ("co-wavelet", lambda: wavelet.encode(a, eb, "haar"), "8x overview (low-pass band)", lambda r: wavelet.overview(r, 3)),
        ("co-wavelet", None, "statistics (coarsest band + energy)", lambda r: wavelet.stats(r)),
        ("co-msb", lambda: msb.encode(a), "count + sum >= q99 (exact)", lambda r: msb.aggregate(r, q99, np.inf)),
        ("co-zpyr", lambda: zpyr.encode(a, 0.0, 64), "count >= q99.9 (exact)", lambda r: zpyr.count(r, q999, np.inf)),
        ("co-wbp", lambda: wbp.encode(a, 1e-5 * rng if isf else 0.0, "haar"), "planned read, RMSE 1e-3 x range", lambda r: (lambda w: w.decode(w.plan(1e-3 * rng)[0]))(wbp.WBP(r))),
    ]
    blob = None
    for key, enc, use, fn in cases:
        if enc is not None:
            blob = enc()
        s = RangeStore(blob)
        rr = RecReader(s)
        fn(rr)
        c = Container(Reader(RangeStore(blob), first=0))
        secs = [(nm, off, n) for nm, (off, n) in c.index.items()]
        rows = {}
        for lay in LAYOUTS:
            rows[lay] = replay(rr.calls, len(blob), c.base, secs, lay)
        actual = metrics(s.log, len(blob))
        assert rows["front"]["rounds"] == actual["rounds"] and rows["front"]["bytes_read"] == actual["bytes_read"], (key, use, rows["front"], actual)
        out_p.append(dict(dataset=name, size=size, format=key, usecase=use, chunk_bytes=len(blob), header_bytes=c.base, raw=a.nbytes, layouts=rows))


# ------------------------------------------------------------------------------------------------ main


def clean(o):
    """JSON-safe: numpy scalars to Python, non-finite floats to null, floats to 5 significant digits."""
    if isinstance(o, dict):
        return {str(k): clean(v) for k, v in o.items()}
    if isinstance(o, (list, tuple)):
        return [clean(v) for v in o]
    if isinstance(o, (bool, np.bool_)):
        return bool(o)
    if isinstance(o, (int, np.integer)):
        return int(o)
    if isinstance(o, (float, np.floating)):
        return float(f"{float(o):.5g}") if np.isfinite(o) else None
    return o


SECTIONS = ("agg", "zpyr", "zlib", "placement", "plan")


def main(only=None):
    """only: subset of SECTIONS to re-run; the other sections are kept from the existing results/lit.json."""
    only = set(only or SECTIONS)
    keys = dict(agg=("formats", "agg"), zpyr=("zpyr_formats", "zpyr"), zlib=("zlib",), placement=("placement",), plan=("plan", "curves"))
    old = json.loads((RES / "lit.json").read_text()) if only != set(SECTIONS) else {}
    out = {k: ([] if sec in only else old[k]) for sec, ks in keys.items() for k in ks}
    names = data.available()
    for name in names:
        print(name, flush=True)
        a = data.load(name, "small")
        if "agg" in only:
            run_agg(name, a, out["formats"], out["agg"])
        for size in ("small", "large"):
            if not only & {"zpyr", "zlib"} and not (name in PLACE_DS and "placement" in only):
                continue
            al = a if size == "small" else data.load(name, "large")
            if "zpyr" in only:
                run_zpyr(name, al, size, out["zpyr_formats"], out["zpyr"])
            if "zlib" in only:
                run_zlib(name, al, size, out["zlib"])
            if name in PLACE_DS and "placement" in only:
                run_placement(name, al, size, out["placement"])
        if name in PLAN_DS and "plan" in only:
            run_planner(name, a, out["plan"], out["curves"])
    txt = json.dumps(clean(out), separators=(",", ":"))
    (RES / "lit.json").write_text(txt)
    SITE.mkdir(parents=True, exist_ok=True)
    (SITE / "lit.json").write_text(txt)
    print("wrote", RES / "lit.json", len(txt) // 1024, "KB")
