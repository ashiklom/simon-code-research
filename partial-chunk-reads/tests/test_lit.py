"""co-msb, co-wbp, co-zpyr, zlib restart points and the index-placement replay."""

import numpy as np
import pytest

from pcr import lit
from pcr.co import msb, wbp, zpyr
from pcr.probes import zlibidx
from pcr.store import RangeStore, Reader
from pcr.util import Container

from test_codecs import A, R



def _ranges(a):
    x = a.astype(np.float64)
    f = x[np.isfinite(x)]
    q = lambda p: float(np.quantile(f, p))
    return [(q(0.99), np.inf), (q(0.25), q(0.75)), (-np.inf, q(0.01)), (q(0.5), q(0.5)), (f.max() + 1, np.inf)]


@pytest.mark.parametrize("k", list(A))
@pytest.mark.parametrize("maxb", [4, 64])
def test_msb(k, maxb):
    a = A[k]
    b = msb.encode(a, maxb)
    assert np.array_equal(msb.decode(R(b)), a, equal_nan=True)
    x = a.astype(np.float64)
    st = msb.stats(R(b))
    assert st["n_valid"] == np.isfinite(x).sum()
    assert np.isclose(st["mean"], np.nanmean(x), rtol=1e-9, atol=1e-12)
    for lo, hi in _ranges(a):
        m = (x >= lo) & (x <= hi)
        n, s = msb.aggregate(R(b), lo, hi)
        assert n == m.sum() and np.isclose(s, x[m].sum(), rtol=1e-9, atol=1e-9)
        assert np.array_equal(msb.where(R(b), lo, hi), np.flatnonzero(m.ravel()))
        nl, nh, sl, sh = msb.bounds(R(b), lo, hi)
        assert nl <= m.sum() <= nh and sl - 1e-6 <= x[m].sum() <= sh + 1e-6
        e = lit.msb_table(R(b), lo, hi)
        assert e["n_lo"] <= m.sum() <= e["n_hi"]


def _fronts():
    g = A["f64"][:128, :256]
    rs = np.random.default_rng(3)
    return (np.where(g > 0, 100.0, 0.0) + np.where(g > 500, 50.0, 0.0) + rs.normal(0, 0.01, g.shape)).astype(np.float32)


@pytest.mark.parametrize("k", ["f32", "f64", "f32neg", "zeros", "u16", "i16", "noise", "fronts"])
@pytest.mark.parametrize("kern", ["haar", "53"])
def test_wbp(k, kern):
    a = _fronts() if k == "fronts" else A[k][:128, :256]
    rng = float(np.ptp(a.astype(np.float64)))
    eb = 1e-4 * rng if a.dtype.kind == "f" else 0.0
    b = wbp.encode(a, eb, kern)
    d = wbp.decode(R(b))
    if eb:
        assert np.abs(d.astype(np.float64) - a).max() <= eb * (1 + 1e-6)
    else:
        assert np.array_equal(d, a)
    w = wbp.WBP(R(b))
    for tg in (1e-1, 3e-2, 1e-2, 3e-3, 1e-3):  # sharp fronts: mid-point fill can overshoot (regression test)
        cut, steps = w.plan(tg * rng, "max")
        x = wbp.WBP(R(b)).decode(cut)
        pr = w.predict(cut)
        assert np.abs(x - a).max() <= pr[1] * (1 + 1e-9) + 1e-12  # the max bound holds
    # reading more never makes the predicted error worse, and reading everything is exact up to eb
    _, steps = w.plan(0.0)
    p = [s[1] for s in steps]
    assert all(p[i + 1] <= p[i] + 1e-12 for i in range(len(p) - 1))
    s = RangeStore(b)
    ww = wbp.WBP(Reader(s, first=0))
    ww.decode({})
    assert s.bytes_read == ww.nbytes({})


@pytest.mark.parametrize("k", list(A))
@pytest.mark.parametrize("tile", [32, 64])
def test_zpyr(k, tile):
    a = A[k]
    b = zpyr.encode(a, 0.0, tile)
    assert np.array_equal(zpyr.decode(R(b)), a, equal_nan=True)
    x = a.astype(np.float64)
    for lo, hi in _ranges(a):
        m = ((x >= lo) & (x <= hi)).sum()
        for lv in (("chunk", "tile", "block"), ("chunk", "block")):
            assert zpyr.count(R(b), lo, hi, lv)[0] == m


def test_zpyr_eb():
    a = A["f32"]
    eb = 0.01
    b = zpyr.encode(a, eb, 64)
    d = zpyr.decode(R(b))
    assert np.abs(d.astype(np.float64) - a).max() <= eb * (1 + 1e-6)


@pytest.mark.parametrize("k", ["f32", "u16", "nan", "u8"])
@pytest.mark.parametrize("shuffle", [False, True])
def test_zlibidx(k, shuffle):
    a = A[k]
    for rows in (0, 16, 50):
        blob, side, meta = zlibidx.encode(a, rows, shuffle)
        assert np.array_equal(zlibidx.decode_full(blob, meta), a, equal_nan=True)
        if rows:
            for y0, h in ((0, 10), (37, 80), (H - 5, 5)):
                x = zlibidx.window_rows(Reader(RangeStore(blob), first=0), Reader(RangeStore(side), first=0), meta, y0, h)
                assert np.array_equal(x, a[y0 : y0 + h], equal_nan=True)


H = A["f32"].shape[0]


def test_placement_front_replay_matches():
    a = A["f32"]
    for blob, fn in ((msb.encode(a), lambda r: msb.aggregate(r, 281.0, np.inf)), (zpyr.encode(a, 0.0, 32), lambda r: zpyr.count(r, 281.0, np.inf))):
        s = RangeStore(blob)
        rr = lit.RecReader(s, first=256)
        fn(rr)
        c = Container(Reader(RangeStore(blob), first=0))
        secs = [(nm, off, n) for nm, (off, n) in c.index.items()]
        m = lit.replay(rr.calls, len(blob), c.base, secs, "front", S=256)
        assert m["bytes_read"] == s.bytes_read and m["rounds"] == s.rounds
        for lay in ("footer", "footer-rev", "sidecar", "sidecar-cached"):
            mm = lit.replay(rr.calls, len(blob), c.base, secs, lay, S=256)
            assert mm["rounds"] >= 1
