"""co-hist: the pcodec-style binning / dictionary + entropy-coder class, re-ordered for partial reads.

Each value is coded as (bin index, offset inside the bin), as in pcodec's Classic mode without delta.  Differences:

* the bin table sits at the front and holds, per bin, the **exact** lowest and highest value present, the exact
  count and the sum of the values (pcodec stores a lower bound, a bit width and an ANS weight normalized to 2^k);
* low-cardinality data gets one bin per distinct value (a dictionary), so the table is the exact histogram;
* all bin indices are stored first (one stream), then all offsets (pcodec interleaves them per 256 values).

So: statistics and value filters need only the table; a coarse version of the array needs table + index stream.
"""

from __future__ import annotations

import numba as nb
import numpy as np

from ..util import Container, from_ordered, pack_container, pack_ints, to_ordered, unpack_ints

NAME = "co-hist"


@nb.njit(cache=True)
def _bin_stats(u, vals, idx, nb_):
    lo = np.full(nb_, np.iinfo(np.uint64).max, np.uint64)
    hi = np.zeros(nb_, np.uint64)
    cnt = np.zeros(nb_, np.int64)
    s = np.zeros(nb_, np.float64)
    s2 = np.zeros(nb_, np.float64)
    for i in range(u.size):
        b = idx[i]
        x = np.uint64(u[i])
        if x < lo[b]:
            lo[b] = x
        if x > hi[b]:
            hi[b] = x
        cnt[b] += 1
        v = vals[i]
        if v == v:
            s[b] += v
            s2[b] += v * v
    return lo, hi, cnt, s, s2


@nb.njit(cache=True)
def _pack_var(off, width, idx):
    total = 0
    for i in range(off.size):
        total += width[idx[i]]
    out = np.zeros((total + 63) // 64 + 1, np.uint64)
    pos = 0
    for i in range(off.size):
        w = width[idx[i]]
        if w == 0:
            continue
        v = np.uint64(off[i])
        word, bit = pos >> 6, pos & 63
        out[word] |= v << np.uint64(bit)
        if bit + w > 64:
            out[word + 1] |= v >> np.uint64(64 - bit)
        pos += w
    return out


@nb.njit(cache=True)
def _unpack_var(words, width, idx, lo, out):
    pos = 0
    for i in range(idx.size):
        b = idx[i]
        w = width[b]
        v = np.uint64(0)
        if w:
            word, bit = pos >> 6, pos & 63
            v = words[word] >> np.uint64(bit)
            if bit + w > 64:
                v |= words[word + 1] << np.uint64(64 - bit)
            if w < 64:
                v &= (np.uint64(1) << np.uint64(w)) - np.uint64(1)
            pos += w
        out[i] = lo[b] + v


def _edges(u, nbins):
    """Lower edges of the bins (ordered-uint domain)."""
    if u.itemsize <= 2:
        present = np.flatnonzero(np.bincount(u, minlength=1 << (8 * u.itemsize)))
        if present.size <= 4096:
            return present.astype(np.uint64), True
    else:
        samp = u[:: max(1, u.size // 200_000)]
        if np.unique(samp).size <= 2048:
            uq = np.unique(u)
            if uq.size <= 4096:
                return uq.astype(np.uint64), True
    samp = np.sort(u[:: max(1, u.size // 1_000_000)])
    q = samp[np.linspace(0, samp.size - 1, nbins + 1).astype(np.int64)[:-1]]
    e = np.unique(q).astype(np.uint64)
    e[0] = 0
    return e, False


def encode(a, nbins=256):
    u = to_ordered(a).ravel()
    edges, exact = _edges(u, nbins)
    if a.dtype.kind == "f":  # NaN gets bins of its own
        nan_lo = np.uint64(to_ordered(np.array([np.inf], a.dtype))[0]) + np.uint64(1)
        if not exact and u.max() >= nan_lo:
            edges = np.unique(np.append(edges, nan_lo))
    idx = (np.searchsorted(edges, u.astype(np.uint64), side="right") - 1).astype(np.uint16 if edges.size > 256 else np.uint8)
    lo, hi, cnt, s, s2 = _bin_stats(u, a.ravel().astype(np.float64), idx, edges.size)
    keep = cnt > 0
    if not keep.all():  # drop empty bins
        remap = np.cumsum(keep) - 1
        idx = remap[idx].astype(idx.dtype)
        lo, hi, cnt, s, s2 = lo[keep], hi[keep], cnt[keep], s[keep], s2[keep]
    width = np.array([int(x).bit_length() for x in (hi - lo)], np.int64)
    words = _pack_var((u.astype(np.uint64) - lo[idx]), width, idx)
    # index stream: raw or horizontally delta-coded, whichever is smaller
    i2 = idx.reshape(a.shape)
    d = np.diff(i2.astype(np.int32), axis=-1, prepend=0).ravel()
    c_raw, c_delta = pack_ints(idx), pack_ints(d)
    istream = (b"r" + c_raw) if len(c_raw) <= len(c_delta) else (b"d" + c_delta)
    bins = b"".join(len(x).to_bytes(4, "little") + x for x in (pack_ints(lo.view(np.int64), ("z",)), pack_ints(hi.view(np.int64), ("z",)), pack_ints(cnt, ("z",))))
    sums = np.concatenate([s, s2]).tobytes()
    return pack_container(dict(codec=NAME, dtype=a.dtype.str, shape=list(a.shape), nbins=int(lo.size), exact=bool(exact)),
                          [("bins", bins), ("sums", sums), ("idx", istream), ("off", words.tobytes())])


class Table:
    def __init__(self, c, sums=True):
        c.fetch(["bins", "sums"] if sums else ["bins"])
        b = c.get("bins")
        arrs, p = [], 0
        for _ in range(3):
            n = int.from_bytes(b[p : p + 4], "little")
            arrs.append(unpack_ints(b[p + 4 : p + 4 + n]).astype(np.int64))
            p += 4 + n
        self.dt = np.dtype(c.meta["dtype"])
        ut = np.dtype(f"u{self.dt.itemsize}")
        self.lo_u, self.hi_u, self.cnt = arrs[0].view(np.uint64), arrs[1].view(np.uint64), arrs[2]
        self.lo = from_ordered(self.lo_u.astype(ut), self.dt).astype(np.float64)
        self.hi = from_ordered(self.hi_u.astype(ut), self.dt).astype(np.float64)
        self.valid = ~np.isnan(self.lo)
        if sums:
            s = np.frombuffer(c.get("sums"), np.float64)
            self.sum, self.sum2 = s[: s.size // 2], s[s.size // 2 :]


def stats(reader, sums=True):
    c = Container(reader)
    t = Table(c, sums)
    v = t.valid
    n = int(t.cnt[v].sum())
    lo, hi, cnt = t.lo[v], t.hi[v], t.cnt[v]
    mid = (lo + hi) / 2
    out = dict(n_valid=n, min=float(lo.min()), max=float(hi.max()), mean_lo=float((cnt * lo).sum() / n), mean_hi=float((cnt * hi).sum() / n))
    if sums:
        mean = float(t.sum[v].sum() / n)
        out.update(mean=mean, sd=float(np.sqrt(max(t.sum2[v].sum() / n - mean * mean, 0.0))))
    else:
        mean = float((cnt * mid).sum() / n)
        ex2 = float((cnt * (mid * mid + (hi - lo) ** 2 / 12)).sum() / n)
        out.update(mean=mean, sd=float(np.sqrt(max(ex2 - mean * mean, 0.0))))
    cum = np.cumsum(cnt)
    for q in (0.01, 0.5, 0.99):
        i = int(np.searchsorted(cum, q * n))
        out[f"q{int(q * 100):02d}_lo"], out[f"q{int(q * 100):02d}_hi"] = float(lo[i]), float(hi[i])
    return out


def value_filter(reader):
    t = Table(Container(reader), sums=False)
    lo, hi = t.lo[t.valid], t.hi[t.valid]
    return lambda a, b: bool(((lo <= b) & (hi >= a)).any())


def _index(c):
    s = c.get("idx")
    idx = unpack_ints(s[1:])
    if s[:1] == b"d":
        idx = np.cumsum(idx.reshape(c.meta["shape"]).astype(np.int64), axis=-1).ravel()
    return idx


def coarse(reader):
    """Bin index stream only: every value replaced by the mean of its bin (float64)."""
    c = Container(reader)
    t = Table(c)
    c.fetch(["idx"])
    idx = _index(c)
    with np.errstate(invalid="ignore"):
        m = np.where(t.valid, t.sum / np.maximum(t.cnt, 1), np.nan)
    return m[idx].reshape(c.meta["shape"])


def decode(reader):
    c = Container(reader)
    c.fetch(["bins", "idx", "off"])
    t = Table(c, sums=False)
    idx = _index(c).astype(np.int64)
    width = np.array([int(x).bit_length() for x in (t.hi_u - t.lo_u)], np.int64)
    out = np.empty(idx.size, np.uint64)
    _unpack_var(np.frombuffer(c.get("off"), np.uint64), width, idx, t.lo_u, out)
    return from_ordered(out.astype(f"u{t.dt.itemsize}"), t.dt).reshape(c.meta["shape"])
