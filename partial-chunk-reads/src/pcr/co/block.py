"""co-block: the LERC / GRIB2 complex packing / frame-of-reference class, re-ordered for partial reads.

The array is cut into 8 x 8 blocks.  Each block stores its minimum and its residuals bit-packed at the block's own
width, exactly as LERC2 does.  Differences from LERC2: all block minima, widths and valid counts are consolidated
(and compressed) at the front, and the packed blocks are byte aligned (8 x 8 values x w bits = 8 w bytes), so the byte
offset of every block follows from the widths alone.  One addition to the class: the front also stores each block's
mean as an offset from its minimum (floor, at most the block's width in bits: about 1.6 % of the body), which
turns the front index into an exact 8x block-mean overview.

Lossless (`eb=0`, on order-preserving integer views, any dtype) or, for floats, max error `eb` (uniform quantization
with step 2 eb, then the same lossless path).  NaN pixels are replaced by the block's valid minimum and recorded in a
mask section; the per-block valid count is in the front.
"""

from __future__ import annotations

import numba as nb
import numpy as np

from ..util import Container, from_ordered, pack_container, pack_ints, to_ordered, unpack_ints, zc, zd

NAME = "co-block"
BS = 8


@nb.njit(cache=True)
def _pack(res, width, offs, out):
    n, m = res.shape
    for b in range(n):
        w = width[b]
        if w == 0:
            continue
        pos = offs[b] * 8
        for j in range(m):
            v = res[b, j]
            for k in range(w - 1, -1, -1):
                if (v >> np.uint64(k)) & np.uint64(1):
                    out[pos >> 3] |= np.uint8(128 >> (pos & 7))
                pos += 1


@nb.njit(cache=True)
def _unpack(buf, base, width, offs, sel, mins, out):
    m = out.shape[1]
    for i in range(sel.size):
        b = sel[i]
        w = width[b]
        pos = (offs[b] - base) * 8
        for j in range(m):
            v = np.uint64(0)
            for k in range(w):
                v = (v << np.uint64(1)) | np.uint64((buf[pos >> 3] >> (7 - (pos & 7))) & 1)
                pos += 1
            out[i, j] = mins[b] + v


def _blocks(x):
    H, W = x.shape
    return x.reshape(H // BS, BS, W // BS, BS).transpose(0, 2, 1, 3).reshape(-1, BS * BS)


def _unblocks(b, shape):
    H, W = shape
    return b.reshape(H // BS, W // BS, BS, BS).transpose(0, 2, 1, 3).reshape(H, W)


def encode(a, eb=0.0):
    H, W = a.shape
    nan = np.isnan(a) if a.dtype.kind == "f" else None
    has_nan = nan is not None and bool(nan.any())
    meta = dict(codec=NAME, dtype=a.dtype.str, shape=[H, W], eb=float(eb), has_nan=has_nan)
    if eb > 0:
        fin = a[~nan] if has_nan else a
        gmin = float(fin.min()) if fin.size else 0.0  # an all-NaN chunk has no finite range
        ulp = float(np.spacing(np.float32(max(abs(gmin), abs(float(fin.max())))))) if a.dtype == np.float32 and fin.size else 0.0
        step = 2 * (eb - 2 * ulp)
        assert step > 0, "error bound below the data type's resolution"
        q = np.rint(((np.where(nan, gmin, a) if has_nan else a).astype(np.float64) - gmin) / step)
        u = q.astype(np.uint64)
        meta.update(gmin=gmin, step=step)
    else:
        u = to_ordered(a).astype(np.uint64)
    ub = _blocks(u)
    if has_nan:
        nb_ = _blocks(nan)
        nvalid = (BS * BS - nb_.sum(1)).astype(np.uint8)
        big = np.uint64(np.iinfo(np.uint64).max)
        mins = np.where(nb_, big, ub).min(1)
        gm = mins[nvalid > 0].min() if (nvalid > 0).any() else np.uint64(0)
        mins = np.where(nvalid > 0, mins, gm)
        ub = np.where(nb_, mins[:, None], ub)
    else:
        nvalid = None
        mins = ub.min(1)
    res = ub - mins[:, None]
    width = np.array([int(x).bit_length() for x in res.max(1)], np.int64) if res.shape[0] < 4096 else _bitlen(res.max(1))
    offs = np.concatenate([[0], np.cumsum(width * (BS * BS // 8))]).astype(np.int64)
    body = np.zeros(int(offs[-1]), np.uint8)
    _pack(res, width, offs[:-1], body)
    nby, nbx = H // BS, W // BS
    m2 = mins.view(np.int64).reshape(nby, nbx)
    dm = np.diff(m2, axis=1, prepend=np.int64(0))  # row-wise delta of the block minima (wraps mod 2^64)
    if eb == 0 and a.dtype.kind == "f":
        # lossless floats: the block mean is taken in value space, rounded to the dtype, and stored as its offset from
        # the block minimum in the ordered-integer domain (min <= mean <= max, so it fits in the block's width)
        import warnings

        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            mv = np.nanmean(_blocks(a).astype(np.float64), axis=1)
        mu = to_ordered(np.where(np.isnan(mv), 0, mv).astype(a.dtype)).astype(np.uint64)
        moff = np.where(np.isnan(mv), 0, np.maximum(mu, mins) - mins).astype(np.int64)
    else:
        nv = nvalid.astype(np.float64) if has_nan else float(BS * BS)
        with np.errstate(invalid="ignore", divide="ignore"):
            moff = np.where(nv > 0, np.floor(res.astype(np.float64).sum(1) / np.maximum(nv, 1)), 0).astype(np.int64)
    secs = [("mins", pack_ints(dm)), ("widths", pack_ints(width.astype(np.uint8)))]
    if has_nan:
        secs.append(("nvalid", pack_ints(nvalid)))
    secs.append(("means", pack_ints(moff)))
    secs.append(("body", body.tobytes()))
    if has_nan:
        secs.append(("mask", zc(np.packbits(nan).tobytes())))
    return pack_container(meta, secs)


def _bitlen(x):
    x = x.astype(np.uint64)
    w = np.zeros(x.shape, np.int64)
    for s in (32, 16, 8, 4, 2, 1):
        big = x >= (np.uint64(1) << np.uint64(s))
        w += np.where(big, s, 0)
        x = np.where(big, x >> np.uint64(s), x)
    return w + (x > 0)


class Front:
    """Everything a reader gets from the front sections: per-block min, width, valid count, byte offset."""

    def __init__(self, reader, means=True):
        c = self.c = Container(reader)
        m = self.m = c.meta
        H, W = m["shape"]
        self.nby, self.nbx = H // BS, W // BS
        names = ["mins", "widths"] + (["nvalid"] if m["has_nan"] else []) + (["means"] if means else [])
        c.fetch(names)
        self.moff = unpack_ints(c.get("means")).astype(np.int64).view(np.uint64) if means else None
        dm = unpack_ints(c.get("mins")).astype(np.int64).reshape(self.nby, self.nbx)
        self.mins = np.cumsum(dm, axis=1).ravel().view(np.uint64)
        self.width = unpack_ints(c.get("widths")).astype(np.int64)
        self.nvalid = unpack_ints(c.get("nvalid")).astype(np.int64) if m["has_nan"] else np.full(self.mins.size, BS * BS, np.int64)
        self.offs = np.concatenate([[0], np.cumsum(self.width * (BS * BS // 8))]).astype(np.int64)
        self.body0 = c.index["body"][0]
        self.dt = np.dtype(m["dtype"])

    def to_value(self, u):
        m = self.m
        if m["eb"] > 0:
            return m["gmin"] + u.astype(np.float64) * m["step"]
        return from_ordered(u.astype(f"u{self.dt.itemsize}"), self.dt)

    def block_means(self):
        """Per-block mean in value units (float64)."""
        if self.m["eb"] > 0 or self.dt.kind != "f":
            # integer domain: the stored offset is a floor; +0.49 removes its expected bias
            base = self.mins.astype(np.float64) if self.m["eb"] > 0 else self.to_value(self.mins).astype(np.float64)
            v = base + self.moff.astype(np.float64) + np.where(self.width > 0, 0.49, 0.0)
            if self.m["eb"] > 0:
                v = self.m["gmin"] + v * self.m["step"]
        else:
            v = self.to_value(self.mins + self.moff).astype(np.float64)
        return np.where(self.nvalid == 0, np.nan, v)

    def bounds(self):
        """Per-block (lo, hi) in value units, float64, NaN where the block has no valid pixel."""
        lo = self.to_value(self.mins).astype(np.float64)
        if self.m["eb"] > 0:
            top = np.uint64(np.iinfo(np.uint64).max)
        elif self.dt.kind == "f":  # saturate at +inf, not in the NaN range above it
            top = np.uint64(to_ordered(np.array([np.inf], self.dt))[0])
        else:
            top = np.uint64(np.iinfo(f"u{self.dt.itemsize}").max)
        span = np.where(self.width >= 64, top, (np.uint64(1) << np.minimum(self.width, 63).astype(np.uint64)) - np.uint64(1))
        hi = self.to_value(self.mins + np.minimum(span, top - np.minimum(self.mins, top))).astype(np.float64)
        bad = self.nvalid == 0
        lo[bad] = np.nan
        hi[bad] = np.nan
        return lo, hi

    def read_blocks(self, sel):
        """Decode the selected blocks -> (len(sel), 64) uint64 (ordered / quantized domain)."""
        sel = np.asarray(sel, np.int64)
        out = np.empty((sel.size, BS * BS), np.uint64)
        if sel.size == 0:
            return out
        out[:] = self.mins[sel][:, None]  # constant blocks (width 0) have no bytes in the body
        ranges = [(self.body0 + int(self.offs[b]), int(self.offs[b + 1] - self.offs[b])) for b in sel if self.width[b]]
        self.c.r.fetch_many(ranges)
        # decode group by group of cached segments
        for seg_off, seg in self.c.r.segs:
            lo_b = np.searchsorted(self.offs[:-1] + self.body0, seg_off, "left")
            hi_b = np.searchsorted(self.offs[1:] + self.body0, seg_off + len(seg), "right")
            pick = np.flatnonzero((sel >= lo_b) & (sel < hi_b))
            if pick.size == 0:
                continue
            tmp = np.empty((pick.size, BS * BS), np.uint64)
            _unpack(np.frombuffer(seg, np.uint8), seg_off - self.body0, self.width, self.offs[:-1], sel[pick], self.mins, tmp)
            out[pick] = tmp
        return out


def decode(reader):
    f = Front(reader, means=False)
    f.c.fetch(["body"] + (["mask"] if f.m["has_nan"] else []))
    n = f.mins.size
    u = f.read_blocks(np.arange(n))
    x = _unblocks(f.to_value(u), f.m["shape"])
    x = x.astype(f.dt) if f.m["eb"] > 0 else x
    if f.m["has_nan"]:
        mask = np.unpackbits(np.frombuffer(zd(f.c.get("mask")), np.uint8))[: x.size].astype(bool).reshape(x.shape)
        x = x.copy()
        x[mask] = np.nan
    return x


def overview(reader, factor, means=True):
    """Overview at `factor` (multiple of 8) with rigorous bounds.  Returns (estimate, lo, hi): the estimate is the
    block mean (means=True) or, from min and width alone as LERC / GRIB would allow, the mid-range."""
    f = Front(reader, means)
    lo, hi = f.bounds()
    k = factor // BS
    w = f.nvalid.reshape(f.nby, f.nbx).astype(np.float64)

    def agg(x):
        x = np.where(np.isnan(x), 0.0, x).reshape(f.nby, f.nbx) * w
        s = x.reshape(f.nby // k, k, f.nbx // k, k).sum((1, 3))
        ws = w.reshape(f.nby // k, k, f.nbx // k, k).sum((1, 3))
        with np.errstate(invalid="ignore", divide="ignore"):
            return np.where(ws > 0, s / ws, np.nan)

    est = agg(f.block_means()) if means else None
    lo, hi = agg(lo), agg(hi)
    return (est if means else (lo + hi) / 2), lo, hi


def stats(reader, means=True):
    f = Front(reader, means)
    lo, hi = f.bounds()
    w = f.nvalid.astype(np.float64)
    ok = w > 0
    n = w.sum()
    mlo, mhi = float((lo[ok] * w[ok]).sum() / n), float((hi[ok] * w[ok]).sum() / n)
    ctr = f.block_means()[ok] if means else (lo[ok] + hi[ok]) / 2
    mean = float((ctr * w[ok]).sum() / n)
    # between-block variance of the block centres + within-block variance assuming a uniform spread.  With the block
    # means the spread is taken as 2 (mean - min); without them it is the bit-width range, which for lossless floats
    # (ordered-integer domain) can be orders of magnitude wider than the data.
    spread = 2 * (ctr - lo[ok]) if means else hi[ok] - lo[ok]
    var = float((w[ok] * ((ctr - mean) ** 2 + spread**2 / 12)).sum() / n)
    return dict(n_valid=int(n), mean=mean, mean_lo=mlo, mean_hi=mhi, sd=float(np.sqrt(var)), min=float(lo[ok].min()), max=float(hi[ok].max()), max_hi=float(hi[ok].max()))


def value_filter(reader):
    f = Front(reader, means=False)
    lo, hi = f.bounds()
    ok = ~np.isnan(lo)
    lo, hi = lo[ok], hi[ok]
    return lambda a, b: bool(((lo <= b) & (hi >= a)).any())


def find(reader, a, b):
    """Exact count of values in [a, b]: the zone map picks candidate blocks, only those are read."""
    f = Front(reader, means=False)
    lo, hi = f.bounds()
    cand = np.flatnonzero((lo <= b) & (hi >= a))
    sure = (lo[cand] >= a) & (hi[cand] <= b) & (f.nvalid[cand] == BS * BS)  # whole block inside the range: no read needed
    need = cand[~sure]
    v = f.to_value(f.read_blocks(need))
    v = (v.astype(f.dt) if f.m["eb"] > 0 else v).astype(np.float64)
    if f.m["has_nan"] and need.size:
        # NaN pixels were replaced by the block minimum; without the mask the count is an upper bound
        pass
    return int(sure.sum() * BS * BS + ((v >= a) & (v <= b)).sum()), int(cand.size), int(need.size)


def window(reader, y0, x0, h, w):
    """Read a spatial window (aligned outward to blocks).  Returns the decoded window."""
    f = Front(reader, means=False)
    by0, by1, bx0, bx1 = y0 // BS, -(-(y0 + h) // BS), x0 // BS, -(-(x0 + w) // BS)
    sel = (np.arange(by0, by1)[:, None] * f.nbx + np.arange(bx0, bx1)[None, :]).ravel()
    u = f.read_blocks(sel)
    x = f.to_value(u).reshape(by1 - by0, bx1 - bx0, BS, BS).transpose(0, 2, 1, 3).reshape((by1 - by0) * BS, (bx1 - bx0) * BS)
    x = x.astype(f.dt) if f.m["eb"] > 0 else x
    return x[y0 - by0 * BS : y0 - by0 * BS + h, x0 - bx0 * BS : x0 - bx0 * BS + w]
