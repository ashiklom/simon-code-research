"""Simulated datasets (seeded). Each generator returns (array, metadata). Sizes target ~32 MB."""

from __future__ import annotations

import numpy as np


def grf(shape, beta=3.0, seed=0, dtype=np.float32):
    """Gaussian random field with isotropic power spectrum ~ k^-beta, unit variance."""
    rng = np.random.default_rng(seed)
    k = np.meshgrid(*[np.fft.fftfreq(n) if i < len(shape) - 1 else np.fft.rfftfreq(n) for i, n in enumerate(shape)], indexing="ij")
    kk = np.sqrt(sum(x**2 for x in k))
    kk[(0,) * len(shape)] = np.inf
    amp = kk ** (-beta / 2)
    noise = rng.standard_normal(amp.shape) + 1j * rng.standard_normal(amp.shape)
    f = np.fft.irfftn(noise * amp, s=shape)
    f /= f.std()
    return f.astype(dtype)


def temp2d():
    ny, nx = 2048, 4096
    lat = np.linspace(-90, 90, ny)[:, None]
    f = 288 - 40 * np.sin(np.deg2rad(lat)) ** 2 + 6 * grf((ny, nx), 3.2, seed=1, dtype=np.float64) + 0.02 * np.random.default_rng(2).standard_normal((ny, nx))
    return f.astype(np.float32), dict(
        title="2-D surface temperature (float32)", kind="realistic", units="K", dims=["lat", "lon"],
        description="Smooth Gaussian random field (power spectrum k⁻³·²) on a 2048×4096 global grid plus a pole-to-equator gradient "
        "and 0.02 K white measurement noise. Stands in for a 2 m temperature or SST analysis.")


def atm3d():
    nz, ny, nx = 32, 512, 512
    z = np.linspace(0, 1, nz)[:, None, None]
    base = 290 - 70 * z
    g = grf((nz, ny, nx), 3.0, seed=3, dtype=np.float64)
    g2 = grf((ny, nx), 3.0, seed=4, dtype=np.float64)[None]
    f = base + 3 * (0.6 * g + 0.8 * g2) * (1 - 0.5 * z) + 0.005 * np.random.default_rng(5).standard_normal((nz, ny, nx))
    return f.astype(np.float32), dict(
        title="3-D atmospheric temperature (level × lat × lon, float32)", kind="realistic", units="K", dims=["level", "lat", "lon"],
        description="32 vertical levels with a lapse-rate profile, horizontally and vertically correlated anomalies, and small noise.")


def wind4d():
    nt, nz, ny, nx = 8, 16, 256, 256
    rng = np.random.default_rng(6)
    base = grf((nz, ny, nx), 3.3, seed=7, dtype=np.float64)
    vel = grf((nz, ny, nx), 3.3, seed=8, dtype=np.float64)
    out = np.empty((nt, nz, ny, nx), np.float32)
    for t in range(nt):
        # advected pattern: shift in x with time plus slowly evolving anomaly
        out[t] = 10 + 8 * np.roll(base, 3 * t, axis=2) + 1.5 * t / nt * vel + 0.05 * rng.standard_normal((nz, ny, nx))
    return out, dict(
        title="4-D wind speed (time × level × lat × lon, float32)", kind="realistic", units="m s⁻¹", dims=["time", "level", "lat", "lon"],
        description="Eight time steps of an advected 3-D field: correlated in time, height and space.")


def precip3d():
    nt, ny, nx = 64, 256, 512
    rng = np.random.default_rng(9)
    g = grf((nt, ny, nx), 3.0, seed=10, dtype=np.float64)
    mask = g > 0.8  # ~20% raining
    amount = np.exp(0.9 * grf((nt, ny, nx), 2.5, seed=11, dtype=np.float64) - 0.5) * (g - 0.8)
    f = np.where(mask, amount, 0.0) * 1e-3  # m per hour
    return f.astype(np.float32), dict(
        title="3-D hourly precipitation (time × lat × lon, float32)", kind="realistic", units="m", dims=["time", "lat", "lon"],
        description="Zero-inflated field: ~80% exact zeros, log-normal rain rates inside correlated rain areas (in metres, so values are small).")


def sensor1d():
    n = 16_000_000
    rng = np.random.default_rng(12)
    t = np.arange(n)
    diurnal = 400 * np.sin(2 * np.pi * t / 86400)
    drift = np.cumsum(rng.standard_normal(n)) * 0.05
    x = np.rint(1500 + diurnal + drift + 6 * rng.standard_normal(n))
    gaps = rng.random(n // 3600) < 0.02
    x = x.astype(np.int16)
    for i in np.flatnonzero(gaps):
        x[i * 3600 : (i + 1) * 3600] = -9999
    return x, dict(
        title="1-D sensor time series (int16 counts)", kind="realistic", units="counts", dims=["time"],
        description="16 M samples at 1 Hz: diurnal cycle, random-walk drift, white noise, and 2% of hours missing (fill −9999).")


def photon2d():
    ny = nx = 4096
    lam = 40 * np.exp(1.2 * grf((ny, nx), 3.0, seed=13, dtype=np.float64))
    x = np.random.default_rng(14).poisson(lam).clip(0, 65535).astype(np.uint16)
    return x, dict(
        title="2-D photon counts (uint16)", kind="realistic", units="counts", dims=["y", "x"],
        description="Poisson counts from a smooth log-normal intensity (mean ≈ 40): irreducible shot noise of ~log₂(√λ)+2 bits per pixel.")


def reflectance2d():
    ny = nx = 4096
    rng = np.random.default_rng(15)
    surf = 0.12 + 0.05 * grf((ny, nx), 2.2, seed=16, dtype=np.float64) + 0.03 * grf((ny, nx), 1.2, seed=17, dtype=np.float64)
    cloud = grf((ny, nx), 3.5, seed=18, dtype=np.float64)
    refl = np.where(cloud > 1.0, 0.55 + 0.15 * np.tanh(cloud - 1.0), surf)
    dn = np.rint(np.clip(refl, 0, 1) * 10000 + 3 * rng.standard_normal((ny, nx)))
    dn = dn.clip(1, 10000).astype(np.uint16)
    dn[:, :600] = 0  # nodata outside the swath
    dn[np.abs(np.arange(ny)[:, None] - 0.25 * np.arange(nx)[None, :] - 900) < 120] = 0  # diagonal nodata stripe
    return dn, dict(
        title="2-D surface reflectance (uint16, scale 1e-4)", kind="realistic", units="reflectance × 10⁴", dims=["y", "x"],
        description="Sentinel-2/Landsat-like digital numbers: textured land surface, bright clouds with sharp edges, sensor noise and nodata (0) regions.")


def landcover2d():
    ny, nx = 4096, 8192
    g1 = grf((ny, nx), 3.6, seed=19, dtype=np.float32)
    g2 = grf((ny, nx), 3.6, seed=20, dtype=np.float32)
    cls = (np.floor((np.arctan2(g2, g1) + np.pi) / (2 * np.pi) * 10) + (g1 > 1.5) * 10).astype(np.uint8)
    return cls, dict(
        title="2-D categorical land cover (uint8)", kind="realistic", units="class", dims=["y", "x"],
        description="12–20 classes in large contiguous patches: long runs and exact repeats, few distinct values.")


def coords2d():
    ny = nx = 2048
    i, j = np.meshgrid(np.arange(ny), np.arange(nx), indexing="ij")
    lat = 35 + 0.01 * i + 0.002 * j + 1e-6 * (j - nx / 2) ** 2  # curved swath
    return lat.astype(np.float64), dict(
        title="2-D swath latitude (float64)", kind="realistic", units="degrees", dims=["along", "across"],
        description="Smooth, full-precision geolocation of a curved swath. Every value has all 52 mantissa bits significant, but it is a low-order polynomial.")


def timestamps1d():
    n = 4_000_000
    rng = np.random.default_rng(21)
    dt = np.full(n, 1000, np.int64)  # ms
    jumps = rng.random(n) < 1e-3
    dt[jumps] = rng.integers(2_000, 3_600_000, size=jumps.sum())
    jitter = rng.integers(-2, 3, size=n)
    t = 1_700_000_000_000 + np.cumsum(dt) + jitter
    return t.astype(np.int64), dict(
        title="1-D timestamps (int64 ms)", kind="realistic", units="ms since epoch", dims=["record"],
        description="Logger timestamps at 1 Hz with ±2 ms jitter and occasional gaps; huge values but tiny second differences.")


def decimal1d():
    n = 4_000_000
    rng = np.random.default_rng(22)
    x = 15 + 8 * np.sin(np.arange(n) * 2 * np.pi / 1440) + np.cumsum(rng.standard_normal(n)) * 0.02
    return np.round(x, 1).astype(np.float64), dict(
        title="1-D station readings with one decimal (float64)", kind="realistic", units="°C", dims=["time"],
        description="Values like 21.3, 21.4 parsed from text into float64: decimal origin (ALP's target), repeated values, smooth.")


# ------------------------------------------------------------------------------------------- worst cases


def wc_noise():
    x = np.random.default_rng(30).random(4_000_000)
    return x.astype(np.float64), dict(
        title="Worst case: i.i.d. uniform float64 noise", kind="worst", units="", dims=["i"],
        description="Independent uniform random doubles.",
        worst_for="every lossless codec",
        why="All 52 mantissa bits are random and neighbours are independent: there are no repeats for LZ, no skew for entropy coders, "
        "no correlation for predictors. Only the exponent/sign bits (≈ 1–2 bits of 64) are predictable, so the best possible lossless ratio is ≈ 1.03.")


def wc_checker():
    ny, nx = 2048, 4096
    smooth = 10 * grf((ny, nx), 3.0, seed=31, dtype=np.float64)
    i, j = np.indices((ny, nx))
    checker = 2.0 * ((-1.0) ** (i + j))
    spikes = np.zeros((ny, nx))
    rng = np.random.default_rng(32)
    idx = rng.random((ny, nx)) < 0.002
    spikes[idx] = 50 * rng.standard_normal(idx.sum())
    return (smooth + checker + spikes).astype(np.float32), dict(
        title="Worst case: Nyquist checkerboard + spikes on a smooth field (float32)", kind="worst", units="", dims=["y", "x"],
        description="A smooth field plus a ±2 checkerboard (the highest representable frequency) and 0.2% large spikes.",
        worst_for="SZ3 (Lorenzo/interpolation), ZFP, JPEG/wavelets",
        why="Predictors assume smoothness: for a checkerboard the 2-D Lorenzo prediction a+b−c has an error of 4× the amplitude and linear interpolation an "
        "error of 2×, so prediction residuals are larger than the signal. Block transforms (ZFP, DCT) put the energy into the highest-frequency "
        "coefficient, which carries the most bit planes, and the spikes spread across whole blocks.")


def wc_period():
    period = 1 << 16
    base = np.random.default_rng(33).integers(0, 2**63, period, dtype=np.uint64)
    x = np.tile(base, (4_000_000 // period) + 1)[:4_000_000]
    return x, dict(
        title="Worst case: long-period exact repeats of random uint64", kind="worst", units="", dims=["i"],
        description="A block of 65 536 random 64-bit integers (512 KiB) repeated end to end.",
        worst_for="pcodec, entropy coders, predictors (but ideal for LZ)",
        why="Each value is uniform over 2⁶⁴, so any distribution- or prediction-based coder (pcodec, Rice, fpzip, SZ3-lossless) sees incompressible "
        "data: the repetition period is longer than pcodec's lookback window (we measured no gain at periods ≥ 2¹⁶). LZ coders whose window "
        "covers 512 KiB (zstd, LZMA, Brotli) replace each repeat by a single match; DEFLATE's 32 KiB and LZ4's 64 KiB windows are too short.")


def wc_perm():
    x = np.random.default_rng(34).permutation(8_000_000).astype(np.int32)
    return x, dict(
        title="Worst case: random permutation of 0…8M−1 (int32)", kind="worst", units="", dims=["i"],
        description="Each integer 0…7 999 999 appears exactly once in random order.",
        worst_for="LZ coders and byte-oriented entropy coders",
        why="No value repeats, so LZ finds no matches longer than chance, and the low bytes are uniform. The only redundancy is that values occupy "
        "23 of 32 bits; numeric coders that see the value range (pcodec, AEC, bit packing) capture that 1.39×, byte coders mostly don't.")


def wc_dynrange():
    ny, nx = 2048, 4096
    logx = 30 * np.tanh(grf((ny, nx), 3.0, seed=35, dtype=np.float64) / 1.5)
    x = np.sign(grf((ny, nx), 4.0, seed=36, dtype=np.float64)) * 10.0**logx
    return x.astype(np.float32), dict(
        title="Worst case: huge dynamic range (±1e−30 … ±1e30, float32)", kind="worst", units="", dims=["y", "x"],
        description="A field that is smooth in log-space and spans 60 orders of magnitude, with sign changes.",
        worst_for="absolute-error compressors (SZ3, ZFP accuracy, LERC, scale–offset, JPEG family)",
        why="An absolute bound relative to the range (≈1e30) wipes out everything below ~1e27, i.e. almost all values become 0. A bound small enough "
        "to preserve the small values leaves nothing to compress for the large ones. ZFP's block-floating-point shares one exponent per 4×4 block, "
        "so small values next to large ones lose all precision. Relative methods (BitRound/GBR) handle it gracefully.")


def wc_fronts():
    ny, nx = 2048, 4096
    regions = (grf((ny, nx), 4.5, seed=37, dtype=np.float32) > 0).astype(np.float64) + (grf((ny, nx), 4.5, seed=38, dtype=np.float32) > 0.5)
    x = 100 * regions + 0.5 * grf((ny, nx), 3.5, seed=39, dtype=np.float64)
    return x.astype(np.float32), dict(
        title="Worst case: sharp fronts between plateaus (float32)", kind="worst", units="", dims=["y", "x"],
        description="Three plateaus separated by sharp, curvy fronts (jumps of 100) with mild smooth variation inside.",
        worst_for="transform coders (JPEG, JPEG 2000, ZFP, SPERR) and smoothness-based interpolation",
        why="A step contains every frequency: DCT/wavelet/ZFP blocks crossing a front need many significant coefficients, and truncating them causes "
        "ringing (Gibbs) near the edge. Interpolation predictors overshoot at jumps. Predictive coders with point-wise bounds still meet the bound, "
        "but spend extra bits along fronts.")


def wc_nan():
    ny, nx = 2048, 4096
    x = 280 + 5 * grf((ny, nx), 3.0, seed=40, dtype=np.float64)
    mask = np.random.default_rng(41).random((ny, nx)) < 0.5
    x[mask] = np.nan
    return x.astype(np.float32), dict(
        title="Worst case: 50% scattered NaN (float32)", kind="worst", units="K", dims=["y", "x"],
        description="A smooth field with half of the pixels set to NaN at random (cloud-masked retrievals, swath gaps).",
        worst_for="codecs without NaN/mask support (SZ3, ZFP, SPERR, TTHRESH, JPEG family, scale–offset without a fill value)",
        why="NaN breaks arithmetic predictors and transforms (NaN propagates through a block or a prediction chain) and absolute error checks. "
        "Scattered NaN also breaks spatial smoothness for every value next to a gap. Codecs either error out, lose the NaNs, or need an explicit "
        "mask (LERC) or fill value.")


def wc_dict():
    vals = np.random.default_rng(42).standard_normal(64).astype(np.float32) * 100
    x = vals[np.random.default_rng(43).integers(0, 64, 8_000_000)]
    return x, dict(
        title="Worst case: 64 distinct random float32 values in random order", kind="worst", units="", dims=["i"],
        description="Every element is one of 64 arbitrary floats (a 'categorical' float field), drawn independently.",
        worst_for="predictors, transforms and float rounding",
        why="Exactly 6 bits of entropy per value, but no numeric structure: neighbours are independent and the 64 values are scattered over a wide range, "
        "so prediction residuals are as large as the values. Only dictionary/entropy approaches (pcodec Dict mode, LZ+Huffman on whole 4-byte symbols) "
        "reach 32/6 ≈ 5.3×. Byte shuffling splits each 4-byte symbol across four streams, losing the joint structure.")


SIMULATED = {
    "sim_temp2d_f32": temp2d,
    "sim_atm3d_f32": atm3d,
    "sim_wind4d_f32": wind4d,
    "sim_precip3d_f32": precip3d,
    "sim_sensor1d_i16": sensor1d,
    "sim_photon2d_u16": photon2d,
    "sim_reflectance2d_u16": reflectance2d,
    "sim_landcover2d_u8": landcover2d,
    "sim_coords2d_f64": coords2d,
    "sim_timestamps1d_i64": timestamps1d,
    "sim_decimal1d_f64": decimal1d,
    "wc_noise_f64": wc_noise,
    "wc_checker_f32": wc_checker,
    "wc_period_u64": wc_period,
    "wc_perm_i32": wc_perm,
    "wc_dynrange_f32": wc_dynrange,
    "wc_fronts_f32": wc_fronts,
    "wc_nan50_f32": wc_nan,
    "wc_dict64_f32": wc_dict,
}
