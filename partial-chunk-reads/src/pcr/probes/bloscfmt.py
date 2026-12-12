"""Blosc1 chunk format (what Zarr's `blosc` codec and numcodecs.Blosc write), read by range requests.

Chunk = 16-byte header | int32 bstarts[nblocks] | blocks.  A *split* block is `typesize` streams, one per byte of the
type (byte 0 first), each prefixed by an int32 compressed size.  Streams are in the inner codec's own format.
"""

from __future__ import annotations

import os
import struct

import numpy as np
import zstandard


def encode(a, cname="zstd", clevel=5, split=True, endian="<", blocksize=0):
    import blosc

    os.environ["BLOSC_SPLITMODE"] = "ALWAYS" if split else "NEVER"
    old = blosc.set_blocksize(blocksize)
    try:
        return blosc.compress(a.astype(a.dtype.newbyteorder(endian), copy=False).tobytes(), typesize=a.itemsize, cname=cname, clevel=clevel, shuffle=blosc.SHUFFLE)
    finally:
        blosc.set_blocksize(0)
        os.environ.pop("BLOSC_SPLITMODE", None)


def decode(blob, dtype, shape, endian="<"):
    import blosc

    dt = np.dtype(dtype)
    return np.frombuffer(blosc.decompress(blob), dt.newbyteorder(endian)).astype(dt).reshape(shape)


class Chunk:
    def __init__(self, reader):
        self.r = reader
        h = reader.read(0, 16)
        self.flags, self.typesize = h[2], h[3]
        self.nbytes, self.blocksize, self.cbytes = struct.unpack("<III", h[4:16])
        self.memcpyed = bool(self.flags & 2)
        self.split_flag = not (self.flags & 16)
        self.codec = self.flags >> 5  # 0 blosclz, 1 lz4/lz4hc, 3 zlib, 4 zstd
        self.nblocks = -(-self.nbytes // self.blocksize)
        self.bstarts = np.frombuffer(reader.read(16, 4 * self.nblocks), "<i4").astype(np.int64)
        # blocks written by several threads are not in order: a block ends where the next one *by offset* starts
        srt = np.sort(self.bstarts)
        nxt = np.append(srt[1:], self.cbytes)
        self.bends = nxt[np.searchsorted(srt, self.bstarts)]

    def block_len(self, i):
        return min(self.blocksize, self.nbytes - i * self.blocksize)

    def is_split(self, i):
        # the leftover (short) last block is never split
        return self.split_flag and self.block_len(i) == self.blocksize and self.blocksize // self.typesize >= 128

    def _dec(self, data, n):
        if len(data) == n:
            return data
        if self.codec == 4:
            return zstandard.ZstdDecompressor().decompress(data, max_output_size=n)
        if self.codec == 1:
            import imagecodecs

            return imagecodecs.lz4_decode(data, header=False, out=n)
        raise NotImplementedError(self.codec)

    def top_streams(self, blocks, k, skip=0):
        """Streams skip .. skip+k-1 of the given split blocks -> list of (k, values_in_block) uint8 arrays.
        A stream's compressed size is only known from the 4 bytes in front of it, so reaching stream j takes j hops
        (one small request per block and hop), then one read of the stream itself."""
        ts = self.typesize
        pos = {i: int(self.bstarts[i]) for i in blocks}
        out = {i: [] for i in blocks}
        for j in range(skip + k):
            want = j >= skip
            self.r.fetch_many([(pos[i], 4 + (256 if want else 0)) for i in blocks])
            cs = {i: struct.unpack("<i", self.r.read(pos[i], 4))[0] for i in blocks}
            if want:
                self.r.fetch_many([(pos[i] + 4, cs[i]) for i in blocks])
            for i in blocks:
                if want:
                    n = self.block_len(i) // ts
                    out[i].append(np.frombuffer(self._dec(self.r.read(pos[i] + 4, cs[i]), n), np.uint8))
                pos[i] += 4 + cs[i]
        return [np.stack(out[i]) for i in blocks]

    def msb_planes(self, k, endian):
        """First k most-significant byte planes of the whole chunk, shape (k, n values), MSB first."""
        ts = self.typesize
        split = [i for i in range(self.nblocks) if self.is_split(i) and not self.memcpyed]
        rest = [i for i in range(self.nblocks) if i not in set(split)]
        parts = {}
        if split:
            if endian == ">":
                got = self.top_streams(split, k)
            else:
                got = [g[::-1] for g in self.top_streams(split, k, skip=ts - k)]
            parts.update(dict(zip(split, got)))
        if rest:  # unsplit (leftover) blocks have to be read whole
            for i, raw in zip(rest, self.read_blocks(rest)):
                b = np.frombuffer(raw, np.uint8)
                m = len(raw) // ts
                pl = b[: m * ts].reshape(m, ts).T
                parts[i] = pl[:k] if endian == ">" else pl[::-1][:k]
        return np.concatenate([parts[i] for i in range(self.nblocks)], axis=1)

    def read_blocks(self, blocks):
        """Fully decode the given blocks (one request round).  Returns list of raw (unshuffled) byte strings."""
        ts = self.typesize
        self.r.fetch_many([(int(self.bstarts[i]), int(self.bends[i] - self.bstarts[i])) for i in blocks])
        res = []
        for i in blocks:
            b = self.r.read(int(self.bstarts[i]), int(self.bends[i] - self.bstarts[i]))
            n = self.block_len(i)
            if self.memcpyed:
                res.append(b[:n])
                continue
            ns = ts if self.is_split(i) else 1
            p, parts = 0, []
            for _ in range(ns):
                cs = struct.unpack("<i", b[p : p + 4])[0]
                parts.append(self._dec(b[p + 4 : p + 4 + cs], n // ns))
                p += 4 + cs
            sh = np.frombuffer(b"".join(parts), np.uint8)
            m = n // ts
            res.append(np.ascontiguousarray(sh[: m * ts].reshape(ts, m).T).tobytes() + sh[m * ts :].tobytes())
        return res
