"""Canonical Huffman + zstd coder for integer arrays (SZ3's back end).

Vendored unchanged from `compression-exploration/src/cx/novel.py` (huffzstd_encode / huffzstd_decode and helpers).
"""

from __future__ import annotations

import heapq

import numba as nb
import numpy as np


def _code_lengths(freq: np.ndarray, maxlen=24) -> np.ndarray:
    nz = np.flatnonzero(freq)
    lengths = np.zeros(freq.size, np.int64)
    if nz.size == 1:
        lengths[nz[0]] = 1
        return lengths
    f = freq.astype(np.int64)
    while True:
        heap = [(int(f[i]), int(i), -1) for i in nz]
        heapq.heapify(heap)
        parent = {}
        nid = freq.size
        while len(heap) > 1:
            a = heapq.heappop(heap)
            b = heapq.heappop(heap)
            parent[a[1]] = nid
            parent[b[1]] = nid
            heapq.heappush(heap, (a[0] + b[0], nid, 0))
            nid += 1
        root = heap[0][1]
        depth = {root: 0}

        def d(n):
            if n in depth:
                return depth[n]
            stack = []
            while n not in depth:
                stack.append(n)
                n = parent[n]
            base = depth[n]
            for m in reversed(stack):
                base += 1
                depth[m] = base
            return base

        for i in nz:
            lengths[i] = d(int(i))
        if lengths.max() <= maxlen:
            return lengths
        f = np.where(freq > 0, np.maximum(1, f >> 1), 0)  # flatten the distribution and retry
        lengths[:] = 0


def _canonical(lengths):
    order = np.lexsort((np.arange(lengths.size), lengths))
    order = order[lengths[order] > 0]
    codes = np.zeros(lengths.size, np.uint64)
    code = 0
    prev = int(lengths[order[0]])
    for k, s in enumerate(order):
        ln = int(lengths[s])
        code <<= ln - prev
        prev = ln
        codes[s] = code
        code += 1
    return codes, order


@nb.njit(cache=True)
def _huff_pack(sym, codes, lengths, nbits_total):
    out = np.zeros((nbits_total + 63) // 64 + 1, np.uint64)
    pos = 0
    for s in sym:
        ln = lengths[s]
        c = codes[s]
        w = pos >> 6
        off = pos & 63
        # write MSB-first
        if off + ln <= 64:
            out[w] |= c << np.uint64(64 - off - ln)
        else:
            spill = off + ln - 64
            out[w] |= c >> np.uint64(spill)
            out[w + 1] |= c << np.uint64(64 - spill)
        pos += ln
    return out


@nb.njit(cache=True)
def _huff_unpack(words, n, first_code, first_index, count, symbols, maxlen):
    out = np.empty(n, np.int64)
    pos = 0
    for i in range(n):
        code = np.uint64(0)
        ln = 0
        while True:
            w = pos >> 6
            off = pos & 63
            bit = (words[w] >> np.uint64(63 - off)) & np.uint64(1)
            code = (code << np.uint64(1)) | bit
            pos += 1
            ln += 1
            if count[ln] > 0 and code - first_code[ln] < np.uint64(count[ln]):
                out[i] = symbols[first_index[ln] + np.int64(code - first_code[ln])]
                break
            if ln >= maxlen:
                break
    return out


def huffzstd_encode(a: np.ndarray, level=3) -> bytes:
    """Canonical Huffman over the integer values, then zstd (SZ3's back end). Values outside a central window
    (outlier sentinels, rare extremes; the window is trimmed by 0.01–5% until it is < 2²² wide) are sent through an escape symbol and stored raw."""
    import imagecodecs as ic

    x = np.ascontiguousarray(a).ravel().astype(np.int64)
    lo = int(x.min()) if x.size else 0
    hi = int(x.max()) if x.size else 0
    esc_vals = np.zeros(0, np.int64)
    if hi - lo >= 1 << 22:
        for trim in (0.01, 0.1, 1.0, 5.0):
            lo, hi = (int(v) for v in np.percentile(x, [trim, 100 - trim], method="nearest"))
            if hi - lo < 1 << 22:
                break
        else:
            raise ValueError("value range too wide for a Huffman alphabet")
        out = (x < lo) | (x > hi)
        esc_vals = x[out]
        sym = x - lo
        sym[out] = hi - lo + 1
        k = hi - lo + 2
    else:
        sym = x - lo
        k = hi - lo + 1
    freq = np.bincount(sym, minlength=k)
    lengths = _code_lengths(freq)
    codes, _ = _canonical(lengths)
    nbits = int((freq * lengths).sum())
    words = _huff_pack(sym, codes, lengths, nbits)
    # header: lo, alphabet size, n, nbits, n_escapes; code lengths (one byte each); escapes; payload -- all zstd-compressed
    head = np.array([lo, k, x.size, nbits, esc_vals.size], np.int64).tobytes()
    payload = head + lengths.astype(np.uint8).tobytes() + esc_vals.tobytes() + words.byteswap().tobytes()
    return ic.zstd_encode(payload, level=level)


def huffzstd_decode(b: bytes, dtype, shape) -> np.ndarray:
    import imagecodecs as ic

    raw = ic.zstd_decode(b)
    lo, k, n, nbits, nesc = (int(v) for v in np.frombuffer(raw[:40], np.int64))
    p = 40
    lengths = np.frombuffer(raw[p : p + k], np.uint8).astype(np.int64)
    p += k
    esc_vals = np.frombuffer(raw[p : p + 8 * nesc], np.int64)
    p += 8 * nesc
    words = np.frombuffer(raw[p:], np.uint64).byteswap()
    maxlen = int(lengths.max())
    codes, order = _canonical(lengths)
    count = np.zeros(maxlen + 2, np.int64)
    for ln in lengths[order]:
        count[ln] += 1
    first_code = np.zeros(maxlen + 2, np.uint64)
    first_index = np.zeros(maxlen + 2, np.int64)
    idx = 0
    for ln in range(1, maxlen + 1):
        first_index[ln] = idx
        if count[ln]:
            first_code[ln] = codes[order[idx]]
        idx += count[ln]
    sym = _huff_unpack(words, n, first_code, first_index, count, order.astype(np.int64), maxlen)
    vals = sym + lo
    if nesc:
        vals[sym == k - 1] = esc_vals
    return vals.astype(dtype).reshape(shape)


# --------------------------------------------------------------------------------------------- registry

