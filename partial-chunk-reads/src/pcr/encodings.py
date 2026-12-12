"""Registry of encodings used in the benchmark: stock codecs (Phase 1) and cloud-optimized variants (Phase 2).

Each entry: key -> Enc(label, cls, mine, lossy, accepts(a), encode(a, eb) -> bytes, decode(blob, a_like) -> array).
`eb` is the absolute error bound for lossy encodings (floats only); lossless encodings ignore it.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Callable

import numpy as np

from .co import block, hist, levels, planes, wavelet
from .probes import bloscfmt, bytestream as bs, others, pcofmt
from .store import RangeStore, Reader


@dataclass
class Enc:
    key: str
    label: str
    cls: str  # algorithm class
    mine: bool
    lossy: bool
    accepts: Callable
    encode: Callable
    decode: Callable
    note: str = ""


def _R(blob, first=0):
    return Reader(RangeStore(blob), first=first)


isf = lambda a: a.dtype.kind == "f"
isi = lambda a: a.dtype.kind in "iu"
nonan = lambda a: not (isf(a) and np.isnan(a).any())
E: dict[str, Enc] = {}


def add(*args, **kw):
    e = Enc(*args, **kw)
    E[e.key] = e


def _q16(a, eb):
    """Float -> uint16 on a uniform grid with step 2 eb (scale-offset), for integer-only image codecs."""
    lo = float(np.nanmin(a))
    q = np.rint((a.astype(np.float64) - lo) / (2 * eb * 0.999))
    assert q.max() < 65536
    return q.astype(np.uint16), lo, 2 * eb * 0.999


def _u16(a):
    return (a.astype(np.int32) + 32768).astype(np.uint16) if a.dtype == np.int16 else a


def _from_u16(d, dt):
    return (d.astype(np.int32) - 32768).astype(np.int16) if np.dtype(dt) == np.int16 else d


# ---- stock, lossless -------------------------------------------------------------------------------------------------
add("zstd", "zstd (no filter)", "LZ + entropy", False, False, lambda a: a.itemsize == 1, lambda a, eb: bs.enc_zstd(a),
    lambda b, a: np.frombuffer(__import__("zstandard").ZstdDecompressor().decompress(b), a.dtype).reshape(a.shape))
add("deflate", "DEFLATE (no filter)", "LZ + entropy", False, False, lambda a: a.itemsize == 1, lambda a, eb: bs.enc_deflate(a),
    lambda b, a: np.frombuffer(__import__("zlib").decompress(b), a.dtype).reshape(a.shape))
for e_, nm in (("<", "le"), (">", "be")):
    add(f"shuffle-zstd-{nm}", f"shuffle + zstd, {'little' if nm == 'le' else 'big'}-endian", "shuffle + LZ", False, False, lambda a: a.itemsize > 1,
        lambda a, eb, e_=e_: bs.enc_shuffle_zstd(a, e_), lambda b, a, e_=e_: bs.dec_shuffle(b, a.dtype, a.shape, e_),
        note="numcodecs.Shuffle / HDF5 shuffle followed by zstd level 3" + ("" if nm == "le" else "; data stored big-endian (Zarr `bytes` codec, endian=big)"))
    add(f"blosc-zstd-{nm}", f"Blosc (shuffle, zstd, split), {'little' if nm == 'le' else 'big'}-endian", "shuffle + LZ", False, False, lambda a: a.itemsize > 1,
        lambda a, eb, e_=e_: bloscfmt.encode(a, "zstd", endian=e_), lambda b, a, e_=e_: bloscfmt.decode(b, a.dtype, a.shape, e_),
        note="c-blosc 1 chunk, clevel 5, byte shuffle, split mode forced on (BLOSC_SPLITMODE=ALWAYS; default for every codec but zstd)")
add("pcodec", "pcodec (defaults)", "binning + ANS", False, False, lambda a: True, lambda a, eb: pcofmt.encode(a) if a.itemsize > 1 else _pco8(a),
    lambda b, a: pcofmt.decode(b, a.dtype, a.shape), note="level 8, auto mode and delta, 2^18 values per pco chunk")
add("pcodec-1chunk", "pcodec, one pco chunk", "binning + ANS", False, False, lambda a: True, lambda a, eb: pcofmt.encode(a, one_chunk=True) if a.itemsize > 1 else _pco8(a, one_chunk=True),
    lambda b, a: pcofmt.decode(b, a.dtype, a.shape), note="paging: up to 2^24 values per pco chunk")
add("pcodec-classic", "pcodec, one chunk, Classic, no delta", "binning + ANS", False, False, lambda a: True,
    lambda a, eb: pcofmt.encode(a, one_chunk=True, classic_nodelta=True) if a.itemsize > 1 else _pco8(a, one_chunk=True, classic_nodelta=True),
    lambda b, a: pcofmt.decode(b, a.dtype, a.shape), note="mode Classic, delta None: the bins describe the values")


def _pco8(a, one_chunk=False, classic_nodelta=False):
    from pcodec import ChunkConfig, DeltaSpec, ModeSpec, PagingSpec, standalone

    kw = dict(compression_level=8, enable_8_bit=True)
    if one_chunk:
        kw["paging_spec"] = PagingSpec.equal_pages_up_to(1 << 24)
    if classic_nodelta:
        kw.update(mode_spec=ModeSpec.classic(), delta_spec=DeltaSpec.no_op())
    return standalone.simple_compress(np.ascontiguousarray(a).ravel(), ChunkConfig(**kw))


def _lerc_dec(b, a):
    import imagecodecs

    if a.dtype.kind == "f":  # LERC stores NaN as invalid pixels (a mask); ask for it and put the NaNs back
        d, valid = imagecodecs.lerc_decode(b, masks=True)
        d = np.asarray(d).astype(a.dtype).reshape(a.shape)
        if valid is not None:  # None: every pixel is valid
            d[~np.broadcast_to(np.asarray(valid, bool), d.shape)] = np.nan
        return d
    d = others.lerc_decode(b)
    return np.asarray(d[0] if isinstance(d, tuple) else d).astype(a.dtype, copy=False).reshape(a.shape)


add("lerc", "LERC2 (lossless)", "block frame-of-reference", False, False, isi, lambda a, eb: others.lerc_encode(a, 0), _lerc_dec)
add("grib-complex", "GRIB2 complex packing", "block frame-of-reference", False, False, lambda a: isi(a) and a.itemsize > 1,
    lambda a, eb: others.grib_encode(a, "grid_complex"), lambda b, a: np.rint(others.grib_decode(b, a.shape)).astype(a.dtype))
add("grib-complex-sd", "GRIB2 complex packing + spatial differencing", "block frame-of-reference", False, False, lambda a: isi(a) and a.itemsize > 1,
    lambda a, eb: others.grib_encode(a, "grid_complex_spatial_differencing"), lambda b, a: np.rint(others.grib_decode(b, a.shape)).astype(a.dtype))
add("j2k", "JPEG 2000 lossless, resolution tile-parts + TLM", "wavelet", False, False, lambda a: isi(a) and a.itemsize <= 2,
    lambda a, eb: others.j2k_encode(_u16(a)), lambda b, a: _from_u16(others.j2k_decode(b), a.dtype),
    note="OpenJPEG opj_compress -n 6 -p RLCP -TP R -TLM -PLT (5/3 reversible)")

# ---- stock, lossy (floats, max error eb) -------------------------------------------------------------------------------
add("sz3", "SZ3", "interpolation predictor", False, True, lambda a: isf(a) and nonan(a), lambda a, eb: others.sz3_encode(a, eb),
    lambda b, a: others.sz3_decode(b, a.dtype, a.shape))
add("zfp-acc", "ZFP fixed accuracy", "block transform", False, True, lambda a: isf(a) and nonan(a), lambda a, eb: others.zfp_encode(a, tolerance=eb),
    lambda b, a: others.zfp_decode(b))
add("lerc-eb", "LERC2 (max error)", "block frame-of-reference", False, True, isf, lambda a, eb: others.lerc_encode(a, eb * 0.999), _lerc_dec, note="maxZError = 0.999 eb")


def _grib_dec_enc(a, eb):
    d = int(np.ceil(-np.log10(2 * eb)))
    return others.grib_encode(a, "grid_complex", decimals=d)


add("grib-complex-eb", "GRIB2 complex packing (decimal scale)", "block frame-of-reference", False, True, lambda a: isf(a) and nonan(a), _grib_dec_enc,
    lambda b, a: others.grib_decode(b, a.shape).astype(a.dtype), note="decimal scale factor D = ceil(-log10(2 eb)), so max error <= eb")


def _j2k_q_enc(a, eb):
    q, lo, step = _q16(a, eb)
    return np.array([lo, step], "<f8").tobytes() + others.j2k_encode(q)


def _j2k_q_dec(b, a):
    lo, step = np.frombuffer(b[:16], "<f8")
    return (lo + others.j2k_decode(b[16:]).astype(np.float64) * step).astype(a.dtype)


add("j2k-q16", "scale-offset to uint16 + JPEG 2000 lossless", "wavelet", False, True, lambda a: isf(a) and nonan(a), _j2k_q_enc, _j2k_q_dec,
    note="uniform quantization with step 2 eb, then the lossless JPEG 2000 settings above; 16-byte prefix holds offset and step")

# ---- mine ----------------------------------------------------------------------------------------------------------------
add("co-planes", "co-planes (byte planes, MSB first)", "shuffle + LZ", True, False, lambda a: True, lambda a, eb: planes.encode(a, 8), lambda b, a: planes.decode(_R(b)))
add("co-planes4", "co-planes (4-bit planes, MSB first)", "shuffle + LZ", True, False, lambda a: True, lambda a, eb: planes.encode(a, 4), lambda b, a: planes.decode(_R(b)))
add("co-hist", "co-hist (bin table, index stream, offsets)", "binning + entropy", True, False, lambda a: True, lambda a, eb: hist.encode(a), lambda b, a: hist.decode(_R(b)))
add("co-block", "co-block (lossless, front block index)", "block frame-of-reference", True, False, lambda a: True, lambda a, eb: block.encode(a, 0.0), lambda b, a: block.decode(_R(b)))
add("co-levels", "co-levels (lossless, level sections)", "interpolation predictor", True, False, isi, lambda a, eb: levels.encode(a, 0.49), lambda b, a: levels.decode(_R(b)))
add("co-wavelet-haar", "co-wavelet Haar (lossless)", "wavelet", True, False, isi, lambda a, eb: wavelet.encode(a, 0, "haar"), lambda b, a: wavelet.decode(_R(b)))
add("co-wavelet-53", "co-wavelet 5/3 (lossless)", "wavelet", True, False, isi, lambda a, eb: wavelet.encode(a, 0, "53"), lambda b, a: wavelet.decode(_R(b)))
add("co-block-eb", "co-block (max error)", "block frame-of-reference", True, True, isf, lambda a, eb: block.encode(a, eb), lambda b, a: block.decode(_R(b)))
add("co-levels-eb", "co-levels (max error)", "interpolation predictor", True, True, isf, lambda a, eb: levels.encode(a, eb), lambda b, a: levels.decode(_R(b)))
add("co-wavelet-haar-eb", "co-wavelet Haar (max error)", "wavelet", True, True, isf, lambda a, eb: wavelet.encode(a, eb, "haar"), lambda b, a: wavelet.decode(_R(b)))
add("co-wavelet-53-eb", "co-wavelet 5/3 (max error)", "wavelet", True, True, isf, lambda a, eb: wavelet.encode(a, eb, "53"), lambda b, a: wavelet.decode(_R(b)))
