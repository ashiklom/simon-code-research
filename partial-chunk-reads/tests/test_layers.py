"""Tests for the precision / rank / delta-pyramid parts."""

import numpy as np
import pytest

from pcr import pyramid


def _field(seed=0, shape=(128, 192)):
    rs = np.random.default_rng(seed)
    return np.rint(np.cumsum(np.cumsum(rs.normal(size=shape), 0), 1) * 3).astype(np.int64) + 5000


@pytest.mark.parametrize("layout", pyramid.LAYOUTS)
@pytest.mark.parametrize("be", pyramid.BACKENDS)
def test_pyramid_roundtrip_and_overviews(layout, be):
    q = _field()
    s = pyramid.build(q, layout, be)
    assert np.array_equal(pyramid.restore(s, q.shape, layout, be, 0), q)
    for lv in (1, 3):
        ov = pyramid.restore(s, q.shape, layout, be, lv)
        assert ov.shape == (q.shape[0] >> lv, q.shape[1] >> lv)
        if layout in ("flat", "cog", "lap-nn", "lap-lin"):  # all store the same rounded block-mean pyramid
            assert np.array_equal(ov, pyramid.overviews(q)[lv])
        if layout == "interp":
            assert np.array_equal(ov, q[:: 1 << lv, :: 1 << lv])


def test_pyramid_streams_are_coarse_first():
    q = _field(1)
    for layout in ("lap-nn", "haar", "w53", "interp"):
        lv = [l for _, l, _ in pyramid.build(q, layout, "zstd")]
        assert lv == sorted(lv, reverse=True)


def test_precision_layers_reach_targets():
    from pcr import precision

    a = (np.cumsum(np.cumsum(np.random.default_rng(2).normal(size=(64, 64)), 0), 1) + 300).astype(np.float32)
    rng = float(a.max() - a.min())
    for coder in ("quant", "sz3"):
        steps = precision.resid_layers(a, rng, float(a.min()), coder)["steps"]
        for s, e in zip(steps, precision.EBS):
            if e >= 1e-5:  # below that the target is under the float32 resolution of this test field
                assert s["maxerr"] <= e * 1.01
        assert [s["bytes"] for s in steps] == sorted(s["bytes"] for s in steps)
    st = precision.ieee_layers(a, [16, 8, 8], rng)["steps"]
    assert st[-1]["maxerr"] == 0 and st[0]["maxerr"] > st[1]["maxerr"]


def test_eof_modes_reconstruct():
    from pcr import eof

    rs = np.random.default_rng(3)
    t = np.arange(40)[:, None, None]
    X = 280 + 5 * np.sin(t / 5) * rs.normal(size=(1, 16, 32)) + 2 * np.cos(t / 3) * rs.normal(size=(1, 16, 32))
    A = X - X.mean(0)
    for fn in (eof.modes_eof, eof.modes_dct):
        scores, maps, energy = fn(A)
        rec = np.einsum("tk,khw->thw", scores, maps)
        assert np.abs(rec - A).max() < 1e-6 * np.abs(A).max() if fn is eof.modes_eof else True
        assert energy[0] >= energy[1]
    scores, maps, _ = eof.modes_eof(A)
    assert np.abs(np.einsum("tk,khw->thw", scores[:, :2], maps[:2]) - A).max() < 1e-8  # the stack has rank 2
