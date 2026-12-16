"""Phase 5: lossy compression with an absolute error bound, and what it does to the zeros.

Dense:
- `sz3`: SZ3 (interpolation/Lorenzo, auto) at eb = tol × range. Reconstructed zeros are only within eb of zero.
- `sz3-half+zero`: SZ3 at eb/2, then every |value| ≤ eb/2 set to exactly 0. Max error stays ≤ eb; true zeros come back
  exactly zero, but small wet values (≤ eb) can become dry.
- `scaleoffset+pcodec`: q = round((v − min) / 2eb) as integers, then pcodec. With min = 0 (precipitation) zeros stay
  exactly zero; wet values below eb become zero (dry).
Sparse:
- `ctx+midrise`: exact mask (N1) + values quantised with a mid-rise quantiser q = floor(v / 2eb), reconstructed as
  (q + ½)·2eb. Max error ≤ eb, every wet cell stays wet (> 0) and every dry cell stays exactly 0. The integers q are
  coded with N2 (rank coding + prediction, or pcodec).

The SZ3 adapter is vendored from compression-exploration/src/cx/codecs.py (NaN handling dropped: these fields have none).
"""

from __future__ import annotations

import json
import time
from pathlib import Path

import numpy as np

from . import coders as K
from .common import value_mask
from .data import load
from .novel import ctx_mask_decode, ctx_mask_encode, pred_values_decode, pred_values_encode

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "results" / "raw" / "lossy.jsonl"
DATASETS = ["mrms_rate", "era5_tp", "era5_tp_wet01", "sim_precip3d", "sweep_clustered_full_0.9", "sweep_clustered_full_0.99"]
TOLS = [1e-3, 1e-4]


def _sz3_enc(a, eb):
    import pysz

    c = pysz.szConfig()
    c.errorBoundMode = pysz.szErrorBoundMode.ABS
    c.absErrorBound = float(eb)
    c.cmprAlgo = pysz.szAlgorithm.INTERP_LORENZO
    comp, _ = pysz.sz.compress(np.ascontiguousarray(a), c)
    return comp.tobytes()


def _sz3_dec(b, dtype, shape):
    import pysz

    d, _ = pysz.sz.decompress(np.frombuffer(b, np.uint8), np.dtype(dtype), shape)
    return np.asarray(d).reshape(shape)


def m_sz3(a, eb):
    b = _sz3_enc(a, eb)
    return b, lambda: _sz3_dec(b, a.dtype, a.shape)


def m_sz3_zero(a, eb):
    b = _sz3_enc(a, eb / 2)

    def dec():
        d = _sz3_dec(b, a.dtype, a.shape).copy()
        d[np.abs(d) <= eb / 2] = 0
        return d

    return b, dec


def _guard(a, eb):
    """Shrink eb by the float rounding of the reconstruction, so that the bound holds after casting back to a.dtype."""
    return eb - 2 * float(np.spacing(np.abs(a).max().astype(a.dtype)))


def m_scaleoffset(a, eb):
    import pcodec

    lo = float(a.min())
    step = 2 * _guard(a, eb)
    q = np.round((a.astype(np.float64) - lo) / step).astype(np.int64)
    q = q.astype(np.uint32) if q.max() < 2**32 else q
    b = np.array([lo, step]).tobytes() + pcodec.standalone.simple_compress(np.ascontiguousarray(q.ravel()), pcodec.ChunkConfig(compression_level=8))

    def dec():
        lo_, st = np.frombuffer(b[:16], np.float64)
        qq = np.asarray(pcodec.standalone.simple_decompress(b[16:])).astype(np.float64)
        return (lo_ + qq * st).astype(a.dtype).reshape(a.shape)

    return b, dec


def m_ctx_midrise(a, eb):
    m = value_mask(a, 0.0)
    step = 2 * _guard(a, eb)
    q = np.zeros(a.shape, np.int64)
    q[m] = np.floor(a[m].astype(np.float64) / step).astype(np.int64)
    mb = ctx_mask_encode(m)
    vb, mode = pred_values_encode(q, m)
    b = K.frame(np.array([step]).tobytes(), mb, vb)

    def dec():
        sb, mb_, vb_ = K.unframe(b)
        st = float(np.frombuffer(sb, np.float64)[0])
        mm = ctx_mask_decode(mb_, a.shape)
        qq = pred_values_decode(vb_, mm, np.int64)
        out = np.zeros(a.shape, a.dtype)
        out[mm] = ((qq.astype(np.float64) + 0.5) * st).astype(a.dtype)
        return out

    return b, dec, {"positions": len(mb), "values": len(vb), "mode": mode}


METHODS = {"sz3": m_sz3, "sz3-half+zero": m_sz3_zero, "scaleoffset+pcodec": m_scaleoffset, "ctx+midrise": m_ctx_midrise}
NAMES = {"sz3": "SZ3 (dense)", "sz3-half+zero": "SZ3 at eb/2, then |x| ≤ eb/2 set to 0 (dense)",
         "scaleoffset+pcodec": "scale–offset integers + pcodec (dense)", "ctx+midrise": "exact mask (N1) + mid-rise quantised values (N2) (sparse)"}


def metrics(a, d, eb):
    a64, d64 = a.astype(np.float64), d.astype(np.float64)
    wet, rwet = a != 0, d != 0
    err = np.abs(d64 - a64)
    return dict(maxerr=float(err.max()), maxerr_over_eb=float(err.max() / eb), rmse=float(np.sqrt(np.mean(err**2))),
                false_wet=int(np.count_nonzero(~wet & rwet)), false_dry=int(np.count_nonzero(wet & ~rwet)),
                wet_cells=int(wet.sum()), wet_cells_rec=int(rwet.sum()),
                sum_rel_err=float((d64.sum() - a64.sum()) / a64.sum()) if a64.sum() else None,
                neg_cells=int(np.count_nonzero(d64 < 0)))


def main(datasets=None):
    from .bench import pin

    done = set()
    if OUT.exists():
        done = {json.loads(l)["id"] for l in OUT.read_text().splitlines() if l.strip()}
    f = OUT.open("a")
    for n in datasets or DATASETS:
        a, meta = load(n)
        rng = float(a.max() - a.min())
        for tol in TOLS:
            eb = tol * rng
            for key, fn in METHODS.items():
                rid = f"{n}|{tol:g}|{key}"
                if rid in done:
                    continue
                t0 = time.perf_counter()
                r = fn(a, eb)
                te = time.perf_counter() - t0
                b, dec = r[0], r[1]
                parts = r[2] if len(r) > 2 else {}
                t0 = time.perf_counter()
                d = dec()
                td = time.perf_counter() - t0
                rec = dict(id=rid, dataset=n, tol=tol, eb=eb, key=key, bytes=len(b), ratio=a.nbytes / len(b), enc_s=te, dec_s=td, parts=parts,
                           **metrics(a, d, eb))
                f.write(json.dumps(rec) + "\n")
                f.flush()
                print(f"{n:26s} {tol:g} {key:20s} {rec['ratio']:8.1f}x  maxerr/eb {rec['maxerr_over_eb']:.3f}  false wet {rec['false_wet']:9d} "
                      f"false dry {rec['false_dry']:7d}  neg {rec['neg_cells']:8d}", flush=True)
