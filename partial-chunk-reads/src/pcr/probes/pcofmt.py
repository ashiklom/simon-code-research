"""pcodec (pco) standalone format: parse the chunk metadata (bins) without the library and without decoding pages.

Spec: pcodec docs/format.md (format 4.1, standalone version 3).  Per latent variable the metadata lists bins of
(weight, lower bound, offset bits).  Weights are tANS weights normalized to 2^ans_size_log, i.e. approximate
relative frequencies.  The bins describe *values* only for mode Classic / Dict / FloatQuant with delta = None.
"""

from __future__ import annotations

import numpy as np

from ..util import from_ordered

DTYPES = {5: "f4", 6: "f8", 3: "i4", 4: "i8", 1: "u4", 2: "u8", 7: "u2", 8: "i2", 9: "f2", 10: "u1", 11: "i1"}
MODES = ["Classic", "IntMult", "FloatMult", "FloatQuant", "Dict"]
DELTAS = ["None", "Consecutive", "Lookback", "Conv1"]


class Bits:
    def __init__(self, b, pos=0):
        self.v = int.from_bytes(b, "little")
        self.n = len(b) * 8
        self.pos = pos

    def read(self, k):
        if self.pos + k > self.n:
            raise EOFError
        x = (self.v >> self.pos) & ((1 << k) - 1)
        self.pos += k
        return x

    def align(self):
        self.pos = (self.pos + 7) // 8 * 8


def encode(a, level=8, one_chunk=False, classic_nodelta=False):
    from pcodec import ChunkConfig, DeltaSpec, ModeSpec, PagingSpec, standalone

    kw = dict(compression_level=level)
    if one_chunk:
        kw["paging_spec"] = PagingSpec.equal_pages_up_to(1 << 24)
    if classic_nodelta:
        kw.update(mode_spec=ModeSpec.classic(), delta_spec=DeltaSpec.no_op() if hasattr(DeltaSpec, "no_op") else DeltaSpec.none())
    return standalone.simple_compress(np.ascontiguousarray(a).ravel(), ChunkConfig(**kw))


def decode(blob, dtype, shape):
    from pcodec import standalone

    return standalone.simple_decompress(blob).astype(dtype, copy=False).reshape(shape)


def parse_first_chunk(b):
    """Parse the standalone header and the first chunk's metadata from a prefix `b` of the file.
    Raises EOFError if the prefix is too short.  Returns a dict; `end` is the byte where the first page starts."""
    assert b[:4] == b"pco!", "not a standalone pco file"
    r = Bits(b, 32)
    sver, utype = r.read(8), r.read(8)
    nh = r.read(6) + 1
    n_hint = r.read(nh)
    r.align()
    major, minor = r.read(8), r.read(8)
    dtype_byte = r.read(8)
    if dtype_byte == 0:
        return dict(n_hint=n_hint, empty=True)
    chunk_n = r.read(24) + 1
    dt = np.dtype(DTYPES[dtype_byte])
    bits = dt.itemsize * 8
    mode = r.read(4)
    extra = None
    if mode in (1, 2):
        extra = r.read(bits)
    elif mode == 3:
        extra = r.read(8)
    elif mode == 4:
        n = r.read(25)
        r.align()
        extra = [r.read(bits) for _ in range(n)]
    delta = r.read(4)
    n_delta_latents = 0
    secondary_delta = False
    if delta == 1:
        order = r.read(3)
        secondary_delta = bool(r.read(1))
    elif delta == 2:
        r.read(5), r.read(4)
        secondary_delta = bool(r.read(1))
        n_delta_latents = 1
    elif delta == 3:
        r.read(5), r.read(64)
        order = r.read(5)
        for _ in range(order):
            r.read(32)
    n_mode_latents = 2 if mode in (1, 2, 3) else 1
    latents = []
    for li in range(n_delta_latents + n_mode_latents):
        lbits = 32 if (li < n_delta_latents or (mode == 4)) else bits
        asl = r.read(4)
        nb = r.read(15)
        ob_bits = lbits.bit_length()  # log2(dtype_size) + 1
        w, lo, ob = np.empty(nb, np.int64), np.empty(nb, np.uint64), np.empty(nb, np.int64)
        for i in range(nb):
            w[i] = r.read(asl) + 1
            lo[i] = r.read(lbits)
            ob[i] = r.read(ob_bits)
        latents.append(dict(ans_size_log=asl, weight=w, lower=lo, offset_bits=ob, bits=lbits))
    r.align()
    return dict(n_hint=n_hint, chunk_n=chunk_n, dtype=dt, mode=MODES[mode], mode_extra=extra, delta=DELTAS[delta],
                latents=latents[n_delta_latents:], end=r.pos // 8, format=(major, minor), standalone_version=sver)


def read_meta(reader):
    """First chunk's metadata via range reads: the first read usually suffices; extend if the table is longer."""
    n = 16384
    while True:
        try:
            return parse_first_chunk(reader.read(0, min(n, reader.size)))
        except EOFError:
            if n >= reader.size:
                raise
            n *= 4


def value_bins(meta):
    """(lo, hi, weight_fraction) in value units when the bins describe values; None otherwise.
    `exact_values` is True when lo == hi for every bin (Dict mode or zero-width bins)."""
    if meta["delta"] != "None":
        return None
    dt = meta["dtype"]
    ut = np.dtype(f"u{dt.itemsize}")
    L = meta["latents"][0]
    frac = L["weight"] / L["weight"].sum()
    lo_u = L["lower"]
    hi_u = lo_u + ((np.uint64(1) << L["offset_bits"].astype(np.uint64)) - np.uint64(1))
    if meta["mode"] == "Classic":
        pass
    elif meta["mode"] == "Dict":
        d = np.array(meta["mode_extra"], np.uint64)
        # bins are ranges of dictionary indices
        lo_i = lo_u.astype(np.int64)
        hi_i = np.minimum(hi_u.astype(np.int64), d.size - 1)
        cs = np.sort(d)
        if (lo_i == hi_i).all():
            lo_u = hi_u = d[lo_i]
        else:  # index ranges: the bin can hold any of the dictionary entries in the range
            lo_u = np.array([d[a : b + 1].min() for a, b in zip(lo_i, hi_i)], np.uint64)
            hi_u = np.array([d[a : b + 1].max() for a, b in zip(lo_i, hi_i)], np.uint64)
    elif meta["mode"] == "FloatQuant":
        k = np.uint64(meta["mode_extra"])
        lo_u = lo_u << k
        hi_u = (hi_u << k) + ((np.uint64(1) << k) - np.uint64(1))
    else:
        return None
    maxu = np.uint64(np.iinfo(ut).max)
    hi_u = np.minimum(hi_u, maxu)
    lo = from_ordered(lo_u.astype(ut), dt).astype(np.float64)
    hi = from_ordered(hi_u.astype(ut), dt).astype(np.float64)
    return lo, hi, frac
