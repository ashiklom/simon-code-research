"""Round trips, partial == truncation of full, layouts tile the object, stock-format parsers agree with the libraries."""

import numpy as np
import pytest

from pcr.co import block, hist, levels, planes, wavelet
from pcr.data import grf
from pcr.probes import bloscfmt, bytestream as bs, others, pcofmt
from pcr.store import RangeStore, Reader
from pcr.util import Container, from_ordered, to_ordered

H, W = 192, 256


def R(b, first=16384):
    return Reader(RangeStore(b), first=first)


def arrays():
    g = grf((H, W), 3.0, seed=1, dtype=np.float64)
    rs = np.random.default_rng(0)
    nan = (280 + 5 * g).astype(np.float32)
    nan[rs.random((H, W)) < 0.3] = np.nan
    nan[:64, :64] = np.nan
    return {
        "f32": (280 + 5 * g).astype(np.float32),
        "f64": (g * 1e3).astype(np.float64),
        "f32neg": (g * 3).astype(np.float32),
        "nan": nan,
        "zeros": np.where(g > 0.5, g, 0).astype(np.float32),
        "u16": np.clip(1000 + 300 * g + rs.normal(0, 3, (H, W)), 0, 65535).astype(np.uint16),
        "i16": (300 * g).astype(np.int16),
        "u8": np.floor((g - g.min()) / (g.max() - g.min()) * 9.99).astype(np.uint8),
        "const": np.full((H, W), 7, np.uint16),
        "noise": rs.random((H, W)).astype(np.float32),
    }


A = arrays()


def eq(a, b):
    return a.dtype == b.dtype and np.array_equal(a, b, equal_nan=True)


def eb_of(a):
    return 1e-3 * float(np.nanmax(a) - np.nanmin(a)) if a.dtype.kind == "f" else 0.0


@pytest.mark.parametrize("name", A)
def test_ordered_view(name):
    a = A[name]
    u = to_ordered(a)
    assert eq(from_ordered(u, a.dtype), a)
    f = a.ravel()[~np.isnan(a.ravel())] if a.dtype.kind == "f" else a.ravel()
    uf = to_ordered(f)
    o = np.argsort(f, kind="stable")
    assert (np.diff(uf[o].astype(np.float64)) >= 0).all()


@pytest.mark.parametrize("name", A)
@pytest.mark.parametrize("group", [8, 4])
def test_planes(name, group):
    a = A[name]
    b = planes.encode(a, group)
    assert eq(planes.decode(R(b)), a)
    c = Container(R(b))
    lay = sorted(c.layout(), key=lambda x: x[1])
    assert lay[0][1] == 0 and all(lay[i][1] + lay[i][2] == lay[i + 1][1] for i in range(len(lay) - 1)) and lay[-1][1] + lay[-1][2] == len(b)
    for k in range(1, c.meta["nplanes"]):
        lo, mid, hi = planes.interval(R(b), k)
        x = a.astype(np.float64)
        ok = np.isfinite(x)
        assert (lo.astype(np.float64)[ok] <= x[ok]).all() and (x[ok] <= hi.astype(np.float64)[ok]).all() or a.dtype.kind == "f" and k * group < 12


@pytest.mark.parametrize("name", A)
def test_hist(name):
    a = A[name]
    b = hist.encode(a)
    assert eq(hist.decode(R(b)), a)
    s = hist.stats(R(b))
    x = a.astype(np.float64)
    assert s["n_valid"] == np.isfinite(x).sum()
    assert np.isclose(s["mean"], np.nanmean(x), rtol=1e-9, atol=1e-9) and s["min"] == np.nanmin(x) and s["max"] == np.nanmax(x)
    assert s["mean_lo"] <= np.nanmean(x) + 1e-9 and np.nanmean(x) <= s["mean_hi"] + 1e-9
    f = hist.value_filter(R(b))
    for v in np.random.default_rng(1).choice(x[np.isfinite(x)], 20):
        assert f(v, v)
    assert not f(np.nanmax(x) + 1, np.inf) and not f(-np.inf, np.nanmin(x) - 1)
    c = hist.coarse(R(b))
    assert np.isclose(np.nanmean(c), np.nanmean(x), rtol=1e-9, atol=1e-9)


@pytest.mark.parametrize("name", A)
@pytest.mark.parametrize("lossy", [False, True])
def test_block(name, lossy):
    a = A[name]
    if lossy and a.dtype != np.float32:
        return
    eb = eb_of(a) if lossy else 0.0
    b = block.encode(a, eb)
    d = block.decode(R(b))
    if lossy:
        assert np.nanmax(np.abs(d.astype(np.float64) - a)) <= eb and np.array_equal(np.isnan(d), np.isnan(a))
    else:
        assert eq(d, a)
    x = d.astype(np.float64)
    est, lo, hi = block.overview(R(b), 8)
    with np.errstate(all="ignore"):
        import warnings

        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            bm = np.nanmean(x.reshape(H // 8, 8, W // 8, 8), axis=(1, 3))
    ok = np.isfinite(bm)
    tol = 1e-9 * max(1.0, float(np.nanmax(np.abs(x))))
    assert (lo[ok] <= bm[ok] + tol).all() and (bm[ok] <= hi[ok] + tol).all()
    assert np.array_equal(np.isnan(est), ~ok)
    step = 2 * eb if lossy else (np.nanmax(np.abs(x)) * 2e-7 if a.dtype.kind == "f" else 1.0)
    assert np.abs(est - bm)[ok].max() <= 1.01 * step + tol
    s = block.stats(R(b))
    assert s["mean_lo"] <= np.nanmean(x) + tol <= s["mean_hi"] + 2 * tol and np.isclose(s["min"], np.nanmin(x))
    f = block.value_filter(R(b))
    for v in np.random.default_rng(1).choice(x[np.isfinite(x)], 20):
        assert f(v, v)
    w = block.window(R(b), 40, 72, 50, 90)
    if not np.isnan(x).any():
        assert np.array_equal(w.astype(np.float64), x[40:90, 72:162])
        thr = float(np.quantile(x, 0.97))
        cnt, _, _ = block.find(R(b), thr, np.inf)
        assert cnt == int((x >= thr).sum())


@pytest.mark.parametrize("name", A)
def test_levels(name):
    a = A[name]
    eb = eb_of(a) if a.dtype.kind == "f" else 0.49
    if a.dtype.kind == "f" and eb == 0:
        return
    b = levels.encode(a, eb)
    d = levels.decode(R(b))
    if a.dtype.kind == "f":
        assert np.nanmax(np.abs(d.astype(np.float64) - a.astype(np.float64))) <= eb * (1 + 1e-9) and np.array_equal(np.isnan(d), np.isnan(a))
    else:
        assert eq(d, a)
    for k in (1, 2, 4, 6):
        assert eq(levels.decode(R(b), k), d[:: 1 << k, :: 1 << k])


@pytest.mark.parametrize("name", A)
@pytest.mark.parametrize("kernel", ["haar", "53"])
def test_wavelet(name, kernel):
    a = A[name]
    isf = a.dtype.kind == "f"
    eb = eb_of(a)
    b = wavelet.encode(a, eb, kernel)
    d = wavelet.decode(R(b))
    if isf:
        assert np.nanmax(np.abs(d.astype(np.float64) - a.astype(np.float64))) <= eb and np.array_equal(np.isnan(d), np.isnan(a))
    else:
        assert eq(d, a)
    if kernel == "haar":
        x = d.astype(np.float64)
        step = 2 * eb if isf else 1.0
        import warnings

        for k in (1, 3, 5):
            f = 1 << k
            with warnings.catch_warnings():
                warnings.simplefilter("ignore")
                bm = np.nanmean(x.reshape(H // f, f, W // f, f), axis=(1, 3))
            ov = wavelet.overview(R(b), k)
            ok = np.isfinite(bm)
            assert np.array_equal(np.isnan(ov), ~ok)
            cnt = np.isfinite(x).reshape(H // f, f, W // f, f).sum((1, 3))
            # rounding of at most half a step per transform step, amplified where few pixels of a block are valid
            assert (np.abs(ov - bm)[ok] <= step * k * f * f / cnt[ok] + 1e-9).all()
        s = wavelet.stats(R(b))
        assert abs(s["mean"] - np.nanmean(x)) <= 6 * step * x.size / np.isfinite(x).sum()


def test_partial_reads_fewer_bytes():
    a = A["f32"]
    for blob, fn in ((planes.encode(a), lambda r: planes.decode(r, 1)), (hist.encode(a), hist.stats), (block.encode(a), block.stats),
                     (levels.encode(a, eb_of(a)), lambda r: levels.decode(r, 4)), (wavelet.encode(a, eb_of(a)), lambda r: wavelet.overview(r, 4))):
        s = RangeStore(blob)
        fn(Reader(s, first=4096))
        assert s.bytes_read < 0.5 * len(blob) and s.requests <= 3


# ---- stock formats ----------------------------------------------------------------------------------------------------


def test_zstd_literal_tables_superset():
    for name in ("u8", "const"):
        a = A[name].astype(np.uint8)
        big = np.tile(a, (8, 8))
        for lvl in (1, 3, 19):
            st, _ = bs.zstd_literal_set(R(bs.enc_zstd(big, lvl)))
            assert set(np.unique(big).tolist()) <= st


def test_shuffle_prefix():
    a = A["f32"]
    b = bs.enc_shuffle_zstd(a, ">")
    assert eq(bs.dec_shuffle(b, a.dtype, a.shape, ">"), a)
    for k in (1, 2, 3):
        s = RangeStore(b)
        p = bs.prefix_planes(s, a.dtype, a.shape, k)
        assert np.array_equal(p, np.frombuffer(a.astype(">f4").tobytes(), np.uint8).reshape(-1, 4).T[:k])


@pytest.mark.parametrize("endian", ["<", ">"])
def test_blosc_streams(endian):
    a = np.tile(A["f32"], (8, 8))
    b = bloscfmt.encode(a, "zstd", endian=endian)
    assert eq(bloscfmt.decode(b, a.dtype, a.shape, endian), a)
    c = bloscfmt.Chunk(R(b))
    assert b"".join(c.read_blocks(list(range(c.nblocks)))) == a.astype(a.dtype.newbyteorder(endian)).tobytes()
    c = bloscfmt.Chunk(R(b))
    p = c.msb_planes(2, endian)
    assert np.array_equal(p, np.frombuffer(a.astype(">f4").tobytes(), np.uint8).reshape(-1, 4).T[:2])


@pytest.mark.parametrize("name", ["f32", "u16", "i16", "zeros", "nan"])
def test_pcodec_bins_contain_values(name):
    a = A[name]
    b = pcofmt.encode(a, one_chunk=True, classic_nodelta=True)
    assert eq(pcofmt.decode(b, a.dtype, a.shape), a)
    m = pcofmt.read_meta(R(b))
    assert m["chunk_n"] == a.size and m["delta"] == "None"
    lo, hi, fr = pcofmt.value_bins(m)
    assert abs(fr.sum() - 1) < 1e-12
    x = a.astype(np.float64).ravel()
    x = x[np.isfinite(x)]
    ok = ~np.isnan(lo)
    order = np.argsort(lo[ok])
    l, h = lo[ok][order], hi[ok][order]
    i = np.searchsorted(l, x, "right") - 1
    assert (i >= 0).all() and (x <= h[i]).all()


def test_lerc_header():
    for name, eb in (("f32", 0.01), ("u16", 0), ("nan", 0.01)):
        a = A[name]
        h = others.lerc_header(R(others.lerc_encode(a, eb)))
        assert h["numValidPixel"] == np.isfinite(a.astype(np.float64)).sum()
        assert abs(h["zMin"] - np.nanmin(a)) <= eb and abs(h["zMax"] - np.nanmax(a)) <= eb


def test_grib_groups_bound_values():
    a = A["u16"]
    b = others.grib_encode(a, "grid_complex")
    d = others.grib_decode(b, a.shape).ravel()
    g = others.grib_groups(R(b))
    assert g["length"].sum() == a.size
    idx = np.repeat(np.arange(g["NG"]), g["length"])
    assert (d >= g["lo"][idx] - 1e-9).all() and (d <= g["hi"][idx] + 1e-9).all()


def test_j2k_truncated_equals_reduced():
    a = np.tile(A["u16"], (2, 2))
    b = others.j2k_encode(a)
    assert eq(others.j2k_decode(b), a)
    for r in (1, 3):
        s = RangeStore(b)
        ov = others.j2k_overview(Reader(s), r)
        assert np.array_equal(ov, others.j2k_decode(b, r)) and s.bytes_read < len(b)


def test_all_nan_chunk():
    from pcr.co import block, levels, planes, wavelet, hist
    from pcr.store import RangeStore, Reader

    a = np.full((64, 128), np.nan, np.float32)
    for mod, kw in ((block, dict(eb=0.0)), (block, dict(eb=0.01)), (planes, {}), (hist, {}), (levels, dict(eb=0.01)), (wavelet, dict(eb=0.01))):
        d = mod.decode(Reader(RangeStore(mod.encode(a, **kw))))
        assert d.shape == a.shape and np.isnan(d).all(), mod.__name__
    f = block.value_filter(Reader(RangeStore(block.encode(a, eb=0.01))))
    assert f(-1e30, 1e30) in (True, False)


def test_zarr_codec_strided_read_is_partial():
    import zarr
    from zarr.storage import MemoryStore

    from pcr.zarr_codec import CoLevelsCodec

    got = []

    class S(MemoryStore):
        async def get(self, key, prototype, byte_range=None):
            r = await super().get(key, prototype, byte_range)
            if r is not None and not key.endswith("zarr.json"):
                got.append(len(r))
            return r

    rs = np.random.default_rng(0)
    a = np.cumsum(np.cumsum(rs.normal(size=(512, 512)), 0), 1).astype(np.float32)
    z = zarr.create_array(S(), shape=a.shape, chunks=(256, 256), dtype=a.dtype, serializer=CoLevelsCodec(eb=0.5), compressors=None, filters=None)
    z[:] = a
    got.clear()
    full = z[:]
    nfull = sum(got)
    assert np.abs(full - a).max() <= 0.5 * (1 + 1e-6)
    got.clear()
    assert np.array_equal(z[::8, ::8], full[::8, ::8])
    assert sum(got) < 0.5 * nfull
    assert np.array_equal(z[5:100:3, 7:9], full[5:100:3, 7:9])  # anything else falls back to a full read


def test_block_constant_chunk_and_partial_blocks():
    from pcr.co import block
    from pcr.store import RangeStore, Reader

    for a, eb in ((np.zeros((64, 64), np.float32), 0.01), (np.full((64, 64), 7, np.uint16), 0.0), (np.zeros((64, 64), np.float32), 0.0)):
        d = block.decode(Reader(RangeStore(block.encode(a, eb))))
        assert np.array_equal(d, a)
    a = np.zeros((64, 64), np.uint16)
    a[:8, :8] = np.arange(64).reshape(8, 8)
    r = Reader(RangeStore(block.encode(a)))
    assert np.array_equal(block.window(r, 0, 0, 64, 64), a)


def test_lerc_nan_roundtrip():
    from pcr.encodings import E

    a = np.linspace(0, 1, 64 * 64, dtype=np.float32).reshape(64, 64)
    a[:20] = np.nan
    d = E["lerc-eb"].decode(E["lerc-eb"].encode(a, 1e-3), a)
    assert np.array_equal(np.isnan(d), np.isnan(a)) and np.nanmax(np.abs(d - a)) <= 1e-3
