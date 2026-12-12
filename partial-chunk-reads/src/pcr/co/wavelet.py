"""co-wavelet: the wavelet class (JPEG 2000 reversible, SPERR), re-ordered for partial reads.

A reversible integer wavelet transform (Haar / S-transform, or CDF 5/3 lifting as in lossless JPEG 2000) is applied
for K levels.  The sub-bands are stored coarse to fine, each level an independently coded section in the front index:
`LL`, then for k = K..1 the three detail bands `D{k}`.  Integers are lossless.  Floats are first quantized uniformly
with step 2 eb, so the max error is eb whatever is read (the transform itself is exact).

* Haar: the low-pass band of level k is the mean of each 2^k x 2^k block (rounded once per step, alternating floor
  and ceiling so the rounding does not accumulate).  Reading LL + D{K}..D{k+1} gives the block-mean overview at
  2^k: the pyramid is *inside* the chunk, at no extra storage.
* 5/3: better compression; the low-pass band is a smoothed sub-sample, not an exact block mean.

The header also stores the sum of squares of every low-pass level (the energy an encoder computes for rate
allocation); with the mean from LL this gives the variance.

NaN: filled with the rounded mean; per-level valid counts (`cnt{k}`) let the reader undo the fill in block means.
"""

from __future__ import annotations

import numpy as np

from ..util import Container, pack_container, pack_ints, unpack_ints, zc, zd

NAME = "co-wavelet"
K = 6


# ---- 1-D steps along the last axis (int64 in, int64 out) -------------------------------------------------------


def _haar_f(x, ceil):
    a, b = x[..., ::2], x[..., 1::2]
    return (a + b + (1 if ceil else 0)) >> 1, a - b


def _haar_i(l, h, ceil):
    a = l + ((h >> 1) if ceil else ((h + 1) >> 1))
    out = np.empty(l.shape[:-1] + (2 * l.shape[-1],), np.int64)
    out[..., ::2] = a
    out[..., 1::2] = a - h
    return out


def _53_f(x, ceil):
    e, o = x[..., ::2], x[..., 1::2]
    en = np.concatenate([e[..., 1:], e[..., -1:]], -1)  # x[2n+2], mirrored at the end
    d = o - ((e + en) >> 1)
    dp = np.concatenate([d[..., :1], d[..., :-1]], -1)  # d[n-1], mirrored at the start
    return e + ((dp + d + 2) >> 2), d


def _53_i(s, d, ceil):
    dp = np.concatenate([d[..., :1], d[..., :-1]], -1)
    e = s - ((dp + d + 2) >> 2)
    en = np.concatenate([e[..., 1:], e[..., -1:]], -1)
    out = np.empty(s.shape[:-1] + (2 * s.shape[-1],), np.int64)
    out[..., ::2] = e
    out[..., 1::2] = d + ((e + en) >> 1)
    return out


KERNELS = {"haar": (_haar_f, _haar_i), "53": (_53_f, _53_i)}


def _fwd2(x, kern):
    f = KERNELS[kern][0]
    l, h = f(x, False)  # along x (floor)
    ll, lh = f(np.swapaxes(l, 0, 1), True)  # along y (ceiling)
    hl, hh = f(np.swapaxes(h, 0, 1), True)
    sw = lambda v: np.ascontiguousarray(np.swapaxes(v, 0, 1))
    return sw(ll), sw(lh), sw(hl), sw(hh)


def _inv2(ll, lh, hl, hh, kern):
    i = KERNELS[kern][1]
    sw = lambda v: np.swapaxes(v, 0, 1)
    l = sw(i(sw(ll), sw(lh), True))
    h = sw(i(sw(hl), sw(hh), True))
    return i(l, h, False)


def encode(a, eb=0.0, kernel="haar"):
    H, W = a.shape
    isf = a.dtype.kind == "f"
    nan = np.isnan(a) if isf else None
    has_nan = nan is not None and bool(nan.any())
    meta = dict(codec=NAME, dtype=a.dtype.str, shape=[H, W], eb=float(eb), kernel=kernel, K=K, has_nan=has_nan)
    if isf:
        assert eb > 0, "floats need an error bound (the transform is an integer transform)"
        fin = a[~nan] if has_nan else a
        gmin = float(fin.min()) if fin.size else 0.0
        ulp = float(np.spacing(np.float32(max(abs(gmin), abs(float(fin.max())) if fin.size else 0.0)))) if a.dtype == np.float32 else 0.0
        step = 2 * (eb - 2 * ulp)
        assert step > 0
        q = np.rint((np.where(nan, gmin, a).astype(np.float64) - gmin) / step).astype(np.int64)
        meta.update(gmin=gmin, step=step)
    else:
        q = a.astype(np.int64)
    if has_nan:
        fill = int(np.rint(q[~nan].mean())) if (~nan).any() else 0
        q[nan] = fill
        meta.update(fill=fill)
    s2 = [float((q.astype(np.float64) ** 2).sum())]
    det = {}
    ll = q
    for k in range(1, K + 1):
        ll, lh, hl, hh = _fwd2(ll, kernel)
        det[k] = b"".join(len(x).to_bytes(4, "little") + x for x in (pack_ints(lh), pack_ints(hl), pack_ints(hh)))
        s2.append(float((ll.astype(np.float64) ** 2).sum()))
    meta.update(s2=s2)
    secs = [("LL", pack_ints(np.diff(ll, axis=1, prepend=0)))]
    cnt = (~nan).astype(np.int64) if has_nan else None
    cnts = {}
    if has_nan:
        c = cnt
        for k in range(1, K + 1):
            c = c.reshape(c.shape[0] // 2, 2, c.shape[1] // 2, 2).sum((1, 3))
            cnts[k] = pack_ints(c)
    for k in range(K, 0, -1):
        if has_nan:
            secs.append((f"cnt{k}", cnts[k]))
        secs.append((f"D{k}", det[k]))
    if has_nan:
        secs.append(("mask", zc(np.packbits(nan).tobytes())))
    return pack_container(meta, secs)


def _to_level(c, k):
    """Integer low-pass band of level k (k = 0: the quantized array)."""
    m = c.meta
    H, W = m["shape"]
    names = ["LL"] + [f"D{j}" for j in range(m["K"], k, -1)]
    if m["has_nan"] and k > 0:
        names.append(f"cnt{k}")
    if m["has_nan"] and k == 0:
        names.append("mask")
    c.fetch(names)
    h, w = H >> m["K"], W >> m["K"]
    ll = np.cumsum(unpack_ints(c.get("LL")).astype(np.int64).reshape(h, w), axis=1)
    for j in range(m["K"], k, -1):
        b = c.get(f"D{j}")
        bands, p = [], 0
        for _ in range(3):
            n = int.from_bytes(b[p : p + 4], "little")
            bands.append(unpack_ints(b[p + 4 : p + 4 + n]).astype(np.int64).reshape(h, w))
            p += 4 + n
        ll = _inv2(ll, *bands, m["kernel"])
        h, w = 2 * h, 2 * w
    return ll


def decode(reader):
    c = Container(reader)
    m = c.meta
    q = _to_level(c, 0)
    dt = np.dtype(m["dtype"])
    if dt.kind == "f":
        x = (m["gmin"] + q * m["step"]).astype(dt)
        if m["has_nan"]:
            mask = np.unpackbits(np.frombuffer(zd(c.get("mask")), np.uint8))[: x.size].astype(bool).reshape(x.shape)
            x[mask] = np.nan
        return x
    return q.astype(dt)


def _value(m, q):
    return m["gmin"] + q * m["step"] if "step" in m else q.astype(np.float64)


def overview(reader, k):
    """Low-pass band of level k as float64 values (block means for Haar), NaN where a block has no valid pixel."""
    c = Container(reader)
    m = c.meta
    ll = _to_level(c, k).astype(np.float64)
    if m["has_nan"] and k > 0:
        n = float(4**k)
        cnt = unpack_ints(c.get(f"cnt{k}")).astype(np.float64).reshape(ll.shape)
        with np.errstate(invalid="ignore", divide="ignore"):
            ll = np.where(cnt > 0, (ll * n - (n - cnt) * m["fill"]) / cnt, np.nan)
    return _value(m, ll)


def stats(reader):
    """Mean from the coarsest low-pass band; SD from that mean and the stored energy of the full-resolution level."""
    c = Container(reader)
    m = c.meta
    H, W = m["shape"]
    N = H * W
    k = m["K"]
    ll = _to_level(c, k).astype(np.float64)
    tot, s2, nv = ll.sum() * 4**k, m["s2"][0], N
    if m["has_nan"]:
        nv = float(unpack_ints(c.get(f"cnt{k}")).sum())
        tot -= (N - nv) * m["fill"]
        s2 -= (N - nv) * m["fill"] ** 2
    mq = tot / nv
    var = max(s2 / nv - mq * mq, 0.0)
    scale = m.get("step", 1.0)
    out = dict(n_valid=int(nv), mean=float(_value(m, np.float64(mq))))
    if m["kernel"] == "haar":  # only for Haar is the low-pass band an exact block mean, so only there is the mean good enough
        out["sd"] = float(np.sqrt(var) * scale)
    return out
