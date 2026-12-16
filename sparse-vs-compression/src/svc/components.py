"""Positions-only and values-only coders. A "mask + values" layout is one of each: its size is the sum of the two parts
(plus a 16-byte header), its encode time the sum of both encoders, its decode time the sum of both decoders plus a scatter.

Positions coders take the boolean mask of non-background cells (shape of the array); values coders take the 1-D array of
non-background values in row-major order.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Callable

import numpy as np

from . import coders as K


def _ic():
    import imagecodecs

    return imagecodecs


@dataclass
class Comp:
    key: str
    name: str
    kind: str  # positions | values
    impl: str
    enc: Callable  # positions: (mask) -> bytes ; values: (vals) -> bytes
    dec: Callable  # positions: (bytes, shape) -> mask ; values: (bytes, dtype, n) -> vals
    note: str = ""
    accepts: Callable = lambda x: None


# --------------------------------------------------------------------------------------------- positions


def _frames(mask):
    return mask.reshape(-1, *mask.shape[-2:])


def _per_frame(encf, decf):
    def enc(mask):
        return K.frame(*[encf(f) for f in _frames(mask)])

    def dec(b, shape):
        fr = [decf(p) for p in K.unframe(b)]
        return np.stack(fr).reshape(shape).astype(bool)

    return enc, dec


def build_positions() -> list[Comp]:
    ic = _ic()
    import pcodec

    out = []

    def add(*a, **k):
        out.append(Comp(*a, **k))

    add("bitmap", "bitmap (1 bit per cell, uncompressed)", "positions", "numpy",
        lambda m: np.packbits(m.reshape(-1)).tobytes(),
        lambda b, sh: np.unpackbits(np.frombuffer(b, np.uint8), count=int(np.prod(sh))).astype(bool).reshape(sh))
    add("bitmap+zstd", "bitmap + zstd (19)", "positions", "numpy + libzstd",
        lambda m: ic.zstd_encode(np.packbits(m.reshape(-1)).tobytes(), level=19),
        lambda b, sh: np.unpackbits(np.frombuffer(ic.zstd_decode(b), np.uint8), count=int(np.prod(sh))).astype(bool).reshape(sh))
    add("bitmap+lzma", "bitmap + LZMA (9)", "positions", "numpy + liblzma",
        lambda m: ic.lzma_encode(np.packbits(m.reshape(-1)).tobytes(), level=9),
        lambda b, sh: np.unpackbits(np.frombuffer(ic.lzma_decode(b), np.uint8), count=int(np.prod(sh))).astype(bool).reshape(sh))
    add("runs+zstd", "run lengths (LEB128) + zstd (19)", "positions", "this experiment + libzstd",
        lambda m: ic.zstd_encode(K.leb128_encode(K.run_lengths(m.reshape(-1))), level=19),
        lambda b, sh: K.from_run_lengths(K.leb128_decode(ic.zstd_decode(b)), int(np.prod(sh))).reshape(sh))
    e, d = _per_frame(lambda f: ic.png_encode(np.ascontiguousarray(f.astype(np.uint8)), level=9), lambda p: ic.png_decode(p))
    add("png", "PNG per time step (0/1 grayscale, level 9)", "positions", "libpng (imagecodecs)", e, d)
    e, d = _per_frame(lambda f: ic.webp_encode(np.ascontiguousarray(np.repeat(f.astype(np.uint8)[..., None] * 255, 3, -1)), lossless=True, level=100),
                      lambda p: ic.webp_decode(p)[..., 0] > 127)
    add("webp", "WebP lossless per time step", "positions", "libwebp (imagecodecs)", e, d, note="mask stored as an RGB image; ≤ 16383 pixels per side",
        accepts=lambda m: None if max(m.shape[-2:]) <= 16383 else "WebP images are at most 16383 pixels wide")
    e, d = _per_frame(lambda f: ic.jpegxl_encode(np.ascontiguousarray(f.astype(np.uint8)), lossless=True), lambda p: ic.jpegxl_decode(p))
    add("jxl", "JPEG XL lossless per time step", "positions", "libjxl (imagecodecs)", e, d)

    def gaps(m):
        idx = np.flatnonzero(m.reshape(-1))
        return np.diff(idx, prepend=-1).astype(np.uint64) - 1, idx.size

    def ungaps(g, sh):
        idx = np.cumsum(g.astype(np.int64) + 1) - 1
        out = np.zeros(int(np.prod(sh)), bool)
        out[idx] = True
        return out.reshape(sh)

    add("gaps+zstd", "gaps between indices (LEB128) + zstd (19)", "positions", "this experiment + libzstd",
        lambda m: ic.zstd_encode(K.leb128_encode(gaps(m)[0]), level=19),
        lambda b, sh: ungaps(K.leb128_decode(ic.zstd_decode(b)), sh))

    def pco_gaps_enc(m):
        g, n = gaps(m)
        if n == 0:
            return b""
        g = g.astype(np.uint32) if g.max(initial=0) < 2**32 else g
        return pcodec.standalone.simple_compress(g, pcodec.ChunkConfig(compression_level=8))

    def pco_gaps_dec(b, sh):
        if not b:
            return np.zeros(sh, bool)
        return ungaps(np.asarray(pcodec.standalone.simple_decompress(b)), sh)

    add("gaps+pcodec", "gaps between indices + pcodec", "positions", "pcodec", pco_gaps_enc, pco_gaps_dec)

    def roar_enc(m):
        from pyroaring import BitMap, BitMap64

        idx = np.flatnonzero(m.reshape(-1))
        bm = (BitMap if m.size < 2**32 else BitMap64)(idx.astype(np.uint32 if m.size < 2**32 else np.uint64))
        bm.run_optimize()
        return (b"\x00" if m.size < 2**32 else b"\x01") + bm.serialize()

    def roar_dec(b, sh):
        from pyroaring import BitMap, BitMap64

        bm = (BitMap if b[:1] == b"\x00" else BitMap64).deserialize(b[1:])
        out = np.zeros(int(np.prod(sh)), bool)
        out[np.asarray(bm.to_array() if hasattr(bm, "to_array") else list(bm), dtype=np.int64)] = True
        return out.reshape(sh)

    add("roaring", "Roaring bitmap (run-optimized, portable serialization)", "positions", "CRoaring (pyroaring)", roar_enc, roar_dec)
    return out


# --------------------------------------------------------------------------------------------- values


def build_values() -> list[Comp]:
    ic = _ic()
    import blosc2
    import pcodec

    out = []

    def add(*a, **k):
        out.append(Comp(*a, **k))

    def frombytes(b, dtype, n):
        return np.frombuffer(b, dtype, count=n)

    add("raw", "raw values (uncompressed)", "values", "numpy", lambda v: v.tobytes(), frombytes)
    add("zstd-3", "zstd (3)", "values", "libzstd", lambda v: ic.zstd_encode(v.tobytes(), level=3),
        lambda b, dt, n: frombytes(ic.zstd_decode(b), dt, n))
    add("zstd-19", "zstd (19)", "values", "libzstd", lambda v: ic.zstd_encode(v.tobytes(), level=19),
        lambda b, dt, n: frombytes(ic.zstd_decode(b), dt, n))
    add("bzip2", "bzip2 (9)", "values", "libbzip2", lambda v: ic.bz2_encode(v.tobytes(), level=9),
        lambda b, dt, n: frombytes(ic.bz2_decode(b), dt, n))

    def bl(filters):
        F = {"shuffle": blosc2.Filter.SHUFFLE, "bytedelta": blosc2.Filter.BYTEDELTA}

        def e(v):
            if v.size == 0:
                return b""
            return blosc2.compress2(np.ascontiguousarray(v), typesize=v.itemsize, clevel=5, codec=blosc2.Codec.ZSTD,
                                    filters=[F[f] for f in filters], nthreads=1)

        def d(b, dt, n):
            return np.zeros(0, dt) if n == 0 else frombytes(blosc2.decompress2(b, nthreads=1), dt, n)

        return e, d

    e, d = bl(["shuffle"])
    add("shuffle+zstd", "byte shuffle + zstd", "values", "c-blosc2", e, d)
    e, d = bl(["shuffle", "bytedelta"])
    add("bytedelta+zstd", "shuffle + bytedelta + zstd", "values", "c-blosc2", e, d)

    def pe(v):
        return b"" if v.size == 0 else pcodec.standalone.simple_compress(np.ascontiguousarray(v), pcodec.ChunkConfig(compression_level=8))

    def pd_(b, dt, n):
        return np.zeros(0, dt) if n == 0 else np.asarray(pcodec.standalone.simple_decompress(b)).astype(dt, copy=False)

    add("pcodec", "pcodec (8)", "values", "pcodec", pe, pd_)
    add("huff-values", "Huffman on values", "values", "this experiment", lambda v: K.huff_values_encode(v)[0],
        lambda b, dt, n: K.huff_values_decode(b, dt, (n,)))
    add("ans-values", "rANS on values", "values", "constriction", lambda v: K.ans_values_encode(v)[0],
        lambda b, dt, n: K.ans_values_decode(b, dt, (n,)))
    return out
