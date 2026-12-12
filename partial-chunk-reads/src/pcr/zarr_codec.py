"""Sketch: `co-levels` as a zarr-python v3 array->bytes codec with partial decoding.

zarr-python calls an array->bytes codec's `_decode_partial_single` (with a ByteGetter that can issue range requests)
only when the pipeline has no array->array and no bytes->bytes codec.  That is the case here, because the codec does
its own entropy coding.  A strided read `z[::8, ::8]` then arrives in the codec as a selection with step 8, and the
codec answers it from the coarse interpolation levels, which are a *prefix* of the chunk: header + levels down to 8.

Not a finished codec: 2-D chunks only, no fill-value handling, the chunk shape must be a multiple of the step.

    python -m pcr.zarr_codec        # demo: bytes fetched for z[:] vs z[::2^k, ::2^k]
"""

from __future__ import annotations

import json
from dataclasses import dataclass

import numpy as np
from zarr.abc.codec import ArrayBytesCodec, ArrayBytesCodecPartialDecodeMixin
from zarr.abc.store import RangeByteRequest
from zarr.core.buffer import default_buffer_prototype
from zarr.registry import register_codec

from .co import levels
from .store import RangeStore, Reader
from .util import Container

FIRST = 16384


@dataclass(frozen=True)
class CoLevelsCodec(ArrayBytesCodec, ArrayBytesCodecPartialDecodeMixin):
    eb: float = 0.0
    is_fixed_size = False

    @classmethod
    def from_dict(cls, data):
        return cls(**(data.get("configuration") or {}))

    def to_dict(self):
        return {"name": "pcr.co-levels", "configuration": {"eb": self.eb}}

    def compute_encoded_size(self, input_byte_length, chunk_spec):
        raise NotImplementedError

    async def _encode_single(self, chunk_array, chunk_spec):
        a = np.ascontiguousarray(chunk_array.as_numpy_array())
        return chunk_spec.prototype.buffer.from_bytes(levels.encode(a, self.eb))

    async def _decode_single(self, chunk_bytes, chunk_spec):
        out = levels.decode(Reader(RangeStore(chunk_bytes.to_bytes())))
        return chunk_spec.prototype.nd_buffer.from_numpy_array(out)

    async def _decode_partial_single(self, byte_getter, selection, chunk_spec):
        proto = chunk_spec.prototype
        k = _stride_level(selection, chunk_spec.shape)
        if k == 0:  # not a power-of-two decimation: full read
            b = await byte_getter.get(prototype=proto)
            if b is None:
                return None
            return proto.nd_buffer.from_numpy_array(levels.decode(Reader(RangeStore(b.to_bytes())))[selection])
        head = await byte_getter.get(prototype=proto, byte_range=RangeByteRequest(0, FIRST))
        if head is None:
            return None
        head = head.to_bytes()
        c = Container(Reader(RangeStore(head)))
        # coarse levels come first: everything before section L{k} is needed
        end = min(off for name, (off, n) in c.index.items() if name.startswith("L") and int(name[1:]) <= k)
        if end > len(head):
            rest = await byte_getter.get(prototype=proto, byte_range=RangeByteRequest(len(head), end))
            head += rest.to_bytes()
        dec = levels.decode(Reader(RangeStore(head[:end])), k)  # the 2^k-decimated grid
        sub = tuple(slice((s.start or 0) >> k, None if s.stop is None else -(-s.stop >> k)) for s in selection)
        return proto.nd_buffer.from_numpy_array(np.ascontiguousarray(dec[sub]))


def _stride_level(selection, shape):
    """k if the selection is slices with step 2^k (k >= 1) starting on that grid in every dimension, else 0."""
    steps = set()
    for s, n in zip(selection, shape):
        if not isinstance(s, slice) or (s.step or 1) < 2 or (s.start or 0) % s.step or n % s.step:
            return 0
        steps.add(s.step)
    if len(steps) != 1:
        return 0
    st = steps.pop()
    return st.bit_length() - 1 if st & (st - 1) == 0 else 0


register_codec("pcr.co-levels", CoLevelsCodec)


def demo(name="real_dem_f32"):
    import zarr
    from zarr.storage import MemoryStore

    from . import data
    from .bench import frange

    class Counting(MemoryStore):
        log: list = []

        async def get(self, key, prototype, byte_range=None):
            r = await super().get(key, prototype, byte_range)
            if r is not None and not key.endswith("zarr.json"):
                Counting.log.append((key, len(r)))
            return r

    a = data.load(name, "large")
    a = a[: a.shape[0] // 1024 * 1024, : a.shape[1] // 1024 * 1024]
    eb = 1e-3 * frange(a) if a.dtype.kind == "f" else 0.0
    store = Counting()
    z = zarr.create_array(store, shape=a.shape, chunks=(1024, 1024), dtype=a.dtype, serializer=CoLevelsCodec(eb=eb), compressors=None, filters=None)
    z[:] = a
    out = dict(dataset=name, shape=list(a.shape), chunks=[1024, 1024], eb=eb, reads=[])
    Counting.log.clear()
    full = z[:]
    total = sum(n for _, n in Counting.log)
    out["reads"].append(dict(selection="z[:]", requests=len(Counting.log), bytes=total, frac=1.0))
    for k in (1, 3, 5):
        f = 1 << k
        Counting.log.clear()
        ov = z[::f, ::f]
        assert np.array_equal(ov, full[::f, ::f], equal_nan=True)
        nb = sum(n for _, n in Counting.log)
        out["reads"].append(dict(selection=f"z[::{f}, ::{f}]", requests=len(Counting.log), bytes=nb, frac=nb / total, equal_to_full_decode_strided=True))
    return out


if __name__ == "__main__":
    print(json.dumps(demo(), indent=1))
