"""co-zpyr: co-block with a min/max pyramid (after idx2's max hierarchy and small materialized aggregates).

Same 8 x 8 frame-of-reference body as co-block, with three changes so that a value filter can drill down instead of
reading every block's metadata:

* every block stores its exact maximum as well as its minimum (co-block's upper bound min + 2^width - 1 is loose);
* blocks are grouped in tiles of `tile` x `tile` pixels; the `tiles` section holds each tile's exact min and max and
  the byte lengths of its metadata and body pieces;
* each tile's block metadata (`leaf`) and packed blocks (`body`) are contiguous, tile after tile.

Levels: chunk min/max in the header, tile min/max, block min/max, values.  A filter reads the header (chunk level),
then `tiles`, then the leaves of candidate tiles only, then the blocks that are not wholly inside the range.
Lossless on order-preserving integers (`eb=0`) or with max error `eb` for floats.  NaN: as co-block (block valid
counts in the leaf, a mask section).
"""

from __future__ import annotations

import numpy as np

from ..util import Container, from_ordered, pack_container, pack_ints, to_ordered, unpack_ints, zc, zd
from .block import BS, _pack, _unpack

NAME = "co-zpyr"
BIG = np.uint64(np.iinfo(np.uint64).max)


def _quant(a, eb):
    nan = np.isnan(a) if a.dtype.kind == "f" else np.zeros(a.shape, bool)
    meta = {}
    if eb > 0:
        fin = a[~nan]
        gmin = float(fin.min()) if fin.size else 0.0
        ulp = float(np.spacing(np.float32(max(abs(gmin), abs(float(fin.max())))))) if a.dtype == np.float32 and fin.size else 0.0
        step = 2 * (eb - 2 * ulp)
        u = np.rint((np.where(nan, gmin, a).astype(np.float64) - gmin) / step).astype(np.uint64)
        meta.update(gmin=gmin, step=step)
    else:
        u = to_ordered(a).astype(np.uint64)
    return u, nan, meta


def _tile_blocks(x, tile):
    """(H, W) -> (ntiles, blocks per tile, 64), tiles row-major, blocks row-major inside a tile."""
    H, W = x.shape
    nb = tile // BS
    return x.reshape(H // tile, nb, BS, W // tile, nb, BS).transpose(0, 3, 1, 4, 2, 5).reshape((H // tile) * (W // tile), nb * nb, BS * BS)


def encode(a, eb=0.0, tile=64):
    H, W = a.shape
    u, nan, meta = _quant(a, eb)
    has_nan = bool(nan.any())
    meta.update(codec=NAME, dtype=a.dtype.str, shape=[H, W], eb=float(eb), tile=tile, has_nan=has_nan)
    ub, nb_ = _tile_blocks(u, tile), _tile_blocks(nan, tile)
    nvalid = (BS * BS - nb_.sum(2)).astype(np.int64)
    bmin = np.where(nb_, BIG, ub).min(2)
    bmax = np.where(nb_, np.uint64(0), ub).max(2)
    empty = nvalid == 0
    bmin = np.where(empty, np.uint64(0), bmin)
    bmax = np.where(empty, np.uint64(0), bmax)
    ub = np.where(nb_, bmin[..., None], ub)
    res = ub - bmin[..., None]
    rng = bmax - bmin
    width = np.array([int(x).bit_length() for x in rng.ravel()], np.int64).reshape(rng.shape)
    T = ub.shape[0]
    tmin = np.where(empty, BIG, bmin).min(1)
    tmax = bmax.max(1)
    tempty = empty.all(1)
    tmin = np.where(tempty, np.uint64(0), tmin)
    leaves, bodies = [], []
    for t in range(T):
        parts = [pack_ints(np.concatenate([(bmin[t] - tmin[t]).view(np.int64), rng[t].view(np.int64)]))]
        if has_nan:
            parts.append(pack_ints(nvalid[t].astype(np.uint8)))
        leaves.append(b"".join(len(p).to_bytes(4, "little") + p for p in parts))
        offs = np.concatenate([[0], np.cumsum(width[t] * (BS * BS // 8))]).astype(np.int64)
        body = np.zeros(int(offs[-1]), np.uint8)
        _pack(res[t], width[t], offs[:-1], body)
        bodies.append(body.tobytes())
    llen = np.array([len(x) for x in leaves], np.int64)
    blen = np.array([len(x) for x in bodies], np.int64)
    tiles = b"".join(len(p).to_bytes(4, "little") + p for p in (pack_ints(np.diff(tmin.view(np.int64), prepend=0)), pack_ints((tmax - tmin).view(np.int64)),
                                                                   pack_ints(tempty.astype(np.uint8)), pack_ints(llen), pack_ints(blen)))
    fin = ~empty
    meta.update(cmin=int(bmin[fin].min()) if fin.any() else 0, cmax=int(bmax[fin].max()) if fin.any() else 0)
    secs = [("tiles", tiles), ("leaf", b"".join(leaves)), ("body", b"".join(bodies))]
    if has_nan:
        secs.append(("mask", zc(np.packbits(nan).tobytes())))
    return pack_container(meta, secs)


def _split(b, n):
    out, p = [], 0
    for _ in range(n):
        k = int.from_bytes(b[p : p + 4], "little")
        out.append(b[p + 4 : p + 4 + k])
        p += 4 + k
    return out


class ZPyr:
    def __init__(self, reader):
        self.c = Container(reader)
        m = self.m = self.c.meta
        self.dt = np.dtype(m["dtype"])
        H, W = m["shape"]
        self.tile = m["tile"]
        self.nbt = (self.tile // BS) ** 2
        self.T = (H // self.tile) * (W // self.tile)
        self.tiles_read = False
        self.leaves = {}

    def to_value(self, u):
        if self.m["eb"] > 0:
            return self.m["gmin"] + np.asarray(u).astype(np.float64) * self.m["step"]
        ut = np.dtype(f"u{self.dt.itemsize}")
        return from_ordered(np.asarray(u, np.uint64).astype(ut), self.dt).astype(np.float64)

    def chunk_bounds(self):
        return float(self.to_value(np.array([self.m["cmin"]], np.uint64))[0]), float(self.to_value(np.array([self.m["cmax"]], np.uint64))[0])

    def read_tiles(self):
        self.c.fetch(["tiles"])
        p = [unpack_ints(x).astype(np.int64) for x in _split(self.c.get("tiles"), 5)]
        self.tmin = np.cumsum(p[0]).view(np.uint64)
        self.tmax = self.tmin + p[1].view(np.uint64)
        self.tempty = p[2].astype(bool)
        self.llen, self.blen = p[3], p[4]
        self.loff = self.c.index["leaf"][0] + np.concatenate([[0], np.cumsum(self.llen)])
        self.boff = self.c.index["body"][0] + np.concatenate([[0], np.cumsum(self.blen)])
        self.tlo, self.thi = self.to_value(self.tmin), self.to_value(self.tmax)

    def read_leaves(self, ts):
        self.c.r.fetch_many([(int(self.loff[t]), int(self.llen[t])) for t in ts])
        for t in ts:
            parts = _split(self.c.r.read(int(self.loff[t]), int(self.llen[t])), 2 if self.m["has_nan"] else 1)
            v = unpack_ints(parts[0]).astype(np.int64).view(np.uint64)
            bmin = self.tmin[t] + v[: self.nbt]
            rng = v[self.nbt :]
            nv = unpack_ints(parts[1]).astype(np.int64) if self.m["has_nan"] else np.full(self.nbt, BS * BS)
            width = np.array([int(x).bit_length() for x in rng], np.int64)
            self.leaves[t] = (bmin, bmin + rng, nv, width, np.concatenate([[0], np.cumsum(width * (BS * BS // 8))]).astype(np.int64))

    def read_blocks(self, picks):
        """picks: list of (tile, block) -> values (n, 64) float64."""
        rs = []
        for t, b in picks:
            bmin, bmax, nv, width, offs = self.leaves[t]
            if width[b]:
                rs.append((int(self.boff[t] + offs[b]), int(offs[b + 1] - offs[b])))
        self.c.r.fetch_many(rs)
        out = np.empty((len(picks), BS * BS))
        for i, (t, b) in enumerate(picks):
            bmin, bmax, nv, width, offs = self.leaves[t]
            tmp = np.empty((1, BS * BS), np.uint64)
            if width[b]:
                seg = np.frombuffer(self.c.r.read(int(self.boff[t] + offs[b]), int(offs[b + 1] - offs[b])), np.uint8)
                _unpack(seg, 0, np.array([width[b]]), np.array([0]), np.array([0]), np.array([bmin[b]], np.uint64), tmp)
            else:
                tmp[:] = bmin[b]
            out[i] = self.to_value(tmp[0])
        return out


def count(reader, a, b, levels=("chunk", "tile", "block")):
    """Exact count of values in [a, b], drilling down the pyramid.  `levels` chooses which zone maps are used
    (dropping 'tile' reads every leaf, as a flat block index would).  Returns (count, info)."""
    z = ZPyr(reader)
    info = dict(tiles_cand=0, blocks_cand=0, blocks_read=0)
    lo, hi = z.chunk_bounds()
    if "chunk" in levels and (hi < a or lo > b):
        return 0, info
    z.read_tiles()
    ok = ~z.tempty
    if "tile" in levels:
        ts = np.flatnonzero(ok & (z.tlo <= b) & (z.thi >= a))
        inside_t = ts[(z.tlo[ts] >= a) & (z.thi[ts] <= b)]
    else:
        ts, inside_t = np.flatnonzero(ok), np.zeros(0, np.int64)
    info["tiles_cand"] = int(ts.size)
    need_t = [t for t in ts if t not in set(inside_t.tolist())]
    n = 0
    if inside_t.size:  # whole tile inside: counts need the leaf only when the tile has NaN
        if z.m["has_nan"]:
            z.read_leaves(inside_t)
            n += int(sum(z.leaves[t][2].sum() for t in inside_t))
        else:
            n += int(inside_t.size * z.nbt * BS * BS)
    z.read_leaves(need_t)
    picks = []
    for t in need_t:
        bmin, bmax, nv, width, offs = z.leaves[t]
        blo, bhi = z.to_value(bmin), z.to_value(bmax)
        cand = np.flatnonzero((nv > 0) & (blo <= b) & (bhi >= a))
        inside = (blo[cand] >= a) & (bhi[cand] <= b)
        n += int(nv[cand[inside]].sum())
        info["blocks_cand"] += int(cand.size)
        picks += [(t, int(x)) for x in cand[~inside]]
    info["blocks_read"] = len(picks)
    if picks:
        v = z.read_blocks(picks)
        if z.m["has_nan"]:
            z.c.fetch(["mask"])
            H, W = z.m["shape"]
            mask = np.unpackbits(np.frombuffer(zd(z.c.get("mask")), np.uint8))[: H * W].astype(bool).reshape(H, W)
            mb = _tile_blocks(mask, z.tile)
            valid = np.array([~mb[t, bb] for t, bb in picks])
        else:
            valid = np.ones(v.shape, bool)
        n += int(((v >= a) & (v <= b) & valid).sum())
    return n, info


def decode(reader):
    z = ZPyr(reader)
    z.read_tiles()
    z.c.fetch(["leaf", "body"] + (["mask"] if z.m["has_nan"] else []))
    z.read_leaves(range(z.T))
    v = z.read_blocks([(t, b) for t in range(z.T) for b in range(z.nbt)])
    H, W = z.m["shape"]
    nb = z.tile // BS
    x = v.reshape(H // z.tile, W // z.tile, nb, nb, BS, BS).transpose(0, 2, 4, 1, 3, 5).reshape(H, W)
    x = x.astype(z.dt)
    if z.m["has_nan"]:
        mask = np.unpackbits(np.frombuffer(zd(z.c.get("mask")), np.uint8))[: H * W].astype(bool).reshape(H, W)
        x[mask] = np.nan
    return x
