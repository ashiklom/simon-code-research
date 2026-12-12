"""co-planes: the shuffle / bitshuffle + LZ class, re-ordered for partial reads.

Values are mapped to order-preserving unsigned integers, cut into groups of `group` bits (8 = byte planes as in
shuffle, 4 = nibble planes), and stored **most significant plane first**, each plane as an independent zstd frame
listed in the front index.  Reading the first k planes gives every value to k*group bits; the unread low bits are
filled at their mid-point (no truncation bias) and each value has a rigorous [lo, hi] interval.
"""

from __future__ import annotations

import numpy as np

from ..util import Container, from_ordered, pack_container, to_ordered, zc, zd

NAME = "co-planes"


def encode(a, group=8):
    u = to_ordered(a).ravel()
    W = 8 * a.itemsize
    nplanes = W // group
    secs = []
    for j in range(nplanes):
        shift = u.dtype.type(W - group * (j + 1))
        p = ((u >> shift) & u.dtype.type((1 << group) - 1)).astype(np.uint8)
        secs.append((f"plane{j}", zc(p.tobytes())))
    return pack_container(dict(codec=NAME, dtype=a.dtype.str, shape=list(a.shape), group=group, nplanes=nplanes), secs)


def _assemble(c, k):
    m = c.meta
    dt = np.dtype(m["dtype"])
    ut = np.dtype(f"u{dt.itemsize}")
    W, g = 8 * dt.itemsize, m["group"]
    k = min(k, m["nplanes"])
    c.fetch([f"plane{j}" for j in range(k)])
    u = np.zeros(int(np.prod(m["shape"])), ut)
    for j in range(k):
        p = np.frombuffer(zd(c.get(f"plane{j}")), np.uint8)
        u |= p.astype(ut) << ut.type(W - g * (j + 1))
    return u, W - g * k, dt, m["shape"]


def decode(reader, k=None, which="mid"):
    """Decode the first k planes (all if None). which: mid | lo | hi fill for the unread bits."""
    c = Container(reader)
    u, rem, dt, shape = _assemble(c, k if k is not None else c.meta["nplanes"])
    if rem:
        if which == "mid":
            u |= u.dtype.type(1) << u.dtype.type(rem - 1)
        elif which == "hi":
            u |= u.dtype.type((1 << rem) - 1)
    return from_ordered(u, dt).reshape(shape)


def interval(reader, k):
    """(lo, mid, hi) value arrays after reading k planes."""
    c = Container(reader)
    u, rem, dt, shape = _assemble(c, k)
    one = u.dtype.type(1)
    lo = from_ordered(u, dt).reshape(shape)
    if rem == 0:
        return lo, lo, lo
    mid = from_ordered(u | (one << u.dtype.type(rem - 1)), dt).reshape(shape)
    hi = from_ordered(u | u.dtype.type((1 << rem) - 1), dt).reshape(shape)
    return lo, mid, hi


def stats(reader, k):
    lo, mid, hi = interval(reader, k)
    f = lambda x: x.astype(np.float64)
    lo, mid, hi = f(lo), f(mid), f(hi)
    out = dict(mean=float(np.nanmean(mid)), sd=float(np.nanstd(mid)), min=float(np.nanmin(mid)), max=float(np.nanmax(mid)),
               n_valid=int(np.isfinite(mid).sum()))
    if np.isnan(lo).sum() == np.isnan(hi).sum() and np.isfinite(lo[~np.isnan(lo)]).all() and np.isfinite(hi[~np.isnan(hi)]).all():
        out.update(mean_lo=float(np.nanmean(lo)), mean_hi=float(np.nanmean(hi)), min_lo=float(np.nanmin(lo)), max_hi=float(np.nanmax(hi)))
    return out


def value_filter(reader, k):
    """Returns may_contain(a, b): can any value lie in [a, b]?  Never a false negative."""
    lo, _, hi = interval(reader, k)
    lo, hi = lo.astype(np.float64).ravel(), hi.astype(np.float64).ravel()
    ok = ~(np.isnan(lo) & np.isnan(hi))
    lo = np.where(np.isnan(lo), -np.inf, lo)[ok]
    hi = np.where(np.isnan(hi), np.inf, hi)[ok]
    return lambda a, b: bool(((lo <= b) & (hi >= a)).any())
