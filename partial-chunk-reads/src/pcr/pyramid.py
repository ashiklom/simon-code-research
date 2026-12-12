"""Overviews as predictors: does storing the full resolution as deltas on top of the overviews make files smaller?

Layouts compared on the same integer field q (raw integers; floats either quantised to 1e-3 x range, or lossless
through their order-preserving bit pattern) and with the same entropy back ends, so differences come from the
structure and not from the coder:

  flat           full resolution only                                  (no overviews)
  cog            full resolution + independent 2x..64x block-mean overviews (what a COG stores)
  lap-nn         coarsest overview + per level: level - nearest-neighbour upsample of the next coarser overview
  lap-lin        the same with bilinear upsampling as the predictor   (both store 4 residuals per 2x2: redundant)
  haar           coarsest low-pass + 3 detail bands per level (S-transform): the non-redundant form of lap-nn
  w53            reversible 5/3 wavelet (JPEG 2000's): low-pass is a smoothed subsample
  interp         decimation pyramid; finer samples predicted by cubic interpolation from the coarser grid (SZ3 style)

Back ends:  zstd = byte shuffle + zstd-9, with horizontal differencing on image-like streams (COG "predictor 2")
            pco  = pcodec (level 8, automatic delta)
            huff = the co-* formats' integer coder (best of shuffle+zstd / Huffman+zstd), horizontal differencing
                   on image-like streams

`pcr pyramid` writes results/pyramid.json.
"""

from __future__ import annotations

import json
import time
from pathlib import Path

import numpy as np
import zstandard

from . import data
from .co.wavelet import _fwd2, _inv2
from .probes import others, pcofmt
from .util import narrow, pack_ints, to_ordered, unpack_ints

RES = Path(__file__).resolve().parents[2] / "results"
K = 6
REL_EB = 1e-3


# ---- back ends: (int array, image_like) -> bytes and back -----------------------------------------------------------------


def _pco_dtype(x):
    x = narrow(x)
    return x.astype({1: np.int16 if x.dtype.kind == "i" else np.uint16}.get(x.itemsize, x.dtype))


def enc(x, image, be):
    if be == "pco":
        y = _pco_dtype(x)
        return y.dtype.char.encode() + pcofmt.encode(y)
    y = np.diff(x, axis=1, prepend=0) if image else x
    if be == "huff":
        return pack_ints(y)
    y = narrow(y)
    return y.dtype.char.encode() + zstandard.ZstdCompressor(level=9).compress(y.view(np.uint8).reshape(-1, y.itemsize).T.tobytes())


def dec(b, shape, image, be):
    if be == "pco":
        return pcofmt.decode(b[1:], np.dtype(b[:1].decode()), shape).astype(np.int64)
    if be == "huff":
        y = unpack_ints(b).astype(np.int64).reshape(shape)
    else:
        dt = np.dtype(b[:1].decode())
        raw = zstandard.ZstdDecompressor().decompress(b[1:])
        y = np.ascontiguousarray(np.frombuffer(raw, np.uint8).reshape(dt.itemsize, -1).T).view(dt).astype(np.int64).reshape(shape)
    return np.cumsum(y, axis=1) if image else y


# ---- pyramids -------------------------------------------------------------------------------------------------------------


def down2(x):
    """2x2 block mean, rounded half up (what gdaladdo -r average does to integers, up to rounding mode)."""
    s = x.reshape(x.shape[0] // 2, 2, x.shape[1] // 2, 2).sum((1, 3))
    return (s + 2) >> 2


def up_nn(c):
    return np.repeat(np.repeat(c, 2, 0), 2, 1)


def _up_lin1(c):  # along the last axis, pixel-centre registered: weights 3/4, 1/4
    l = np.concatenate([c[..., :1], c[..., :-1]], -1)
    r = np.concatenate([c[..., 1:], c[..., -1:]], -1)
    out = np.empty(c.shape[:-1] + (2 * c.shape[-1],), np.int64)
    out[..., ::2] = 3 * c + l
    out[..., 1::2] = 3 * c + r
    return out  # scaled by 4


def up_lin(c):
    y = _up_lin1(np.swapaxes(_up_lin1(c), 0, 1))
    return (np.swapaxes(y, 0, 1) + 8) >> 4


def _mid(a):
    """Cubic (-1, 9, 9, -1)/16 prediction of the sample half-way between a[..., i] and a[..., i+1]; linear next to the
    edges; the last one (no right neighbour) copies a[..., -1].  Integer result, same length as a."""
    n = a.shape[-1]
    r1 = np.concatenate([a[..., 1:], a[..., -1:]], -1)
    p = (a + r1 + 1) >> 1
    if n >= 4:
        l1 = np.concatenate([a[..., :1], a[..., :-1]], -1)
        r2 = np.concatenate([a[..., 2:], a[..., -1:], a[..., -1:]], -1)
        c = (-l1 + 9 * a + 9 * r1 - r2 + 8) >> 4
        p[..., 1 : n - 2] = c[..., 1 : n - 2]
    p[..., -1] = a[..., -1]
    return p


def overviews(q):
    ov = [q]
    for _ in range(K):
        ov.append(down2(ov[-1]))
    return ov  # ov[k] = 2^k


def build(q, layout, be):
    """-> list of (name, level, bytes): level = coarsest overview factor (log2) that needs this stream."""
    E = lambda x, image: enc(np.ascontiguousarray(x), image, be)
    if layout == "flat":
        return [("full", 0, E(q, True))]
    if layout == "cog":
        return [(f"ov{k}" if k else "full", k, E(o, True)) for k, o in reversed(list(enumerate(overviews(q))))]
    if layout in ("lap-nn", "lap-lin"):
        ov = overviews(q)
        up = up_nn if layout == "lap-nn" else up_lin
        out = [(f"ov{K}", K, E(ov[K], True))]
        for k in range(K - 1, -1, -1):
            out.append((f"res{k}", k, E(ov[k] - up(ov[k + 1]), False)))
        return out
    if layout in ("haar", "w53"):
        ll, det = q, []
        for k in range(1, K + 1):
            ll, lh, hl, hh = _fwd2(ll, "haar" if layout == "haar" else "53")
            det.append((f"det{k - 1}", k - 1, b"".join(len(x).to_bytes(4, "little") + x for x in (E(lh, False), E(hl, False), E(hh, False)))))
        return [(f"ll{K}", K, E(ll, True))] + det[::-1]
    if layout == "interp":
        out = [(f"g{K}", K, E(q[:: 1 << K, :: 1 << K], True))]
        for k in range(K - 1, -1, -1):
            g = q[:: 1 << k, :: 1 << k]
            r1 = g[::2, 1::2] - _mid(g[::2, ::2])
            r2 = g[1::2, :] - np.swapaxes(_mid(np.swapaxes(g[::2, :], 0, 1)), 0, 1)
            a, b = E(r1, False), E(r2, False)
            out.append((f"res{k}", k, len(a).to_bytes(4, "little") + a + b))
        return out
    raise ValueError(layout)


def restore(streams, shape, layout, be, level=0):
    """Decode the 2^level overview (level 0 = the data) from the streams it needs."""
    H, W = shape
    S = {name: b for name, _, b in streams}
    D = lambda b, shp, image: dec(b, shp, image, be)
    sh = lambda k: (H >> k, W >> k)
    if layout == "flat":
        q = D(S["full"], shape, True)
        for _ in range(level):
            q = down2(q)
        return q
    if layout == "cog":
        return D(S[f"ov{level}" if level else "full"], sh(level), True)
    if layout in ("lap-nn", "lap-lin"):
        up = up_nn if layout == "lap-nn" else up_lin
        x = D(S[f"ov{K}"], sh(K), True)
        for k in range(K - 1, level - 1, -1):
            x = up(x) + D(S[f"res{k}"], sh(k), False)
        return x
    if layout in ("haar", "w53"):
        x = D(S[f"ll{K}"], sh(K), True)
        for k in range(K - 1, level - 1, -1):
            b, parts, p = S[f"det{k}"], [], 0
            for _ in range(3):
                n = int.from_bytes(b[p : p + 4], "little")
                parts.append(D(b[p + 4 : p + 4 + n], sh(k + 1), False))
                p += 4 + n
            x = _inv2(x, *parts, "haar" if layout == "haar" else "53")
        return x
    if layout == "interp":
        x = D(S[f"g{K}"], sh(K), True)
        for k in range(K - 1, level - 1, -1):
            b = S[f"res{k}"]
            n = int.from_bytes(b[:4], "little")
            h, w = sh(k)
            g = np.empty((h, w), np.int64)
            g[::2, ::2] = x
            g[::2, 1::2] = _mid(x) + D(b[4 : 4 + n], (h // 2, w // 2), False)
            g[1::2, :] = np.swapaxes(_mid(np.swapaxes(g[::2, :], 0, 1)), 0, 1) + D(b[4 + n :], (h // 2, w), False)
            x = g
        return x
    raise ValueError(layout)


LAYOUTS = ["flat", "cog", "lap-nn", "lap-lin", "haar", "w53", "interp"]
BACKENDS = ["zstd", "pco", "huff"]


def _best(fn, reps=2):
    best = None
    for _ in range(reps):
        t = time.process_time()
        r = fn()
        dt = time.process_time() - t
        best = dt if best is None else min(best, dt)
    return r, best


def integer_views(name):
    """-> list of (mode, q int64, raw_bytes).  NaNs are filled with the finite mean (a mask would be stored either way)."""
    a = data.load(name, "large")
    if a.dtype.kind != "f":
        return [("lossless", a.astype(np.int64), a.nbytes)]
    nan = np.isnan(a)
    fin = a[~nan]
    lo, hi = float(fin.min()), float(fin.max())
    step = 2 * REL_EB * (hi - lo)
    af = np.where(nan, np.float32(fin.mean()), a)
    out = [("lossy 1e-3", np.rint((af.astype(np.float64) - lo) / step).astype(np.int64), a.nbytes)]
    out.append(("lossless (float bits)", to_ordered(af).astype(np.int64), a.nbytes))
    return out


def run(name):
    recs = []
    for mode, q, raw in integer_views(name):
        H, W = q.shape
        for be in BACKENDS:
            for layout in LAYOUTS:
                try:
                    streams, t_enc = _best(lambda: build(q, layout, be), 1)
                    full, t_dec = _best(lambda: restore(streams, q.shape, layout, be, 0))
                    assert np.array_equal(full, q), "round trip"
                    total = sum(len(b) for _, _, b in streams)
                    rec = dict(dataset=name, mode=mode, backend=be, layout=layout, raw_bytes=raw, bytes=total, ratio=raw / total, enc_s=t_enc, dec_s=t_dec,
                               streams=[[n, lv, len(b)] for n, lv, b in streams], overview={})
                    for lv in (1, 3, 5):
                        ov, t = _best(lambda: restore(streams, q.shape, layout, be, lv))
                        if layout == "flat":
                            need = total
                        elif layout == "cog":
                            need = next(len(b) for n, l, b in streams if l == lv)
                        else:
                            need = sum(len(b) for _, l, b in streams if l >= lv)
                        truth = q.reshape(H >> lv, 1 << lv, W >> lv, 1 << lv).mean((1, 3))
                        rng = float(q.max() - q.min()) or 1.0
                        rec["overview"][str(1 << lv)] = dict(bytes=need, frac=need / total, cpu_s=t, rmse=float(np.sqrt(((ov - truth) ** 2).mean()) / rng))
                    recs.append(rec)
                except Exception as ex:  # noqa: BLE001
                    recs.append(dict(dataset=name, mode=mode, backend=be, layout=layout, error=f"{type(ex).__name__}: {ex}"[:200]))
        # stock image codecs that are pyramids themselves, for integer data that fits 16 bits
        a = data.load(name, "large")
        if mode == "lossless" and a.dtype.kind != "f" and a.itemsize <= 2:
            for label, fn in (("JPEG 2000 lossless (5/3, stock)", lambda: others.j2k_encode(a.astype(np.uint16) if a.dtype != np.int16 else (a.astype(np.int32) + 32768).astype(np.uint16))),
                              ("JPEG XL lossless (stock)", lambda: others.jxl_encode(a if a.dtype != np.int16 else (a.astype(np.int32) + 32768).astype(np.uint16), 0.0, progressive=False)),
                              ("JPEG XL lossless progressive (stock)", lambda: others.jxl_encode(a if a.dtype != np.int16 else (a.astype(np.int32) + 32768).astype(np.uint16), 0.0, progressive=True))):
                try:
                    b = fn()
                    recs.append(dict(dataset=name, mode=mode, backend="stock", layout=label, raw_bytes=raw, bytes=len(b), ratio=raw / len(b)))
                except Exception as ex:  # noqa: BLE001
                    recs.append(dict(dataset=name, mode=mode, backend="stock", layout=label, error=str(ex)[:200]))
    return recs


def main():
    out = []
    for name in data.available():
        print(name, flush=True)
        out += run(name)
        (RES / "pyramid.json").write_text(json.dumps(out, separators=(",", ":"), default=float))
    bad = [r for r in out if "error" in r]
    print(len(out), "records,", len(bad), "errors", bad[:5])
