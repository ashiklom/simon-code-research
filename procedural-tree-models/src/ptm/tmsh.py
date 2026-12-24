"""Read/write the mesh container used between workers: u32 header length, JSON header, raw little-endian arrays."""
import json
import struct

import numpy as np


def write(path, arrays, meta):
    lst, parts, off = [], [], 0
    for name, a in arrays.items():
        if a is None:
            continue
        a = np.asarray(a)
        dt = {"f": "f4", "i": "u4", "u": "u1" if a.dtype == np.uint8 else "u4"}[a.dtype.kind]
        a = np.ascontiguousarray(a, dtype="<" + dt if dt != "u1" else dt)
        lst.append(dict(name=name, dtype=dt, shape=list(a.shape), offset=off))
        b = a.tobytes()
        b += b"\0" * (-len(b) % 4)
        parts.append(b)
        off += len(b)
    head = json.dumps(dict(meta, arrays=lst)).encode()
    head += b" " * (-len(head) % 4)
    with open(path, "wb") as f:
        f.write(struct.pack("<I", len(head)) + head)
        f.writelines(parts)


def read(path):
    buf = open(path, "rb").read()
    n = struct.unpack_from("<I", buf)[0]
    meta = json.loads(buf[4 : 4 + n])
    out = {}
    for a in meta.pop("arrays"):
        cnt = int(np.prod(a["shape"]))
        out[a["name"]] = np.frombuffer(buf, "<" + a["dtype"] if a["dtype"] != "u1" else "u1", cnt, 4 + n + a["offset"]).reshape(a["shape"])
    return out, meta
