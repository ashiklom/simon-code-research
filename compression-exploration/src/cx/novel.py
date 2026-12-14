"""Checkpoint 3: lossy stages that until now only existed inside an integrated codec, re-implemented so that their integer
output can be handed to any lossless codec (the empty cells of the matrix).

* SZ3 interpolation predictor + error-bounded linear quantizer: a numba port of SZ3 3.x
  (include/SZ3/decomposition/InterpolationDecomposition.hpp, utils/Interpolators.hpp, quantizer/LinearQuantizer.hpp):
  multilevel cubic interpolation, level-wise error bound eb / min(1.25^(level-1), 2), quantization radius 32768.
  Simplifications: no anchor grid and no blockwise traversal (the whole array is one block), dimensions processed in
  natural order, ≥4-D arrays are folded to 3-D.
* SZ2-style Lorenzo predictor (3-D, first order) + the same quantizer.
* LERC-style block quantization: per 8×8 block minimum + uniform quantization with step 2·eb.
* CDF 9/7 wavelet (PyWavelets 'bior4.4', periodization) and 8×8 block DCT-II with uniform coefficient quantization
  (not point-wise bounded; the step is swept).
* A canonical-Huffman + zstd lossless coder for integer arrays (SZ3's own back end), usable after any integer stage.

Every lossy stage returns (codes, meta). Side information that a real format would have to store (outlier values,
NaN masks, block minima) is zstd-compressed into meta["side"], and its size is added to the pipeline's compressed size.
"""

from __future__ import annotations

import heapq
import math

import numba as nb
import numpy as np

OUT32 = np.int32(-(2**31))
OUT16 = np.int16(-(2**15))
RADIUS = 32768


def _zstd(b: bytes) -> bytes:
    import imagecodecs as ic

    return ic.zstd_encode(b, level=3)


def _unzstd(b: bytes) -> bytes:
    import imagecodecs as ic

    return ic.zstd_decode(b)


def _as3d(a):
    if a.ndim == 1:
        return a.reshape(1, 1, -1)
    if a.ndim == 2:
        return a.reshape(1, *a.shape)
    if a.ndim == 3:
        return a
    return a.reshape(-1, *a.shape[-2:])


def _prep(a):
    """Float working copy with NaN filled by the finite mean; returns (x, mask or None)."""
    if a.dtype.kind == "f":
        fin = np.isfinite(a)
        if not fin.all():
            x = np.where(fin, a, np.mean(a[fin]) if fin.any() else 0).astype(a.dtype)
            return x, ~fin
    return a, None


def _side_pack(mask, outliers, extra: bytes = b"") -> bytes:
    parts = []
    m = np.packbits(mask.ravel()).tobytes() if mask is not None else b""
    o = outliers.tobytes() if outliers is not None else b""
    head = np.array([len(m), len(o), len(extra)], np.uint64).tobytes()
    parts = head + m + o + extra
    return _zstd(parts)


def _side_unpack(side: bytes, n: int, odtype):
    raw = _unzstd(side)
    lm, lo, le = np.frombuffer(raw[:24], np.uint64)
    p = 24
    mask = np.unpackbits(np.frombuffer(raw[p : p + int(lm)], np.uint8))[:n].astype(bool) if lm else None
    p += int(lm)
    outl = np.frombuffer(raw[p : p + int(lo)], odtype) if lo else np.zeros(0, odtype)
    p += int(lo)
    extra = raw[p : p + int(le)]
    return mask, outl, extra


def _narrow(codes32):
    """int32 codes with OUT32 sentinel -> int16 (OUT16 sentinel) when they fit."""
    c = codes32
    inner = c[c != OUT32]
    if inner.size == 0 or (inner.min() > -(2**15) and inner.max() < 2**15):
        out = c.astype(np.int16)
        out[c == OUT32] = OUT16
        return out
    return c


def _widen(codes):
    if codes.dtype == np.int16:
        c = codes.astype(np.int32)
        c[codes == OUT16] = OUT32
        return c
    return codes.astype(np.int32)


# --------------------------------------------------------------------------------------------- integer error bounds
# For integer data the achievable bound is e = floor(eb). Quantizing with step 2*eb and then rounding the reconstruction
# to an integer can add up to 0.5 to the error, so integer stages use an odd integer step 2e+1 (exact integer arithmetic),
# or, for predictors with non-integer predictions, a working bound just under e + 1/2 so that rounding stays within e.

_U_BIAS = np.uint64(1 << 63)


def int_bound(eb: float) -> int:
    return int(math.floor(eb + 1e-9))


def pred_eb(dtype, eb: float) -> float:
    """Working bound for a predictor whose float reconstruction is rounded to an integer dtype."""
    return int_bound(eb) + 0.5 - 1e-3 if np.dtype(dtype).kind in "iu" else float(eb)


def _to_u(x):
    """Order-preserving map of any integer array to uint64 (so differences never overflow)."""
    x = np.asarray(x)
    return x.astype(np.uint64) if x.dtype.kind == "u" else x.astype(np.int64).view(np.uint64) ^ _U_BIAS


def _from_u(u, dt):
    dt = np.dtype(dt)
    info = np.iinfo(dt)
    u = np.clip(u, _to_u(np.array(info.min, dt)), _to_u(np.array(info.max, dt)))
    return u.astype(dt) if dt.kind == "u" else (u ^ _U_BIAS).view(np.int64).astype(dt)


def int_quantize(x, lo_u, e: int):
    """Nearest multiple of the odd step 2e+1 above lo (lo given in the uint64 domain, broadcastable); returns uint64 codes."""
    step = np.uint64(2 * e + 1)
    d = _to_u(x) - lo_u
    q = d // step
    return q + ((d - q * step) > np.uint64(e)).astype(np.uint64)


def int_reconstruct(q, lo_u, e: int, dt):
    step = np.uint64(2 * e + 1)
    v = lo_u + np.asarray(q).astype(np.uint64) * step
    v = np.where(v < lo_u, np.uint64(np.iinfo(np.uint64).max), v)  # wrapped past the top of the range: saturate
    return _from_u(v, dt)


def _smallest_uint(qmax):
    return np.uint8 if qmax < 256 else np.uint16 if qmax < 65536 else np.uint32 if qmax < 2**32 else np.uint64


# --------------------------------------------------------------------------------------------- quantizer (SZ3 LinearQuantizer)


@nb.njit(cache=True, inline="always")
def _quant(x, pred, eb, scratch):
    """Return (code, reconstructed value); code OUT32 => unpredictable (store x)."""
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
def _recover(q, pred, eb, scratch):
    scratch[0] = pred + 2.0 * q * eb
    return scratch[0]


# --------------------------------------------------------------------------------------------- SZ3 interpolation


@nb.njit(cache=True)
def _interp_pred(v0, v1, v2, v3, kind):
    # kind: 0 linear (v1,v2), 1 linear1 (v0=a,v1=b), 2 copy v1, 3 cubic(v0..v3), 4 quad_1(v1,v2,v3), 5 quad_2(v0,v1,v2), 6 quad_3(v0,v1,v2)
    if kind == 0:
        return (v1 + v2) / 2
    if kind == 1:
        return -0.5 * v0 + 1.5 * v1
    if kind == 2:
        return v1
    if kind == 3:
        return (-v0 + 9 * v1 + 9 * v2 - v3) / 16
    if kind == 4:
        return (3 * v1 + 6 * v2 - v3) / 8
    if kind == 5:
        return (-v0 + 6 * v1 + 3 * v2) / 8
    return (3 * v0 - 10 * v1 + 15 * v2) / 8


@nb.njit(cache=True)
def _line(rec, codes, data, base, step, n, eb, scratch, decode):
    """Interpolate the odd points of one line of n points (flat index base + k*step), SZ3 interpolation_1d (cubic)."""
    if n <= 1:
        return
    if n < 5:
        i = 1
        while i + 1 < n:
            p = _interp_pred(0.0, rec[base + (i - 1) * step], rec[base + (i + 1) * step], 0.0, 0)
            _put(rec, codes, data, base + i * step, p, eb, scratch, decode)
            i += 2
        if n % 2 == 0:
            j = n - 1
            if n < 4:
                p = rec[base + (j - 1) * step] * 1.0
            else:
                p = _interp_pred(rec[base + (j - 3) * step], rec[base + (j - 1) * step], 0.0, 0.0, 1)
            _put(rec, codes, data, base + j * step, p, eb, scratch, decode)
        return
    i = 3
    while i + 3 < n:
        p = _interp_pred(rec[base + (i - 3) * step], rec[base + (i - 1) * step], rec[base + (i + 1) * step], rec[base + (i + 3) * step], 3)
        _put(rec, codes, data, base + i * step, p, eb, scratch, decode)
        i += 2
    p = _interp_pred(0.0, rec[base], rec[base + 2 * step], rec[base + 4 * step], 4)
    _put(rec, codes, data, base + step, p, eb, scratch, decode)
    p = _interp_pred(rec[base + (i - 3) * step], rec[base + (i - 1) * step], rec[base + (i + 1) * step], 0.0, 5)
    _put(rec, codes, data, base + i * step, p, eb, scratch, decode)
    if n % 2 == 0:
        j = n - 1
        p = _interp_pred(rec[base + (j - 5) * step], rec[base + (j - 3) * step], rec[base + (j - 1) * step], 0.0, 6)
        _put(rec, codes, data, base + j * step, p, eb, scratch, decode)


@nb.njit(cache=True, inline="always")
def _put(rec, codes, data, idx, pred, eb, scratch, decode):
    if decode:
        q = codes[idx]
        if q != OUT32:
            rec[idx] = _recover(q, pred, eb, scratch)
        # outliers were pre-filled into rec
    else:
        q, r = _quant(np.float64(data[idx]), pred, eb, scratch)
        codes[idx] = q
        rec[idx] = r


@nb.njit(cache=True)
def _sz_interp(rec, codes, data, shape, eb, decode):
    n0, n1, n2 = shape
    st = (n1 * n2, n2, 1)
    dims = (n0, n1, n2)
    scratch = np.empty(1, rec.dtype)
    mx = max(n0, max(n1, n2))
    L = int(math.ceil(math.log2(mx))) if mx > 1 else 1
    # first point, predicted by 0
    _put(rec, codes, data, 0, 0.0, eb, scratch, decode)
    for level in range(L, 0, -1):
        ratio = min(1.25 ** (level - 1), 2.0)
        e = eb / ratio
        s = 1 << (level - 1)
        for d in range(3):
            nd = dims[d]
            if nd <= 1:
                continue
            n = (nd - 1) // s + 1
            # other dims: e<d on the s grid, e>d on the 2s grid
            sa = s if 0 < d else 2 * s
            sb = s if 1 < d else 2 * s
            sc = s if 2 < d else 2 * s
            r0 = n0 if d != 0 else 1
            r1 = n1 if d != 1 else 1
            r2 = n2 if d != 2 else 1
            step = st[d] * s
            for i0 in range(0, r0, sa if d != 0 else 1):
                for i1 in range(0, r1, sb if d != 1 else 1):
                    for i2 in range(0, r2, sc if d != 2 else 1):
                        base = i0 * st[0] + i1 * st[1] + i2 * st[2]
                        _line(rec, codes, data, base, step, n, e, scratch, decode)


@nb.njit(cache=True)
def _lorenzo(rec, codes, data, shape, eb, decode):
    n0, n1, n2 = shape
    scratch = np.empty(1, rec.dtype)
    for i in range(n0):
        for j in range(n1):
            for k in range(n2):
                idx = (i * n1 + j) * n2 + k
                f100 = rec[idx - n1 * n2] if i > 0 else 0.0
                f010 = rec[idx - n2] if j > 0 else 0.0
                f001 = rec[idx - 1] if k > 0 else 0.0
                f110 = rec[idx - n1 * n2 - n2] if i > 0 and j > 0 else 0.0
                f101 = rec[idx - n1 * n2 - 1] if i > 0 and k > 0 else 0.0
                f011 = rec[idx - n2 - 1] if j > 0 and k > 0 else 0.0
                f111 = rec[idx - n1 * n2 - n2 - 1] if i > 0 and j > 0 and k > 0 else 0.0
                p = np.float64(f100) + f010 + f001 - f110 - f101 - f011 + f111
                _put(rec, codes, data, idx, p, eb, scratch, decode)


def _work_dtype(a):
    return a.dtype if a.dtype.kind == "f" else np.dtype(np.float64)


def predictive_encode(a, eb, method):
    x, mask = _prep(a)
    x3 = _as3d(np.ascontiguousarray(x))
    wd = _work_dtype(a)
    data = x3.astype(wd, copy=False).ravel()
    rec = np.empty_like(data)
    codes = np.zeros(data.size, np.int32)
    f = _sz_interp if method == "interp" else _lorenzo
    ebw = pred_eb(a.dtype, eb)  # integer data: leave room for rounding the reconstruction
    f(rec, codes, data, x3.shape, ebw, False)
    out_vals = data[codes == OUT32]
    side = _side_pack(mask, out_vals)
    return _narrow(codes).reshape(a.shape), dict(side=side, eb=ebw, dtype=str(a.dtype), wd=str(wd), shape3=x3.shape, method=method)


def _to_dtype(x, dt):
    """Reconstruction -> original dtype. Integers are rounded and clipped to the dtype's range: a value within eb of
    the original can fall just outside it (e.g. -0.4 for a uint16 zero), and a plain cast would wrap around."""
    dt = np.dtype(dt)
    if dt.kind == "f":
        return x.astype(dt)
    info = np.iinfo(dt)
    return np.clip(np.rint(x), info.min, info.max).astype(dt)


def predictive_decode(codes, meta):
    c = _widen(np.asarray(codes)).ravel()
    wd = np.dtype(meta["wd"])
    mask, outl, _ = _side_unpack(meta["side"], c.size, wd)
    rec = np.zeros(c.size, wd)
    rec[c == OUT32] = outl
    f = _sz_interp if meta["method"] == "interp" else _lorenzo
    f(rec, c, rec, tuple(meta["shape3"]), meta["eb"], True)
    out = _to_dtype(rec, meta["dtype"])
    if mask is not None:
        out[mask] = np.nan
    return out.reshape(codes.shape)


# --------------------------------------------------------------------------------------------- LERC-style blocks


def lerc_block_encode(a, eb, bs=8):
    from .codecs import as_2d

    if a.dtype.kind in "iu":  # exact integer path: odd integer step, no rounding of the reconstruction
        e = int_bound(eb)
        x2 = as_2d(np.ascontiguousarray(a))
        H, W = x2.shape
        Hp, Wp = -(-H // bs) * bs, -(-W // bs) * bs
        blk = np.pad(x2, ((0, Hp - H), (0, Wp - W)), mode="edge").reshape(Hp // bs, bs, Wp // bs, bs)
        mins = blk.min(axis=(1, 3))
        q = int_quantize(blk, _to_u(mins)[:, None, :, None], e)
        codes = q.reshape(Hp, Wp)[:H, :W].astype(_smallest_uint(int(q.max()) if q.size else 0))
        side = _side_pack(None, None, mins.tobytes())
        return codes.reshape(a.shape) if a.ndim >= 2 else codes.ravel(), dict(side=side, int_e=e, dtype=str(a.dtype), mins_dtype=str(mins.dtype),
                                                                              bs=bs, hw=(H, W), mins_shape=mins.shape)
    x, mask = _prep(a)
    x2 = as_2d(np.ascontiguousarray(x)).astype(np.float64)
    H, W = x2.shape
    Hp, Wp = -(-H // bs) * bs, -(-W // bs) * bs
    xp = np.pad(x2, ((0, Hp - H), (0, Wp - W)), mode="edge")
    blk = xp.reshape(Hp // bs, bs, Wp // bs, bs)
    mins = blk.min(axis=(1, 3)).astype(a.dtype if a.dtype.kind == "f" else np.float64)
    # leave room for the rounding of the reconstruction to the data type (and of the block minimum)
    big = float(np.max(np.abs(xp))) if xp.size else 0.0
    ulp = float(np.spacing(np.asarray(big, a.dtype))) if a.dtype.kind == "f" else 0.0
    eb_eff = eb - 2 * ulp
    if eb_eff <= 0:
        raise ValueError("error bound below the data type's resolution")
    step = 2 * eb_eff
    q = np.rint((blk - mins.astype(np.float64)[:, None, :, None]) / step)
    qmax = q.max() if q.size else 0
    dt = np.uint8 if qmax < 256 else np.uint16 if qmax < 65536 else np.uint32
    codes = q.reshape(Hp, Wp)[:H, :W].astype(dt)
    side = _side_pack(mask, None, mins.tobytes())
    return codes.reshape(a.shape) if a.ndim >= 2 else codes.ravel(), dict(side=side, eb=float(eb_eff), dtype=str(a.dtype), mins_dtype=str(mins.dtype),
                                                                          bs=bs, hw=(H, W), mins_shape=mins.shape)


def lerc_block_decode(codes, meta):
    bs = meta["bs"]
    H, W = meta["hw"]
    if meta.get("int_e") is not None:
        _, _, extra = _side_unpack(meta["side"], H * W, np.float64)
        mins = np.frombuffer(extra, meta["mins_dtype"]).reshape(meta["mins_shape"])
        lo = np.repeat(np.repeat(_to_u(mins), bs, 0), bs, 1)[:H, :W]
        out = int_reconstruct(np.asarray(codes).reshape(H, W), lo, meta["int_e"], meta["dtype"])
        return out.reshape(np.asarray(codes).shape)
    c2 = np.asarray(codes).reshape(H, W).astype(np.float64)
    mask, _, extra = _side_unpack(meta["side"], H * W, np.float64)
    mins = np.frombuffer(extra, meta["mins_dtype"]).reshape(meta["mins_shape"]).astype(np.float64)
    m = np.repeat(np.repeat(mins, bs, 0), bs, 1)[:H, :W]
    out = m + c2 * 2 * meta["eb"]
    dt = np.dtype(meta["dtype"])
    out = _to_dtype(out, dt)
    if mask is not None:
        out = out.ravel()
        out[mask] = np.nan
    return out.reshape(np.asarray(codes).shape)


# --------------------------------------------------------------------------------------------- transforms


def _q_ints(c, step):
    q = np.rint(c / step)
    m = np.abs(q).max() if q.size else 0
    dt = np.int8 if m < 127 else np.int16 if m < 32767 else np.int32 if m < 2**31 - 1 else np.int64
    return q.astype(dt)


def wavelet_encode(a, rel_step, wavelet="bior4.4"):
    import pywt

    from .codecs import finite_range

    x, mask = _prep(a)
    x = x.astype(np.float64)
    step = rel_step * finite_range(a)
    lev = None
    coeffs = pywt.wavedecn(x, wavelet, mode="periodization", level=lev)
    arr, slices = pywt.coeffs_to_array(coeffs)
    q = _q_ints(arr, step)
    side = _side_pack(mask, None)
    return q, dict(side=side, step=step, slices=slices, dtype=str(a.dtype), shape=a.shape, wavelet=wavelet)


def wavelet_decode(q, meta):
    import pywt

    arr = np.asarray(q).astype(np.float64) * meta["step"]
    coeffs = pywt.array_to_coeffs(arr, meta["slices"], output_format="wavedecn")
    x = pywt.waverecn(coeffs, meta["wavelet"], mode="periodization")
    x = x[tuple(slice(0, s) for s in meta["shape"])]
    dt = np.dtype(meta["dtype"])
    out = x.astype(dt) if dt.kind == "f" else np.clip(np.rint(x), np.iinfo(dt).min, np.iinfo(dt).max).astype(dt)
    mask, _, _ = _side_unpack(meta["side"], out.size, np.float64)
    if mask is not None:
        out = out.ravel()
        out[mask] = np.nan
    return out.reshape(meta["shape"])


def dct_encode(a, rel_step, bs=8):
    from scipy.fft import dctn

    from .codecs import as_2d, finite_range

    x, mask = _prep(a)
    x2 = as_2d(np.ascontiguousarray(x)).astype(np.float64)
    H, W = x2.shape
    Hp, Wp = -(-H // bs) * bs, -(-W // bs) * bs
    xp = np.pad(x2, ((0, Hp - H), (0, Wp - W)), mode="edge")
    blk = xp.reshape(Hp // bs, bs, Wp // bs, bs).transpose(0, 2, 1, 3)
    c = dctn(blk, type=2, axes=(2, 3), norm="ortho")
    step = rel_step * finite_range(a)
    # coefficient-major 2-D layout: tile (u, v) holds coefficient (u, v) of every block, i.e. 64 small
    # sub-images (DC image top-left).  Keeps like-coefficients adjacent for entropy coders and is a valid 2-D raster.
    by, bx = blk.shape[:2]
    q = _q_ints(c.transpose(2, 0, 3, 1).reshape(bs * by, bs * bx), step)
    side = _side_pack(mask, None)
    return q, dict(side=side, step=step, hw=(H, W), dtype=str(a.dtype), shape=a.shape, bs=bs)


def dct_decode(q, meta):
    from scipy.fft import idctn

    bs = meta["bs"]
    H, W = meta["hw"]
    q = np.asarray(q)
    by, bx = q.shape[0] // bs, q.shape[1] // bs
    c = q.reshape(bs, by, bs, bx).transpose(1, 3, 0, 2).astype(np.float64) * meta["step"]
    blk = idctn(c, type=2, axes=(2, 3), norm="ortho")
    x = blk.transpose(0, 2, 1, 3).reshape(by * bs, bx * bs)[:H, :W]
    dt = np.dtype(meta["dtype"])
    out = x.astype(dt) if dt.kind == "f" else np.clip(np.rint(x), np.iinfo(dt).min, np.iinfo(dt).max).astype(dt)
    mask, _, _ = _side_unpack(meta["side"], out.size, np.float64)
    if mask is not None:
        out = out.ravel()
        out[mask] = np.nan
    return out.reshape(meta["shape"])


# --------------------------------------------------------------------------------------------- Huffman + zstd (integer arrays)


def _code_lengths(freq: np.ndarray, maxlen=24) -> np.ndarray:
    nz = np.flatnonzero(freq)
    lengths = np.zeros(freq.size, np.int64)
    if nz.size == 1:
        lengths[nz[0]] = 1
        return lengths
    f = freq.astype(np.int64)
    while True:
        heap = [(int(f[i]), int(i), -1) for i in nz]
        heapq.heapify(heap)
        parent = {}
        nid = freq.size
        while len(heap) > 1:
            a = heapq.heappop(heap)
            b = heapq.heappop(heap)
            parent[a[1]] = nid
            parent[b[1]] = nid
            heapq.heappush(heap, (a[0] + b[0], nid, 0))
            nid += 1
        root = heap[0][1]
        depth = {root: 0}

        def d(n):
            if n in depth:
                return depth[n]
            stack = []
            while n not in depth:
                stack.append(n)
                n = parent[n]
            base = depth[n]
            for m in reversed(stack):
                base += 1
                depth[m] = base
            return base

        for i in nz:
            lengths[i] = d(int(i))
        if lengths.max() <= maxlen:
            return lengths
        f = np.where(freq > 0, np.maximum(1, f >> 1), 0)  # flatten the distribution and retry
        lengths[:] = 0


def _canonical(lengths):
    order = np.lexsort((np.arange(lengths.size), lengths))
    order = order[lengths[order] > 0]
    codes = np.zeros(lengths.size, np.uint64)
    code = 0
    prev = int(lengths[order[0]])
    for k, s in enumerate(order):
        ln = int(lengths[s])
        code <<= ln - prev
        prev = ln
        codes[s] = code
        code += 1
    return codes, order


@nb.njit(cache=True)
def _huff_pack(sym, codes, lengths, nbits_total):
    out = np.zeros((nbits_total + 63) // 64 + 1, np.uint64)
    pos = 0
    for s in sym:
        ln = lengths[s]
        c = codes[s]
        w = pos >> 6
        off = pos & 63
        # write MSB-first
        if off + ln <= 64:
            out[w] |= c << np.uint64(64 - off - ln)
        else:
            spill = off + ln - 64
            out[w] |= c >> np.uint64(spill)
            out[w + 1] |= c << np.uint64(64 - spill)
        pos += ln
    return out


@nb.njit(cache=True)
def _huff_unpack(words, n, first_code, first_index, count, symbols, maxlen):
    out = np.empty(n, np.int64)
    pos = 0
    for i in range(n):
        code = np.uint64(0)
        ln = 0
        while True:
            w = pos >> 6
            off = pos & 63
            bit = (words[w] >> np.uint64(63 - off)) & np.uint64(1)
            code = (code << np.uint64(1)) | bit
            pos += 1
            ln += 1
            if count[ln] > 0 and code - first_code[ln] < np.uint64(count[ln]):
                out[i] = symbols[first_index[ln] + np.int64(code - first_code[ln])]
                break
            if ln >= maxlen:
                break
    return out


def huffzstd_encode(a: np.ndarray, level=3) -> bytes:
    """Canonical Huffman over the integer values, then zstd (SZ3's back end). Values outside a central window
    (outlier sentinels, rare extremes; the window is trimmed by 0.01–5% until it is < 2²² wide) are sent through an escape symbol and stored raw."""
    import imagecodecs as ic

    x = np.ascontiguousarray(a).ravel().astype(np.int64)
    lo = int(x.min()) if x.size else 0
    hi = int(x.max()) if x.size else 0
    esc_vals = np.zeros(0, np.int64)
    if hi - lo >= 1 << 22:
        for trim in (0.01, 0.1, 1.0, 5.0):
            lo, hi = (int(v) for v in np.percentile(x, [trim, 100 - trim], method="nearest"))
            if hi - lo < 1 << 22:
                break
        else:
            raise ValueError("value range too wide for a Huffman alphabet")
        out = (x < lo) | (x > hi)
        esc_vals = x[out]
        sym = x - lo
        sym[out] = hi - lo + 1
        k = hi - lo + 2
    else:
        sym = x - lo
        k = hi - lo + 1
    freq = np.bincount(sym, minlength=k)
    lengths = _code_lengths(freq)
    codes, _ = _canonical(lengths)
    nbits = int((freq * lengths).sum())
    words = _huff_pack(sym, codes, lengths, nbits)
    # header: lo, alphabet size, n, nbits, n_escapes; code lengths (one byte each); escapes; payload -- all zstd-compressed
    head = np.array([lo, k, x.size, nbits, esc_vals.size], np.int64).tobytes()
    payload = head + lengths.astype(np.uint8).tobytes() + esc_vals.tobytes() + words.byteswap().tobytes()
    return ic.zstd_encode(payload, level=level)


def huffzstd_decode(b: bytes, dtype, shape) -> np.ndarray:
    import imagecodecs as ic

    raw = ic.zstd_decode(b)
    lo, k, n, nbits, nesc = (int(v) for v in np.frombuffer(raw[:40], np.int64))
    p = 40
    lengths = np.frombuffer(raw[p : p + k], np.uint8).astype(np.int64)
    p += k
    esc_vals = np.frombuffer(raw[p : p + 8 * nesc], np.int64)
    p += 8 * nesc
    words = np.frombuffer(raw[p:], np.uint64).byteswap()
    maxlen = int(lengths.max())
    codes, order = _canonical(lengths)
    count = np.zeros(maxlen + 2, np.int64)
    for ln in lengths[order]:
        count[ln] += 1
    first_code = np.zeros(maxlen + 2, np.uint64)
    first_index = np.zeros(maxlen + 2, np.int64)
    idx = 0
    for ln in range(1, maxlen + 1):
        first_index[ln] = idx
        if count[ln]:
            first_code[ln] = codes[order[idx]]
        idx += count[ln]
    sym = _huff_unpack(words, n, first_code, first_index, count, order.astype(np.int64), maxlen)
    vals = sym + lo
    if nesc:
        vals[sym == k - 1] = esc_vals
    return vals.astype(dtype).reshape(shape)


# --------------------------------------------------------------------------------------------- registry


def warmup():
    """Compile the numba kernels before anything is timed."""
    a = np.random.default_rng(0).normal(size=(8, 9, 10)).astype(np.float32)
    for m in ("interp", "lorenzo"):
        predictive_decode(*predictive_encode(a, 0.01, m))
    q = np.arange(-5, 5, dtype=np.int16)
    huffzstd_decode(huffzstd_encode(q), q.dtype, q.shape)


TRANSFORM_GRID = [3e-2, 1e-2, 3e-3, 1e-3, 3e-4, 1e-4, 3e-5, 1e-5, 3e-6, 1e-6]


def build_novel():
    from .codecs import Lossy

    def ok_float_or_int(a):
        return None if a.dtype.kind in "fiu" and a.ndim <= 4 else "numeric ≤4-D"

    def need2d(a):
        return None if a.ndim >= 2 else "1-D data is not a raster"

    R = {}
    R["sz3-pred"] = Lossy("sz3-pred", "SZ3 interpolation predictor (re-implemented)", "prediction", "numba port of SZ3 3.x interpolation + LinearQuantizer",
                          None, lambda a, eb: predictive_encode(a, eb, "interp"), predictive_decode, accepts=ok_float_or_int, abs_bound=True,
                          note="quantization codes (int16/int32, positional order) handed to any lossless codec; outliers and NaN mask stored as zstd side data")
    R["sz3-lorenzo"] = Lossy("sz3-lorenzo", "Lorenzo predictor (re-implemented)", "prediction", "numba, SZ-style 3-D Lorenzo + LinearQuantizer",
                             None, lambda a, eb: predictive_encode(a, eb, "lorenzo"), predictive_decode, accepts=ok_float_or_int, abs_bound=True)
    R["lerc-block"] = Lossy("lerc-block", "LERC-style block quantization (re-implemented)", "quantize", "numpy: 8×8 block minimum + uniform quantization",
                            None, lerc_block_encode, lerc_block_decode, accepts=need2d, abs_bound=True, note="block minima stored as zstd side data")
    R["cdf97"] = Lossy("cdf97", "CDF 9/7 wavelet, uniform coefficient quantization", "transform", "PyWavelets bior4.4 (periodization, full depth)",
                       lambda a: TRANSFORM_GRID, wavelet_encode, wavelet_decode, accepts=lambda a: None if a.dtype.kind in "fiu" else "numeric",
                       note="parameter: quantization step ÷ data range; not point-wise bounded")
    R["dct8"] = Lossy("dct8", "8×8 DCT, uniform coefficient quantization", "transform", "scipy.fft dctn (orthonormal)",
                      lambda a: TRANSFORM_GRID, dct_encode, dct_decode, accepts=need2d, note="parameter: quantization step ÷ data range; flat quantization table")
    return R
