"""Benchmark: every use case, on every chunk, with four strategies.

A  full read            read the whole object, decode, compute
B  explicit sidecar     stored overview pyramid / statistics / min-max zone map (extra storage)
C  partial, stock codec Phase 1 readers
D  partial, co-* codec  Phase 2 readers

Records go to results/raw/<dataset>.<size>.jsonl (one JSON object per line).
"""

from __future__ import annotations

import json
import time
import warnings
from pathlib import Path

import numpy as np

from . import data
from .co import block, hist, levels, planes, wavelet
from .encodings import E
from .measure import measure
from .probes import bloscfmt, bytestream as bs, others, pcofmt
from .store import RangeStore, Reader

RAW = Path(__file__).resolve().parents[2] / "results" / "raw"
FIRST = 16384
REL_EB = 1e-3
FULL_KEYS = ["pcodec", "shuffle-zstd-le", "sz3", "zfp-acc", "j2k", "j2k-q16", "co-planes", "co-hist", "co-block", "co-levels", "co-wavelet-haar", "co-wavelet-53",
             "co-block-eb", "co-levels-eb", "co-wavelet-haar-eb", "co-wavelet-53-eb"]


def R(store, first=FIRST):
    return Reader(store, first=first)


def read_all(store):
    return store.get(0, store.size)


# ---- truth ---------------------------------------------------------------------------------------------------------------


def block_mean(a, f):
    x = a.astype(np.float64)
    H, W = x.shape
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        return np.nanmean(x.reshape(H // f, f, W // f, f), axis=(1, 3))


def true_stats(a):
    x = a.astype(np.float64)
    return dict(mean=float(np.nanmean(x)), sd=float(np.nanstd(x)), min=float(np.nanmin(x)), max=float(np.nanmax(x)), n_valid=int(np.isfinite(x).sum()))


def frange(a):
    x = a.astype(np.float64)
    return float(np.nanmax(x) - np.nanmin(x)) or 1.0


# ---- error metrics --------------------------------------------------------------------------------------------------------


def err_array(est, truth, rng):
    est, truth = np.asarray(est, np.float64), np.asarray(truth, np.float64)
    if est.shape != truth.shape:
        return dict(shape_mismatch=[list(est.shape), list(truth.shape)])
    both = np.isfinite(est) & np.isfinite(truth)
    d = (est - truth)[both]
    out = dict(nan_mismatch=int((np.isnan(est) != np.isnan(truth)).sum()))
    if d.size:
        out.update(rmse=float(np.sqrt((d * d).mean()) / rng), maxerr=float(np.abs(d).max() / rng), bias=float(d.mean() / rng))
    return out


def err_stats(est, t, rng):
    out = {}
    if est is None:
        return dict(unavailable=True)
    if "mean" in est:
        out["mean_err"] = (est["mean"] - t["mean"]) / rng
    if "sd" in est and t["sd"] > 0:
        out["sd_relerr"] = est["sd"] / t["sd"] - 1
    for k in ("min", "max"):
        if k in est:
            out[f"{k}_err"] = (est[k] - t[k]) / rng
    if "mean_lo" in est:
        out["mean_bound_width"] = (est["mean_hi"] - est["mean_lo"]) / rng
        out["mean_bound_ok"] = bool(est["mean_lo"] <= t["mean"] + 1e-9 * rng and t["mean"] <= est["mean_hi"] + 1e-9 * rng)
    if "n_valid" in est:
        out["n_valid_err"] = int(est["n_valid"] - t["n_valid"])
    return {k: (float(v) if isinstance(v, (float, np.floating)) else v) for k, v in out.items()}


# ---- readers that are not one-liners -----------------------------------------------------------------------------------------


def stats_from_values(v):
    x = np.asarray(v, np.float64)
    return dict(mean=float(np.nanmean(x)), sd=float(np.nanstd(x)), min=float(np.nanmin(x)), max=float(np.nanmax(x)), n_valid=int(np.isfinite(x).sum()))


def pco_stats(store):
    m = pcofmt.read_meta(R(store))
    vb = pcofmt.value_bins(m)
    if vb is None:
        return None
    lo, hi, fr = vb
    ok = ~np.isnan(lo) & ~np.isnan(hi)
    if not ok.any():
        return None
    w = fr[ok] / fr[ok].sum()
    lo, hi = lo[ok], hi[ok]
    mid = (lo + hi) / 2
    mean = float((w * mid).sum())
    var = float((w * ((mid - mean) ** 2 + (hi - lo) ** 2 / 12)).sum())
    return dict(mean=mean, sd=var**0.5, min=float(lo.min()), max=float(hi.max()), covers=m["chunk_n"])


def pco_filter(store):
    m = pcofmt.read_meta(R(store))
    vb = pcofmt.value_bins(m)
    if vb is None:
        return None
    lo, hi, _ = vb
    lo = np.where(np.isnan(lo), -np.inf, lo)
    hi = np.where(np.isnan(hi), np.inf, hi)
    return (lambda a, b: bool(((lo <= b) & (hi >= a)).any())), m["chunk_n"]


def grib_stats(store):
    g = others.grib_groups(R(store))
    if "lo" not in g or g.get("spatial_differencing"):
        return None
    n = g["length"].sum()
    mlo, mhi = float((g["lo"] * g["length"]).sum() / n), float((g["hi"] * g["length"]).sum() / n)
    mid = (g["lo"] + g["hi"]) / 2
    mean = (mlo + mhi) / 2
    var = float((g["length"] * ((mid - mean) ** 2 + (g["hi"] - g["lo"]) ** 2 / 12)).sum() / n)
    return dict(mean=mean, mean_lo=mlo, mean_hi=mhi, sd=var**0.5, min=float(g["lo"].min()), max=float(g["hi"].max()))


def grib_filter(store):
    g = others.grib_groups(R(store))
    if "lo" not in g or g.get("spatial_differencing"):
        return None
    lo, hi = g["lo"], g["hi"]
    return lambda a, b: bool(((lo <= b + 1e-9) & (hi >= a - 1e-9)).any())


def lerc_stats(store):
    h = others.lerc_header(R(store))
    return dict(min=h["zMin"], max=h["zMax"], n_valid=h["numValidPixel"])


def lerc_filter(store):
    h = others.lerc_header(R(store))
    e = h["maxZError"] if h["maxZError"] != 0.5 else 0.0
    return lambda a, b: bool(h["zMin"] - e <= b and h["zMax"] + e >= a)


def shuffle_prefix_values(store, a, k):
    p = bs.prefix_planes(store, a.dtype, a.shape, k)
    return bs.planes_to_values(p, a.dtype, a.shape)


def blosc_values(store, a, k, endian):
    c = bloscfmt.Chunk(R(store))
    return bs.planes_to_values(c.msb_planes(k, endian), a.dtype, a.shape)


def blosc_sample(store, a, m, seed=0):
    c = bloscfmt.Chunk(R(store))
    pick = sorted(np.random.default_rng(seed).choice(c.nblocks, size=min(m, c.nblocks), replace=False).tolist())
    raw = b"".join(c.read_blocks(pick))
    return np.frombuffer(raw, a.dtype)


def j2k_ov(store, rlevel, q=None):
    ov = others.j2k_overview(R(store), rlevel).astype(np.float64)
    return ov if q is None else q[0] + ov * q[1]


def j2k_q_ov(store, rlevel):
    head = store.blob[:16]  # offset and step would live in the array metadata; not counted as a request
    lo, step = np.frombuffer(head, "<f8")
    sub = RangeStore(store.blob[16:])
    out = lo + others.j2k_overview(R(sub), rlevel).astype(np.float64) * step
    store.log, store.round = sub.log, sub.round
    return out


# ---- one dataset ------------------------------------------------------------------------------------------------------------


class Out:
    def __init__(self, path, base):
        self.f = open(path, "w")
        self.base = base

    def rec(self, **kw):
        self.f.write(json.dumps({**self.base, **kw}, default=float) + "\n")
        self.f.flush()


def run_method(out, blobs, a, usecase, param, strategy, key, method, fn, evalf, reps=3, extra=None):
    if key not in blobs:
        return
    try:
        res, m = measure(fn, blobs[key], reps=reps)
        err = evalf(res)
        out.rec(kind="method", usecase=usecase, param=param, strategy=strategy, codec=key, method=method, raw_bytes=a.nbytes, err=err, **m, **(extra or {}))
    except Exception as e:  # noqa: BLE001
        out.rec(kind="method", usecase=usecase, param=param, strategy=strategy, codec=key, method=method, error=f"{type(e).__name__}: {e}"[:300])


def run_dataset(name, size):
    RAW.mkdir(parents=True, exist_ok=True)
    a = data.load(name, size)
    rng = frange(a)
    isfl = a.dtype.kind == "f"
    eb = REL_EB * rng if isfl else 0.0
    out = Out(RAW / f"{name}.{size}.jsonl", dict(dataset=name, size=size))
    out.rec(kind="dataset", shape=list(a.shape), dtype=str(a.dtype), raw_bytes=a.nbytes, range=rng, eb=eb, nan_frac=float(np.isnan(a).mean()) if isfl else 0.0)
    H, W = a.shape

    # ---------------------------------------------------------------- encodings
    blobs = {}
    for key, e in E.items():
        if not e.accepts(a):
            continue
        try:
            t = time.process_time()
            b = e.encode(a, eb)
            te = time.process_time() - t
            d, m = measure(lambda s, e=e: e.decode(s.get(0, s.size), a), b, reps=2)
            if e.lossy:
                mx = float(np.nanmax(np.abs(d.astype(np.float64) - a.astype(np.float64))))
                ok = mx <= eb * (1 + 1e-6) and np.array_equal(np.isnan(d), np.isnan(a))
            else:
                mx = 0.0
                ok = d.dtype == a.dtype and np.array_equal(d, a, equal_nan=True)
            out.rec(kind="encoding", codec=key, label=e.label, cls=e.cls, mine=e.mine, lossy=e.lossy, bytes=len(b), ratio=a.nbytes / len(b), enc_s=te, dec_s=m["cpu_s"],
                    dec_mem_mb=m["mem_mb"], ok=bool(ok), maxerr=mx / rng, note=e.note)
            if ok:
                blobs[key] = b
        except Exception as ex:  # noqa: BLE001
            out.rec(kind="encoding", codec=key, label=e.label, cls=e.cls, mine=e.mine, lossy=e.lossy, error=f"{type(ex).__name__}: {ex}"[:300])
    print(f"  {len(blobs)} encodings", flush=True)

    def full(key):
        e = E[key]
        return lambda s: e.decode(read_all(s), a)

    # ---------------------------------------------------------------- U1 overviews
    pyr = {}
    for f in (2, 4, 8, 16, 32, 64):
        ov = block_mean(a, f)
        if isfl:
            pyr[f] = ov.astype(np.float32)
        else:
            i = np.iinfo(a.dtype)
            pyr[f] = np.clip(np.rint(ov), i.min, i.max).astype(a.dtype)
    pyr_blob = {f: (pcofmt.encode(v) if v.itemsize > 1 else E["pcodec"].encode(v, 0)) for f, v in pyr.items()}
    pyr_total = sum(len(b) for b in pyr_blob.values())
    sz_pyr = None
    if isfl and "sz3" in blobs:
        sz_pyr = {f: others.sz3_encode(v, eb) for f, v in pyr.items()}
    for f in (2, 8, 32):
        k = int(np.log2(f))
        truth = block_mean(a, f)
        dec = a[::f, ::f].astype(np.float64)
        ev = lambda r: {**err_array(r, truth, rng), "vs_decimated": err_array(r, dec, rng)}
        for key in FULL_KEYS:
            run_method(out, blobs, a, "overview", f, "A", key, "full read + block mean", lambda s, key=key: block_mean(full(key)(s), f), ev, reps=2)
        # sidecar pyramids (the object read is the overview itself; storage overhead recorded)
        if "pcodec" in blobs:
            run_method(out, {"pcodec": pyr_blob[f]}, a, "overview", f, "B", "pcodec", "stored pyramid level (pcodec)",
                       lambda s: pcofmt.decode(read_all(s), pyr[f].dtype, pyr[f].shape).astype(np.float64), ev,
                       extra=dict(main_bytes=len(blobs["pcodec"]), sidecar_total=pyr_total))
        if sz_pyr:
            run_method(out, {"sz3": sz_pyr[f]}, a, "overview", f, "B", "sz3", "stored pyramid level (SZ3)",
                       lambda s: others.sz3_decode(read_all(s), np.float32, pyr[f].shape).astype(np.float64), ev,
                       extra=dict(main_bytes=len(blobs["sz3"]), sidecar_total=sum(len(b) for b in sz_pyr.values())))
        run_method(out, blobs, a, "overview", f, "C", "j2k", "resolution tile-parts via TLM", lambda s: j2k_ov(s, k) - (32768 if a.dtype == np.int16 else 0), ev)
        run_method(out, blobs, a, "overview", f, "C", "j2k-q16", "resolution tile-parts via TLM", lambda s: j2k_q_ov(s, k), ev)
        for sfx in ("", "-eb"):
            run_method(out, blobs, a, "overview", f, "D", "co-wavelet-haar" + sfx, "low-pass band (block means)", lambda s: wavelet.overview(R(s), k), ev)
            run_method(out, blobs, a, "overview", f, "D", "co-wavelet-53" + sfx, "low-pass band", lambda s: wavelet.overview(R(s), k), ev)
            run_method(out, blobs, a, "overview", f, "D", "co-levels" + sfx, "coarse levels (decimation)", lambda s: levels.decode(R(s), k).astype(np.float64), ev)
            if f >= 8:
                run_method(out, blobs, a, "overview", f, "D", "co-block" + sfx, "block means from front index", lambda s: block.overview(R(s), f)[0], ev)
                run_method(out, blobs, a, "overview", f, "D", "co-block" + sfx, "block mid-range (min + width only)", lambda s: block.overview(R(s), f, means=False)[0], ev)
    print("  U1 done", flush=True)

    # ---------------------------------------------------------------- U2 statistics
    T = true_stats(a)
    ev = lambda r: err_stats(r, T, rng)
    for key in FULL_KEYS:
        run_method(out, blobs, a, "stats", "", "A", key, "full read + numpy", lambda s, key=key: stats_from_values(full(key)(s)), ev, reps=2)
    out.rec(kind="method", usecase="stats", param="", strategy="B", codec="metadata", method="statistics stored in array metadata", raw_bytes=a.nbytes,
            chunk_bytes=len(blobs.get("pcodec", b"")), bytes_read=0, requests=0, rounds=0, cpu_s=0.0, mem_mb=0.0, t_in=0.0, t_remote=0.0, err=err_stats(T, T, rng))
    for key in ("pcodec", "pcodec-1chunk", "pcodec-classic"):
        run_method(out, blobs, a, "stats", "", "C", key, "bins in chunk metadata", pco_stats, ev)
    for key in ("lerc", "lerc-eb"):
        run_method(out, blobs, a, "stats", "", "C", key, "blob header (min, max, valid count)", lerc_stats, ev)
    for key in ("grib-complex", "grib-complex-eb", "grib-complex-sd"):
        run_method(out, blobs, a, "stats", "", "C", key, "group references, widths, lengths", grib_stats, ev)
    for k in range(1, a.itemsize):
        run_method(out, blobs, a, "stats", f"{k} byte", "C", "shuffle-zstd-be", "prefix stream decode of top byte planes", lambda s: stats_from_values(shuffle_prefix_values(s, a, k)), ev)
        run_method(out, blobs, a, "stats", f"{k} byte", "C", "blosc-zstd-be", "top byte streams of every block", lambda s: stats_from_values(blosc_values(s, a, k, ">")), ev)
        run_method(out, blobs, a, "stats", f"{k} byte", "C", "blosc-zstd-le", "top byte streams of every block (hop over low streams)", lambda s: stats_from_values(blosc_values(s, a, k, "<")), ev)
    if "blosc-zstd-le" in blobs:
        for m_ in (1, 4):
            ests = [stats_from_values(blosc_sample(RangeStore(blobs["blosc-zstd-le"]), a, m_, seed)) for seed in range(20)]
            rms = lambda k: float(np.sqrt(np.mean([((e[k] - T[k]) / (rng if k == "mean" else T["sd"] or 1)) ** 2 for e in ests])))
            _, mm = measure(lambda s: stats_from_values(blosc_sample(s, a, m_, 0)), blobs["blosc-zstd-le"])
            out.rec(kind="method", usecase="stats", param=f"{m_} blocks", strategy="C", codec="blosc-zstd-le", method="random sample of Blosc blocks (RMS over 20 draws)", raw_bytes=a.nbytes,
                    err=dict(mean_err=rms("mean"), sd_relerr=rms("sd"), rms_over_draws=True), **mm)
    run_method(out, blobs, a, "stats", "", "C", "j2k", "mean of coarsest low-pass band", lambda s: dict(mean=float(j2k_ov(s, 5).mean()) - (32768 if a.dtype == np.int16 else 0)), ev)
    run_method(out, blobs, a, "stats", "", "C", "j2k-q16", "mean of coarsest low-pass band", lambda s: dict(mean=float(j2k_q_ov(s, 5).mean())), ev)
    for k in range(1, a.itemsize + 1):
        run_method(out, blobs, a, "stats", f"{k} byte", "D", "co-planes", "top byte planes", lambda s: planes.stats(R(s), k), ev)
    for k in range(1, 2 * a.itemsize, 1):
        run_method(out, blobs, a, "stats", f"{k * 4} bit", "D", "co-planes4", "top 4-bit planes", lambda s: planes.stats(R(s), k), ev)
    run_method(out, blobs, a, "stats", "table + sums", "D", "co-hist", "bin table with per-bin sums", lambda s: hist.stats(R(s), True), ev)
    run_method(out, blobs, a, "stats", "table", "D", "co-hist", "bin table (bounds and counts only)", lambda s: hist.stats(R(s), False), ev)
    for sfx in ("", "-eb"):
        run_method(out, blobs, a, "stats", "min+width+mean", "D", "co-block" + sfx, "front index (block min, width, mean)", lambda s: block.stats(R(s)), ev)
        run_method(out, blobs, a, "stats", "min+width", "D", "co-block" + sfx, "front index (block min, width only)", lambda s: block.stats(R(s), means=False), ev)
        run_method(out, blobs, a, "stats", "", "D", "co-wavelet-haar" + sfx, "coarsest low-pass band + stored energy", lambda s: wavelet.stats(R(s)), ev)
        run_method(out, blobs, a, "stats", "", "D", "co-wavelet-53" + sfx, "coarsest low-pass band + stored energy", lambda s: wavelet.stats(R(s)), ev)
        for k in (3, 5):
            run_method(out, blobs, a, "stats", f"1/{4**k} sample", "D", "co-levels" + sfx, "decimated sub-sample from coarse levels", lambda s: {k_: v for k_, v in stats_from_values(levels.decode(R(s), k)).items() if k_ != "n_valid"}, ev)
    print("  U2 done", flush=True)

    # ---------------------------------------------------------------- U4 reduced precision
    ev = lambda r: err_array(r, a, rng)
    run_method(out, blobs, a, "precision", "all", "A", "shuffle-zstd-le", "full read", full("shuffle-zstd-le"), ev, reps=2)
    run_method(out, blobs, a, "precision", "all", "A", "co-planes", "full read", full("co-planes"), ev, reps=2)
    for k in range(1, a.itemsize):
        bits = 8 * k
        run_method(out, blobs, a, "precision", bits, "C", "shuffle-zstd-be", "prefix stream decode", lambda s: shuffle_prefix_values(s, a, k), ev)
        run_method(out, blobs, a, "precision", bits, "C", "blosc-zstd-be", "top byte streams of every block", lambda s: blosc_values(s, a, k, ">"), ev)
        run_method(out, blobs, a, "precision", bits, "C", "blosc-zstd-le", "top byte streams (hop over low streams)", lambda s: blosc_values(s, a, k, "<"), ev)
        run_method(out, blobs, a, "precision", bits, "D", "co-planes", "top byte planes", lambda s: planes.decode(R(s), k), ev)
    for k in range(1, 2 * a.itemsize):
        run_method(out, blobs, a, "precision", 4 * k, "D", "co-planes4", "top 4-bit planes", lambda s: planes.decode(R(s), k), ev)
    run_method(out, blobs, a, "precision", "bins", "D", "co-hist", "bin index stream only (bin means)", lambda s: hist.coarse(R(s)), ev)
    print("  U4 done", flush=True)

    # ---------------------------------------------------------------- find (exact, zone-map guided) and window reads
    if size == "large":
        x = a.astype(np.float64)
        fin = x[np.isfinite(x)]
        for label, lo, hi in (("top 0.1%", np.quantile(fin, 0.999), np.inf), ("top 1%", np.quantile(fin, 0.99), np.inf), ("bottom 1%", -np.inf, np.quantile(fin, 0.01))):
            truth = int(((x >= lo) & (x <= hi)).sum())
            for key in ("co-block", "co-block-eb"):
                if key in blobs:
                    d = E[key].decode(blobs[key], a).astype(np.float64)
                    t2 = int(((d >= lo) & (d <= hi)).sum())  # what a full read of this encoding would count
                    run_method(out, blobs, a, "find", label, "D", key, "zone map, then only candidate blocks", lambda s: block.find(R(s), lo, hi),
                               lambda r: dict(count=r[0], count_full_read=t2, count_truth=truth, exact=bool(r[0] == t2) or bool(np.isnan(x).any()), cand_blocks=r[1], read_blocks=r[2], n_blocks=H * W // 64))
                    run_method(out, blobs, a, "find", label, "A", key, "full read", lambda s: int(((full(key)(s).astype(np.float64) >= lo) & (full(key)(s).astype(np.float64) <= hi)).sum()),
                               lambda r: dict(count=r), reps=1)
        y0, x0, hh, ww = (H // 2 // 64) * 64, (W // 2 // 64) * 64, 256, 256
        tw = a[y0 : y0 + hh, x0 : x0 + ww]
        for key in ("co-block", "co-block-eb"):
            run_method(out, blobs, a, "window", "256x256", "D", key, "front index, then the blocks of the window", lambda s: block.window(R(s), y0, x0, hh, ww),
                       lambda r: err_array(r, tw, rng))

        def blosc_window(s):
            c = bloscfmt.Chunk(R(s))
            rowb = W * a.itemsize
            b0, b1 = y0 * rowb // c.blocksize, ((y0 + hh) * rowb - 1) // c.blocksize
            raw = b"".join(c.read_blocks(list(range(b0, b1 + 1))))
            v = np.frombuffer(raw, a.dtype)
            off = (y0 * rowb - b0 * c.blocksize) // a.itemsize
            return v[off : off + hh * W].reshape(hh, W)[:, x0 : x0 + ww]

        run_method(out, blobs, a, "window", "256x256", "C", "blosc-zstd-le", "bstarts, then the blocks covering the rows", blosc_window, lambda r: err_array(r, tw, rng))
        run_method(out, blobs, a, "window", "256x256", "A", "pcodec", "full read", lambda s: full("pcodec")(s)[y0 : y0 + hh, x0 : x0 + ww], lambda r: err_array(r, tw, rng), reps=1)
    out.f.close()


# ---- tiles: filters, regional aggregates, compressed size as a statistic -------------------------------------------------------

TILE_ENC = ["zstd", "deflate", "pcodec", "pcodec-classic", "lerc", "lerc-eb", "grib-complex", "grib-complex-eb", "shuffle-zstd-be", "co-planes", "co-hist", "co-block", "co-block-eb",
            "co-wavelet-haar", "co-wavelet-haar-eb"]


def _queries(a):
    x = a.astype(np.float64)
    fin = x[np.isfinite(x)]
    if a.dtype == np.uint8:
        vals = np.unique(a).tolist()
        absent = [v for v in range(256) if v not in set(vals)][:3]
        return [("class value", float(v), float(v)) for v in vals + absent]
    qs = []
    for q in (0.0001, 0.001, 0.01, 0.05):
        qs.append((f"<= q{q * 100:g}%", -np.inf, float(np.quantile(fin, q))))
    for q in (0.95, 0.99, 0.999, 0.9999):
        qs.append((f">= q{q * 100:g}%", float(np.quantile(fin, q)), np.inf))
    rs = np.random.default_rng(0)
    for v in rs.choice(fin, 8):
        qs.append(("exact value", float(v), float(v)))
    return qs


def run_tiles(name, n=512):
    RAW.mkdir(parents=True, exist_ok=True)
    whole = np.load(data.DATA / f"{name}.npy")
    if min(whole.shape) < 1024:
        n = 256
    tiles = data.tiles(name, n)
    rng = frange(whole)
    isfl = whole.dtype.kind == "f"
    eb = REL_EB * rng if isfl else 0.0
    out = Out(RAW / f"{name}.tiles.jsonl", dict(dataset=name, size="tiles"))
    queries = _queries(whole)
    out.rec(kind="tiles", n_tiles=len(tiles), tile=n, queries=[q[0] for q in queries])
    enc = {}
    for key in TILE_ENC:
        e = E[key]
        if not e.accepts(tiles[0]):
            continue
        try:
            blobs = [e.encode(t, eb) for t in tiles]
            for t, b in zip(tiles, blobs):  # the filters are scored against the decoded tiles, so the decode must be right
                d = e.decode(b, t)
                if e.lossy:
                    with warnings.catch_warnings():
                        warnings.simplefilter("ignore")
                        good = np.array_equal(np.isnan(d), np.isnan(t)) and not (np.abs(d.astype(np.float64) - t.astype(np.float64)) > eb * (1 + 1e-6)).any()
                else:
                    good = np.array_equal(d, t, equal_nan=True)
                if not good:
                    raise ValueError("round trip failed on a tile")
            enc[key] = blobs
        except Exception as ex:  # noqa: BLE001
            out.rec(kind="tile_error", codec=key, error=str(ex)[:200])

    def filt(key, method, mk):
        """mk(store) -> may_contain function (or None)."""
        if key not in enc:
            return
        agg = {}
        fn_total = 0
        nreq, nbytes, cbytes, unavailable = 0, 0, 0, 0
        for t, blob in zip(tiles, enc[key]):
            s = RangeStore(blob)
            try:
                f = mk(s)
            except Exception:  # noqa: BLE001
                f = None
            nreq += s.requests
            nbytes += s.bytes_read
            cbytes += len(blob)
            x = E[key].decode(blob, t).astype(np.float64) if E[key].lossy else t.astype(np.float64)
            for label, lo, hi in queries:
                present = bool(((x >= lo) & (x <= hi)).any())
                if f is None:
                    ans = True
                    unavailable += 1
                else:
                    ans = f(lo, hi)
                g = agg.setdefault(label, dict(present=0, absent=0, pruned=0, false_neg=0))
                g["present" if present else "absent"] += 1
                if not present and not ans:
                    g["pruned"] += 1
                if present and not ans:
                    g["false_neg"] += 1
                    fn_total += 1
        out.rec(kind="filter", codec=key, method=method, strategy="D" if E[key].mine else "C", by_query=agg, false_neg=fn_total, requests_per_tile=nreq / len(tiles),
                bytes_frac=nbytes / cbytes, unavailable=unavailable)

    # zone map in metadata (strategy B): exact per-chunk min/max
    agg = {}
    for t in tiles:
        x = t.astype(np.float64)
        if np.isfinite(x).any():
            mn, mx = np.nanmin(x), np.nanmax(x)
        else:
            mn, mx = np.inf, -np.inf
        for label, lo, hi in queries:
            present = bool(((x >= lo) & (x <= hi)).any())
            ans = bool(mn <= hi and mx >= lo)
            g = agg.setdefault(label, dict(present=0, absent=0, pruned=0, false_neg=0))
            g["present" if present else "absent"] += 1
            g["pruned"] += (not present) and (not ans)
            g["false_neg"] += present and not ans
    out.rec(kind="filter", codec="metadata", method="per-chunk min/max in metadata", strategy="B", by_query=agg, false_neg=0, requests_per_tile=0, bytes_frac=0.0, unavailable=0)

    def zstd_f(s):
        st, _ = bs.zstd_literal_set(R(s))
        return lambda lo, hi: any(lo <= v <= hi for v in st)

    def deflate_f(s):
        st, _ = bs.deflate_first_block(R(s))
        return None if st is None else (lambda lo, hi: any(lo <= v <= hi for v in st))

    def pco_f(s):
        r = pco_filter(s)
        return None if r is None or r[1] < tiles[0].size else r[0]

    filt("zstd", "literal Huffman tables of every block", zstd_f)
    filt("deflate", "Huffman table of the first block only", deflate_f)
    filt("pcodec", "bins in chunk metadata", pco_f)
    filt("pcodec-classic", "bins in chunk metadata", pco_f)
    filt("lerc", "blob header min/max", lerc_filter)
    filt("lerc-eb", "blob header min/max", lerc_filter)
    filt("grib-complex", "group references and widths", grib_filter)
    filt("grib-complex-eb", "group references and widths", grib_filter)
    filt("co-hist", "bin table", lambda s: hist.value_filter(R(s)))
    filt("co-block", "front index (block min, width)", lambda s: block.value_filter(R(s)))
    filt("co-block-eb", "front index (block min, width)", lambda s: block.value_filter(R(s)))
    filt("co-planes", "top byte plane", lambda s: planes.value_filter(R(s), 1))

    # regional aggregate: mean and SD over all tiles from per-tile partial reads
    T = true_stats(whole[: (whole.shape[0] // n) * n, : (whole.shape[1] // n) * n])

    def regional(key, method, fn, param=""):
        if key not in enc:
            return
        ests, nreq, nbytes, cbytes = [], 0, 0, 0
        for t, blob in zip(tiles, enc[key]):
            s = RangeStore(blob)
            try:
                e = fn(s, t)
            except Exception:  # noqa: BLE001
                e = None
            nreq += s.requests
            nbytes += s.bytes_read
            cbytes += len(blob)
            ests.append(e)
        if any(e is None or "mean" not in e for e in ests):
            out.rec(kind="regional", codec=key, method=method, param=param, unavailable=True)
            return
        tt = [true_stats(t) if np.isfinite(t.astype(np.float64)).any() else None for t in tiles]
        w = np.array([t["n_valid"] if t else 0 for t in tt], np.float64)
        m = np.array([e["mean"] if t else 0.0 for e, t in zip(ests, tt)])
        tm = np.array([t["mean"] if t else 0.0 for t in tt])
        ok = w > 0
        reg = float((w * np.where(ok, m, 0)).sum() / w.sum())
        rec = dict(kind="regional", codec=key, method=method, param=param, strategy="D" if E[key].mine else "C", regional_mean_err=(reg - T["mean"]) / rng,
                   tile_mean_rmse=float(np.sqrt((((m - tm)[ok]) ** 2).mean()) / rng), tile_mean_bias=float((m - tm)[ok].mean() / rng),
                   requests_per_tile=nreq / len(tiles), bytes_frac=nbytes / cbytes)
        if all("sd" in e for e in ests):
            # law of total variance: within-tile variance + variance of tile means
            v = np.array([e["sd"] ** 2 if t else 0.0 for e, t in zip(ests, tt)])
            tot = float((w * (v + (m - reg) ** 2)).sum() / w.sum())
            rec["regional_sd_relerr"] = tot**0.5 / T["sd"] - 1
        out.rec(**rec)

    regional("pcodec-classic", "bins in chunk metadata", lambda s, t: pco_stats(s))
    regional("grib-complex", "group metadata", lambda s, t: grib_stats(s))
    regional("grib-complex-eb", "group metadata", lambda s, t: grib_stats(s))
    for k in (1, 2):
        regional("shuffle-zstd-be", "prefix stream decode", lambda s, t: stats_from_values(shuffle_prefix_values(s, t, k)) if k < t.itemsize else None, f"{k} byte")
        regional("co-planes", "top byte planes", lambda s, t: planes.stats(R(s), k), f"{k} byte")
    regional("co-hist", "bin table with sums", lambda s, t: hist.stats(R(s), True), "table + sums")
    regional("co-hist", "bin table", lambda s, t: hist.stats(R(s), False), "table")
    for sfx in ("", "-eb"):
        regional("co-block" + sfx, "front index (min, width, mean)", lambda s, t: block.stats(R(s)), "min+width+mean")
        regional("co-block" + sfx, "front index (min, width only)", lambda s, t: block.stats(R(s), means=False), "min+width")
        regional("co-wavelet-haar" + sfx, "coarsest low-pass band + stored energy", lambda s, t: wavelet.stats(R(s)))

    # compressed size as a statistic
    from scipy.stats import spearmanr

    sds = np.array([np.nanstd(t.astype(np.float64)) if np.isfinite(t.astype(np.float64)).any() else 0.0 for t in tiles])
    grad = np.array([np.nanmean(np.abs(np.diff(t.astype(np.float64), axis=1))) if np.isfinite(t.astype(np.float64)).any() else 0.0 for t in tiles])
    for key in ("pcodec", "shuffle-zstd-be", "zstd", "co-block"):
        if key in enc:
            sz = np.array([len(b) for b in enc[key]])
            with warnings.catch_warnings():
                warnings.simplefilter("ignore")
                out.rec(kind="sizecorr", codec=key, spearman_sd=float(np.nan_to_num(spearmanr(sz, sds).statistic)), spearman_roughness=float(np.nan_to_num(spearmanr(sz, np.nan_to_num(grad)).statistic)),
                        min_bytes=int(sz.min()), max_bytes=int(sz.max()), sizes=sz.tolist(), sd=sds.tolist(), roughness=np.nan_to_num(grad).tolist())
    out.f.close()
