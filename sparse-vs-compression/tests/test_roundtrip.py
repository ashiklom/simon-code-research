"""Bit-exact round trips for every representation and component, on small arrays with edge cases."""

from __future__ import annotations

import numpy as np
import pytest

from svc.common import gather, scatter, uview, value_mask
from svc.components import build_positions, build_values
from svc.reps import build_all

SHAPE = (3, 40, 72)


def _cases():
    rng = np.random.default_rng(0)
    base = np.where(rng.random(SHAPE) < 0.1, rng.lognormal(size=SHAPE), 0).astype(np.float32)
    c = {"sparse": (base, 0.0)}
    c["all_bg"] = (np.zeros(SHAPE, np.float32), 0.0)
    c["no_bg"] = (rng.lognormal(size=SHAPE).astype(np.float32) + 1, 0.0)
    one = np.zeros(SHAPE, np.float32)
    one[-1, -1, -1] = 2.5
    c["one_corner"] = (one, 0.0)
    negz = base.copy()
    negz[0, 0, :5] = -0.0
    c["neg_zero"] = (negz, 0.0)
    nanbg = np.where(base > 0, base, np.nan).astype(np.float32)
    c["nan_bg"] = (nanbg, np.nan)
    nanval = base.copy()
    nanval[1, 2, 3] = np.nan
    c["nan_value"] = (nanval, 0.0)
    u16 = np.where(base > 0, (base * 100).astype(np.uint16), 65535).astype(np.uint16)
    c["u16_fill"] = (u16, 65535)
    c["quantised"] = (np.where(base > 0, np.maximum(np.round(base * 10) / 10, 0.1), 0).astype(np.float32), 0.0)
    return c


CASES = _cases()
REPS = build_all()
KNOWN = {  # documented limitations: (rep, case) pairs that are not bit-exact by design
    ("lerc0", "neg_zero"), ("lerc-mask", "neg_zero"), ("openvdb", "neg_zero"),
    ("lerc-mask", "nan_value"), ("lerc0", "nan_value"), ("openvdb", "nan_value"),
}


def bits_equal(a, b):
    b = np.asarray(b).reshape(a.shape).astype(a.dtype, copy=False)
    return np.array_equal(uview(a), uview(b))


@pytest.mark.parametrize("case", list(CASES))
@pytest.mark.parametrize("key", list(REPS))
def test_rep_roundtrip(key, case):
    a, bg = CASES[case]
    r = REPS[key]
    why = r.accepts(a, bg)
    if why:
        pytest.skip(why)
    if (key, case) in KNOWN:
        pytest.xfail("documented limitation")
    e = r.enc(a, bg)
    assert e.size > 0
    b = r.dec(e, a.dtype, a.shape, bg)
    assert bits_equal(a, b), key


@pytest.mark.parametrize("case", list(CASES))
def test_components(case):
    a, bg = CASES[case]
    m = value_mask(a, bg)
    for c in build_positions():
        if c.accepts(m):
            continue
        b = c.enc(m)
        assert np.array_equal(c.dec(b, m.shape), m), c.key
    idx, vals = gather(a, bg)
    for c in build_values():
        b = c.enc(vals)
        v = c.dec(b, vals.dtype, vals.size)
        assert np.array_equal(uview(np.asarray(v, vals.dtype)), uview(vals)), c.key
    assert bits_equal(a, scatter(a.shape, a.dtype, bg, idx, vals))


from svc.novel import build_novel, build_novel_positions  # noqa: E402

NOVEL = build_novel()


@pytest.mark.parametrize("case", list(CASES))
@pytest.mark.parametrize("key", list(NOVEL))
def test_novel_roundtrip(key, case):
    a, bg = CASES[case]
    r = NOVEL[key]
    e = r.enc(a, bg)
    b = r.dec(e, a.dtype, a.shape, bg)
    assert bits_equal(a, b), key


@pytest.mark.parametrize("case", list(CASES))
def test_novel_positions(case):
    a, bg = CASES[case]
    m = value_mask(a, bg)
    for c in build_novel_positions():
        assert np.array_equal(c.dec(c.enc(m), m.shape), m), c.key


def test_ctx_mask_2d_and_large():
    rng = np.random.default_rng(1)
    for shape in [(50, 70), (2, 3, 300, 200)]:
        m = rng.random(shape) < 0.03
        for c in build_novel_positions():
            assert np.array_equal(c.dec(c.enc(m), m.shape), m)


@pytest.mark.parametrize("case", list(CASES))
def test_rank_path(case):
    from svc.novel import pred_values_decode, pred_values_encode

    a, bg = CASES[case]
    m = value_mask(a, bg)
    for pid in range(5):
        b, mode = pred_values_encode(a, m, predictors=(pid,), allow_pcodec=False)
        assert mode == f"rank+p{pid}" or m.sum() == 0
        v = pred_values_decode(b, m, a.dtype)
        assert np.array_equal(uview(np.asarray(v, a.dtype)), uview(a[m]))
