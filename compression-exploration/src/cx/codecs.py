"""Codec registry: lossy stages (matrix rows), lossless stages (columns) and native (integrated) codecs.

One implementation per *algorithm* (see PLAN.md, amendment 1): where several libraries implement the
same algorithm, the one expected to be fastest is used, and the alternatives are listed in IMPLEMENTATIONS.
Everything runs single-threaded.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any, Callable

import numpy as np

# Library imports are lazy so that a broken optional library doesn't break the whole registry.


def _ic():
    import imagecodecs

    return imagecodecs


# --------------------------------------------------------------------------------------------
# helpers


def finite_range(a: np.ndarray) -> float:
    f = a[np.isfinite(a)] if a.dtype.kind == "f" else a
    if f.size == 0:
        return 0.0
    return float(np.max(f).astype("f8") - np.min(f).astype("f8"))


def as_2d(a: np.ndarray) -> np.ndarray:
    """Collapse leading dims so image-style codecs see a 2-D raster (rows x fastest dim)."""
    if a.ndim == 2:
        return a
    return a.reshape(-1, a.shape[-1])


def is_int(dt) -> bool:
    return np.dtype(dt).kind in "iu"


def to_unsigned(a: np.ndarray) -> tuple[np.ndarray, Any]:
    """Bijective signed->unsigned view (offset by 2^(bits-1)); image codecs want unsigned samples."""
    if a.dtype.kind == "u":
        return a, None
    if a.dtype.kind == "i":
        u = a.view(a.dtype.str.replace("i", "u")) ^ np.array(1 << (8 * a.itemsize - 1), dtype=a.dtype.str.replace("i", "u"))
        return u, a.dtype
    raise TypeError(a.dtype)


def from_unsigned(u: np.ndarray, orig_dtype) -> np.ndarray:
    if orig_dtype is None:
        return u
    return (u ^ np.array(1 << (8 * u.itemsize - 1), dtype=u.dtype)).view(orig_dtype)


# --------------------------------------------------------------------------------------------
# Lossless stages (matrix columns)


@dataclass
class Lossless:
    key: str  # e.g. "zstd"
    name: str  # display name
    family: str  # lz | entropy | blosc | numeric | image | float | grib | none
    impl: str  # library actually used
    enc: Callable[[np.ndarray, Any], bytes]
    dec: Callable[[bytes, np.dtype, tuple, Any], np.ndarray]
    levels: list = field(default_factory=lambda: [None])  # parameter sweep on the lossless-only row
    default_level: Any = None  # level used when chained after a lossy stage
    accepts: Callable[[np.ndarray], str | None] = lambda a: None  # None = OK, else reason it's N/A
    alternatives: str = ""  # other implementations of the same algorithm (not benchmarked)
    note: str = ""


def _bytes_codec(enc_fn, dec_fn):
    def enc(a, lvl):
        return enc_fn(np.ascontiguousarray(a).view(np.uint8).ravel(), lvl)

    def dec(b, dtype, shape, lvl):
        return np.frombuffer(dec_fn(b), dtype=np.uint8).view(dtype).reshape(shape)

    return enc, dec


def _ic_bytes(name, **kw):
    ic = _ic()
    e, d = getattr(ic, name + "_encode"), getattr(ic, name + "_decode")
    return _bytes_codec(lambda x, lvl: e(x, level=lvl, **kw) if lvl is not None else e(x, **kw), d)


def _blosc2(codec: str, filters: list[str]):
    import blosc2

    C = {"blosclz": blosc2.Codec.BLOSCLZ, "lz4": blosc2.Codec.LZ4, "lz4hc": blosc2.Codec.LZ4HC, "zlib": blosc2.Codec.ZLIB, "zstd": blosc2.Codec.ZSTD}[codec]
    F = {"shuffle": blosc2.Filter.SHUFFLE, "bitshuffle": blosc2.Filter.BITSHUFFLE, "bytedelta": blosc2.Filter.BYTEDELTA, "delta": blosc2.Filter.DELTA}

    def enc(a, lvl):
        a = np.ascontiguousarray(a)
        fl = [F[f] for f in filters] or [blosc2.Filter.NOFILTER]
        out = []
        # blosc2 chunks are limited to 2 GB; split anyway into <=256 MB pieces
        raw = a.view(np.uint8).ravel()
        step = (256 << 20) // a.itemsize * a.itemsize
        for i in range(0, raw.size, step):
            out.append(blosc2.compress2(raw[i : i + step], typesize=a.itemsize, clevel=5 if lvl is None else lvl, codec=C, filters=fl, nthreads=1))
        import pickle

        return pickle.dumps(out, protocol=5)

    def dec(b, dtype, shape, lvl):
        import pickle

        parts = pickle.loads(b)
        raw = b"".join(blosc2.decompress2(p, nthreads=1) for p in parts)
        return np.frombuffer(raw, dtype=dtype).reshape(shape)

    return enc, dec


def _need_int(max_bits=16, min_ndim=2, allow_float32=False):
    def check(a):
        if a.ndim < min_ndim:
            return "1-D data is not an image"
        if a.dtype.kind == "f":
            if allow_float32 and a.dtype == np.float32:
                return None
            return "needs integer samples"
        if a.itemsize * 8 > max_bits:
            return f"needs ≤{max_bits}-bit integers"
        return None

    return check


def _img(enc_kw: dict, name: str, max_bits=16, allow_float32=False):
    ic = _ic()
    e, d = getattr(ic, name + "_encode"), getattr(ic, name + "_decode")

    def enc(a, lvl):
        x = as_2d(a)
        if x.dtype.kind == "i":
            x, _ = to_unsigned(x)
        kw = dict(enc_kw)
        if lvl is not None:
            kw["level"] = lvl
        return e(np.ascontiguousarray(x), **kw)

    def dec(b, dtype, shape, lvl):
        x = np.asarray(d(b))
        if np.dtype(dtype).kind == "i":
            x = from_unsigned(x.astype(np.dtype(dtype).str.replace("i", "u"), copy=False), np.dtype(dtype))
        return x.reshape(shape).astype(dtype, copy=False)

    return enc, dec, _need_int(max_bits, 2, allow_float32)


def _pcodec():
    import pcodec

    def enc(a, lvl):
        x = np.ascontiguousarray(a).ravel()
        if x.dtype.itemsize == 1:
            return pcodec.standalone.simple_compress(x, pcodec.ChunkConfig(compression_level=8 if lvl is None else lvl, enable_8_bit=True))
        return pcodec.standalone.simple_compress(x, pcodec.ChunkConfig(compression_level=8 if lvl is None else lvl))

    def dec(b, dtype, shape, lvl):
        return np.asarray(pcodec.standalone.simple_decompress(b)).reshape(shape)

    return enc, dec


def _fpzip():
    import fpzip

    def enc(a, lvl):
        return fpzip.compress(np.ascontiguousarray(a), precision=0)

    def dec(b, dtype, shape, lvl):
        return fpzip.decompress(b).reshape(shape)

    return enc, dec


def _zfp_rev():
    ic = _ic()

    def enc(a, lvl):
        x = a if a.ndim <= 4 else a.reshape(-1, *a.shape[-3:])
        return ic.zfp_encode(np.ascontiguousarray(x), mode=ic.ZFP.MODE.REVERSIBLE)

    def dec(b, dtype, shape, lvl):
        return np.asarray(ic.zfp_decode(b)).reshape(shape)

    return enc, dec


def _lerc_lossless():
    ic = _ic()

    def enc(a, lvl):
        return ic.lerc_encode(np.ascontiguousarray(as_2d(a)), level=0.0)

    def dec(b, dtype, shape, lvl):
        return _lerc_dec(b, shape)

    return enc, dec


def _lerc_dec(b, shape):
    """LERC stores NaN as an invalid-pixel mask; decoded invalid pixels are 0 unless the mask is applied."""
    d, m = _ic().lerc_decode(b, masks=True)
    d = np.asarray(d)
    if d.dtype.kind == "f" and m is not None and not np.all(m):
        d = d.copy()
        d[~np.asarray(m, bool).reshape(d.shape)] = np.nan
    return d.reshape(shape)


def _aec():
    ic = _ic()

    def prep(a):
        if a.dtype.kind == "f":
            return a.view(a.dtype.str.replace("f", "u")), None
        return to_unsigned(a)

    def enc(a, lvl):
        u, _ = prep(np.ascontiguousarray(a))
        return ic.aec_encode(u.ravel(), bitspersample=u.itemsize * 8)

    def dec(b, dtype, shape, lvl):
        dt = np.dtype(dtype)
        ut = np.dtype(dt.str.replace("f", "u").replace("i", "u"))
        u = np.frombuffer(ic.aec_decode(b, bitspersample=ut.itemsize * 8), dtype=ut)[: math.prod(shape)]  # output is block-padded
        if dt.kind == "f":
            return u.view(dt).reshape(shape)
        return from_unsigned(u, dt if dt.kind == "i" else None).reshape(shape)

    return enc, dec


def _alp():
    import alp

    def enc(a, lvl):
        return alp.encode(np.ascontiguousarray(a, dtype=np.float64).ravel())

    def dec(b, dtype, shape, lvl):
        return np.asarray(alp.decode(b), dtype=np.float64).astype(dtype).reshape(shape)

    return enc, dec


def _delta_zstd():
    ic = _ic()

    def enc(a, lvl):
        x = np.ascontiguousarray(a)
        if x.dtype.kind not in "iu":
            raise TypeError("integers only")
        flat = x.ravel()
        d = flat.copy()
        d[1:] = flat[1:] - flat[:-1]  # wrapping integer differences; the first value is kept
        return ic.zstd_encode(d.view(np.uint8), level=3 if lvl is None else lvl)

    def dec(b, dtype, shape, lvl):
        d = np.frombuffer(ic.zstd_decode(b), dtype=dtype)
        return np.cumsum(d, dtype=dtype).reshape(shape)

    return enc, dec


def _grib(packing: str):
    """GRIB2 packing of *already integer-quantized* data (scale–offset row): bit-packing or complex + spatial differencing."""

    def enc(a, lvl):
        import eccodes as ec

        x = as_2d(a).astype(np.float64)
        bits = max(1, int(math.ceil(math.log2(float(x.max() - x.min()) + 1)))) if x.size else 1
        msgs = []
        # one message per 2-D slice (max 2^31 points per message; use row blocks of <= 4096 rows)
        rows = min(x.shape[0], 4096)
        for i in range(0, x.shape[0], rows):
            blk = x[i : i + rows]
            h = ec.codes_grib_new_from_samples("regular_ll_sfc_grib2")
            ec.codes_set(h, "Ni", blk.shape[1])
            ec.codes_set(h, "Nj", blk.shape[0])
            ec.codes_set(h, "packingType", packing)
            ec.codes_set(h, "bitsPerValue", bits)
            ec.codes_set_values(h, blk.ravel())
            msgs.append(ec.codes_get_message(h))
            ec.codes_release(h)
        import pickle

        return pickle.dumps(msgs, protocol=5)

    def dec(b, dtype, shape, lvl):
        import pickle

        import eccodes as ec

        out = []
        for m in pickle.loads(b):
            h = ec.codes_new_from_message(m)
            out.append(ec.codes_get_values(h))
            ec.codes_release(h)
        return np.rint(np.concatenate(out)).astype(dtype).reshape(shape)

    def accepts(a):
        if a.dtype.kind == "f":
            return "GRIB packing is applied to scale–offset integers"
        if a.itemsize > 4:
            return "≤32-bit"
        if a.size and max(abs(int(a.min())), abs(int(a.max()))) >= 1 << 24:
            return "|values| ≥ 2²⁴: GRIB2 stores the reference value as a float32, so it cannot be exact"
        if packing == "grid_complex_spatial_differencing" and a.size and int(a.max()) - int(a.min()) >= 1 << 23:
            return "range ≥ 2²³: ecCodes complex packing caps at 23 bits/value and falls back to a binary scale factor (lossy)"
        if a.size and int(a.max()) - int(a.min()) >= 1 << 24:
            return "range ≥ 2²⁴: exceeds GRIB2 simple packing's exact range"
        return None

    return enc, dec, accepts


def _tth_enc_child(x, p):
    from numcodecs_wasm_tthresh import Tthresh

    return bytes(Tthresh(eb_mode="psnr", eb_psnr=p).encode(x))


def _tth_dec_child(b, p):
    from numcodecs_wasm_tthresh import Tthresh

    return np.asarray(Tthresh(eb_mode="psnr", eb_psnr=p).decode(np.frombuffer(b, np.uint8)))


def _in_fresh_process(fn, *args):
    """Run module-level fn in a new Python process (inherits CPU pinning) so WebAssembly memory starts empty each call."""
    import pickle
    import subprocess
    import sys

    # the codec prints diagnostics to stdout: keep a private copy of fd 1 for the result, send fd 1 to stderr
    code = ("import os,pickle,sys; out = os.fdopen(os.dup(1), 'wb'); os.dup2(2, 1); "
            "from cx import codecs as C; fn, args = pickle.load(sys.stdin.buffer); "
            "out.write(pickle.dumps(getattr(C, fn)(*args), protocol=5)); out.flush()")
    r = subprocess.run([sys.executable, "-c", code], input=pickle.dumps((fn.__name__, args), protocol=5),
                       capture_output=True, check=False)
    if r.returncode != 0:
        raise RuntimeError(r.stderr.decode(errors="replace").strip().splitlines()[-1][:200])
    return pickle.loads(r.stdout)


def build_lossless() -> dict[str, Lossless]:
    ic = _ic()
    L: dict[str, Lossless] = {}

    def add(*args, **kw):
        c = Lossless(*args, **kw)
        L[c.key] = c

    add("none", "none (raw bytes)", "none", "numpy", lambda a, l: np.ascontiguousarray(a).tobytes(), lambda b, dt, sh, l: np.frombuffer(b, dt).reshape(sh))
    e, d = _ic_bytes("deflate")
    add("deflate", "DEFLATE", "lz", "libdeflate (imagecodecs)", e, d, levels=[1, 6, 9, 12], default_level=6,
        alternatives="zlib, zlib-ng, gzip, numcodecs Zlib/GZip, netCDF-4/HDF5 deflate (ncks -L), Zarr gzip, zopfli", note="libdeflate level 12 is its maximum (zlib's max is 9)")
    e, d = _ic_bytes("zstd")
    add("zstd", "zstd", "lz", "libzstd (imagecodecs)", e, d, levels=[1, 3, 9, 19], default_level=3,
        alternatives="numcodecs Zstd, zstandard, Zarr zstd codec, netCDF/HDF5 zstd filter (ncks --cmp=zst)")
    e, d = _ic_bytes("lz4")
    add("lz4", "LZ4", "lz", "liblz4 (imagecodecs)", e, d, alternatives="numcodecs LZ4, python-lz4, HDF5 LZ4 filter")
    e, d = _ic_bytes("lz4", hc=True)
    add("lz4hc", "LZ4HC", "lz", "liblz4 HC (imagecodecs)", e, d, levels=[9], default_level=9)
    e, d = _ic_bytes("snappy")
    add("snappy", "Snappy", "lz", "snappy (imagecodecs)", e, d, alternatives="python-snappy, Blosc1 snappy")
    e, d = _ic_bytes("lzf")
    add("lzf", "LZF", "lz", "liblzf (imagecodecs)", e, d, alternatives="h5py LZF filter")
    e, d = _ic_bytes("brotli")
    add("brotli", "Brotli", "lz", "brotli (imagecodecs)", e, d, levels=[1, 6, 11], default_level=6, alternatives="brotli (Python)")
    e, d = _ic_bytes("bz2")
    add("bzip2", "bzip2 (BWT)", "entropy", "libbzip2 (imagecodecs)", e, d, levels=[9], default_level=9,
        alternatives="numcodecs BZ2, Python bz2, netCDF bzip2 filter (ncks --cmp=bz2)")
    e, d = _ic_bytes("lzma")
    add("lzma", "LZMA / xz", "lz", "liblzma (imagecodecs)", e, d, levels=[1, 6, 9], default_level=6, alternatives="numcodecs LZMA, Python lzma")
    e, d = _blosc2("blosclz", [])
    add("blosclz", "BloscLZ", "lz", "c-blosc2", e, d, alternatives="c-blosc1")
    for codec in ["lz4", "zstd", "zlib"]:
        for filt in ["shuffle", "bitshuffle"]:
            e, d = _blosc2(codec, [filt])
            add(f"{filt}+{codec}", f"{filt} + {'DEFLATE' if codec == 'zlib' else codec}", "blosc", "c-blosc2 (1 thread)", e, d,
                alternatives="numcodecs Shuffle/Blosc, HDF5 shuffle filter + codec, bitshuffle library, Zarr blosc codec, ncks --cmp='shf|…'")
    e, d = _blosc2("zstd", ["shuffle", "bytedelta"])
    add("bytedelta+zstd", "shuffle + bytedelta + zstd", "blosc", "c-blosc2 (1 thread)", e, d)
    e, d = _delta_zstd()
    add("delta+zstd", "delta + zstd", "numeric", "numpy + libzstd", e, d, accepts=lambda a: "integer data only (float delta is lossy)" if a.dtype.kind == "f" else None,
        alternatives="numcodecs Delta + Zstd")
    e, d = _aec()
    add("aec", "CCSDS-121 Rice (szip/AEC)", "entropy", "libaec (imagecodecs)", e, d, accepts=lambda a: "≤32-bit samples" if a.itemsize > 4 else None,
        alternatives="szip, HDF5/netCDF szip filter, GRIB2 CCSDS packing, hdf5plugin")
    e, d = _pcodec()
    add("pcodec", "pcodec", "numeric", "pcodec 1.1 (git 7387c94)", e, d, levels=[4, 8, 12], default_level=8,
        alternatives="numcodecs PCodec, Zarr numcodecs.pcodec, numcodecs-wasm-pco, imagecodecs pcodec")
    e, d = _fpzip()
    add("fpzip", "fpzip (lossless)", "float", "fpzip (PyPI)", e, d, accepts=lambda a: None if a.dtype.kind == "f" and a.ndim <= 4 else "float, ≤4-D")
    e, d = _zfp_rev()
    add("zfp-rev", "ZFP reversible", "float", "zfp (imagecodecs)", e, d,
        accepts=lambda a: None if a.dtype in (np.float32, np.float64, np.int32, np.int64) else "f32/f64/i32/i64 only")
    e, d = _lerc_lossless()
    add("lerc0", "LERC lossless", "image", "LERC 4 (imagecodecs)", e, d,
        accepts=lambda a: "1-D data is not a raster" if a.ndim < 2 else "float16 not supported by LERC" if a.dtype == np.float16 else None,
        note="maxZError = 0 is value-exact but not bit-exact: LERC stores −0.0 as +0.0")
    e, d = _alp()
    add("alp", "ALP", "float", "alp-codec (pure Python)", e, d, accepts=lambda a: None if a.dtype.kind == "f" else "floats only",
        note="only implementation available here is pure Python: its speed is not representative of C++/Rust ALP")
    e, d, acc = _img({}, "png")
    add("png", "PNG", "image", "libpng (imagecodecs)", e, d, accepts=acc, alternatives="spng, GRIB2 PNG packing")
    e, d, acc = _img({}, "jpegls")
    add("jpegls", "JPEG-LS (lossless)", "image", "CharLS (imagecodecs)", e, d, accepts=acc)
    e, d, acc = _img({"reversible": True}, "jpeg2k")
    add("j2k-rev", "JPEG 2000 reversible", "image", "OpenJPEG (imagecodecs)", e, d, accepts=acc, alternatives="GRIB2 JPEG2000 packing, Kakadu")
    e, d, acc = _img({"reversible": True}, "htj2k")
    add("htj2k-rev", "HTJ2K reversible", "image", "OpenJPH (imagecodecs)", e, d, accepts=acc)
    e, d, acc = _img({"lossless": True}, "jpegxl", allow_float32=True)
    add("jxl-lossless", "JPEG XL lossless", "image", "libjxl (imagecodecs)", e, d, accepts=acc)
    e, d, acc = _img({"lossless": True, "bitspersample": None}, "jpeg8")

    def ljpeg_enc(a, lvl):
        x = as_2d(a)
        if x.dtype.kind == "i":
            x, _ = to_unsigned(x)
        return ic.jpeg8_encode(np.ascontiguousarray(x), lossless=True, bitspersample=x.itemsize * 8)

    add("ljpeg", "Lossless JPEG (1992)", "image", "libjpeg-turbo (imagecodecs)", ljpeg_enc, d, accepts=acc)

    def webp_enc(a, lvl):
        x = as_2d(a)
        return ic.webp_encode(np.ascontiguousarray(np.dstack([x, x, x])), lossless=True)

    def webp_dec(b, dt, sh, lvl):
        return np.asarray(ic.webp_decode(b))[..., 0].reshape(sh)

    add("webp-lossless", "WebP lossless", "image", "libwebp (imagecodecs)", webp_enc, webp_dec, accepts=_need_int(8, 2),
        note="8-bit grey replicated into RGB (WebP has no single-channel mode)")
    def hz_enc(a, lvl):
        from .novel import huffzstd_encode

        return huffzstd_encode(a)

    def hz_dec(b, dtype, shape, lvl):
        from .novel import huffzstd_decode

        return huffzstd_decode(b, dtype, shape)

    add("huffzstd", "Huffman + zstd (SZ3 back end)", "entropy", "this experiment (numba canonical Huffman) + libzstd", hz_enc, hz_dec,
        accepts=lambda a: "integers only (symbols = values)" if a.dtype.kind not in "iu" else None,
        note="SZ3's lossless back end, re-implemented as a standalone codec for any integer array")
    e, d, acc = _grib("grid_simple")
    add("grib-simple", "GRIB2 simple packing", "grib", "ecCodes", e, d, accepts=acc)
    e, d, acc = _grib("grid_complex_spatial_differencing")
    add("grib-complex", "GRIB2 complex packing + spatial differencing", "grib", "ecCodes", e, d, accepts=acc)
    return L


# Lossless columns used after a lossy stage (a representative subset; the "none" row runs every column at every level)
CHAIN_COLUMNS = [
    "none", "deflate", "zstd", "lz4", "brotli", "shuffle+zstd", "bitshuffle+zstd", "bitshuffle+lz4",
    "aec", "pcodec", "fpzip", "zfp-rev", "lerc0", "png", "jpegls", "j2k-rev", "htj2k-rev", "jxl-lossless", "grib-simple", "grib-complex", "huffzstd",
]


# --------------------------------------------------------------------------------------------
# Lossy stages (matrix rows) that produce an array for a lossless stage


@dataclass
class Lossy:
    key: str
    name: str
    family: str
    impl: str
    # params ordered from lossiest to least lossy; or a callable(eb, a) -> param for abs-error-driven stages
    grid: Callable[[np.ndarray], list]
    enc: Callable[[np.ndarray, Any], tuple[np.ndarray, Any]]
    dec: Callable[[np.ndarray, Any], np.ndarray]
    accepts: Callable[[np.ndarray], str | None] = lambda a: None if a.dtype.kind == "f" else "floating-point only"
    abs_bound: bool = False  # True: param is an absolute error bound (eb)
    alternatives: str = ""
    note: str = ""


def _q(mode):
    ic = _ic()
    return lambda a, p: (ic.quantize_encode(a, mode, int(p)), None)


def _ident_dec(b, meta):
    return b


def keepbits_grid(a):
    m = 23 if a.dtype == np.float32 else 52
    return list(range(0, m + 1))


def _xbitinfo_keepbits(a: np.ndarray, level: float) -> int:
    """Keepbits from bitwise real information (xbitinfo's pure-Python implementation), max over axes like xbitinfo's default."""
    import xarray as xr
    import xbitinfo as xb

    dims = [f"d{i}" for i in range(a.ndim)]
    x = np.where(np.isfinite(a), a, 0).astype(a.dtype)
    # analyse a deterministic subsample of ≤ 2^22 values (xbitinfo is slow on large arrays)
    sl = tuple(slice(0, None, max(1, int(round((x.size / 2**22) ** (1 / x.ndim))))) for _ in range(x.ndim))
    ds = xr.Dataset({"v": (dims, x[sl])})
    info = xb.get_bitinformation(ds, dim=dims[-1], implementation="python")
    kb = xb.get_keepbits(info, inflevel=level)
    # xbitinfo can return negative keepbits when no mantissa bit carries information (e.g. zero-inflated data); keep ≥ 1
    return max(1, int(np.asarray(kb["v"]).max()))


def build_lossy() -> dict[str, Lossy]:
    ic = _ic()
    R: dict[str, Lossy] = {}

    def add(*a, **k):
        r = Lossy(*a, **k)
        R[r.key] = r

    add("bitround", "BitRound", "rounding", "imagecodecs quantize (netCDF-C/NCO code)", keepbits_grid, _q("bitround"), _ident_dec,
        alternatives="numcodecs BitRound, xbitinfo, netCDF-C nc_def_var_quantize, NCO (ncks --qnt_alg=btr), Blosc2 trunc_prec (truncates)")
    add("bitgroom", "BitGroom", "rounding", "imagecodecs quantize (netCDF-C/NCO code)", lambda a: list(range(1, 8 if a.dtype == np.float32 else 16)), _q("bitgroom"), _ident_dec,
        alternatives="netCDF-C, NCO (btg)", note="parameter: decimal significant digits")
    add("gbr", "Granular BitRound", "rounding", "imagecodecs quantize (netCDF-C/NCO code)", lambda a: list(range(1, 8 if a.dtype == np.float32 else 16)), _q("gbr"), _ident_dec,
        alternatives="netCDF-C, NCO (gbr)", note="parameter: decimal significant digits")
    add("digitround", "DigitRound", "rounding", "numba port of NCO's DigitRound", lambda a: list(range(1, 8 if a.dtype == np.float32 else 16)),
        lambda a, p: (digitround(a, int(p)), None), _ident_dec, alternatives="NCO (ncks --qnt_alg=dgr), the only other implementation")
    add("bitshave", "BitShave", "rounding", "numpy mask", keepbits_grid, lambda a, p: (bitshave(a, int(p)), None), _ident_dec,
        alternatives="NCO (ncks --qnt_alg=bitshave), Blosc2 trunc_prec")
    add("quantize", "Quantize (absolute 2^−n step)", "rounding", "imagecodecs quantize 'scale' (= numcodecs Quantize)", lambda a: list(range(-6, 10)),
        lambda a, p: (ic.quantize_encode(a, "scale", int(p)), None), _ident_dec, alternatives="numcodecs Quantize", note="parameter: decimal digits after the point")

    def xbi_enc(a, p):
        kb = _xbitinfo_keepbits(a, float(p))
        return ic.quantize_encode(a, "bitround", kb), {"keepbits": kb}

    add("xbitinfo", "xbitinfo (info-preserving BitRound)", "rounding", "xbitinfo (Python impl.) + imagecodecs BitRound", lambda a: [0.99, 0.999, 0.9999], xbi_enc, _ident_dec,
        note="parameter: fraction of real information kept; not tolerance-driven")

    def f16_enc(a, p):
        if p == "float16":
            return a.astype(np.float16), a.dtype
        return _bf16(a), a.dtype

    def f16_dec(b, meta):
        if b.dtype == np.float16:
            return b.astype(meta)
        return _bf16_dec(b).astype(meta)

    add("half", "cast to float16 / bfloat16", "cast", "numpy", lambda a: ["bfloat16", "float16"], f16_enc, f16_dec, alternatives="numcodecs AsType, imagecodecs bfloat16")

    def so_enc(a, eb):
        """Uniform absolute-error quantization to the smallest unsigned int type (CF scale_factor/add_offset, GRIB2 simple packing, FixedScaleOffset)."""
        if a.dtype.kind in "iu":  # integers: odd integer step 2*floor(eb)+1, exact integer arithmetic (no rounding error on decode)
            from .novel import _smallest_uint, _to_u, int_bound, int_quantize

            e = int_bound(eb)
            lo = a.min() if a.size else np.zeros((), a.dtype)
            q = int_quantize(a, _to_u(lo), e)
            return q.astype(_smallest_uint(int(q.max()) if q.size else 0)), ("int", lo, e, a.dtype)
        fin = np.isfinite(a)
        lo = float(np.min(a[fin])) if fin.any() else 0.0
        hi = float(np.max(a[fin])) if fin.any() else 0.0
        n = int(math.floor((hi - lo) / (2 * eb))) + 1
        dt = np.uint8 if n < 255 else np.uint16 if n < 65535 else np.uint32 if n < 2**32 - 1 else np.uint64
        q = np.rint((np.where(fin, a, lo).astype(np.float64) - lo) / (2 * eb))
        fill = np.iinfo(dt).max
        q = np.where(fin, q, fill).astype(dt)
        return q, (lo, eb, a.dtype, fill)

    def so_dec(q, meta):
        if meta[0] == "int":
            from .novel import _to_u, int_reconstruct

            _, lo, e, dt = meta
            return int_reconstruct(q, _to_u(lo), e, dt)
        lo, eb, dt, fill = meta
        out = (lo + q.astype(np.float64) * 2 * eb).astype(dt)
        if dt.kind == "f":
            out[q == fill] = np.nan
        return out

    add("scaleoffset", "uniform quantization → ints (scale–offset)", "quantize", "numpy (≈ numcodecs FixedScaleOffset)", None, so_enc, so_dec,
        accepts=lambda a: None, abs_bound=True,
        alternatives="numcodecs FixedScaleOffset, CF scale_factor/add_offset (netCDF), HDF5 scale-offset filter, GRIB2 simple-packing quantizer",
        note="parameter: absolute error bound; NaN mapped to the integer type's max as a fill value")
    return R


def _bf16(a):
    u = np.ascontiguousarray(a, dtype=np.float32).view(np.uint32)
    r = ((u + 0x7FFF + ((u >> 16) & 1)) >> 16).astype(np.uint16)  # round to nearest even
    return r


def _bf16_dec(b):
    return (b.astype(np.uint32) << 16).view(np.float32)


def bitshave(a, keep):
    m = 23 if a.dtype == np.float32 else 52
    if keep >= m:
        return a.copy()
    ut = np.uint32 if a.dtype == np.float32 else np.uint64
    mask = ut(~((1 << (m - keep)) - 1) & (2 ** (8 * a.itemsize) - 1))
    return (a.view(ut) & mask).view(a.dtype)


def digitround(a, nsd):
    """DigitRound (Delaunay et al. 2019) as implemented in NCO nco_ppc.c (nco_ppc_bitmask_scl / DGR): keep the bits
    needed for nsd decimal digits given each value's binary exponent, then set the dropped bits to the middle of the interval."""
    from ._dgr import dgr

    return dgr(a, nsd)


# --------------------------------------------------------------------------------------------
# Native (integrated) codecs: one library does the lossy and lossless stages


@dataclass
class Native:
    key: str
    name: str
    row: str  # lossy-stage family key in the matrix
    col: str  # encoder key in the matrix
    impl: str
    grid: Callable[[np.ndarray], list] | None  # param sweep; None => abs_bound uses eb
    enc: Callable[[np.ndarray, Any], bytes]
    dec: Callable[[bytes, np.dtype, tuple, Any], np.ndarray]
    accepts: Callable[[np.ndarray], str | None] = lambda a: None
    abs_bound: bool = False
    bound_kind: str = ""  # what the parameter controls
    alternatives: str = ""
    note: str = ""


def build_native() -> dict[str, Native]:
    ic = _ic()
    N: dict[str, Native] = {}

    def add(*a, **k):
        n = Native(*a, **k)
        N[n.key] = n

    import pysz

    def sz_fns(algo):
        # SZ3 has no NaN handling, so (as for the re-implemented predictors) NaN is replaced by the mean of the finite values
        # before compression and restored from a bit mask, which is zstd-compressed and stored in front of the SZ3 stream.
        def enc(a, eb):
            x = a.astype(np.int32) if a.dtype.kind in "iu" and a.itemsize < 4 else a
            mask = b""
            if x.dtype.kind == "f":
                fin = np.isfinite(x)
                if not fin.all():
                    mask = ic.zstd_encode(np.packbits(~fin.ravel()).tobytes(), level=3)
                    x = np.where(fin, x, np.mean(x[fin]) if fin.any() else 0).astype(x.dtype)
            c = pysz.szConfig()
            c.errorBoundMode = pysz.szErrorBoundMode.ABS
            c.absErrorBound = float(eb)
            c.cmprAlgo = getattr(pysz.szAlgorithm, algo)
            comp, _ = pysz.sz.compress(np.ascontiguousarray(x), c)
            return len(mask).to_bytes(8, "little") + mask + comp.tobytes()

        def dec(b, dtype, shape, eb):
            nm = int.from_bytes(b[:8], "little")
            mask, b = b[8:8 + nm], b[8 + nm:]
            dt = np.dtype(np.int32) if np.dtype(dtype).kind in "iu" and np.dtype(dtype).itemsize < 4 else np.dtype(dtype)
            d, _ = pysz.sz.decompress(np.frombuffer(b, np.uint8), dt, shape)
            d = np.asarray(d).reshape(shape)
            if nm:
                n = int(np.prod(shape))
                m = np.unpackbits(np.frombuffer(ic.zstd_decode(mask), np.uint8))[:n].astype(bool).reshape(shape)
                d = d.copy()
                d[m] = np.nan
            if np.dtype(dtype).kind in "iu" and d.dtype != np.dtype(dtype):
                # SZ3 works in int32 here; values within eb of the original can leave e.g. uint16's range: clip, don't wrap
                info = np.iinfo(dtype)
                d = np.clip(d, info.min, info.max)
            return d.astype(dtype)

        return enc, dec

    sz_acc = lambda a: None if a.ndim <= 4 else "≤4-D"
    alts = "imagecodecs sz3, numcodecs-wasm-sz3, hdf5plugin SZ3, H5Z-SZ3"
    e, d = sz_fns("INTERP_LORENZO")
    add("sz3", "SZ3 (interpolation/Lorenzo, auto)", "sz3-pred", "huffman+zstd", "pysz (official SZ3 3.x bindings)", None, e, d, sz_acc, True, "absolute error", alternatives=alts,
        note="NaN (unsupported by SZ3) filled with the mean and restored from a zstd-compressed bit mask, counted in the size")
    e, d = sz_fns("LORENZO_REG")
    add("sz3-lr", "SZ3 Lorenzo + regression (SZ2 algorithm)", "sz3-lorenzo", "huffman+zstd", "pysz", None, e, d, sz_acc, True, "absolute error")
    e, d = sz_fns("NOPRED")
    add("sz3-nopred", "SZ3 no prediction", "quantize", "huffman+zstd", "pysz", None, e, d, sz_acc, True, "absolute error",
        note="uniform quantization of the values themselves, then SZ3's Huffman + zstd")

    def zfp_acc_enc(a, eb):
        x = a if a.ndim <= 4 else a.reshape(-1, *a.shape[-3:])
        return ic.zfp_encode(np.ascontiguousarray(x), level=float(eb), mode=ic.ZFP.MODE.ACCURACY)

    def zfp_dec(b, dtype, shape, p):
        return np.asarray(ic.zfp_decode(b)).reshape(shape)

    zfp_ok = lambda a: None if a.dtype in (np.float32, np.float64) else "float only (lossy modes)"
    add("zfp-acc", "ZFP fixed accuracy", "zfp", "zfp-bitplanes", "zfp (imagecodecs)", None, zfp_acc_enc, zfp_dec, zfp_ok, True, "absolute error",
        alternatives="zfpy, numcodecs ZFPY, numcodecs-wasm-zfp, hdf5plugin/H5Z-ZFP")

    def zfp_prec_enc(a, p):
        x = a if a.ndim <= 4 else a.reshape(-1, *a.shape[-3:])
        return ic.zfp_encode(np.ascontiguousarray(x), level=int(p), mode=ic.ZFP.MODE.PRECISION)

    add("zfp-prec", "ZFP fixed precision", "zfp", "zfp-bitplanes", "zfp (imagecodecs)", lambda a: [8, 12, 16, 20, 24, 28, 32], zfp_prec_enc, zfp_dec, zfp_ok, False, "bit planes")

    def zfp_rate_enc(a, p):
        x = a if a.ndim <= 4 else a.reshape(-1, *a.shape[-3:])
        return ic.zfp_encode(np.ascontiguousarray(x), level=float(p), mode=ic.ZFP.MODE.RATE)

    add("zfp-rate", "ZFP fixed rate", "zfp", "zfp-bitplanes", "zfp (imagecodecs)", lambda a: [1, 2, 4, 8, 12, 16], zfp_rate_enc, zfp_dec, zfp_ok, False, "bits/value")

    from numcodecs_wasm_sperr import Sperr

    def sperr_enc(a, eb):
        return bytes(Sperr(mode="pwe", pwe=float(eb)).encode(np.ascontiguousarray(a)))

    def sperr_dec(b, dtype, shape, eb):
        return np.asarray(Sperr(mode="pwe", pwe=float(eb)).decode(np.frombuffer(b, np.uint8))).reshape(shape)

    add("sperr", "SPERR", "wavelet", "speck", "numcodecs-wasm-sperr (WebAssembly)", None, sperr_enc, sperr_dec,
        lambda a: ("float only" if a.dtype.kind != "f" else "NaN not supported by SPERR" if not np.isfinite(a).all() else None),
        True, "absolute error", alternatives="imagecodecs sperr (not built in this conda build), SPERR C++, H5Z-SPERR",
        note="WebAssembly build: slower than native SPERR")

    def tth_enc(a, p):
        x = a if a.ndim == 3 else a.reshape(-1, *a.shape[-2:])
        return _in_fresh_process(_tth_enc_child, np.ascontiguousarray(x), float(p))

    def tth_dec(b, dtype, shape, p):
        return np.asarray(_in_fresh_process(_tth_dec_child, b, float(p))).reshape(shape)

    add("tthresh", "TTHRESH (Tucker/HOSVD)", "tensor", "bitplanes", "numcodecs-wasm-tthresh (WebAssembly)", lambda a: [40, 60, 80, 100], tth_enc, tth_dec,
        lambda a: ("float only" if a.dtype.kind != "f" else "this TTHRESH build fails on 2-D input (needs 3-D)" if a.ndim < 3 else None),
        False, "target PSNR (dB)",
        note="WebAssembly build, run in a fresh process per call (its memory is not released between calls); 4-D folded to 3-D; "
             "fails on 2-D input and on tensors of about 2^23 values or more (8.39 M fails, 8.31 M works), so it has results only "
             "for the two smaller 3-D datasets; controls PSNR, not point-wise error; timings include ~1 s process start")

    from numcodecs_wasm_ebcc import Ebcc

    def ebcc_enc(a, eb):
        x = a.astype(np.float32)
        x = x if x.ndim >= 2 else x.reshape(1, -1)
        return bytes(Ebcc(residual="absolute", base_cr=10.0, error=float(eb)).encode(np.ascontiguousarray(x)))

    def ebcc_dec(b, dtype, shape, eb):
        return np.asarray(Ebcc(residual="absolute", base_cr=10.0, error=float(eb)).decode(np.frombuffer(b, np.uint8))).reshape(shape).astype(dtype)

    add("ebcc", "EBCC (JPEG 2000 + error-bounded residual)", "wavelet", "j2k+residual", "numcodecs-wasm-ebcc (WebAssembly)", None, ebcc_enc, ebcc_dec,
        lambda a: ("float32, ≥2-D" if not (a.dtype == np.float32 and a.ndim >= 2)
                   else "NaN not supported by EBCC" if not np.isfinite(a).all() else None),
        True, "absolute error", note="WebAssembly build")

    def lerc_enc(a, eb):
        return ic.lerc_encode(np.ascontiguousarray(as_2d(a)), level=float(eb))

    def lerc_dec(b, dtype, shape, eb):
        return _lerc_dec(b, shape)

    add("lerc", "LERC", "lerc-block", "bitstuff", "LERC 4 (imagecodecs)", None, lerc_enc, lerc_dec, lambda a: None if a.ndim >= 2 else "1-D data is not a raster", True,
        "absolute error (maxZError)", alternatives="Esri lerc Python, GDAL LERC (GeoTIFF/MRF)")

    def fpzip_enc(a, p):
        import fpzip

        return fpzip.compress(np.ascontiguousarray(a), precision=int(p))

    def fpzip_dec(b, dtype, shape, p):
        import fpzip

        return fpzip.decompress(b).reshape(shape)

    add("fpzip-lossy", "fpzip (reduced precision)", "truncate", "fpzip-range", "fpzip (PyPI)", lambda a: [8, 12, 16, 20, 24] if a.dtype == np.float32 else [16, 24, 32, 40, 48],
        fpzip_enc, fpzip_dec, lambda a: None if a.dtype.kind == "f" and a.ndim <= 4 else "float, ≤4-D", False, "bits of precision")

    # Image codecs used lossily, on the scale–offset integers (16-bit) -- handled as pipelines in bench.py
    return N


# Lossy image codecs: they need integers, so they run on scale–offset quantized data with a fixed 16-bit (or 8/12-bit) grid.
# key -> (name, impl, bits, param grid, encoder)
def build_lossy_image():
    ic = _ic()

    def j8(a, q):
        return ic.jpeg8_encode(np.ascontiguousarray(a), level=int(q))

    def j12(a, q):
        return ic.jpeg8_encode(np.ascontiguousarray(a), level=int(q), bitspersample=12)

    def jls(a, near):
        return ic.jpegls_encode(np.ascontiguousarray(a), level=int(near))

    def j2k(a, psnr):
        return ic.jpeg2k_encode(np.ascontiguousarray(a), level=float(psnr), reversible=False)

    def htj2k(a, qstep):
        return ic.htj2k_encode(np.ascontiguousarray(a), level=float(qstep), reversible=False)

    def jxl(a, dist):
        return ic.jpegxl_encode(np.ascontiguousarray(a), distance=float(dist))

    return {
        "jpeg": ("JPEG baseline (8-bit DCT)", "libjpeg-turbo (imagecodecs)", 8, [50, 75, 90, 95, 100], j8, ic.jpeg8_decode, "quality"),
        "jpeg12": ("JPEG 12-bit DCT", "libjpeg-turbo (imagecodecs)", 12, [50, 75, 90, 95, 100], j12, ic.jpeg8_decode, "quality"),
        "jpegls-near": ("JPEG-LS near-lossless", "CharLS (imagecodecs)", 16, "near", jls, ic.jpegls_decode, "NEAR (max abs error in integer units)"),
        "j2k-lossy": ("JPEG 2000 irreversible (9/7)", "OpenJPEG (imagecodecs)", 16, [40, 50, 60, 70, 80, 90], j2k, ic.jpeg2k_decode, "target PSNR (dB)"),
        "htj2k-lossy": ("HTJ2K irreversible", "OpenJPH (imagecodecs)", 16, [0.1, 0.03, 0.01, 0.003, 0.001, 0.0003], htj2k, ic.htj2k_decode, "quantization step"),
        "jxl-lossy": ("JPEG XL VarDCT", "libjxl (imagecodecs)", 16, [8.0, 4.0, 2.0, 1.0, 0.5, 0.2, 0.1], jxl, ic.jpegxl_decode, "Butteraugli distance"),
    }


IMPLEMENTATION_NOTES = {
    "ncks": "NCO's ncks applies DEFLATE (-L), Shuffle, zstd/bzip2/Blosc/szip filters (--cmp) and BitGroom/GBR/BitRound/DigitRound/BitShave "
    "quantization (--qnt_alg) while writing netCDF-4 files. Each of those algorithms is benchmarked here through a faster in-memory "
    "implementation; DigitRound is a numba port of NCO's code.",
    "zarr": "Zarr v3 supports gzip, zstd, Blosc, crc32c, bytes, transpose and sharding codecs natively, plus every numcodecs codec "
    "through numcodecs.zarr3 (BitRound, Quantize, FixedScaleOffset, Delta, Shuffle, PackBits, AsType, Zlib, GZip, BZ2, LZMA, LZ4, "
    "Zstd, Blosc, PCodec, ZFPY), and imagecodecs' numcodecs wrappers for LERC, JPEG family, AEC, Brotli, Snappy, SZ3, SPERR …",
}
