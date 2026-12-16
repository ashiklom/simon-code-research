"""Reference floors for positions (the mask of non-background cells) and for the values.

Mask:
- order-0: n · h(p), the cost of i.i.d. positions at the observed density;
- context: empirical conditional entropy of each mask bit given causal neighbours, in space only (6 neighbours in the same
  time step) and in space and time (plus 5 neighbours in the previous time step);
- adaptive: the code length an adaptive binary arithmetic coder with that context would actually reach, using the
  Krichevsky–Trofimov estimator per context (includes the cost of learning the statistics, so it is achievable).
Values:
- order-0 entropy of the bit patterns of the non-background values (empirical; ignores the cost of the table);
- order-0 entropy per byte position, summed (what byte-shuffle + an order-0 coder could reach).
"""

from __future__ import annotations

import numpy as np
from scipy.special import gammaln

from .common import gather, uview, value_mask


def h2(p):
    p = np.clip(np.asarray(p, float), 1e-300, 1 - 1e-16)
    return np.where((p <= 1e-300) | (p >= 1 - 1e-16), 0.0, -(p * np.log2(p) + (1 - p) * np.log2(1 - p)))


def _shift(m, dt=0, dy=0, dx=0):
    """m shifted so that out[t, y, x] = m[t - dt, y - dy, x - dx] (zero outside)."""
    out = np.zeros_like(m)
    T, Y, X = m.shape
    ts, td = (slice(dt, T), slice(0, T - dt)) if dt >= 0 else (slice(0, T + dt), slice(-dt, T))
    ys, yd = (slice(dy, Y), slice(0, Y - dy)) if dy >= 0 else (slice(0, Y + dy), slice(-dy, Y))
    xs, xd = (slice(dx, X), slice(0, X - dx)) if dx >= 0 else (slice(0, X + dx), slice(-dx, X))
    out[ts, ys, xs] = m[td, yd, xd]
    return out


SPATIAL = [(0, 0, 1), (0, 0, 2), (0, 1, 0), (0, 2, 0), (0, 1, 1), (0, 1, -1)]  # W, WW, N, NN, NW, NE
TEMPORAL = [(1, 0, 0), (1, 1, 0), (1, -1, 0), (1, 0, 1), (1, 0, -1)]  # same cell, N, S, W, E in the previous step


def _context_costs(m, offsets):
    ctx = np.zeros(m.shape, np.int64)
    for i, o in enumerate(offsets):
        ctx |= _shift(m, *o).astype(np.int64) << i
    k = 1 << len(offsets)
    c = ctx.reshape(-1)
    b = m.reshape(-1).astype(np.int64)
    n1 = np.bincount(c, weights=b, minlength=k)
    n = np.bincount(c, minlength=k).astype(float)
    n0 = n - n1
    emp = float(np.sum(n * h2(np.divide(n1, n, out=np.zeros(k), where=n > 0))))
    kt = float(np.sum(-(gammaln(n0 + 0.5) + gammaln(n1 + 0.5) - np.log(np.pi) - gammaln(n + 1)) / np.log(2)))
    return emp, kt


def mask_floors(mask: np.ndarray) -> dict:
    m = mask if mask.ndim == 3 else mask.reshape(-1, *mask.shape[-2:])
    n = m.size
    p = float(m.mean())
    out = {"cells": n, "value_cells": int(m.sum()), "value_frac": p, "h0_bytes": float(n * h2(p)) / 8}
    e, kt = _context_costs(m, SPATIAL)
    out.update(ctx_space_bytes=e / 8, kt_space_bytes=kt / 8)
    if m.shape[0] > 1:
        e, kt = _context_costs(m, SPATIAL + TEMPORAL)
        out.update(ctx_spacetime_bytes=e / 8, kt_spacetime_bytes=kt / 8)
    return out


def _h0(sym) -> float:
    if sym.size == 0:
        return 0.0
    _, c = np.unique(sym, return_counts=True)
    p = c / sym.size
    return float(-(c * np.log2(p)).sum())


def value_floors(vals: np.ndarray) -> dict:
    u = uview(np.ascontiguousarray(vals))
    by = u.view(np.uint8).reshape(-1, vals.dtype.itemsize) if vals.size else np.zeros((0, vals.dtype.itemsize), np.uint8)
    return {"values": int(vals.size), "distinct": int(np.unique(u).size), "h0_bytes": _h0(u) / 8,
            "h0_bytewise_bytes": sum(_h0(by[:, i]) for i in range(by.shape[1])) / 8, "raw_bytes": int(vals.nbytes)}


def floors(a: np.ndarray, bg) -> dict:
    m = value_mask(a, bg)
    _, vals = gather(a, bg)
    return {"mask": mask_floors(m), "values": value_floors(vals), "raw_bytes": int(a.nbytes)}
