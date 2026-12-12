"""Pyramids by precision: a low-precision "overview" first, refinements after it, full precision when all are read.

Every method turns a 2-D float chunk into an ordered list of layers.  Reading the first k layers gives the data at
precision level k; reading all of them gives the original bits (methods marked lossless).

  ieee-bytes        the 4 bytes of each float32, most significant first, each plane zstd-coded     (= co-planes)
  ieee-16/8/8       bit pattern split into 16 + 8 + 8 bits; each part coded as integers (best of pcodec / zstd)
  ieee-8/4/4/4/4/8  the same with finer steps
  resid-quant       layer 1 = round(x / 2e1) coded with pcodec; layer k = round((x - recon) / 2ek): value-domain
                    refinement with a guaranteed maximum error ek = range x 10^-(k+1); last layer = exact bits
  resid-sz3         layer k = SZ3(x - recon, ek): any error-bounded codec applied to the remaining error
                    (the multi-component scheme of Magri & Lindstrom); last layer = exact bits

References (single shot, not progressive): SZ3 and quantise+pcodec at each ek; pcodec and shuffle+zstd lossless.

`pcr precision` writes results/precision.json.
"""

from __future__ import annotations

import json
import time
from pathlib import Path

import numpy as np
import zstandard

from . import data
from .probes import others, pcofmt
from .util import from_ordered, to_ordered

RES = Path(__file__).resolve().parents[2] / "results"
EBS = [1e-2, 1e-3, 1e-4, 1e-5, 1e-6]
DATASETS = ["sim_temp_f32", "sim_precip_f32", "wc_noise_f32", "wc_fronts_f32", "real_era5_t2m_f32", "real_era5_tp_f32", "real_dem_f32"]


def zs(b):
    return zstandard.ZstdCompressor(level=9).compress(b)


def code_uint(u, bits):
    """Best of pcodec and shuffle+zstd for an unsigned-integer layer of `bits` bits."""
    dt = np.uint16 if bits <= 16 else np.uint32
    x = u.astype(dt)
    a = pcofmt.encode(x)
    y = u.astype(np.uint8 if bits <= 8 else dt)
    b = zs(y.view(np.uint8).reshape(-1, y.itemsize).T.tobytes())
    return min(len(a), len(b)), ("pcodec" if len(a) <= len(b) else "zstd")


def errs(rec, a, rng):
    d = rec.astype(np.float64) - a.astype(np.float64)
    return dict(maxerr=float(np.abs(d).max() / rng), rmse=float(np.sqrt((d * d).mean()) / rng), bias=float(d.mean() / rng))


def ieee_layers(a, split, rng, plane_zstd=False):
    """Split the order-preserving bit pattern into groups of bits, most significant first."""
    u = to_ordered(a).astype(np.uint32)
    steps, cum, used = [], 0, 0
    for nb in split:
        shift = 32 - used - nb
        part = (u >> np.uint32(shift)) & np.uint32((1 << nb) - 1)
        if plane_zstd:
            n, how = len(zs(part.astype(np.uint8).tobytes())), "zstd"
        else:
            n, how = code_uint(part, nb)
        cum += n
        used += nb
        keep = (u >> np.uint32(32 - used)) << np.uint32(32 - used)
        if used < 32:
            keep = keep | np.uint32(1 << (31 - used))  # fill the unread bits at their mid-point
        rec = from_ordered(keep, a.dtype)
        steps.append(dict(label=f"top {used} bits", layer_bytes=n, bytes=cum, coder=how, **errs(rec, a, rng)))
    return dict(lossless=True, steps=steps)


def lossless_tail(a, rec32):
    """Exact bits given the best lossy reconstruction: difference of the ordered bit patterns."""
    d = to_ordered(a).astype(np.int64) - to_ordered(rec32).astype(np.int64)
    return len(pcofmt.encode(d.astype(np.int32)))


def resid_layers(a, rng, lo, coder):
    x = a.astype(np.float64)
    rec = np.zeros_like(x)
    steps, cum = [], 0
    t_dec = 0.0
    for i, e in enumerate(EBS):
        eb = e * rng
        if coder == "quant":
            base = lo if i == 0 else 0.0
            q = np.rint((x - rec - base) / (2 * eb)).astype(np.int64)
            blob = pcofmt.encode(q.astype(np.int32))
            t = time.process_time()
            layer = pcofmt.decode(blob, np.int32, a.shape).astype(np.float64) * (2 * eb) + base
            t_dec += time.process_time() - t
        else:
            r = (x - rec).astype(np.float32)
            blob = others.sz3_encode(r, eb * 0.98)  # the float32 cast of the residual costs a little of the budget
            t = time.process_time()
            layer = others.sz3_decode(blob, np.float32, a.shape).astype(np.float64)
            t_dec += time.process_time() - t
        rec = rec + layer
        cum += len(blob)
        steps.append(dict(label=f"max error {e:g} x range", target=e, layer_bytes=len(blob), bytes=cum, dec_s=t_dec, **errs(rec.astype(np.float32), a, rng)))
    tail = lossless_tail(a, rec.astype(np.float32))
    steps.append(dict(label="exact bits", layer_bytes=tail, bytes=cum + tail, maxerr=0.0, rmse=0.0, bias=0.0))
    return dict(lossless=True, steps=steps)


def references(a, rng, lo):
    x = a.astype(np.float64)
    out = []
    for e in EBS:
        eb = e * rng
        b = others.sz3_encode(a, eb)
        d = others.sz3_decode(b, a.dtype, a.shape)
        out.append(dict(codec="SZ3", target=e, bytes=len(b), **errs(d, a, rng)))
        q = np.rint((x - lo) / (2 * eb)).astype(np.int64)
        n = len(pcofmt.encode(q.astype(np.int32)))
        out.append(dict(codec="quantise + pcodec", target=e, bytes=n, **errs((q * (2 * eb) + lo).astype(np.float32), a, rng)))
    out.append(dict(codec="pcodec (lossless)", target=0, bytes=len(pcofmt.encode(a)), maxerr=0.0, rmse=0.0, bias=0.0))
    u = np.ascontiguousarray(a)
    out.append(dict(codec="shuffle + zstd (lossless)", target=0, bytes=len(zs(u.view(np.uint8).reshape(-1, 4).T.tobytes())), maxerr=0.0, rmse=0.0, bias=0.0))
    return out


def run(name):
    a = data.load(name, "large")
    assert a.dtype == np.float32 and not np.isnan(a).any()
    lo, hi = float(a.min()), float(a.max())
    rng = hi - lo
    methods = {
        "ieee-bytes": ieee_layers(a, [8, 8, 8, 8], rng, plane_zstd=True),
        "ieee-16/8/8": ieee_layers(a, [16, 8, 8], rng),
        "ieee-8/4/4/4/4/8": ieee_layers(a, [8, 4, 4, 4, 4, 8], rng),
        "resid-quant": resid_layers(a, rng, lo, "quant"),
        "resid-sz3": resid_layers(a, rng, lo, "sz3"),
    }
    return dict(dataset=name, shape=list(a.shape), raw_bytes=a.nbytes, range=rng, methods=methods, references=references(a, rng, lo))


def main():
    out = []
    for name in DATASETS:
        print(name, flush=True)
        out.append(run(name))
        (RES / "precision.json").write_text(json.dumps(out, separators=(",", ":"), default=float))
