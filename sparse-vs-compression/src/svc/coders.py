"""Order-0 entropy coders (canonical Huffman, rANS) and small integer codings (LEB128 varints, run lengths).

The Huffman bit packer/unpacker is vendored from compression-exploration/src/cx/novel.py (`_huff_pack`, `_huff_unpack`);
code-length construction is rewritten here as an O(n) two-queue algorithm in numba so that alphabets of millions of
distinct float values are practical. rANS is constriction's AnsCoder (Rust), an existing implementation.
"""

from __future__ import annotations

import numba as nb
import numpy as np


def _zstd(b, level=19):
    import imagecodecs as ic

    return ic.zstd_encode(b, level=level)


def _unzstd(b):
    import imagecodecs as ic

    return ic.zstd_decode(b)


# --------------------------------------------------------------------------------------------- Huffman


@nb.njit(cache=True)
def _depths_sorted(f):
    """Leaf depths of a Huffman tree for ascending frequencies f (n >= 2), two-queue method."""
    n = f.size
    w = np.empty(2 * n - 1, np.int64)
    parent = np.empty(2 * n - 1, np.int64)
    w[:n] = f
    i = 0
    j = n
    for k in range(n, 2 * n - 1):
        s = np.int64(0)
        for _ in range(2):
            if i < n and (j >= k or w[i] <= w[j]):
                s += w[i]
                parent[i] = k
                i += 1
            else:
                s += w[j]
                parent[j] = k
                j += 1
        w[k] = s
    depth = np.zeros(2 * n - 1, np.int64)
    for node in range(2 * n - 3, -1, -1):
        depth[node] = depth[parent[node]] + 1
    return depth[:n]


def code_lengths(freq: np.ndarray, maxlen=32) -> np.ndarray:
    nz = np.flatnonzero(freq)
    lengths = np.zeros(freq.size, np.int64)
    if nz.size == 0:
        return lengths
    if nz.size == 1:
        lengths[nz[0]] = 1
        return lengths
    f = freq[nz].astype(np.int64)
    while True:
        order = np.argsort(f, kind="stable")
        d = _depths_sorted(f[order])
        if d.max() <= maxlen:
            lengths[nz[order]] = d
            return lengths
        f = np.maximum(1, f >> 1)  # flatten the distribution and retry


@nb.njit(cache=True)
def _canonical_codes(lengths_sorted):
    codes = np.zeros(lengths_sorted.size, np.uint64)
    code = np.uint64(0)
    prev = lengths_sorted[0]
    for k in range(lengths_sorted.size):
        ln = lengths_sorted[k]
        code <<= np.uint64(ln - prev)
        prev = ln
        codes[k] = code
        code += np.uint64(1)
    return codes


def canonical(lengths):
    order = np.lexsort((np.arange(lengths.size), lengths))
    order = order[lengths[order] > 0]
    codes = np.zeros(lengths.size, np.uint64)
    codes[order] = _canonical_codes(lengths[order].astype(np.int64))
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


def huff_encode_symbols(sym: np.ndarray, k: int) -> tuple[bytes, bytes]:
    """Canonical Huffman of integer symbols in [0, k). Returns (table, payload); the table (code lengths) is zstd-compressed,
    the payload is the raw bit stream."""
    sym = np.ascontiguousarray(sym, dtype=np.int64)
    freq = np.bincount(sym, minlength=k)
    lengths = code_lengths(freq)
    codes, _ = canonical(lengths)
    nbits = int((freq * lengths).sum())
    words = _huff_pack(sym, codes, lengths, nbits)
    head = np.array([sym.size, k, nbits], np.int64).tobytes()
    table = _zstd(head + lengths.astype(np.uint8).tobytes())
    payload = words[: (nbits + 63) // 64].byteswap().tobytes()
    return table, payload


def huff_decode_symbols(table: bytes, payload: bytes) -> np.ndarray:
    raw = _unzstd(table)
    n, k, nbits = (int(v) for v in np.frombuffer(raw[:24], np.int64))
    lengths = np.frombuffer(raw[24 : 24 + k], np.uint8).astype(np.int64)
    if n == 0:
        return np.zeros(0, np.int64)
    words = np.concatenate([np.frombuffer(payload, np.uint64).byteswap(), np.zeros(2, np.uint64)])
    maxlen = int(lengths.max())
    codes, order = canonical(lengths)
    count = np.zeros(maxlen + 2, np.int64)
    np.add.at(count, lengths[order], 1)
    first_code = np.zeros(maxlen + 2, np.uint64)
    first_index = np.zeros(maxlen + 2, np.int64)
    idx = 0
    for ln in range(1, maxlen + 1):
        first_index[ln] = idx
        if count[ln]:
            first_code[ln] = codes[order[idx]]
        idx += count[ln]
    return _huff_unpack(words, n, first_code, first_index, count, order.astype(np.int64), maxlen)


# --------------------------------------------------------------------------------------------- framing


def frame(*parts: bytes) -> bytes:
    """Concatenate byte strings with a small length header."""
    head = np.array([len(parts), *[len(p) for p in parts]], np.uint64).tobytes()
    return head + b"".join(parts)


def unframe(b: bytes) -> list[bytes]:
    n = int(np.frombuffer(b[:8], np.uint64)[0])
    lens = np.frombuffer(b[8 : 8 + 8 * n], np.uint64).astype(np.int64)
    out, p = [], 8 + 8 * n
    for ln in lens:
        out.append(b[p : p + ln])
        p += ln
    return out


# --------------------------------------------------------------------------------------------- order-0 coders on cells


def symbolize(a: np.ndarray):
    """Map each cell's bit pattern to a dense symbol id. Returns (alphabet values as unsigned ints, symbols)."""
    u = np.ascontiguousarray(a).reshape(-1).view(f"u{a.dtype.itemsize}")
    alpha, sym = np.unique(u, return_inverse=True)
    return alpha, sym.astype(np.int64)


def _alpha_table(alpha: np.ndarray) -> bytes:
    """Sorted alphabet stored as zstd-compressed deltas (part of the model, not of the payload)."""
    d = np.diff(alpha.astype(np.uint64), prepend=np.uint64(0))
    return _zstd(d.tobytes())


def _alpha_untable(b: bytes, dtype) -> np.ndarray:
    d = np.frombuffer(_unzstd(b), np.uint64)
    return np.cumsum(d, dtype=np.uint64).astype(f"u{np.dtype(dtype).itemsize}")


def huff_values_encode(a: np.ndarray, zstd_after: bool = False) -> tuple[bytes, dict]:
    alpha, sym = symbolize(a)
    table, payload = huff_encode_symbols(sym, alpha.size)
    at = _alpha_table(alpha)
    if zstd_after:
        payload = _zstd(payload, level=3)
    return frame(at, table, payload), {"model": len(at) + len(table), "payload": len(payload)}


def huff_values_decode(b: bytes, dtype, shape, zstd_after: bool = False) -> np.ndarray:
    at, table, payload = unframe(b)
    if zstd_after:
        payload = _unzstd(payload)
    alpha = _alpha_untable(at, dtype)
    sym = huff_decode_symbols(table, payload)
    return alpha[sym].view(dtype).reshape(shape)


def huff_bytes_encode(a: np.ndarray, shuffle: bool) -> tuple[bytes, dict]:
    raw = np.ascontiguousarray(a).reshape(-1).view(np.uint8)
    streams = [raw.reshape(-1, a.dtype.itemsize)[:, i] for i in range(a.dtype.itemsize)] if shuffle else [raw]
    parts, model, pay = [], 0, 0
    for s in streams:
        t, p = huff_encode_symbols(s.astype(np.int64), 256)
        parts += [t, p]
        model += len(t)
        pay += len(p)
    return frame(*parts), {"model": model, "payload": pay}


def huff_bytes_decode(b: bytes, dtype, shape, shuffle: bool) -> np.ndarray:
    parts = unframe(b)
    streams = [huff_decode_symbols(parts[i], parts[i + 1]).astype(np.uint8) for i in range(0, len(parts), 2)]
    raw = np.stack(streams, axis=1).reshape(-1) if shuffle else streams[0]
    return raw.view(dtype).reshape(shape)


def _ans_model(counts: np.ndarray):
    import constriction

    p = counts.astype(np.float64) / counts.sum()
    return constriction.stream.model.Categorical(p, perfect=False)


def ans_encode_symbols(sym: np.ndarray, k: int) -> tuple[bytes, bytes]:
    import constriction

    counts = np.bincount(sym, minlength=k)
    ct = min_uint_counts(counts)
    if k <= 1:  # a single symbol needs no payload
        return _zstd(np.array([sym.size, k], np.int64).tobytes() + ct.tobytes()), b""
    model = _ans_model(counts)
    coder = constriction.stream.stack.AnsCoder()
    coder.encode_reverse(sym.astype(np.int32), model)
    comp = coder.get_compressed()
    table = _zstd(np.array([sym.size, k], np.int64).tobytes() + ct.tobytes())
    return table, comp.tobytes()


def min_uint_counts(counts):
    return counts.astype(np.uint32 if counts.max(initial=0) < 2**32 else np.uint64)


def ans_decode_symbols(table: bytes, payload: bytes) -> np.ndarray:
    import constriction

    raw = _unzstd(table)
    n, k = (int(v) for v in np.frombuffer(raw[:16], np.int64))
    width = (len(raw) - 16) // max(k, 1)
    if k <= 1:
        return np.zeros(n, np.int64)
    counts = np.frombuffer(raw[16:], np.uint32 if width == 4 else np.uint64).astype(np.int64)
    model = _ans_model(counts)
    coder = constriction.stream.stack.AnsCoder(np.frombuffer(payload, np.uint32).copy())
    return np.asarray(coder.decode(model, n), dtype=np.int64)


def ans_values_encode(a: np.ndarray) -> tuple[bytes, dict]:
    alpha, sym = symbolize(a)
    table, payload = ans_encode_symbols(sym, alpha.size)
    at = _alpha_table(alpha)
    return frame(at, table, payload), {"model": len(at) + len(table), "payload": len(payload)}


def ans_values_decode(b: bytes, dtype, shape) -> np.ndarray:
    at, table, payload = unframe(b)
    alpha = _alpha_untable(at, dtype)
    return alpha[ans_decode_symbols(table, payload)].view(dtype).reshape(shape)


def ans_bytes_encode(a: np.ndarray) -> tuple[bytes, dict]:
    raw = np.ascontiguousarray(a).reshape(-1).view(np.uint8).reshape(-1, a.dtype.itemsize)
    parts, model, pay = [], 0, 0
    for i in range(a.dtype.itemsize):
        t, p = ans_encode_symbols(raw[:, i].astype(np.int64), 256)
        parts += [t, p]
        model += len(t)
        pay += len(p)
    return frame(*parts), {"model": model, "payload": pay}


def ans_bytes_decode(b: bytes, dtype, shape) -> np.ndarray:
    parts = unframe(b)
    streams = [ans_decode_symbols(parts[i], parts[i + 1]).astype(np.uint8) for i in range(0, len(parts), 2)]
    return np.stack(streams, axis=1).reshape(-1).view(dtype).reshape(shape)


# --------------------------------------------------------------------------------------------- varints, runs


@nb.njit(cache=True)
def _leb128_enc(x):
    out = np.empty(x.size * 10, np.uint8)
    p = 0
    for v in x:
        v = np.uint64(v)
        while v >= 0x80:
            out[p] = np.uint8((v & np.uint64(0x7F)) | np.uint64(0x80))
            v >>= np.uint64(7)
            p += 1
        out[p] = np.uint8(v)
        p += 1
    return out[:p]


@nb.njit(cache=True)
def _leb128_dec(b, n):
    out = np.empty(n, np.uint64)
    p = 0
    for i in range(n):
        v = np.uint64(0)
        s = np.uint64(0)
        while True:
            c = np.uint64(b[p])
            p += 1
            v |= (c & np.uint64(0x7F)) << s
            if c < 0x80:
                break
            s += np.uint64(7)
        out[i] = v
    return out


def leb128_encode(x: np.ndarray) -> bytes:
    return np.array([x.size], np.uint64).tobytes() + _leb128_enc(np.ascontiguousarray(x, dtype=np.uint64)).tobytes()


def leb128_decode(b: bytes) -> np.ndarray:
    n = int(np.frombuffer(b[:8], np.uint64)[0])
    return _leb128_dec(np.frombuffer(b[8:], np.uint8), n)


def run_lengths(flat_mask: np.ndarray) -> np.ndarray:
    """Alternating run lengths, starting with a (possibly empty) background run."""
    m = flat_mask.astype(np.int8)
    change = np.flatnonzero(np.diff(m)) + 1
    edges = np.concatenate([[0], change, [m.size]])
    runs = np.diff(edges)
    if m.size and m[0]:
        runs = np.concatenate([[0], runs])
    return runs.astype(np.uint64)


def from_run_lengths(runs: np.ndarray, n: int) -> np.ndarray:
    vals = np.zeros(runs.size, bool)
    vals[1::2] = True
    return np.repeat(vals, runs.astype(np.int64))[:n] if runs.size else np.zeros(n, bool)
