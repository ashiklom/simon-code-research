"""co-msb: leading-bit binning with an inverted index (after ALACRITY, Jenkins et al. 2013, and the positional SMAs
of HyPer's Data Blocks, Lang et al. 2016).

Values are mapped to order-preserving unsigned integers.  The top `hb` bits of each value name its bin (`hb` is the
largest number of leading bits that gives at most `maxb` (default 64) distinct bins, so bins follow fixed-precision boundaries,
not quantiles as in co-hist).  The file holds:

* `table`: per bin the leading bits, the exact count, the exact lowest and highest value, and the byte length of its
  position piece (the low-bit piece's length follows from count and width); `sums`: per-bin sum and sum of squares.  As in co-hist, statistics and value filters need only this.
* `pos`: per bin, the sorted positions of its values (delta-coded), one piece per bin.  This is the inverted index:
  it says *where* a bin's values are without reading anything else.
* `low`: per bin, the remaining low bits of its values (offset from the bin's lowest value, bit-packed at the bin's
  own width, byte-aligned per bin), in position order.

So a range query reads the table, then the positions of every bin that overlaps the range, and the low bits only of
the (at most two) bins that straddle a range edge.  An aggregate over a range (count, sum, mean) needs no positions at
all: the table for the bins inside, the low bits of the edge bins.  Lossless for any numeric dtype.
"""

from __future__ import annotations

import struct

import numba as nb
import numpy as np

from ..util import Container, from_ordered, narrow, pack_container, pack_ints, to_ordered, unpack_ints, zc, zd

NAME = "co-msb"
MAXB = 64  # 16-256 compress best; more bins filter more sharply but the inverted index costs ~log2(bins) bits per value


@nb.njit(cache=True)
def _pack_bits(vals, w, out):
    pos = 0
    for i in range(vals.size):
        v = vals[i]
        for k in range(w - 1, -1, -1):
            if (v >> np.uint64(k)) & np.uint64(1):
                out[pos >> 3] |= np.uint8(128 >> (pos & 7))
            pos += 1


@nb.njit(cache=True)
def _unpack_bits(buf, n, w, base, out):
    pos = 0
    for i in range(n):
        v = np.uint64(0)
        for k in range(w):
            v = (v << np.uint64(1)) | np.uint64((buf[pos >> 3] >> (7 - (pos & 7))) & 1)
            pos += 1
        out[i] = base + v


def _choose_hb(u, W, maxb):
    lo, hi = 1, W
    best = 1
    while lo <= hi:  # number of distinct leading-bit values grows with hb: binary search
        mid = (lo + hi) // 2
        n = np.unique(u >> u.dtype.type(W - mid)).size
        if n <= maxb:
            best = mid
            lo = mid + 1
        else:
            hi = mid - 1
    return best


def _pos_piece(d):
    if d.size >= 64:
        return b"c" + pack_ints(d)
    x = narrow(d)
    return b"r" + x.dtype.char.encode() + x.tobytes()


def _pos_unpiece(b):
    if b[:1] == b"c":
        return unpack_ints(b[1:]).astype(np.int64)
    return np.frombuffer(b[2:], np.dtype(b[1:2].decode())).astype(np.int64)


def encode(a, maxb=MAXB):
    u = to_ordered(a).ravel()
    W = 8 * u.itemsize
    hb = _choose_hb(u, W, maxb)
    s = u.dtype.type(W - hb)
    hv = (u >> s).astype(np.uint64)
    order = np.argsort(hv, kind="stable")  # positions grouped by bin, ascending inside each bin
    keys, starts, cnt = np.unique(hv[order], return_index=True, return_counts=True)
    low = (u & u.dtype.type((1 << (W - hb)) - 1 if hb < W else 0)).astype(np.uint64)[order]
    vals = a.ravel().astype(np.float64)[order]
    nb_ = keys.size
    lo_low = np.minimum.reduceat(low, starts)
    hi_low = np.maximum.reduceat(low, starts)
    width = np.array([int(x).bit_length() for x in (hi_low - lo_low)], np.int64)
    with np.errstate(invalid="ignore", over="ignore"):
        fin = np.where(np.isfinite(vals), vals, 0.0)
        sm = np.add.reduceat(fin, starts)
        sm2 = np.add.reduceat(fin * fin, starts)
    pos_pieces, low_pieces = [], []
    for b in range(nb_):
        i0, n = starts[b], cnt[b]
        p = order[i0 : i0 + n].astype(np.int64)
        pos_pieces.append(_pos_piece(np.diff(p, prepend=0)))
        buf = np.zeros((n * width[b] + 7) // 8, np.uint8)
        if width[b]:
            _pack_bits(low[i0 : i0 + n] - lo_low[b], int(width[b]), buf)
        low_pieces.append(buf.tobytes())
    plen = np.array([len(x) for x in pos_pieces], np.int64)
    tab = b"".join(len(x).to_bytes(4, "little") + x for x in (pack_ints(np.diff(keys.view(np.int64), prepend=0)), pack_ints(cnt), pack_ints(lo_low.view(np.int64)),
                                                              pack_ints((hi_low - lo_low).view(np.int64)), pack_ints(plen)))
    meta = dict(codec=NAME, dtype=a.dtype.str, shape=list(a.shape), hb=hb, nbins=int(nb_))
    return pack_container(meta, [("table", tab), ("sums", np.concatenate([sm, sm2]).tobytes()), ("pos", b"".join(pos_pieces)), ("low", b"".join(low_pieces))])


class Table:
    def __init__(self, reader, sums=True):
        c = self.c = Container(reader)
        m = self.m = c.meta
        c.fetch(["table", "sums"] if sums else ["table"])
        b, arrs, p = c.get("table"), [], 0
        for _ in range(5):
            n = int.from_bytes(b[p : p + 4], "little")
            arrs.append(unpack_ints(b[p + 4 : p + 4 + n]).astype(np.int64))
            p += 4 + n
        self.dt = np.dtype(m["dtype"])
        self.ut = np.dtype(f"u{self.dt.itemsize}")
        W = 8 * self.dt.itemsize
        sh = np.uint64(W - m["hb"])
        self.keys = np.cumsum(arrs[0]).view(np.uint64)
        self.cnt, self.lo_low, rng, self.plen = arrs[1], arrs[2].view(np.uint64), arrs[3].view(np.uint64), arrs[4]
        self.width = np.array([int(x).bit_length() for x in rng], np.int64)
        self.lo_u = (self.keys << sh) | self.lo_low  # exact lowest and highest value of each bin
        self.hi_u = self.lo_u + rng
        self.lo = from_ordered(self.lo_u.astype(self.ut), self.dt).astype(np.float64)
        self.hi = from_ordered(self.hi_u.astype(self.ut), self.dt).astype(np.float64)
        self.valid = ~np.isnan(self.lo) & ~np.isnan(self.hi)
        self.lbytes = (self.cnt * self.width + 7) // 8
        self.poff = c.index["pos"][0] + np.concatenate([[0], np.cumsum(self.plen)])
        self.loff = c.index["low"][0] + np.concatenate([[0], np.cumsum(self.lbytes)])
        if sums:
            s = np.frombuffer(c.get("sums"), np.float64)
            self.sum, self.sum2 = s[: s.size // 2], s[s.size // 2 :]

    def fetch(self, pos_bins=(), low_bins=()):
        r = [(int(self.poff[b]), int(self.plen[b])) for b in pos_bins] + [(int(self.loff[b]), int(self.lbytes[b])) for b in low_bins if self.lbytes[b]]
        if r:
            self.c.r.fetch_many(r)

    def positions(self, b):
        return np.cumsum(_pos_unpiece(self.c.r.read(int(self.poff[b]), int(self.plen[b]))))

    def values(self, b):
        n, w = int(self.cnt[b]), int(self.width[b])
        out = np.empty(n, np.uint64)
        buf = np.frombuffer(self.c.r.read(int(self.loff[b]), int(self.lbytes[b])), np.uint8) if self.lbytes[b] else np.zeros(1, np.uint8)
        _unpack_bits(buf, n, w, self.lo_u[b], out)
        return from_ordered(out.astype(self.ut), self.dt)


def stats(reader):
    t = Table(reader)
    v = t.valid
    n = int(t.cnt[v].sum())
    mean = float(t.sum[v].sum() / n)
    out = dict(n_valid=n, mean=mean, sd=float(np.sqrt(max(t.sum2[v].sum() / n - mean * mean, 0.0))), min=float(t.lo[v].min()), max=float(t.hi[v].max()))
    return out


def value_filter(reader):
    t = Table(reader, sums=False)
    lo, hi = t.lo[t.valid], t.hi[t.valid]
    return lambda a, b: bool(((lo <= b) & (hi >= a)).any())


def _classify(t, a, b):
    ok = t.valid & (t.lo <= b) & (t.hi >= a)
    inside = ok & (t.lo >= a) & (t.hi <= b)
    return np.flatnonzero(inside), np.flatnonzero(ok & ~inside)


def where(reader, a, b):
    """Exact positions (flat indices) of all values in [a, b]."""
    t = Table(reader, sums=False)
    inside, edge = _classify(t, a, b)
    t.fetch(pos_bins=np.concatenate([inside, edge]), low_bins=edge)
    out = [t.positions(i) for i in inside]
    for i in edge:
        v = t.values(i).astype(np.float64)
        out.append(t.positions(i)[(v >= a) & (v <= b)])
    return np.sort(np.concatenate(out)) if out else np.zeros(0, np.int64)


def aggregate(reader, a, b):
    """Exact count and sum of the values in [a, b]: table for the bins inside, low bits of the edge bins."""
    t = Table(reader)
    inside, edge = _classify(t, a, b)
    t.fetch(low_bins=edge)
    n, s = int(t.cnt[inside].sum()), float(t.sum[inside].sum())
    for i in edge:
        v = t.values(i).astype(np.float64)
        k = (v >= a) & (v <= b)
        n += int(k.sum())
        s += float(v[k].sum())
    return n, s


def bounds(reader, a, b):
    """Count and sum of values in [a, b] from the table alone: (n_lo, n_hi, s_lo, s_hi)."""
    t = Table(reader)
    inside, edge = _classify(t, a, b)
    n0, s0 = int(t.cnt[inside].sum()), float(t.sum[inside].sum())
    ne = t.cnt[edge]
    lo_e, hi_e = np.maximum(t.lo[edge], a), np.minimum(t.hi[edge], b)
    s_lo = s0 + float(np.minimum(0, ne * lo_e).sum())
    s_hi = s0 + float(np.maximum(0, ne * hi_e).sum())
    return n0, n0 + int(ne.sum()), s_lo, s_hi


def coarse(reader):
    """Every value replaced by the mean of its bin (positions of all bins, no low bits)."""
    t = Table(reader)
    nbin = t.keys.size
    t.fetch(pos_bins=range(nbin))
    out = np.full(int(np.prod(t.m["shape"])), np.nan)
    with np.errstate(invalid="ignore", divide="ignore"):
        m = np.where(t.valid, t.sum / np.maximum(t.cnt, 1), np.nan)
    for i in range(nbin):
        out[t.positions(i)] = m[i]
    return out.reshape(t.m["shape"])


def decode(reader):
    t = Table(reader, sums=False)
    nbin = t.keys.size
    t.c.fetch(["pos", "low"])
    out = np.empty(int(np.prod(t.m["shape"])), t.dt)
    for i in range(nbin):
        out[t.positions(i)] = t.values(i)
    return out.reshape(t.m["shape"])
