"""Pyramids by rank: store a (time, y, x) stack as time mean + leading EOFs / principal components + a residual.

  eof        mean map, then modes in order of explained variance: for mode k the score series (T float32) and the
             spatial pattern (an error-bounded SZ3 map), then an SZ3 residual that restores a max error of `eb`.
             Reading the mean and the first z modes gives the rank-z approximation.
  dct-time   the same with a fixed basis (DCT along time, coefficient fields in order of energy): no basis to store.

References: SZ3 on the 3-D stack (best single shot), SZ3 on each time step (what time-chunked storage does), and SZ3
at coarser error bounds (precision as the "overview" axis, for the same bytes).

`pcr eof` writes results/eof.json.
"""

from __future__ import annotations

import json
import time
from pathlib import Path

import numpy as np
from scipy.fft import dct, idct

from . import data
from .probes import others

RES = Path(__file__).resolve().parents[2] / "results"
REL_EB = 1e-3
ZS = [1, 2, 4, 8, 16, 32, 64]


def sz(a, eb):
    return others.sz3_encode(np.ascontiguousarray(a, np.float32), eb)


def unsz(b, shape):
    return others.sz3_decode(b, np.float32, shape).astype(np.float64)


def err(rec, X, rng):
    d = rec - X
    return dict(rmse=float(np.sqrt((d * d).mean()) / rng), maxerr=float(np.abs(d).max() / rng),
                series_rmse=float(np.sqrt((d.mean((1, 2)) ** 2).mean()) / rng))  # error of the area-mean time series


def modes_eof(A):
    """Leading modes of the anomaly stack via the T x T Gram matrix.  -> scores (T, Z) = U S, maps (Z, H, W), s^2."""
    T = A.shape[0]
    M = A.reshape(T, -1)
    w, U = np.linalg.eigh(M @ M.T)
    order = np.argsort(w)[::-1][: max(ZS)]
    w, U = np.maximum(w[order], 0), U[:, order]
    s = np.sqrt(w)
    V = (U.T @ M) / np.maximum(s, 1e-30)[:, None]
    return U * s, V.reshape(-1, *A.shape[1:]), w


def modes_dct(A):
    """DCT-II along time (orthonormal), coefficient fields ordered by their energy (the order is a short index list in
    the header; lowest-frequency-first would put a diurnal cycle sampled 6-hourly at the very end).
    'Scores' are the basis functions, 'maps' the coefficient fields."""
    T = A.shape[0]
    C = dct(A, axis=0, norm="ortho")
    e = (C.reshape(T, -1) ** 2).sum(1)
    order = np.argsort(e)[::-1][: max(ZS)]
    B = idct(np.eye(T), axis=0, norm="ortho")[:, order]  # (T, Z): column k = basis function of the k-th kept frequency
    return B, C[order], e[order]


def run(name):
    X = data.load_stack(name).astype(np.float64)
    T, H, W = X.shape
    rng = float(X.max() - X.min())
    eb = REL_EB * rng
    raw = X.size * 4
    out = dict(dataset=name, shape=[T, H, W], raw_bytes=raw, range=rng, eb=eb, methods={}, references=[])

    # ---- references
    t = time.process_time()
    b = sz(X, eb)
    te = time.process_time() - t
    t = time.process_time()
    d = unsz(b, X.shape)
    out["references"].append(dict(label="SZ3, 3-D stack", target=REL_EB, bytes=len(b), enc_s=te, dec_s=time.process_time() - t, **err(d, X, rng)))
    per = [len(sz(X[i], eb)) for i in range(T)]
    out["references"].append(dict(label="SZ3, one 2-D chunk per time step", target=REL_EB, bytes=int(sum(per)), one_step_bytes=float(np.mean(per))))
    for e in (3e-1, 1e-1, 3e-2, 1e-2, 3e-3):
        b = sz(X, e * rng)
        out["references"].append(dict(label="SZ3, 3-D stack, coarser error bound", target=e, bytes=len(b), **err(unsz(b, X.shape), X, rng)))

    mean = X.mean(0)
    mb = sz(mean, eb / 4)
    mean_q = unsz(mb, (H, W))
    A = X - mean
    total_var = float((A * A).sum())
    out["mean_bytes"] = len(mb)
    out["mean_only"] = err(np.broadcast_to(mean_q, X.shape), X, rng)

    for method, fn in (("eof", modes_eof), ("dct-time", modes_dct)):
        t = time.process_time()
        scores, maps, energy = fn(A)
        t_modes = time.process_time() - t
        Z = scores.shape[1]
        blobs, maps_q = [], np.empty_like(maps)
        for k in range(Z):
            amp = float(np.abs(scores[:, k]).max()) or 1.0
            delta = eb / (4 * amp * np.sqrt(8))  # so that the map errors of the first modes stay well inside eb
            bk = sz(maps[k], delta)
            maps_q[k] = unsz(bk, (H, W))
            blobs.append(len(bk) + (4 * T if method == "eof" else 0))  # + the float32 score series
        cum = np.cumsum(blobs)
        steps = []
        rec = np.broadcast_to(mean_q, X.shape).copy()
        done = 0
        for z in ZS:
            if z > Z:
                break
            t = time.process_time()
            rec += np.einsum("tk,khw->thw", scores[:, done:z].astype(np.float32).astype(np.float64), maps_q[done:z])
            t_rec = time.process_time() - t
            done = z
            st = dict(z=z, bytes=int(len(mb) + cum[z - 1]), var_explained=float(energy[:z].sum() / total_var) if total_var else 1.0, rec_s=t_rec, **err(rec, X, rng))
            # residual that restores the error bound, and the total size of "modes + residual"
            rb = sz(X - rec, eb * 0.98)
            st.update(residual_bytes=len(rb), total_bytes=int(st["bytes"] + len(rb)))
            if z in (8, 64):
                full = rec + unsz(rb, X.shape)
                st["total_maxerr"] = float(np.abs(full - X).max() / rng)
            steps.append(st)
        out["methods"][method] = dict(modes_s=t_modes, steps=steps, mode_bytes=[int(x) for x in blobs],
                                      energy_frac=[float(x / total_var) if total_var else 0.0 for x in energy])
    # residual with no modes at all (mean removed only)
    out["anomaly_bytes"] = len(mb) + len(sz(A - (mean_q - mean), eb * 0.98))
    return out


def main():
    out = []
    for name in data.STACKS:
        print(name, flush=True)
        out.append(run(name))
        (RES / "eof.json").write_text(json.dumps(out, separators=(",", ":"), default=float))
