"""Sub-chunk access to a stock zlib chunk through a sidecar index of restart points.

In the spirit of the netCDF-4 sub-chunk index of Penard et al. (GMD 2026): the chunk stays a standard zlib stream that
any decoder reads in full, but the encoder issues a full flush (Z_FULL_FLUSH) after every `rows` rows.  A full flush
byte-aligns the stream and resets the LZ77 window, so decoding can start at any flush point with a raw inflater.  The
sidecar is the list of compressed offsets of the flush points.

`shuffle=True` byte-shuffles each segment before compressing it (as Blosc does per block); the stream is then a
standard zlib stream of shuffled segments, which a plain zlib reader can inflate but must unshuffle.

The alternative that needs no re-encoding (zran / indexed_gzip: store the 32 KB window and the bit offset at each
access point) is costed, not run: Python's zlib does not expose inflatePrime.
"""

from __future__ import annotations

import zlib

import numpy as np

from ..util import pack_ints, unpack_ints


def encode(a, rows=64, shuffle=False, level=6):
    """Returns (zlib stream, sidecar bytes).  rows=0: no flush points (plain zlib)."""
    H = a.shape[0]
    rowb = a[0].nbytes
    co = zlib.compressobj(level)
    out = [co.compress(b"")]
    offs = []
    pos = 0
    step = rows or H
    for y in range(0, H, step):
        seg = np.ascontiguousarray(a[y : y + step])
        b = seg.view(np.uint8).reshape(-1, a.itemsize).T.tobytes() if shuffle else seg.tobytes()
        piece = co.compress(b)
        out.append(piece)
        pos += len(piece)
        if y + step < H:
            f = co.flush(zlib.Z_FULL_FLUSH)
            out.append(f)
            pos += len(f)
            offs.append(pos)
    out.append(co.flush())
    blob = b"".join(out)
    hdr = 2  # zlib header bytes
    offs = np.array([0] + offs, np.int64) + hdr
    side = pack_ints(np.diff(offs, prepend=0))
    return blob, side, dict(rows=step, rowb=rowb, shape=list(a.shape), dtype=a.dtype.str, shuffle=shuffle)


def decode_full(blob, meta):
    raw = zlib.decompress(blob)
    a = np.frombuffer(raw, np.dtype(meta["dtype"]))
    if meta["shuffle"]:
        dt, step, (H, W) = np.dtype(meta["dtype"]), meta["rows"], meta["shape"]
        out = np.empty((H, W), dt)
        b = np.frombuffer(raw, np.uint8)
        p = 0
        for y in range(0, H, step):
            n = min(step, H - y) * W
            out[y : y + min(step, H - y)] = np.ascontiguousarray(b[p : p + n * dt.itemsize].reshape(dt.itemsize, n).T).view(dt).reshape(-1, W)
            p += n * dt.itemsize
        return out
    return a.reshape(meta["shape"])


def window_rows(reader, side_reader, meta, y0, h):
    """Rows [y0, y0 + h) through the sidecar: one request for the sidecar, one range for the covering segments."""
    offs = np.cumsum(unpack_ints(side_reader.read_all()).astype(np.int64))
    ends = np.append(offs[1:], reader.size - 4)  # adler32 trailer
    s0, s1 = y0 // meta["rows"], (y0 + h - 1) // meta["rows"]
    seg = reader.read(int(offs[s0]), int(ends[s1] - offs[s0]))
    d = zlib.decompressobj(-15)
    raw = d.decompress(seg)
    dt = np.dtype(meta["dtype"])
    W = meta["shape"][1]
    if meta["shuffle"]:
        rows, parts, p = meta["rows"], [], 0
        for s in range(s0, s1 + 1):
            n = min(rows, meta["shape"][0] - s * rows) * W
            parts.append(np.ascontiguousarray(np.frombuffer(raw[p : p + n * dt.itemsize], np.uint8).reshape(dt.itemsize, n).T).view(dt))
            p += n * dt.itemsize
        x = np.concatenate(parts).reshape(-1, W)
    else:
        x = np.frombuffer(raw, dt).reshape(-1, W)
    return x[y0 - s0 * meta["rows"] : y0 - s0 * meta["rows"] + h]
