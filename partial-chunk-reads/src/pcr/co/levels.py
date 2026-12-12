"""co-levels: the SZ3 class (multilevel interpolation predictor + error-bounded quantizer + Huffman/zstd),
re-ordered for partial reads.

The predictor and quantizer are the numba port of SZ3 3.x from `compression-exploration/src/cx/novel.py`
(`_sz_interp`, `_line`, `_quant`), reduced to 2-D.  SZ3 visits the grid coarse to fine: level l fills the points on
the 2^(l-1) grid that are not on the 2^l grid, predicting them from the coarser points already reconstructed.  SZ3
then Huffman-codes all quantization codes as one stream inside one zstd frame.  Here every level is its own section
(codes, unpredictable values and NaN mask bits of that level), coarsest first, listed in the front index.

Reading the sections down to level k+1 reconstructs exactly the points on the 2^k grid: a decimated overview whose
values are identical to what the full decode gives at those points (so within `eb` of the original).
"""

from __future__ import annotations

import math
import struct

import numba as nb
import numpy as np

from ..util import Container, pack_container, pack_ints, unpack_ints, zc, zd

NAME = "co-levels"
OUT32 = np.int32(-(2**31))
RADIUS = 32768


@nb.njit(cache=True, inline="always")
def _quant(x, pred, eb, scratch):
    diff = x - pred
    scaled = abs(diff) / eb
    if scaled < 2 * RADIUS - 1:
        q = (np.int64(scaled) + 1) >> 1
        if diff < 0:
            q = -q
        scratch[0] = pred + 2.0 * q * eb
        r = scratch[0]
        if abs(np.float64(r) - x) <= eb:
            return np.int32(q), r
    scratch[0] = x
    return OUT32, scratch[0]


@nb.njit(cache=True, inline="always")
def _put(rec, codes, data, idx, pred, eb, scratch, decode):
    if decode:
        q = codes[idx]
        if q != OUT32:
            scratch[0] = pred + 2.0 * q * eb
            rec[idx] = scratch[0]
    else:
        q, r = _quant(np.float64(data[idx]), pred, eb, scratch)
        codes[idx] = q
        rec[idx] = r


@nb.njit(cache=True)
def _line(rec, codes, data, base, step, n, eb, scratch, decode):
    """Interpolate the odd points of one line of n points (SZ3 interpolation_1d, cubic with linear/quadratic ends)."""
    if n <= 1:
        return
    if n < 5:
        i = 1
        while i + 1 < n:
            p = (rec[base + (i - 1) * step] + rec[base + (i + 1) * step]) / 2
            _put(rec, codes, data, base + i * step, p, eb, scratch, decode)
            i += 2
        if n % 2 == 0:
            j = n - 1
            if n < 4:
                p = rec[base + (j - 1) * step] * 1.0
            else:
                p = -0.5 * rec[base + (j - 3) * step] + 1.5 * rec[base + (j - 1) * step]
            _put(rec, codes, data, base + j * step, p, eb, scratch, decode)
        return
    i = 3
    while i + 3 < n:
        p = (-rec[base + (i - 3) * step] + 9 * rec[base + (i - 1) * step] + 9 * rec[base + (i + 1) * step] - rec[base + (i + 3) * step]) / 16
        _put(rec, codes, data, base + i * step, p, eb, scratch, decode)
        i += 2
    p = (3 * rec[base] + 6 * rec[base + 2 * step] - rec[base + 4 * step]) / 8
    _put(rec, codes, data, base + step, p, eb, scratch, decode)
    p = (-rec[base + (i - 3) * step] + 6 * rec[base + (i - 1) * step] + 3 * rec[base + (i + 1) * step]) / 8
    _put(rec, codes, data, base + i * step, p, eb, scratch, decode)
    if n % 2 == 0:
        j = n - 1
        p = (3 * rec[base + (j - 5) * step] - 10 * rec[base + (j - 3) * step] + 15 * rec[base + (j - 1) * step]) / 8
        _put(rec, codes, data, base + j * step, p, eb, scratch, decode)


@nb.njit(cache=True)
def _interp2d(rec, codes, data, n0, n1, eb, decode, nlev, koff):
    """Levels nlev..1 of an (n0, n1) grid.  koff shifts the level number used for the per-level error bound, so that
    the same routine decodes a 2^koff-decimated grid from the top sections only."""
    scratch = np.empty(1, rec.dtype)
    _put(rec, codes, data, 0, 0.0, eb / min(1.25 ** (nlev + koff), 2.0), scratch, decode)
    for level in range(nlev, 0, -1):
        e = eb / min(1.25 ** (level + koff - 1), 2.0)
        s = 1 << (level - 1)
        # dimension 0: lines along axis 0 at columns on the 2s grid
        n = (n0 - 1) // s + 1
        for i1 in range(0, n1, 2 * s):
            _line(rec, codes, data, i1, n1 * s, n, e, scratch, decode)
        # dimension 1: lines along axis 1 at rows on the s grid
        n = (n1 - 1) // s + 1
        for i0 in range(0, n0, s):
            _line(rec, codes, data, i0 * n1, s, n, e, scratch, decode)


def _nlev(shape):
    return int(math.ceil(math.log2(max(shape)))) if max(shape) > 1 else 1


def _parts(A, s):
    """The three sub-lattices that level s adds: views into A."""
    sub = A[::s, ::s]
    return sub[::2, 1::2], sub[1::2, ::2], sub[1::2, 1::2]


def _gather(A, s):
    return np.concatenate([p.ravel() for p in _parts(A, s)])


def _scatter(A, s, vals):
    p = 0
    for part in _parts(A, s):
        part[...] = vals[p : p + part.size].reshape(part.shape)
        p += part.size


def _pack_level(codes, data, mask):
    out = codes == OUT32
    inner = codes[~out]
    sent = int(inner.min()) - 1 if inner.size else 0
    c = np.where(out, sent, codes)
    cb = pack_ints(c)
    ob = data[out].tobytes()
    mb = zc(np.packbits(mask).tobytes()) if mask is not None else b""
    return struct.pack("<qIII", sent, len(cb), len(ob), len(mb)) + cb + ob + mb


def _unpack_level(b, wd, n, has_mask):
    sent, lc, lo, lm = struct.unpack("<qIII", b[:20])
    c = unpack_ints(b[20 : 20 + lc]).astype(np.int64)
    out = c == sent
    codes = np.where(out, np.int64(OUT32), c).astype(np.int32)
    ov = np.frombuffer(b[20 + lc : 20 + lc + lo], wd)
    mask = np.unpackbits(np.frombuffer(zd(b[20 + lc + lo :]), np.uint8))[:n].astype(bool) if has_mask else None
    return codes, out, ov, mask


def encode(a, eb):
    """eb: absolute error bound (use 0.49 for integers = lossless after rounding)."""
    H, W = a.shape
    isf = a.dtype.kind == "f"
    wd = a.dtype if isf else np.dtype(np.float64)
    nan = np.isnan(a) if isf else None
    has_nan = nan is not None and bool(nan.any())
    x = a
    if has_nan:
        x = np.where(nan, np.float32(np.mean(a[~nan])) if (~nan).any() else 0, a)
    data = np.ascontiguousarray(x, wd).ravel()
    rec = np.empty_like(data)
    codes = np.zeros(data.size, np.int32)
    L = _nlev((H, W))
    _interp2d(rec, codes, data, H, W, float(eb), False, L, 0)
    C, D = codes.reshape(H, W), data.reshape(H, W)
    secs = [(f"L{L + 1}", _pack_level(C[:1, :1].ravel(), D[:1, :1].ravel(), nan[:1, :1].ravel() if has_nan else None))]
    for level in range(L, 0, -1):
        s = 1 << (level - 1)
        secs.append((f"L{level}", _pack_level(_gather(C, s), _gather(D, s), _gather(nan, s) if has_nan else None)))
    return pack_container(dict(codec=NAME, dtype=a.dtype.str, wd=wd.str, shape=[H, W], eb=float(eb), nlev=L, has_nan=has_nan), secs)


def decode(reader, k=0):
    """Reconstruct the points on the 2^k grid (k = 0: everything).  Returns an array of shape ceil(shape / 2^k)."""
    c = Container(reader)
    m = c.meta
    H, W = m["shape"]
    L = m["nlev"]
    wd = np.dtype(m["wd"])
    S = 1 << k
    h, w = (H - 1) // S + 1, (W - 1) // S + 1
    names = [f"L{l}" for l in range(L + 1, k, -1)]
    c.fetch(names)
    codes = np.zeros((h, w), np.int32)
    rec = np.zeros((h, w), wd)
    mask = np.zeros((h, w), bool) if m["has_nan"] else None
    for l in range(L + 1, k, -1):
        s = 1 << (l - 1 - k) if l <= L else None
        n = 1 if s is None else sum(p.size for p in _parts(codes, s))
        cd, out, ov, mk = _unpack_level(c.get(f"L{l}"), wd, n, m["has_nan"])
        if s is None:
            codes[0, 0] = cd[0]
            if out[0]:
                rec[0, 0] = ov[0]
            if mk is not None:
                mask[0, 0] = mk[0]
            continue
        if n == 0:
            continue
        _scatter(codes, s, cd)
        if out.any():
            tmp = np.zeros(n, wd)
            tmp[out] = ov
            full = np.zeros((h, w), wd)
            _scatter(full, s, tmp)
            sel = np.zeros((h, w), bool)
            _scatter(sel, s, out)
            rec[sel] = full[sel]
        if mk is not None:
            _scatter(mask, s, mk)
    r = rec.ravel()
    _interp2d(r, codes.ravel(), r, h, w, m["eb"], True, L - k, k)
    dt = np.dtype(m["dtype"])
    if dt.kind == "f":
        out = rec.astype(dt, copy=False)
        if mask is not None:
            out[mask] = np.nan
    else:
        i = np.iinfo(dt)
        out = np.clip(np.rint(rec), i.min, i.max).astype(dt)
    return out
