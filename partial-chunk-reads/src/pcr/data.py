"""Test chunks: simulated (seeded) and real (public cloud buckets, anonymous access).

The generators and loaders are a vendored subset of `compression-exploration/src/cx/sim.py` and `real.py`
(same seeds, sources and windows), reduced to 2-D arrays.  Every array is one "chunk".  Two sizes are used:
`large` (the full array, 4-32 MB uncompressed) and `small` (a centred 1024 x 1024 crop, 1-4 MB).
Shapes are cropped to multiples of 64 so that block, pyramid and wavelet codecs need no edge handling.
"""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np

DATA = Path(__file__).resolve().parents[2] / "data"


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


# ------------------------------------------------------------------------------------------------ simulated


def temp2d():
    ny, nx = 2048, 4096
    lat = np.linspace(-90, 90, ny)[:, None]
    f = 288 - 40 * np.sin(np.deg2rad(lat)) ** 2 + 6 * grf((ny, nx), 3.2, seed=1, dtype=np.float64) + 0.02 * np.random.default_rng(2).standard_normal((ny, nx))
    return f.astype(np.float32), dict(title="Simulated surface temperature", units="K", kind="sim",
        description="Smooth Gaussian random field (spectrum k^-3.2) plus a pole-to-equator gradient and 0.02 K white noise.")


def precip2d():
    ny, nx = 2048, 4096
    g = grf((ny, nx), 3.0, seed=10, dtype=np.float64)
    amount = np.exp(0.9 * grf((ny, nx), 2.5, seed=11, dtype=np.float64) - 0.5) * (g - 0.8)
    f = np.where(g > 0.8, amount, 0.0) * 1e-3
    return f.astype(np.float32), dict(title="Simulated precipitation", units="m", kind="sim",
        description="Zero-inflated: about 80% exact zeros, log-normal rain rates inside correlated rain areas.")


def photon2d():
    ny = nx = 4096
    lam = 40 * np.exp(1.2 * grf((ny, nx), 3.0, seed=13, dtype=np.float64))
    x = np.random.default_rng(14).poisson(lam).clip(0, 65535).astype(np.uint16)
    return x, dict(title="Simulated photon counts", units="counts", kind="sim",
        description="Poisson counts from a smooth log-normal intensity (mean about 40): irreducible shot noise.")


def reflectance2d():
    ny = nx = 4096
    rng = np.random.default_rng(15)
    surf = 0.12 + 0.05 * grf((ny, nx), 2.2, seed=16, dtype=np.float64) + 0.03 * grf((ny, nx), 1.2, seed=17, dtype=np.float64)
    cloud = grf((ny, nx), 3.5, seed=18, dtype=np.float64)
    refl = np.where(cloud > 1.0, 0.55 + 0.15 * np.tanh(cloud - 1.0), surf)
    dn = np.rint(np.clip(refl, 0, 1) * 10000 + 3 * rng.standard_normal((ny, nx)))
    dn = dn.clip(1, 10000).astype(np.uint16)
    dn[:, :600] = 0
    dn[np.abs(np.arange(ny)[:, None] - 0.25 * np.arange(nx)[None, :] - 900) < 120] = 0
    return dn, dict(title="Simulated surface reflectance", units="reflectance x 1e4", kind="sim",
        description="Sentinel-2-like digital numbers: textured land, bright clouds with sharp edges, sensor noise, nodata (0) regions.")


def landcover2d():
    ny, nx = 4096, 4096
    g1 = grf((ny, nx), 3.6, seed=19, dtype=np.float32)
    g2 = grf((ny, nx), 3.6, seed=20, dtype=np.float32)
    cls = (np.floor((np.arctan2(g2, g1) + np.pi) / (2 * np.pi) * 10) + (g1 > 1.5) * 10).astype(np.uint8)
    return cls, dict(title="Simulated land cover classes", units="class", kind="sim",
        description="About 12-20 classes in large contiguous patches; some classes are rare and local.")


def wc_noise():
    x = (np.random.default_rng(30).random((2048, 4096)) * 100).astype(np.float32)
    return x, dict(title="Worst case: white noise", units="", kind="worst",
        description="Independent uniform float32 values: nothing to predict, no spatial structure, incompressible mantissas.")


def wc_fronts():
    ny, nx = 2048, 4096
    regions = (grf((ny, nx), 4.5, seed=37, dtype=np.float32) > 0).astype(np.float64) + (grf((ny, nx), 4.5, seed=38, dtype=np.float32) > 0.5)
    x = 100 * regions + 0.5 * grf((ny, nx), 3.5, seed=39, dtype=np.float64)
    return x.astype(np.float32), dict(title="Worst case: sharp fronts", units="", kind="worst",
        description="Three plateaus separated by sharp curvy fronts (jumps of 100), mild smooth variation inside.")


def wc_nan():
    ny, nx = 2048, 4096
    x = 280 + 5 * grf((ny, nx), 3.0, seed=40, dtype=np.float64)
    x[np.random.default_rng(41).random((ny, nx)) < 0.5] = np.nan
    return x.astype(np.float32), dict(title="Worst case: 50% scattered NaN", units="K", kind="worst",
        description="A smooth field with half of the pixels set to NaN at random.")


# ------------------------------------------------------------------------------------------------ real

ERA5 = "gs://gcp-public-data-arco-era5/ar/full_37-1h-0p25deg-chunk-1.zarr-v3"


def _era5(var, t="2023-07-01T00"):
    import xarray as xr

    ds = xr.open_zarr(ERA5, storage_options={"token": "anon"}, chunks=None, consolidated=True)
    return ds[var].sel(time=t).values.astype(np.float32)


def era5_t2m():
    return _era5("2m_temperature"), dict(title="ERA5 2 m temperature", units="K", kind="real",
        source="ERA5 via ARCO-ERA5 (gs://gcp-public-data-arco-era5), 2023-07-01 00 UTC, 0.25 deg global",
        description="Smooth global field with strong land/sea structure.")


def era5_tp():
    return _era5("total_precipitation"), dict(title="ERA5 hourly precipitation", units="m", kind="real",
        source="ERA5 via ARCO-ERA5, 2023-07-01 00 UTC, 0.25 deg global",
        description="Zero-inflated, highly skewed field.")


def _cog(url, window=None):
    import rasterio
    from rasterio.windows import Window

    with rasterio.Env(AWS_NO_SIGN_REQUEST="YES", GDAL_DISABLE_READDIR_ON_OPEN="EMPTY_DIR"):
        with rasterio.open(url) as src:
            return src.read(1, window=Window(*window) if window else None)


S2 = "/vsis3/sentinel-cogs/sentinel-s2-l2a-cogs/13/S/DV/2025/7/S2B_13SDV_20250701_0_L2A"


def s2_b04():
    return _cog(f"{S2}/B04.tif", (2000, 2000, 4096, 4096)).astype(np.uint16), dict(title="Sentinel-2 L2A band 4 reflectance", units="reflectance x 1e4 (+1000)", kind="real",
        source="Sentinel-2B L2A tile 13SDV, 2025-07-01 (sentinel-cogs on AWS), 4096 x 4096 window at 10 m",
        description="Textured reflectance with sharp field edges, 16-bit integers.")


def s2_scl():
    return _cog(f"{S2}/SCL.tif", (600, 600, 4096, 4096)).astype(np.uint8), dict(title="Sentinel-2 scene classification", units="class", kind="real",
        source="Sentinel-2B L2A tile 13SDV, 2025-07-01, 20 m SCL layer, 4096 x 4096 window",
        description="Up to 12 categorical classes (vegetation, soil, cloud, shadow, water ...) in patches.")


def dem():
    a = _cog("/vsis3/copernicus-dem-30m/Copernicus_DSM_COG_10_N46_00_E007_00_DEM/Copernicus_DSM_COG_10_N46_00_E007_00_DEM.tif")
    return a.astype(np.float32), dict(title="Copernicus DEM GLO-30, Swiss Alps", units="m", kind="real",
        source="Copernicus DSM COG 10 N46 E007 (copernicus-dem-30m on AWS)",
        description="Steep terrain (about 400-4600 m), rough at pixel scale, full-precision float32.")


def mur_sst():
    import xarray as xr

    ds = xr.open_zarr("s3://mur-sst/zarr-v1", storage_options={"anon": True}, consolidated=True)
    v = ds["analysed_sst"].sel(time="2018-08-01T09:00:00").isel(lat=slice(11000, 13048), lon=slice(16500, 20596))
    return v.values.astype(np.float32), dict(title="MUR sea surface temperature", units="K", kind="real",
        source="NASA JPL MUR v4.1 (s3://mur-sst/zarr-v1), 2018-08-01, 0.01 deg, 2048 x 4096 window (Mediterranean / N. Atlantic)",
        description="Smooth SST on a 0.001 K grid, decoded to float32, with land as NaN.")


def goes_rad():
    import netCDF4
    import s3fs

    fs = s3fs.S3FileSystem(anon=True)
    files = sorted(f for f in fs.ls("noaa-goes19/ABI-L1b-RadC/2026/150/18") if "M6C02_" in f)
    with fs.open(files[0], "rb") as f:
        with netCDF4.Dataset("mem", memory=f.read()) as nc:
            v = nc["Rad"]
            v.set_auto_maskandscale(False)
            a = np.asarray(v[:])
    a = a[:4096, 2048 : 2048 + 4096]
    return np.ascontiguousarray(a.astype(np.int16)), dict(title="GOES-19 ABI band 2 radiance counts", units="raw counts (12-bit)", kind="real",
        source=f"NOAA GOES-19 ABI L1b CONUS band 2, {files[0].split('/')[-1]}, 4096 x 4096 window",
        description="Visible-band raw counts: clouds, land texture and sensor noise.")


DATASETS = {
    "sim_temp_f32": temp2d,
    "sim_precip_f32": precip2d,
    "sim_reflectance_u16": reflectance2d,
    "sim_photon_u16": photon2d,
    "sim_landcover_u8": landcover2d,
    "wc_noise_f32": wc_noise,
    "wc_fronts_f32": wc_fronts,
    "wc_nan50_f32": wc_nan,
    "real_era5_t2m_f32": era5_t2m,
    "real_era5_tp_f32": era5_tp,
    "real_mur_sst_f32": mur_sst,
    "real_dem_f32": dem,
    "real_s2_b04_u16": s2_b04,
    "real_s2_scl_u8": s2_scl,
    "real_goes_rad_i16": goes_rad,
}


def _crop64(a):
    return np.ascontiguousarray(a[: a.shape[0] // 64 * 64, : a.shape[1] // 64 * 64])


def build(names=None, force=False):
    DATA.mkdir(exist_ok=True)
    for name in names or DATASETS:
        p = DATA / f"{name}.npy"
        if p.exists() and not force:
            continue
        a, meta = DATASETS[name]()
        a = _crop64(a)
        np.save(p, a)
        meta.update(shape=list(a.shape), dtype=str(a.dtype), nbytes=int(a.nbytes))
        (DATA / f"{name}.json").write_text(json.dumps(meta, indent=1))
        print(f"{name:24s} {a.dtype} {a.shape} {a.nbytes / 2**20:.1f} MiB", flush=True)


def load(name, size="large"):
    a = np.load(DATA / f"{name}.npy")
    if size == "small":
        n = 1024
        if a.shape[0] <= n or a.shape[1] <= n:
            return np.ascontiguousarray(a[: min(a.shape[0], n), : min(a.shape[1], n)])
        y0, x0 = (a.shape[0] - n) // 2 // 64 * 64, (a.shape[1] - n) // 2 // 64 * 64
        if a.dtype.kind == "f" and np.isnan(a[y0 : y0 + n, x0 : x0 + n]).mean() > 0.9:
            # centre window is (almost) all NaN: take the window on a 512 grid whose valid fraction is closest to 70%
            best = None
            for yy in range(0, a.shape[0] - n + 1, 512):
                for xx in range(0, a.shape[1] - n + 1, 512):
                    d = abs(np.isfinite(a[yy : yy + n, xx : xx + n]).mean() - 0.7)
                    if best is None or d < best[0]:
                        best = (d, yy, xx)
            _, y0, x0 = best
        a = np.ascontiguousarray(a[y0 : y0 + n, x0 : x0 + n])
    return a


def tiles(name, n=512):
    """The large array cut into n x n tiles (each one chunk), row-major."""
    a = np.load(DATA / f"{name}.npy")
    return [np.ascontiguousarray(a[y : y + n, x : x + n]) for y in range(0, a.shape[0] - n + 1, n) for x in range(0, a.shape[1] - n + 1, n)]


def meta(name):
    return json.loads((DATA / f"{name}.json").read_text())


def available():
    return [n for n in DATASETS if (DATA / f"{n}.npy").exists()]


if __name__ == "__main__":
    import sys

    build(sys.argv[1:] or None)


# ------------------------------------------------------------------------------------------------ 3-D stacks (time, y, x)
# Used only by the "pyramids by rank" part (EOFs need a time axis).


def era5_stack(var="2m_temperature", start="2023-06-01T00", steps=240, every=6, region=(100, 356, 496, 1008)):
    """`steps` fields every `every` hours over a 256 x 512 window (default: 65N-1N, 56W-72E wrapped: Europe/N Africa)."""
    import pandas as pd
    import xarray as xr

    ds = xr.open_zarr(ERA5, storage_options={"token": "anon"}, chunks=None, consolidated=True)
    t = pd.date_range(start, periods=steps, freq=f"{every}h")
    y0, y1, x0, x1 = region
    out = np.empty((steps, y1 - y0, x1 - x0), np.float32)
    v = ds[var]
    for i, ti in enumerate(t):
        f = v.sel(time=ti).values
        out[i] = np.roll(f, 720, axis=1)[y0:y1, x0:x1]  # roll so that 0 E is in the middle
        if i % 20 == 0:
            print(var, i, flush=True)
    return out


def sim_stack(kind="waves", T=240, shape=(256, 512), seed=7):
    """Simulated stacks: 'waves' = a few travelling smooth modes + weak red noise (low rank by construction);
    'advect' = one rough field translating across the window (full rank for PCA although it is one pattern);
    'noise' = white noise (worst case)."""
    rs = np.random.default_rng(seed)
    H, W = shape
    if kind == "noise":
        return rs.normal(280, 5, (T, H, W)).astype(np.float32)
    if kind == "advect":
        big = grf((H, W + 2 * T), beta=3.0, seed=seed).astype(np.float64)
        return np.stack([big[:, 2 * t : 2 * t + W] for t in range(T)]).astype(np.float32) * 8 + 280
    tt = np.arange(T)[:, None, None]
    out = np.zeros((T, H, W))
    for k in range(6):
        a = grf((H, W), beta=3.5, seed=seed + 10 * k).astype(np.float64)
        b = grf((H, W), beta=3.5, seed=seed + 10 * k + 1).astype(np.float64)
        w = 2 * np.pi * (k + 1) / T * 3
        out += (a * np.cos(w * tt) + b * np.sin(w * tt)) * 6 / (k + 1)
    out += np.stack([grf((H, W), beta=2.0, seed=1000 + t) for t in range(T)]) * 0.3
    return (out + 285).astype(np.float32)


STACKS = {
    "real_era5_t2m_stack": lambda: era5_stack("2m_temperature"),
    "real_era5_tp_stack": lambda: era5_stack("total_precipitation"),
    "sim_waves_stack": lambda: sim_stack("waves"),
    "sim_advect_stack": lambda: sim_stack("advect"),
    "wc_noise_stack": lambda: sim_stack("noise"),
}


def build_stacks(names=None):
    DATA.mkdir(exist_ok=True)
    for name in names or STACKS:
        p = DATA / f"{name}.npy"
        if not p.exists():
            np.save(p, STACKS[name]())
            print(name, "saved", flush=True)


def load_stack(name):
    return np.load(DATA / f"{name}.npy")
