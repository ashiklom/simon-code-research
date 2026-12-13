"""co-wbp: wavelet sub-bands x bit planes (after idx2, Hoang et al. 2021, and progressive MGARD, Liang et al. 2021).

The integer wavelet of co-wavelet (Haar / S-transform or reversible 5/3, K levels) is applied, then each level's three
detail bands are stored as sign + magnitude bit planes, most significant plane first, every (level, plane) an
independent zstd section.  A reader can stop at any *resolution* (skip the finest levels) and any *precision* (skip
the low planes of a level) independently, per level.

The header carries what an error planner needs, computed by the encoder (as progressive MGARD stores an error matrix
per level and bit plane):

* `sse[k][b][t]`: sum of squared coefficient errors in band b of level k when its t lowest planes are not read
  (coefficients whose read planes are all zero are set to 0, the others to the mid-point of the unread bits);
* `maxe[k][b][t]`: the largest such coefficient error;
* the synthesis gains of each band (energy and worst-case L1 weight of its reconstruction functions), from the linear
  version of the transform.

Predicted pixel error: SSE = sum of gain x sse, max <= sum of L1 weight x maxe, plus a rounding term for the integer
lifting steps and the quantisation error for floats.
Floats are quantised with step 2 eb first, so reading everything gives max error eb; integers are lossless.
"""

from __future__ import annotations

import functools

import numpy as np

from ..util import Container, pack_container, pack_ints, unpack_ints, zc, zd
from .wavelet import _fwd2, _inv2

NAME = "co-wbp"
K = 6
BANDS = ("lh", "hl", "hh")


# ---- linear (unrounded) inverse, for the synthesis gains ---------------------------------------------------------


def _haar_lin(l, h):
    out = np.empty(l.shape[:-1] + (2 * l.shape[-1],))
    out[..., ::2] = l + h / 2
    out[..., 1::2] = l - h / 2
    return out


def _53_lin(s, d):
    dp = np.concatenate([d[..., :1], d[..., :-1]], -1)
    e = s - (dp + d) / 4
    en = np.concatenate([e[..., 1:], e[..., -1:]], -1)
    out = np.empty(s.shape[:-1] + (2 * s.shape[-1],))
    out[..., ::2] = e
    out[..., 1::2] = d + (e + en) / 2
    return out


def _inv2_lin(ll, lh, hl, hh, kern):
    f = _haar_lin if kern == "haar" else _53_lin
    sw = lambda v: np.swapaxes(v, 0, 1)
    l = sw(f(sw(ll), sw(lh)))
    h = sw(f(sw(hl), sw(hh)))
    return f(l, h)


@functools.lru_cache(maxsize=None)
def gains(kern, k):
    """(energy, worst-case L1 weight) of one coefficient of each detail band of level k, and of the LL band."""
    n = 32
    out = {}
    for band in BANDS + ("ll",):
        c = {b: np.zeros((n, n)) for b in ("ll",) + BANDS}
        c[band][n // 2, n // 2] = 1.0
        x = _inv2_lin(c["ll"], c["lh"], c["hl"], c["hh"], kern)
        for _ in range(k - 1):
            z = np.zeros_like(x)
            x = _inv2_lin(x, z, z, z, kern)
        s = 1 << k
        a = np.abs(x)
        fold = a.reshape(a.shape[0] // s, s, a.shape[1] // s, s).sum((0, 2))  # sum over all coefficients of the band, per pixel phase
        out[band] = (float((x * x).sum()), float(fold.max()))
    return out


def _quantize(a, eb):
    isf = a.dtype.kind == "f"
    meta = {}
    if isf:
        assert eb > 0
        nan = np.isnan(a)
        fin = a[~nan]
        gmin = float(fin.min()) if fin.size else 0.0
        ulp = float(np.spacing(np.float32(max(abs(gmin), abs(float(fin.max())) if fin.size else 0.0)))) if a.dtype == np.float32 else 0.0
        step = 2 * (eb - 2 * ulp)
        q = np.rint((np.where(nan, gmin, a).astype(np.float64) - gmin) / step).astype(np.int64)
        meta.update(gmin=gmin, step=step)
        assert not nan.any(), "co-wbp: NaN not supported (use co-wavelet)"
    else:
        q = a.astype(np.int64)
    return q, meta


def _recon(m, t):
    if t == 0:
        return m
    top = m >> t
    return np.where(top > 0, (top << t) + (1 << (t - 1)), 0)


def encode(a, eb=0.0, kernel="haar"):
    H, W = a.shape
    q, meta = _quantize(a, eb)
    meta.update(codec=NAME, dtype=a.dtype.str, shape=[H, W], eb=float(eb), kernel=kernel, K=K)
    ll, levels = q, {}
    for k in range(1, K + 1):
        ll, lh, hl, hh = _fwd2(ll, kernel)
        levels[k] = (lh, hl, hh)
    secs = [("LL", pack_ints(np.diff(ll, axis=1, prepend=0)))]
    P, sse, maxe = {}, {}, {}
    for k in range(K, 0, -1):
        c = np.concatenate([x.ravel() for x in levels[k]])
        m = np.abs(c)
        P[k] = int(m.max()).bit_length() if m.size else 0
        n = levels[k][0].size
        sse[k], maxe[k] = [], []
        for bi in range(3):
            mb = m[bi * n : (bi + 1) * n]
            e = [mb - _recon(mb, t) for t in range(P[k] + 1)]
            sse[k].append([float((x.astype(np.float64) ** 2).sum()) for x in e])
            maxe[k].append([int(np.abs(x).max()) if x.size else 0 for x in e])  # mid-point fill can overshoot: absolute error
        if P[k]:
            secs.append((f"s{k}", zc(np.packbits(c < 0).tobytes())))
        for j in range(P[k] - 1, -1, -1):
            secs.append((f"p{k}.{j}", zc(np.packbits((m >> j) & 1).tobytes())))
    meta.update(P={str(k): v for k, v in P.items()}, sse={str(k): v for k, v in sse.items()}, maxe={str(k): v for k, v in maxe.items()})
    return pack_container(meta, secs)


class WBP:
    def __init__(self, reader):
        self.c = Container(reader)
        m = self.m = self.c.meta
        self.K = m["K"]
        self.P = {int(k): v for k, v in m["P"].items()}
        self.sse = {int(k): v for k, v in m["sse"].items()}
        self.maxe = {int(k): v for k, v in m["maxe"].items()}
        self.N = m["shape"][0] * m["shape"][1]
        self.step = m.get("step", 1.0)

    def cost(self, k, t):
        """Bytes of the sections needed to have level k with its t lowest planes unread."""
        names = self.names({k: t})
        return sum(self.c.index[n][1] for n in names if n != "LL")

    def nbytes(self, cut):
        """Bytes a reader fetches for this cut: header, LL and the sections of every level."""
        cut = {k: cut.get(k, self.P[k]) for k in range(1, self.K + 1)}
        return self.c.base + sum(self.c.index[n][1] for n in self.names(cut))

    def names(self, cut):
        out = ["LL"]
        for k, t in cut.items():
            if t < self.P[k]:
                out.append(f"s{k}")
                out += [f"p{k}.{j}" for j in range(self.P[k] - 1, t - 1, -1)]
        return out

    def predict(self, cut):
        """(rmse, max bound) of the reconstruction, in value units, from header metadata only."""
        kern = self.m["kernel"]
        sse = mx = 0.0
        for k in range(1, self.K + 1):
            t = cut.get(k, self.P[k])
            g = gains(kern, k)
            for bi, b in enumerate(BANDS):
                sse += g[b][0] * self.sse[k][bi][t]
                mx += g[b][1] * self.maxe[k][bi][t]
        lossy_q = self.m["eb"] > 0
        # integer lifting rounds where the linear model does not: each level with inexact details adds up to 1/2 unit
        # per 1-D step (2 per level) to the reconstruction; variance about 1/12 per step
        rounding = sum(1 for k in range(1, self.K + 1) if cut.get(k, self.P[k]) > 0)
        rmse = np.sqrt(sse / self.N + rounding / 6) * self.step
        if lossy_q:
            rmse = np.sqrt(rmse**2 + self.step**2 / 12)
        return float(rmse), float((mx + rounding) * self.step + (self.m["eb"] if lossy_q else 0.0))

    def decode(self, cut):
        """Reconstruction (float64 values) for cut = {level: number of unread low planes} (missing level = nothing read)."""
        cut = {k: cut.get(k, self.P[k]) for k in range(1, self.K + 1)}
        self.c.fetch(self.names(cut))
        H, W = self.m["shape"]
        h, w = H >> self.K, W >> self.K
        ll = np.cumsum(unpack_ints(self.c.get("LL")).astype(np.int64).reshape(h, w), axis=1)
        for k in range(self.K, 0, -1):
            n = h * w
            t = cut[k]
            if t >= self.P[k]:
                bands = [np.zeros((h, w), np.int64)] * 3
            else:
                m = np.zeros(3 * n, np.int64)
                for j in range(self.P[k] - 1, t - 1, -1):
                    m |= np.unpackbits(np.frombuffer(zd(self.c.get(f"p{k}.{j}")), np.uint8))[: 3 * n].astype(np.int64) << j
                m = _recon(m, t)
                sgn = np.unpackbits(np.frombuffer(zd(self.c.get(f"s{k}")), np.uint8))[: 3 * n].astype(bool)
                c = np.where(sgn, -m, m)
                bands = [c[i * n : (i + 1) * n].reshape(h, w) for i in range(3)]
            ll = _inv2(ll, *bands, self.m["kernel"])
            h, w = 2 * h, 2 * w
        return self.m["gmin"] + ll * self.step if "gmin" in self.m else ll.astype(np.float64)

    def plan(self, target, kind="rmse"):
        """Greedy: add the (level, plane) section with the largest predicted error drop per byte until the predicted
        error meets the target.  Returns (cut, list of steps (detail bytes, predicted rmse, predicted max, cut))."""
        cut = {k: self.P[k] for k in range(1, self.K + 1)}
        idx = 0 if kind == "rmse" else 1
        cur = self.predict(cut)
        steps = [(0, *cur, dict(cut))]
        while cur[idx] > target and any(cut[k] > 0 for k in cut):
            best, bk = None, None
            for k in cut:
                if cut[k] == 0:
                    continue
                trial = {**cut, k: cut[k] - 1}
                gain = cur[idx] - self.predict(trial)[idx]
                b = self.c.index[f"p{k}.{cut[k] - 1}"][1] + (self.c.index[f"s{k}"][1] if cut[k] == self.P[k] else 0)
                score = gain / max(b, 1)
                if best is None or score > best:
                    best, bk = score, k
            cut[bk] -= 1
            cur = self.predict(cut)
            steps.append((sum(self.cost(k, cut[k]) for k in cut), *cur, dict(cut)))
        return cut, steps


def decode(reader):
    w = WBP(reader)
    x = w.decode({k: 0 for k in range(1, w.K + 1)})
    dt = np.dtype(w.m["dtype"])
    return x.astype(dt) if dt.kind == "f" else np.rint(x).astype(dt)
