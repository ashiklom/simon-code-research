"""New layouts written for this experiment (phase 4), each aimed at a gap measured in phase 3.

N1 `ctx-ac` (positions): the mask coded bit by bit with an adaptive binary arithmetic coder. Each bit's probability comes
   from counts kept per context; the context is 11 causal neighbours (6 in the same time step: W, WW, N, NN, NW, NE;
   5 in the previous one: the same cell and its 4 neighbours). This is the JBIG idea (context modelling of a bilevel
   image) extended to time. Its target is the KT code length in results/floors.json.
N2 `pred` (values): rank coding. Each non-background value is replaced by its index in the sorted table of distinct
   values (exact and order-preserving: quantised data such as GRIB-packed ERA5 or 0.1 mm/h radar rates becomes small
   integers), predicted from already decoded neighbours in the grid, and the zigzag residuals go to pcodec; the table
   is stored delta-coded. The encoder keeps whichever is smaller: this, or plain pcodec on the values (full-mantissa
   data, where the table would be as big as the data). Predictors (1 byte records which):
     0 none (keys in raster order), 1 W, 2 first wet of W, N, previous step, NW,
     3 2-D Lorenzo W + N − NW where all three are wet (else as 2),
     4 3-D Lorenzo where all seven are wet (else as 3).
   Background neighbours count as "not wet"; nothing is predicted across them.
N3 `tiles` (whole array): per 64×64 tile and time step, store nothing (all background), a sparse list (local mask with
   N1-style coding is too much machinery here, so: the tile's mask bits + values), or the dense tile — whichever is
   smaller, measured with zstd. Implemented to test whether adaptivity at tile level beats one global choice.
"""

from __future__ import annotations

import numba as nb
import numpy as np

from . import coders as K
from .common import Encoded, Rep, gather, scatter, uview, value_mask

# --------------------------------------------------------------------------------------------- N1: context-coded mask

OFFS = np.array([(0, 0, 1), (0, 0, 2), (0, 1, 0), (0, 2, 0), (0, 1, 1), (0, 1, -1),
                 (1, 0, 0), (1, 1, 0), (1, -1, 0), (1, 0, 1), (1, 0, -1)], np.int64)
LIMIT = 1 << 16  # halve the counts of a context when they reach this (keeps adapting)


@nb.njit(cache=True, inline="always")
def _ctx(m, t, y, x, offs):
    T, Y, X = m.shape
    c = 0
    for i in range(offs.shape[0]):
        tt, yy, xx = t - offs[i, 0], y - offs[i, 1], x - offs[i, 2]
        if 0 <= tt < T and 0 <= yy < Y and 0 <= xx < X and m[tt, yy, xx]:
            c |= 1 << i
    return c


@nb.njit(cache=True, inline="always")
def _p16(n0, n1):
    p = (n1 + 0.4) / (n0 + n1 + 0.8)
    q = int(p * 65536.0)
    return 1 if q < 1 else (65535 if q > 65535 else q)


@nb.njit(cache=True)
def _ac_encode(m, offs):
    T, Y, X = m.shape
    k = 1 << offs.shape[0]
    n0 = np.zeros(k, np.float64)
    n1 = np.zeros(k, np.float64)
    out = np.empty(m.size // 4 + 1024, np.uint8)
    p = 0
    x1 = np.uint32(0)
    x2 = np.uint32(0xFFFFFFFF)
    for t in range(T):
        for y in range(Y):
            for x in range(X):
                c = _ctx(m, t, y, x, offs)
                pr = np.uint64(_p16(n0[c], n1[c]))
                rng = np.uint64(x2 - x1)
                xmid = np.uint32(np.uint64(x1) + ((rng >> np.uint64(16)) * pr) + (((rng & np.uint64(0xFFFF)) * pr) >> np.uint64(16)))
                bit = m[t, y, x]
                if bit:
                    x2 = xmid
                    n1[c] += 1
                else:
                    x1 = np.uint32(xmid + np.uint32(1))
                    n0[c] += 1
                if n0[c] + n1[c] >= LIMIT:
                    n0[c] *= 0.5
                    n1[c] *= 0.5
                while ((x1 ^ x2) & np.uint32(0xFF000000)) == 0:
                    if p >= out.size:
                        new = np.empty(out.size * 2, np.uint8)
                        new[: out.size] = out
                        out = new
                    out[p] = np.uint8(x2 >> np.uint32(24))
                    p += 1
                    x1 = np.uint32(x1 << np.uint32(8))
                    x2 = np.uint32((x2 << np.uint32(8)) | np.uint32(255))
    for _ in range(4):
        if p >= out.size:
            new = np.empty(out.size * 2, np.uint8)
            new[: out.size] = out
            out = new
        out[p] = np.uint8(x1 >> np.uint32(24))
        p += 1
        x1 = np.uint32(x1 << np.uint32(8))
    return out[:p]


@nb.njit(cache=True)
def _ac_decode(buf, T, Y, X, offs):
    k = 1 << offs.shape[0]
    n0 = np.zeros(k, np.float64)
    n1 = np.zeros(k, np.float64)
    m = np.zeros((T, Y, X), np.bool_)
    x1 = np.uint32(0)
    x2 = np.uint32(0xFFFFFFFF)
    xv = np.uint32(0)
    p = 0
    for _ in range(4):
        b = buf[p] if p < buf.size else 0
        xv = np.uint32((xv << np.uint32(8)) | np.uint32(b))
        p += 1
    for t in range(T):
        for y in range(Y):
            for x in range(X):
                c = _ctx(m, t, y, x, offs)
                pr = np.uint64(_p16(n0[c], n1[c]))
                rng = np.uint64(x2 - x1)
                xmid = np.uint32(np.uint64(x1) + ((rng >> np.uint64(16)) * pr) + (((rng & np.uint64(0xFFFF)) * pr) >> np.uint64(16)))
                if xv <= xmid:
                    m[t, y, x] = True
                    x2 = xmid
                    n1[c] += 1
                else:
                    x1 = np.uint32(xmid + np.uint32(1))
                    n0[c] += 1
                if n0[c] + n1[c] >= LIMIT:
                    n0[c] *= 0.5
                    n1[c] *= 0.5
                while ((x1 ^ x2) & np.uint32(0xFF000000)) == 0:
                    x1 = np.uint32(x1 << np.uint32(8))
                    x2 = np.uint32((x2 << np.uint32(8)) | np.uint32(255))
                    b = buf[p] if p < buf.size else 0
                    xv = np.uint32((xv << np.uint32(8)) | np.uint32(b))
                    p += 1
    return m


def _as3(shape):
    return (int(np.prod(shape[:-2])) if len(shape) > 2 else 1, shape[-2], shape[-1])


def ctx_mask_encode(mask: np.ndarray) -> bytes:
    m3 = np.ascontiguousarray(mask.reshape(_as3(mask.shape)))
    return _ac_encode(m3, OFFS).tobytes()


def ctx_mask_decode(b: bytes, shape) -> np.ndarray:
    T, Y, X = _as3(shape)
    return _ac_decode(np.frombuffer(b, np.uint8), T, Y, X, OFFS).reshape(shape)


# --------------------------------------------------------------------------------------------- N2: predicted values


def to_keys(vals: np.ndarray) -> np.ndarray:
    """Order-preserving map from value bits to int64 keys (floats: sign-magnitude -> two's complement; ints: as is)."""
    if vals.dtype.kind == "f":
        bits = 8 * vals.dtype.itemsize
        u = uview(vals).astype(np.int64)
        neg = (u >> (bits - 1)) & 1
        mag = u & ((1 << (bits - 1)) - 1)
        return np.where(neg == 1, -mag - 1, mag)
    return vals.astype(np.int64)


def from_keys(keys: np.ndarray, dtype) -> np.ndarray:
    dtype = np.dtype(dtype)
    if dtype.kind == "f":
        bits = 8 * dtype.itemsize
        u = np.where(keys < 0, (-keys - 1) | (1 << (bits - 1)), keys).astype(f"u{dtype.itemsize}")
        return u.view(dtype)
    return keys.astype(dtype)


@nb.njit(cache=True, inline="always")
def _pred(K, W, t, y, x, pid):
    """Prediction (key) for cell (t, y, x) from decoded neighbours. W = wet mask, K = keys (valid where W)."""
    if pid == 0:
        return np.int64(0), False
    w = x > 0 and W[t, y, x - 1]
    if pid == 1:
        return (K[t, y, x - 1], True) if w else (np.int64(0), False)
    n = y > 0 and W[t, y - 1, x]
    nw = x > 0 and y > 0 and W[t, y - 1, x - 1]
    tt = t > 0 and W[t - 1, y, x]
    if pid >= 4 and w and n and nw and tt and W[t - 1, y, x - 1] and W[t - 1, y - 1, x] and W[t - 1, y - 1, x - 1]:
        return (K[t, y, x - 1] + K[t, y - 1, x] + K[t - 1, y, x] - K[t, y - 1, x - 1] - K[t - 1, y, x - 1] - K[t - 1, y - 1, x]
                + K[t - 1, y - 1, x - 1]), True
    if pid >= 3 and w and n and nw:
        return K[t, y, x - 1] + K[t, y - 1, x] - K[t, y - 1, x - 1], True
    if w:
        return K[t, y, x - 1], True
    if n:
        return K[t, y - 1, x], True
    if tt:
        return K[t - 1, y, x], True
    if nw:
        return K[t, y - 1, x - 1], True
    return np.int64(0), False


@nb.njit(cache=True)
def _residuals(K, W, pid):
    T, Y, X = W.shape
    n = 0
    for t in range(T):
        for y in range(Y):
            for x in range(X):
                if W[t, y, x]:
                    n += 1
    r = np.empty(n, np.int64)
    has = np.empty(n, np.bool_)
    i = 0
    for t in range(T):
        for y in range(Y):
            for x in range(X):
                if W[t, y, x]:
                    p, ok = _pred(K, W, t, y, x, pid)
                    r[i] = K[t, y, x] - p
                    has[i] = ok
                    i += 1
    return r, has


@nb.njit(cache=True)
def _reconstruct(r, W, pid):
    T, Y, X = W.shape
    K = np.zeros((T, Y, X), np.int64)
    i = 0
    for t in range(T):
        for y in range(Y):
            for x in range(X):
                if W[t, y, x]:
                    p, ok = _pred(K, W, t, y, x, pid)
                    K[t, y, x] = r[i] + p
                    i += 1
    return K


def _zz(r):
    return ((r << 1) ^ (r >> 63)).astype(np.uint64)


def _unzz(z):
    z = z.astype(np.uint64)
    return ((z >> np.uint64(1)).astype(np.int64)) ^ (-(z & np.uint64(1)).astype(np.int64))


def _pco(x: np.ndarray) -> bytes:
    import pcodec

    if x.size == 0:
        return b""
    x = x.astype(np.uint32) if x.max(initial=0) < 2**32 else x.astype(np.uint64)
    return pcodec.standalone.simple_compress(np.ascontiguousarray(x), pcodec.ChunkConfig(compression_level=8))


def _unpco(b: bytes) -> np.ndarray:
    import pcodec

    return np.zeros(0, np.uint64) if not b else np.asarray(pcodec.standalone.simple_decompress(b)).astype(np.uint64)


PREDICTORS = (0, 1, 2, 3, 4)


def _alpha_pack(alpha: np.ndarray) -> bytes:
    import imagecodecs as ic

    d = np.diff(alpha, prepend=np.int64(0)).astype(np.int64)
    z = ic.zstd_encode(d.tobytes(), level=19)
    p = _pco(_zz(d))
    return (b"z" + z) if len(z) <= len(p) else (b"p" + p)


def _alpha_unpack(b: bytes) -> np.ndarray:
    import imagecodecs as ic

    d = np.frombuffer(ic.zstd_decode(b[1:]), np.int64) if b[:1] == b"z" else _unzz(_unpco(b[1:]))
    return np.cumsum(d)


def pred_values_encode(a: np.ndarray, mask: np.ndarray, predictors=PREDICTORS, allow_pcodec=True) -> tuple[bytes, str]:
    """Values of the cells in `mask`: the smaller of (a) pcodec on the values in raster order and (b) rank coding: each value
    replaced by its index in the sorted table of distinct values (exact, order-preserving), predicted from decoded
    neighbours (best of `predictors`), zigzag residuals to pcodec, plus the table. `allow_pcodec=False` forces (b) (tests)."""
    import pcodec

    a3 = a.reshape(_as3(a.shape))
    W = np.ascontiguousarray(mask.reshape(a3.shape))
    v = a3[W]
    cands = []
    if allow_pcodec or v.size == 0:
        cands.append((b"\xff" + (b"" if v.size == 0 else pcodec.standalone.simple_compress(np.ascontiguousarray(v), pcodec.ChunkConfig(compression_level=8))), "pcodec"))
    if v.size:
        alpha, ids = np.unique(to_keys(v), return_inverse=True)
        tb = _alpha_pack(alpha)
        if not cands or len(tb) < len(cands[0][0]):  # the table alone is already bigger than plain pcodec: skip
            G = np.zeros(a3.shape, np.int64)
            G[W] = ids
            for pid in predictors:
                r, _ = _residuals(G, W, pid)
                cands.append((bytes([pid]) + K.frame(tb, _pco(_zz(r))), f"rank+p{pid}"))
    return min(cands, key=lambda c: len(c[0]))


def pred_values_decode(b: bytes, mask: np.ndarray, dtype) -> np.ndarray:
    import pcodec

    pid = b[0]
    if pid == 0xFF:
        return np.zeros(0, dtype) if len(b) == 1 else np.asarray(pcodec.standalone.simple_decompress(b[1:])).astype(dtype, copy=False)
    tb, rb = K.unframe(b[1:])
    alpha = _alpha_unpack(tb)
    W = np.ascontiguousarray(mask.reshape(_as3(mask.shape)))
    G = _reconstruct(_unzz(_unpco(rb)), W, pid)
    return from_keys(alpha[G[W]], dtype)


def _dense_rank_rep():
    """Control for N2: the same rank coding + prediction on the whole dense grid (background is just another value)."""

    def enc(a, bg):
        m = np.ones(a.shape, bool)
        b, mode = pred_values_encode(a, m)
        return Encoded(b, len(b), {}, {"mode": mode})

    def dec(e, dtype, shape, bg):
        return pred_values_decode(e.payload, np.ones(shape, bool), dtype).reshape(shape)

    return Rep("dense-rank", "Dense rank coding + prediction (control for N2)", "novel", "this experiment (numba) + pcodec", enc, dec,
               note="every cell, background included, coded as in N2: the smaller of pcodec and rank ids + best predictor + pcodec")


# --------------------------------------------------------------------------------------------- full layouts


def _novel_rep(key, name, mask_coder: str, value_coder: str, note: str):
    import pcodec

    def enc(a, bg):
        m = value_mask(a, bg)
        if mask_coder == "ctx":
            mb = ctx_mask_encode(m)
        else:
            import imagecodecs as ic

            mb = ic.zstd_encode(K.leb128_encode(K.run_lengths(m.reshape(-1))), level=19)
        if value_coder == "pred":
            vb, pid = pred_values_encode(a, m)
        else:
            _, vals = gather(a, bg)
            vb = b"" if vals.size == 0 else pcodec.standalone.simple_compress(np.ascontiguousarray(vals), pcodec.ChunkConfig(compression_level=8))
            pid = None
        b = K.frame(mb, vb)
        return Encoded(b, len(b), {"positions": len(mb), "values": len(vb)}, {"mode": pid})

    def dec(e, dtype, shape, bg):
        mb, vb = K.unframe(e.payload)
        if mask_coder == "ctx":
            m = ctx_mask_decode(mb, shape)
        else:
            import imagecodecs as ic

            m = K.from_run_lengths(K.leb128_decode(ic.zstd_decode(mb)), int(np.prod(shape))).reshape(shape)
        if value_coder == "pred":
            vals = pred_values_decode(vb, m, dtype)
        else:
            vals = np.zeros(0, dtype) if not vb else np.asarray(pcodec.standalone.simple_decompress(vb)).astype(dtype, copy=False)
        out = np.full(shape, bg, dtype)
        out[m] = vals
        return out

    return Rep(key, name, "novel", "this experiment (numba) + pcodec", enc, dec, sparse=True, note=note)


# --------------------------------------------------------------------------------------------- N3: adaptive tiles


def _tiles_rep(tile=64):
    import imagecodecs as ic

    def enc(a, bg):
        a3 = a.reshape(_as3(a.shape))
        T, Y, X = a3.shape
        m3 = value_mask(a3, bg)
        kinds, parts = [], []
        for t in range(T):
            for y0 in range(0, Y, tile):
                for x0 in range(0, X, tile):
                    mt = m3[t, y0 : y0 + tile, x0 : x0 + tile]
                    if not mt.any():
                        kinds.append(0)
                        continue
                    blk = np.ascontiguousarray(a3[t, y0 : y0 + tile, x0 : x0 + tile])
                    dense = blk.tobytes()
                    sparse = np.packbits(mt.reshape(-1)).tobytes() + blk[mt].tobytes()
                    if len(sparse) < len(dense):
                        kinds.append(1)
                        parts.append(sparse)
                    else:
                        kinds.append(2)
                        parts.append(dense)
        # one zstd stream per kind keeps zstd's window useful across tiles
        k = np.array(kinds, np.uint8)
        s1 = ic.zstd_encode(b"".join(p for p, kk in zip(parts, [x for x in kinds if x]) if kk == 1), level=19)
        s2 = ic.zstd_encode(b"".join(p for p, kk in zip(parts, [x for x in kinds if x]) if kk == 2), level=19)
        kb = ic.zstd_encode(k.tobytes(), level=19)
        b = K.frame(kb, s1, s2)
        return Encoded(b, len(b), {"tile_kinds": len(kb), "sparse_tiles": len(s1), "dense_tiles": len(s2)},
                       {"empty": int((k == 0).sum()), "sparse": int((k == 1).sum()), "dense": int((k == 2).sum())})

    def dec(e, dtype, shape, bg):
        kb, s1, s2 = K.unframe(e.payload)
        kinds = np.frombuffer(ic.zstd_decode(kb), np.uint8)
        b1, b2 = ic.zstd_decode(s1), ic.zstd_decode(s2)
        T, Y, X = _as3(shape)
        out = np.full((T, Y, X), bg, dtype)
        it = np.dtype(dtype).itemsize
        i = p1 = p2 = 0
        for t in range(T):
            for y0 in range(0, Y, tile):
                for x0 in range(0, X, tile):
                    kk = kinds[i]
                    i += 1
                    h, w = min(tile, Y - y0), min(tile, X - x0)
                    if kk == 1:
                        nb_ = (h * w + 7) // 8
                        mt = np.unpackbits(np.frombuffer(b1, np.uint8, nb_, p1), count=h * w).astype(bool).reshape(h, w)
                        p1 += nb_
                        nv = int(mt.sum())
                        out[t, y0 : y0 + h, x0 : x0 + w][mt] = np.frombuffer(b1, dtype, nv, p1)
                        p1 += nv * it
                    elif kk == 2:
                        out[t, y0 : y0 + h, x0 : x0 + w] = np.frombuffer(b2, dtype, h * w, p2).reshape(h, w)
                        p2 += h * w * it
        return out.reshape(shape)

    return Rep("tiles64", "Adaptive 64×64 tiles: empty / mask + values / dense, zstd (19)", "novel", "this experiment", enc, dec, sparse=True,
               note="per tile and time step, the smaller of a sparse and a dense encoding (raw size); kinds and the two tile streams zstd-compressed")


def build_novel() -> dict[str, Rep]:
    reps = [
        _novel_rep("ctx+pcodec", "Context-coded mask (N1) + pcodec values", "ctx", "pcodec",
                   "N1 mask; values as one pcodec stream in raster order"),
        _novel_rep("ctx+pred", "Context-coded mask (N1) + rank-coded, predicted values (N2)", "ctx", "pred",
                   "N1 mask; N2 values: the smaller of pcodec and rank ids (index in the table of distinct values) + best of 5 predictors + pcodec"),
        _novel_rep("runs+pred", "Run-length mask + rank-coded, predicted values (N2)", "runs", "pred",
                   "existing mask coder (runs + zstd) with N2 values, to separate the two contributions"),
        _tiles_rep(64),
        _dense_rank_rep(),
    ]
    return {r.key: r for r in reps}


def build_novel_positions():
    from .components import Comp

    return [Comp("ctx-ac", "context-coded mask (N1: 11 causal neighbours in space and time, adaptive arithmetic coding)", "positions",
                 "this experiment (numba)", ctx_mask_encode, ctx_mask_decode)]
