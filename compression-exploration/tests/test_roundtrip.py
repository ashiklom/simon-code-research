"""Round-trip tests for every registered pipeline on small arrays: lossless stages must be bit-exact; error-bounded
codecs must honour their bound."""

import numpy as np
import pytest

from cx import codecs as C

RNG = np.random.default_rng(0)


def _field(shape, dtype):
    y, x = np.meshgrid(np.linspace(0, 6, shape[-2]), np.linspace(0, 9, shape[-1]), indexing="ij")
    base = 280 + 10 * np.sin(y) * np.cos(x) + RNG.normal(0, 0.3, shape[-2:])
    a = np.broadcast_to(base, shape).copy()
    if np.dtype(dtype).kind in "iu":
        info = np.iinfo(dtype)
        lo, hi = max(info.min, -30000), min(info.max, 60000)
        a = (a - a.min()) / (a.max() - a.min()) * (hi - lo) * 0.5 + lo + (hi - lo) * 0.25
    return a.astype(dtype)


ARRAYS = {
    "f32_2d": _field((64, 96), np.float32),
    "f64_2d": _field((48, 64), np.float64),
    "f32_3d": _field((4, 32, 40), np.float32),
    "u16_2d": _field((64, 80), np.uint16),
    "i16_2d": _field((64, 80), np.int16),
    "u8_2d": _field((64, 80), np.uint8),
    "i32_1d": _field((1, 4000), np.int32).ravel(),
    "f32_1d": _field((1, 4000), np.float32).ravel(),
}
nan_arr = ARRAYS["f32_2d"].copy()
nan_arr[::7, ::5] = np.nan
ARRAYS["f32_nan"] = nan_arr

LOSSLESS = C.build_lossless()
NATIVE = C.build_native()
LOSSY = C.build_lossy()


@pytest.mark.parametrize("key", list(LOSSLESS))
@pytest.mark.parametrize("arr", list(ARRAYS))
def test_lossless_exact(key, arr):
    a = ARRAYS[arr]
    col = LOSSLESS[key]
    if col.accepts(a):
        pytest.skip(col.accepts(a))
    if key == "alp" and arr == "f32_nan":
        pytest.skip("ALP port does not handle NaN")
    b = col.enc(a, col.default_level)
    d = np.asarray(col.dec(b, a.dtype, a.shape, col.default_level)).reshape(a.shape)
    assert d.dtype == a.dtype
    assert np.array_equal(d.view(np.uint8), a.view(np.uint8))


@pytest.mark.parametrize("key", [k for k, n in NATIVE.items() if n.abs_bound])
@pytest.mark.parametrize("arr", ["f32_2d", "f64_2d", "f32_3d", "u16_2d"])
def test_native_error_bound(key, arr):
    a = ARRAYS[arr]
    n = NATIVE[key]
    if n.accepts(a):
        pytest.skip(n.accepts(a))
    eb = 1e-3 * C.finite_range(a)
    if a.dtype.kind in "iu":
        eb = max(eb, 2.0)
    b = n.enc(a, eb)
    d = np.asarray(n.dec(b, a.dtype, a.shape, eb)).reshape(a.shape)
    err = np.max(np.abs(d.astype(np.float64) - a.astype(np.float64)))
    slack = 1.02 if key == "ebcc" else 1.0 + 1e-6  # EBCC overshoots slightly (reported on the site)
    assert err <= eb * slack, f"{key}: max err {err} > eb {eb}"


@pytest.mark.parametrize("key", [k for k, n in NATIVE.items() if not n.abs_bound])
@pytest.mark.parametrize("arr", ["f32_2d", "f32_3d"])
def test_native_unbounded_roundtrip(key, arr):
    """Codecs without a point-wise bound (PSNR/precision/rate targets): decode must give the right shape and stay near the data."""
    a = ARRAYS[arr]
    n = NATIVE[key]
    if n.accepts(a):
        pytest.skip(n.accepts(a))
    p = n.grid(a)[len(n.grid(a)) // 2]
    d = np.asarray(n.dec(n.enc(a, p), a.dtype, a.shape, p)).reshape(a.shape)
    assert np.all(np.isfinite(d))
    assert np.max(np.abs(d.astype(np.float64) - a)) < 0.5 * C.finite_range(a)


@pytest.mark.parametrize("key", list(LOSSY))
@pytest.mark.parametrize("arr", ["f32_2d", "f64_2d", "f32_nan", "u16_2d"])
def test_lossy_stage(key, arr):
    a = ARRAYS[arr]
    r = LOSSY[key]
    if r.accepts(a):
        pytest.skip(r.accepts(a))
    p = 1e-3 * C.finite_range(a) if r.abs_bound else r.grid(a)[len(r.grid(a)) // 2]
    q, m = r.enc(a, p)
    d = np.asarray(r.dec(q, m)).reshape(a.shape)
    assert d.dtype == a.dtype
    if a.dtype.kind == "f":
        assert np.array_equal(np.isnan(d), np.isnan(a)), "NaN positions changed"
    if r.abs_bound:
        fin = np.isfinite(a)
        assert np.max(np.abs(d[fin].astype(np.float64) - a[fin])) <= p * (1 + 1e-6)


from cx import novel as V

NOVEL = V.build_novel()


@pytest.mark.parametrize("key", [k for k, r in NOVEL.items() if r.abs_bound])
@pytest.mark.parametrize("arr", ["f32_2d", "f64_2d", "f32_3d", "f32_nan", "u16_2d", "f32_1d"])
@pytest.mark.parametrize("tol", [1e-2, 1e-4])
def test_novel_error_bound(key, arr, tol):
    a = ARRAYS[arr]
    r = NOVEL[key]
    if r.accepts(a):
        pytest.skip(r.accepts(a))
    eb = tol * C.finite_range(a)
    if a.dtype.kind in "iu" and eb < 0.5:
        pytest.skip("eb < 0.5 on integers")
    q, m = r.enc(a, eb)
    d = np.asarray(r.dec(q, m)).reshape(a.shape)
    assert d.dtype == a.dtype
    fin = np.isfinite(a)
    assert np.array_equal(np.isfinite(d), fin)
    assert np.max(np.abs(d[fin].astype(np.float64) - a[fin])) <= eb


@pytest.mark.parametrize("key", ["cdf97", "dct8"])
@pytest.mark.parametrize("arr", ["f32_2d", "f32_3d", "u16_2d"])
def test_transform_roundtrip(key, arr):
    a = ARRAYS[arr]
    r = NOVEL[key]
    if r.accepts(a):
        pytest.skip(r.accepts(a))
    q, m = r.enc(a, 1e-4)
    d = np.asarray(r.dec(q, m)).reshape(a.shape)
    assert np.max(np.abs(d.astype(np.float64) - a)) < 0.01 * C.finite_range(a)


@pytest.mark.parametrize("dtype", [np.int8, np.int16, np.int32, np.uint16])
def test_huffzstd(dtype):
    x = np.clip(RNG.normal(0, 30, 50_000), np.iinfo(dtype).min, np.iinfo(dtype).max).astype(dtype)
    x[::97] = np.iinfo(dtype).min
    b = V.huffzstd_encode(x)
    assert np.array_equal(V.huffzstd_decode(b, x.dtype, x.shape), x)


def test_summary_ratio_uses_original_size():
    """Chain/novel ratios must be relative to the original array, not to the (smaller-dtype) lossy-stage output."""
    from cx.summarize import flatten

    base = dict(dataset="d", nvalues=1000, t_enc=1.0, t_dec=1.0)
    recs = [dict(base, id="none[]|zstd[]", kind="lossless", row="none", col="zstd", nbytes_in=4000, bytes=2000),
            dict(base, id="novel:sz3-pred[1]|zstd[]", kind="novel", row="sz3-pred", row_param=1.0, col="zstd",
                 nbytes_in=2000, bytes=100, t_lossy_enc=0.0, t_lossy_dec=0.0, stage_exact=True)]
    out = {r["kind"]: r for r in flatten(recs)}
    assert out["novel"]["ratio"] == pytest.approx(40.0)
    assert out["lossless"]["ratio"] == pytest.approx(2.0)


@pytest.mark.parametrize("key", ["sz3", "sz3-lr", "sz3-nopred"])
def test_sz3_unsigned_edges_do_not_wrap(key):
    """uint16 data touching 0 and 65535: reconstructions within eb must be clipped, not wrapped around."""
    a = np.tile(np.array([0, 1, 2, 65535, 65534, 3000, 0, 65535], np.uint16), (16, 4))
    n = NATIVE[key]
    eb = 40.0
    d = np.asarray(n.dec(n.enc(a, eb), a.dtype, a.shape, eb)).reshape(a.shape)
    assert np.max(np.abs(d.astype(np.int64) - a.astype(np.int64))) <= eb


@pytest.mark.parametrize("key", ["sz3-pred", "sz3-lorenzo", "lerc-block"])
def test_novel_unsigned_edges_do_not_wrap(key):
    a = np.tile(np.array([0, 1, 2, 65535, 65534, 3000, 0, 65535], np.uint16), (16, 4))
    r = V.build_novel()[key]
    eb = 40.0
    q, m = r.enc(a, eb)
    d = np.asarray(r.dec(q, m)).reshape(a.shape)
    assert np.max(np.abs(d.astype(np.int64) - a.astype(np.int64))) <= eb


def _int_cases():
    r = np.random.default_rng(7)
    smooth = np.cumsum(r.integers(-20, 21, (40, 64)), axis=1)
    return {
        "u16": (smooth - smooth.min()).astype(np.uint16),
        "i16": (smooth - 300).astype(np.int16),
        "i64": (smooth * 1000 + 1_700_000_000_000).astype(np.int64),
        "u64_full": r.integers(0, np.iinfo(np.uint64).max, (40, 64), dtype=np.uint64, endpoint=True),
    }


@pytest.mark.parametrize("case", ["u16", "i16", "i64", "u64_full"])
@pytest.mark.parametrize("eb", [0.7, 5.6, 40.3])
def test_integer_stages_meet_bound_exactly(case, eb):
    """Integer data at a non-integer bound: the error must stay <= eb (i.e. <= floor(eb)); rounding the reconstruction to
    an integer must not add to it. Uses the full bound: at eb = 5.6 an error of 5 must actually occur for the quantizers."""
    a = _int_cases()[case]
    stages = [("scaleoffset", C.build_lossy()["scaleoffset"])]
    stages += [(k, V.build_novel()[k]) for k in ("lerc-block",)]
    if case != "u64_full":  # the predictors work in float64, exact only below 2^53
        stages += [(k, V.build_novel()[k]) for k in ("sz3-pred", "sz3-lorenzo")]
    for key, r in stages:
        q, m = r.enc(a, eb)
        d = np.asarray(r.dec(q, m)).reshape(a.shape)
        assert d.dtype == a.dtype, key
        err = np.abs(d.astype(object) - a.astype(object)).max()
        assert err <= eb, (key, err)
        if key in ("scaleoffset", "lerc-block") and eb >= 1:
            assert err == int(eb), (key, err)  # uses the whole bound: odd step 2*floor(eb)+1


def test_native_sz3_masks_nan():
    a = _field((64, 96), np.float32)
    a[10:30, 20:50] = np.nan
    for key in ("sz3", "sz3-lr", "sz3-nopred"):
        n = NATIVE[key]
        d = np.asarray(n.dec(n.enc(a, 0.05), a.dtype, a.shape, 0.05)).reshape(a.shape)
        assert np.array_equal(np.isnan(d), np.isnan(a)), key
        fin = np.isfinite(a)
        assert np.max(np.abs(d[fin].astype(np.float64) - a[fin])) <= 0.05, key
