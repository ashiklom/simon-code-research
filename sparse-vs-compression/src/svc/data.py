"""Datasets: simulated precipitation, a sparsity sweep, and real sparse fields from public buckets.

Each generator returns (array, meta). `meta["background"]` is the background value the sparse layouts leave out (0, NaN or a
fill value); it is matched bit for bit, so -0.0 counts as a value, not as background.

Vendored code (experiments are standalone, see /CLAUDE.md):
  grf, precip3d          <- compression-exploration/src/cx/sim.py
  _era5, era5_tp         <- compression-exploration/src/cx/real.py
  _goes_file, goes_acha  <- compression-exploration/src/cx/real.py (trimmed to fewer scans)
  _earthdata_token, IMERG file naming <- climate-product-compare/src/cpc/http.py, products/imerg.py
"""

from __future__ import annotations

import gzip
import io
import json
import os
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "data"


# --------------------------------------------------------------------------------------------- simulated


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


def precip3d():
    nt, ny, nx = 64, 256, 512
    g = grf((nt, ny, nx), 3.0, seed=10, dtype=np.float64)
    mask = g > 0.8  # ~20% raining
    amount = np.exp(0.9 * grf((nt, ny, nx), 2.5, seed=11, dtype=np.float64) - 0.5) * (g - 0.8)
    f = np.where(mask, amount, 0.0) * 1e-3  # m per hour
    return f.astype(np.float32), dict(
        title="Simulated hourly precipitation (time × lat × lon, float32)", kind="simulated", units="m", dims=["time", "lat", "lon"],
        background=0.0, source="compression-exploration sim_precip3d_f32 (same seed, same array)",
        description="Zero-inflated field: ~80% exact zeros, log-normal rain rates inside correlated rain areas (in metres, so values are small).")


SWEEP_ZF = [0.5, 0.8, 0.9, 0.95, 0.98, 0.99, 0.995, 0.999]
SWEEP_SHAPE = (16, 512, 512)  # 16 MB of float32


def _sweep_base():
    """Clustered field shared by all sweep members: a GRF for the wet area and a log-normal intensity field."""
    g = grf(SWEEP_SHAPE, 3.0, seed=21, dtype=np.float64)
    inten = np.exp(0.9 * grf(SWEEP_SHAPE, 2.5, seed=22, dtype=np.float64))
    return g, inten


def sweep(zf: float, layout: str, values: str):
    """Sparsity sweep member. layout: 'clustered' (thresholded GRF) or 'scatter' (same values at i.i.d. random cells).
    values: 'full' (full-mantissa float32 mm/h) or 'q01' (rounded to 0.1 mm/h, at least 0.1)."""
    g, inten = _sweep_base()
    thr = np.quantile(g, zf)
    mask = g > thr
    amt = inten * (g - thr) * 4.0  # mm/h, tapering to zero at the edge of the wet area
    vals = amt[mask]
    if values == "q01":
        vals = np.maximum(np.round(vals * 10) / 10, 0.1)
    vals = vals.astype(np.float32)
    out = np.zeros(SWEEP_SHAPE, np.float32)
    if layout == "clustered":
        out[mask] = vals
    else:
        rng = np.random.default_rng(23)
        idx = rng.choice(out.size, size=vals.size, replace=False)
        idx.sort()
        out.reshape(-1)[idx] = rng.permutation(vals)
    meta = dict(title=f"Sweep: {100 * zf:g}% zeros, {layout}, {'full-mantissa' if values == 'full' else '0.1 mm/h'} values",
                kind="sweep", units="mm/h", dims=["time", "y", "x"], background=0.0,
                sweep=dict(zf=zf, layout=layout, values=values),
                description=("Thresholded Gaussian random field (k⁻³, correlated in time and space) with log-normal intensities"
                             if layout == "clustered" else
                             "The same nonzero values as the clustered member, placed at uniformly random cells (no spatial structure)")
                + (", values rounded to 0.1 mm/h." if values == "q01" else ", full float32 mantissa."))
    return out, meta


# --------------------------------------------------------------------------------------------- real

ERA5 = "gs://gcp-public-data-arco-era5/ar/full_37-1h-0p25deg-chunk-1.zarr-v3"


def _era5():
    import xarray as xr

    return xr.open_zarr(ERA5, storage_options={"token": "anon"}, chunks=None, consolidated=True)


def era5_tp():
    ds = _era5()
    a = ds["total_precipitation"].sel(time=slice("2023-07-01T00", "2023-07-01T07")).values.astype(np.float32)
    return a, dict(title="ERA5 hourly total precipitation, 8 hours (time × lat × lon, float32)", kind="real", units="m", dims=["time", "lat", "lon"],
                   background=0.0, source="ERA5 via ARCO-ERA5 (gs://gcp-public-data-arco-era5), 2023-07-01 00–07 UTC, 0.25° global; "
                   "the same array as compression-exploration real_era5_tp_f32",
                   description="Global reanalysis precipitation: GRIB-quantised values, large dry areas and widespread tiny 'drizzle' values.")


def era5_tp_wet01():
    """ERA5 tp with hourly totals below 0.1 mm set to zero (a common 'wet hour' threshold). This is a lossy preprocessing step."""
    a, meta = era5_tp()
    a = np.where(a < 1e-4, np.float32(0), a)
    meta = dict(meta, title="ERA5 hourly total precipitation, values < 0.1 mm set to 0 (float32)",
                description="The ERA5 array with the 'drizzle' removed: every hourly total below 0.1 mm (the usual wet-hour threshold) "
                "is set to exactly zero. This changes the data (lossy); it shows what a sparse layout gains once a threshold is accepted.")
    return a, meta


def _goes_file(product, band=None, n=1, hours=(18,)):
    import s3fs

    fs = s3fs.S3FileSystem(anon=True)
    files = sorted(f for h in hours for f in fs.ls(f"noaa-goes19/{product}/2026/150/{h:02d}"))
    if band:
        files = [f for f in files if f"M6C{band:02d}_" in f]
    return fs, files[:n]


def goes_acha():
    import netCDF4

    fs, files = _goes_file("ABI-L2-ACHAC", n=64, hours=range(16, 23))
    out = []
    for fn in files:
        with fs.open(fn, "rb") as f:
            with netCDF4.Dataset("mem", memory=f.read()) as nc:
                v = nc["HT"]
                v.set_auto_maskandscale(False)
                out.append(np.asarray(v[:]))
    a = np.stack(out).astype(np.uint16)
    return a, dict(title="GOES-19 ABI cloud-top height, 64 scans (uint16 packed, fill 65535)", kind="real", units="packed m", dims=["time", "y", "x"],
                   background=65535, source="NOAA GOES-19 ABI L2 ACHA CONUS, 64 consecutive 5-min scans from 2026-05-30 16 UTC; "
                   "the same array as compression-exploration real_goes_acha_u16",
                   description="Retrieval only where there are clouds; the background is the fill value 65535, not zero.")


MRMS_BUCKET = "noaa-mrms-pds"


def _mrms_frame(fs, key):
    import eccodes

    raw = gzip.decompress(fs.cat(key))
    h = eccodes.codes_new_from_message(raw)
    try:
        ny, nx = eccodes.codes_get(h, "Nj"), eccodes.codes_get(h, "Ni")
        v = eccodes.codes_get_values(h).reshape(ny, nx)
        info = {k: eccodes.codes_get(h, k) for k in ("latitudeOfFirstGridPointInDegrees", "longitudeOfFirstGridPointInDegrees",
                                                      "iDirectionIncrementInDegrees", "jDirectionIncrementInDegrees",
                                                      "packingType", "bitsPerValue", "binaryScaleFactor", "decimalScaleFactor")}
    finally:
        eccodes.codes_release(h)
    return v, info


MRMS_DAY = "20250705"
MRMS_T0 = "180000"
MRMS_WIN = (slice(1000, 2024), slice(3000, 5048))  # rows (north->south) x cols (west->east): central / eastern US


def mrms_rate():
    """MRMS PrecipRate (mm/h), CONUS 0.01°: 8 consecutive 2-min frames from 10-min spacing, a 1024×2048 window."""
    import s3fs

    fs = s3fs.S3FileSystem(anon=True)
    keys = sorted(fs.ls(f"{MRMS_BUCKET}/CONUS/PrecipRate_00.00/{MRMS_DAY}"))
    keys = [k for k in keys if k.rsplit("_", 1)[-1][9:15] >= MRMS_T0][:40:5]  # every 5th 2-min file = 10 min spacing
    frames, info = [], None
    for k in keys:
        v, info = _mrms_frame(fs, k)
        frames.append(v[MRMS_WIN])
    a = np.stack(frames).astype(np.float32)
    # GRIB decoding gives float64 of packed values; float32 holds them exactly only if the packing is coarse enough: record it
    missing = float(np.mean(a < 0))
    return a, dict(title="MRMS radar precipitation rate, 8 frames 10 min apart (time × lat × lon, float32)", kind="real", units="mm/h",
                   dims=["time", "lat", "lon"], background=0.0,
                   source=f"NOAA MRMS PrecipRate_00.00 (s3://{MRMS_BUCKET}), {MRMS_DAY} from {MRMS_T0} UTC, 0.01° CONUS grid, rows "
                   f"{MRMS_WIN[0].start}–{MRMS_WIN[0].stop}, cols {MRMS_WIN[1].start}–{MRMS_WIN[1].stop}; first file {keys[0].split('/')[-1]}",
                   description=f"Radar-derived rain rate at 1 km: very sparse, sharp-edged rain cells. Negative codes (−1, −3: no coverage) "
                   f"are kept as values ({100 * missing:.2f}% of cells).", grib=info)


IMERG_BASE = "https://data.gesdisc.earthdata.nasa.gov/data/GPM_L3"


def _earthdata_token() -> str:
    import requests

    if tok := os.environ.get("EARTHDATA_TOKEN"):
        return tok
    auth = (os.environ["EARTHDATA_LOGIN_USER"], os.environ["EARTHDATA_LOGIN_PASSWORD"])
    r = requests.get("https://urs.earthdata.nasa.gov/api/users/tokens", auth=auth, timeout=60)
    r.raise_for_status()
    if toks := r.json():
        return toks[0]["access_token"]
    r = requests.post("https://urs.earthdata.nasa.gov/api/users/find_or_create_token", auth=auth, timeout=60)
    r.raise_for_status()
    return r.json()["access_token"]


def imerg_hh():
    """IMERG Final V07 half-hourly precipitation (mm/h), 8 consecutive half hours, global 0.1° (60°S–60°N has data)."""
    import h5py
    import pandas as pd
    import requests

    hdr = {"Authorization": f"Bearer {_earthdata_token()}"}
    frames = []
    names = []
    for ts in pd.date_range("2025-07-05 18:00", periods=8, freq="30min"):
        te = ts + pd.Timedelta(minutes=29, seconds=59)
        mins = ts.hour * 60 + ts.minute
        name = f"3B-HHR.MS.MRG.3IMERG.{ts:%Y%m%d}-S{ts:%H%M%S}-E{te:%H%M%S}.{mins:04d}.V07B.HDF5"
        url = f"{IMERG_BASE}/GPM_3IMERGHH.07/{ts:%Y}/{ts:%j}/{name}"
        r = requests.get(url, headers=hdr, timeout=300)
        r.raise_for_status()
        with h5py.File(io.BytesIO(r.content), "r") as h:
            frames.append(np.asarray(h["Grid/precipitation"][0]).T[::-1])  # (lon, lat) -> (lat north->south, lon)
        names.append(name)
    a = np.stack(frames).astype(np.float32)
    return a, dict(title="IMERG Final V07 half-hourly precipitation, 8 half hours (time × lat × lon, float32)", kind="real", units="mm/h",
                   dims=["time", "lat", "lon"], background=0.0,
                   source=f"NASA GES DISC GPM_3IMERGHH.07, 2025-07-05 18:00–21:30 UTC, 0.1° global; first file {names[0]}",
                   description="Satellite multi-sensor precipitation: zeros, rain at 0.01 mm/h resolution, and the fill value −9999.9 at high "
                   "latitudes (kept as a value).")


REAL = {"era5_tp": era5_tp, "era5_tp_wet01": era5_tp_wet01, "mrms_rate": mrms_rate, "goes_acha": goes_acha}
# Not in the default list: urs.earthdata.nasa.gov (Earthdata Login) is not reachable from the session that ran this experiment.
OPTIONAL = {"imerg_hh": imerg_hh}


def all_names() -> list[str]:
    names = ["sim_precip3d", *REAL]
    for zf in SWEEP_ZF:
        for layout in ("clustered", "scatter"):
            for values in ("full", "q01"):
                names.append(f"sweep_{layout}_{values}_{zf:g}")
    return names


def generate(name: str):
    if name == "sim_precip3d":
        return precip3d()
    if name in REAL or name in OPTIONAL:
        return {**REAL, **OPTIONAL}[name]()
    if name.startswith("sweep_"):
        _, layout, values, zf = name.split("_")
        return sweep(float(zf), layout, values)
    raise KeyError(name)


def save(name: str, a: np.ndarray, meta: dict):
    DATA.mkdir(parents=True, exist_ok=True)
    np.save(DATA / f"{name}.npy", a)
    m = dict(meta, shape=list(a.shape), dtype=str(a.dtype), nbytes=int(a.nbytes))
    (DATA / f"{name}.json").write_text(json.dumps(m, indent=1, default=float))


def load(name: str):
    a = np.load(DATA / f"{name}.npy")
    meta = json.loads((DATA / f"{name}.json").read_text())
    return a, meta


def available() -> list[str]:
    return [n for n in all_names() if (DATA / f"{n}.npy").exists()]
