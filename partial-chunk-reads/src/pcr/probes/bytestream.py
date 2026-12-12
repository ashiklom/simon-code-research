"""Probes of general-purpose byte codecs as they are: DEFLATE (zlib), zstd, and shuffle + zstd/DEFLATE."""

from __future__ import annotations

import zlib

import numpy as np
import zstandard

from . import zstdfmt

# ---- encoders (stock libraries) -----------------------------------------------------------------------------------


def enc_zstd(a, level=3):
    return zstandard.ZstdCompressor(level=level).compress(a.tobytes())


def enc_deflate(a, level=6):
    return zlib.compress(a.tobytes(), level)


def _shuffled(a, endian):
    b = a.astype(a.dtype.newbyteorder(endian), copy=False)
    return np.frombuffer(b.tobytes(), np.uint8).reshape(-1, a.itemsize).T.tobytes()


def enc_shuffle_zstd(a, endian="<", level=3):
    """numcodecs.Shuffle / HDF5 shuffle (whole buffer) followed by zstd.  endian '<' is what everyone writes."""
    return zstandard.ZstdCompressor(level=level).compress(_shuffled(a, endian))


def enc_shuffle_deflate(a, endian="<", level=6):
    return zlib.compress(_shuffled(a, endian), level)


def dec_shuffle(blob, dtype, shape, endian="<", codec="zstd"):
    raw = zstandard.ZstdDecompressor().decompress(blob) if codec == "zstd" else zlib.decompress(blob)
    dt = np.dtype(dtype)
    return np.ascontiguousarray(np.frombuffer(raw, np.uint8).reshape(dt.itemsize, -1).T).view(dt.newbyteorder(endian)).astype(dt).reshape(shape)


# ---- U4: prefix stream decode ------------------------------------------------------------------------------------------


def prefix_planes(store, dtype, shape, k, endian=">", codec="zstd", first_frac=0.1):
    """Decode only the first k byte planes of a shuffled stream by reading a prefix of the compressed bytes.

    The compressed length of the first k planes is not stored anywhere, so the reader starts with a guess
    (`first_frac` of k/itemsize of the object: high planes compress much better than average), stream-decodes what it
    has, and then extends by the larger of (a) the shortfall extrapolated from the ratio so far + 25 % and (b) what it
    has read so far, so the number of requests stays logarithmic."""
    dt = np.dtype(dtype)
    n = int(np.prod(shape))
    need = k * n
    d = zstandard.ZstdDecompressor().decompressobj() if codec == "zstd" else zlib.decompressobj()
    out = bytearray()
    off = 0
    step = max(16384, int(store.size * k / dt.itemsize * first_frac))
    while len(out) < need and off < store.size:
        chunk = store.get(off, step)
        off += len(chunk)
        out += d.decompress(chunk)
        if len(out) < need:
            step = max(int((need - len(out)) * off / max(len(out), 1) * 1.25), off)
    return np.frombuffer(bytes(out[:need]), np.uint8).reshape(k, n)


def planes_to_values(planes, dtype, shape, endian=">", fill="mid"):
    """First k big-endian byte planes -> values, unread low bytes filled at the mid-point."""
    dt = np.dtype(dtype)
    k, n = planes.shape
    full = np.zeros((dt.itemsize, n), np.uint8)
    full[:k] = planes
    if k < dt.itemsize and fill == "mid":
        full[k] = 0x80
    return np.ascontiguousarray(full.T).view(dt.newbyteorder(">")).astype(dt).reshape(shape)


# ---- U3: literal tables ---------------------------------------------------------------------------------------------------


def zstd_literal_set(reader, probe=400):
    """Union of the byte values that can occur as literals, from the per-block Huffman tables, hopping block to block.
    Sound (no false negatives) for unshuffled 1-byte data: every output byte is a literal of this frame or a copy of one.
    Returns (set, info)."""
    present = set()
    blocks = {"huffman": 0, "treeless": 0, "raw": 0, "rle": 0, "rawblock": 0, "rleblock": 0}

    def read(off, n):
        return reader.read(off, min(n, reader.size - off))

    for b in zstdfmt.walk(read, reader.size, probe):
        if b["type"] == "raw":
            blocks["rawblock"] += 1
            present.update(reader.read(b["off"] + 3, b["size"]))
        elif b["type"] == "rle":
            blocks["rleblock"] += 1
            present.update(reader.read(b["off"] + 3, 1))
        elif b["lit"] in ("raw", "rle"):
            blocks[b["lit"]] += 1
            if b["lit_len"]:
                present.update(reader.read(b["lit_off"], b["lit_len"]))
        else:
            blocks[b["lit"]] += 1
            present.update(b["symbols"])
    return present, blocks


def deflate_first_block(reader):
    """Literal byte values with a code in the first DEFLATE block's dynamic Huffman table.
    Returns (set or None if the first block is stored/fixed, bytes of header used)."""
    b = reader.read(0, 400)
    v = int.from_bytes(b, "little")
    pos = 16  # zlib header

    def rd(n):
        nonlocal pos
        x = (v >> pos) & ((1 << n) - 1)
        pos += n
        return x

    rd(1)
    btype = rd(2)
    if btype != 2:
        return None, 3
    hlit, hdist, hclen = rd(5) + 257, rd(5) + 1, rd(4) + 4
    order = [16, 17, 18, 0, 8, 7, 9, 6, 10, 5, 11, 4, 12, 3, 13, 2, 14, 1, 15]
    cl = [0] * 19
    for i in range(hclen):
        cl[order[i]] = rd(3)
    # canonical code for the code-length alphabet
    codes = {}
    code = 0
    for ln in range(1, 8):
        for s in range(19):
            if cl[s] == ln:
                codes[(ln, code)] = s
                code += 1
        code <<= 1
    lens = []
    while len(lens) < hlit + hdist:
        c, ln = 0, 0
        while True:
            c = (c << 1) | rd(1)
            ln += 1
            if (ln, c) in codes:
                s = codes[(ln, c)]
                break
        if s < 16:
            lens.append(s)
        elif s == 16:
            lens += [lens[-1]] * (3 + rd(2))
        elif s == 17:
            lens += [0] * (3 + rd(3))
        else:
            lens += [0] * (11 + rd(7))
    return {i for i in range(256) if lens[i]}, (pos + 7) // 8
