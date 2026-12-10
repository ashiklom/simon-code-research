"""DigitRound (Delaunay, Courtois & Gouillon 2019) following NCO's nco_ppc.c implementation (DGR branch).

For each value: estimate its number of decimal digits from the binary exponent and log10 of the mantissa,
derive the power-of-two quantum for `nsd` significant digits, zero the mantissa bits below it, and set the
highest dropped bit ("half-shave") so the value sits in the middle of the quantization interval.
"""

import math

import numba
import numpy as np

DGT_PER_BIT = math.log10(2.0)
BIT_PER_DGT = math.log2(10.0)


@numba.njit(cache=True)
def _dgr32(u, f, nsd):
    mnt_nbr = 23
    for i in range(f.size):
        val = f[i]
        if val == 0.0 or not np.isfinite(val):
            continue
        mnt, xpn = math.frexp(val)
        mnt_fabs = abs(mnt)
        mnt_log10 = math.log10(mnt_fabs)
        dgt_nbr = int(math.floor(xpn * DGT_PER_BIT + mnt_log10)) + 1
        qnt_pwr = int(math.floor(BIT_PER_DGT * (dgt_nbr - nsd)))
        prc = abs(int(math.floor(xpn - BIT_PER_DGT * mnt_log10)) - qnt_pwr) - 1
        zro = mnt_nbr - prc
        if zro <= 0:
            continue
        if zro > mnt_nbr:
            zro = mnt_nbr
        msk_zro = np.uint32(0xFFFFFFFF) << np.uint32(zro)
        msk_hshv = np.uint32(1) << np.uint32(zro - 1)
        u[i] = (u[i] & msk_zro) | msk_hshv


@numba.njit(cache=True)
def _dgr64(u, f, nsd):
    mnt_nbr = 52
    for i in range(f.size):
        val = f[i]
        if val == 0.0 or not np.isfinite(val):
            continue
        mnt, xpn = math.frexp(val)
        mnt_fabs = abs(mnt)
        mnt_log10 = math.log10(mnt_fabs)
        dgt_nbr = int(math.floor(xpn * DGT_PER_BIT + mnt_log10)) + 1
        qnt_pwr = int(math.floor(BIT_PER_DGT * (dgt_nbr - nsd)))
        prc = abs(int(math.floor(xpn - BIT_PER_DGT * mnt_log10)) - qnt_pwr) - 1
        zro = mnt_nbr - prc
        if zro <= 0:
            continue
        if zro > mnt_nbr:
            zro = mnt_nbr
        msk_zro = np.uint64(0xFFFFFFFFFFFFFFFF) << np.uint64(zro)
        msk_hshv = np.uint64(1) << np.uint64(zro - 1)
        u[i] = (u[i] & msk_zro) | msk_hshv


def dgr(a: np.ndarray, nsd: int) -> np.ndarray:
    out = np.array(a, copy=True, order="C")
    flat = out.reshape(-1)
    if out.dtype == np.float32:
        _dgr32(flat.view(np.uint32), flat, int(nsd))
    elif out.dtype == np.float64:
        _dgr64(flat.view(np.uint64), flat, int(nsd))
    else:
        raise TypeError(out.dtype)
    return out
