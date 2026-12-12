"""Shared helpers: container format with a front index, integer packing, order-preserving integer views."""

from __future__ import annotations

import json
import struct

import numpy as np
import zstandard

from . import huff

MAGIC = b"PCR1"
_ZC = zstandard.ZstdCompressor(level=3)
_ZD = zstandard.ZstdDecompressor()


def zc(b, level=3):
    return (_ZC if level == 3 else zstandard.ZstdCompressor(level=level)).compress(bytes(b))


def zd(b):
    return _ZD.decompress(bytes(b))


# ---- container: MAGIC | u32 header length | zstd(JSON header) | sections ------------------------------------------
# The header lists every section as [name, offset, length], offsets relative to the end of the header.


def pack_container(meta: dict, sections: list[tuple[str, bytes]]) -> bytes:
    index, off = [], 0
    for name, b in sections:
        index.append([name, off, len(b)])
        off += len(b)
    meta = dict(meta, sections=index)
    h = zc(json.dumps(meta, separators=(",", ":")).encode())
    return MAGIC + struct.pack("<I", len(h)) + h + b"".join(b for _, b in sections)


class Container:
    """Opens a container through a Reader (first read is the speculative one)."""

    def __init__(self, reader):
        self.r = reader
        head = reader.read(0, 8)
        assert head[:4] == MAGIC
        hl = struct.unpack("<I", head[4:8])[0]
        self.meta = json.loads(zd(reader.read(8, hl)))
        self.base = 8 + hl
        self.index = {name: (self.base + off, n) for name, off, n in self.meta["sections"]}

    def fetch(self, names):
        self.r.fetch_many([self.index[n] for n in names])

    def get(self, name):
        off, n = self.index[name]
        return self.r.read(off, n)

    def layout(self):
        out = [("header", 0, self.base)]
        out += [(name, off, n) for name, (off, n) in self.index.items()]
        return out


# ---- integer array coder: best of a few, tagged ---------------------------------------------------------------------


def narrow(a):
    a = np.ascontiguousarray(a)
    if a.size == 0:
        return a.astype(np.int8)
    lo, hi = int(a.min()), int(a.max())
    for dt in (np.uint8, np.int8, np.uint16, np.int16, np.uint32, np.int32, np.uint64, np.int64):
        i = np.iinfo(dt)
        if i.min <= lo and hi <= i.max:
            return a.astype(dt)
    raise ValueError


def _shuffle(a):
    return a.view(np.uint8).reshape(-1, a.itemsize).T.tobytes()


def _unshuffle(b, dt, n):
    dt = np.dtype(dt)
    return np.ascontiguousarray(np.frombuffer(b, np.uint8).reshape(dt.itemsize, n).T).view(dt).ravel()


def pack_ints(a, methods=("z", "h")) -> bytes:
    """Encode an integer array (any shape, flattened).  Tries shuffle+zstd and Huffman+zstd and keeps the smaller."""
    x = narrow(np.asarray(a).ravel())
    head = struct.pack("<cQ", x.dtype.char.encode(), x.size)
    best = None
    if "z" in methods:
        best = b"z" + head + zc(_shuffle(x))
    if "h" in methods and x.size:
        lo, hi = int(x.min()), int(x.max())
        if hi - lo < 1 << 20:
            c = b"h" + head + huff.huffzstd_encode(x)
            if best is None or len(c) < len(best):
                best = c
    return best


def unpack_ints(b) -> np.ndarray:
    tag = b[:1]
    ch, n = struct.unpack("<cQ", b[1:10])
    dt = np.dtype(ch.decode())
    if tag == b"z":
        return _unshuffle(zd(b[10:]), dt, n)
    return huff.huffzstd_decode(b[10:], dt, (n,))


# ---- order-preserving unsigned view --------------------------------------------------------------------------------


def to_ordered(a):
    """Map any numeric array to unsigned integers of the same width such that the order of values is kept.
    Floats: IEEE bits with the sign bit flipped for positives and all bits flipped for negatives (NaN sorts above +inf)."""
    a = np.ascontiguousarray(a)
    k = a.dtype.kind
    ut = np.dtype(f"u{a.itemsize}")
    if k == "u":
        return a
    top = ut.type(1) << ut.type(8 * a.itemsize - 1)
    if k == "i":
        return a.view(ut) ^ top
    u = a.view(ut)
    neg = (u & top) != 0
    return np.where(neg, ~u, u | top)


def from_ordered(u, dtype):
    dtype = np.dtype(dtype)
    k = dtype.kind
    u = np.ascontiguousarray(u)
    if k == "u":
        return u.astype(dtype, copy=False)
    top = u.dtype.type(1) << u.dtype.type(8 * u.itemsize - 1)
    if k == "i":
        return (u ^ top).view(dtype)
    pos = (u & top) != 0
    return np.where(pos, u ^ top, ~u).view(dtype)


def finite_range(a):
    if a.dtype.kind == "f":
        f = a[np.isfinite(a)]
        return float(f.max() - f.min()) if f.size else 0.0
    return float(int(a.max()) - int(a.min()))
