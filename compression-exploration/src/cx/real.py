"""Real datasets from public cloud buckets (anonymous access). Each function returns (array, metadata).

Sources (all public, no credentials):
  ERA5 (ARCO, Google Cloud), GOES-19 ABI (NOAA, AWS), Sentinel-2 L2A COGs (Element 84, AWS),
  Copernicus DEM GLO-30 (AWS), MUR SST Zarr (AWS), GHCN-Daily (NOAA, AWS), CMIP6 GFDL-ESM4 (Google Cloud).
"""

from __future__ import annotations

import io

import numpy as np

ERA5 = "gs://gcp-public-data-arco-era5/ar/full_37-1h-0p25deg-chunk-1.zarr-v3"


def _era5():
    import xarray as xr

    return xr.open_zarr(ERA5, storage_options={"token": "anon"}, chunks=None, consolidated=True)


def era5_t2m():
    ds = _era5()
    a = ds["2m_temperature"].sel(time=slice("2023-07-01T00", "2023-07-01T07")).values.astype(np.float32)
    return a, dict(title="ERA5 2 m temperature, 8 hours (time × lat × lon, float32)", kind="real", units="K", dims=["time", "lat", "lon"],
                   source="ERA5 via ARCO-ERA5 (gs://gcp-public-data-arco-era5), 2023-07-01 00–07 UTC, 0.25° global",
                   description="Smooth global field with strong land/sea and diurnal structure.")


def era5_tp():
    ds = _era5()
    a = ds["total_precipitation"].sel(time=slice("2023-07-01T00", "2023-07-01T07")).values.astype(np.float32)
    return a, dict(title="ERA5 hourly total precipitation, 8 hours (float32)", kind="real", units="m", dims=["time", "lat", "lon"],
                   source="ERA5 via ARCO-ERA5, 2023-07-01 00–07 UTC, 0.25° global",
                   description="Zero-inflated, highly skewed field (most grid cells dry; rain rates in metres).")


def era5_q():
    ds = _era5()
    v = ds["specific_humidity"].sel(time=slice("2023-07-01T00", "2023-07-01T01"), latitude=slice(60, 0), longitude=slice(230, 350))
    a = v.values.astype(np.float32)
    return a, dict(title="ERA5 specific humidity on 37 levels, 2 hours (time × level × lat × lon, float32)", kind="real", units="kg kg⁻¹", dims=["time", "level", "lat", "lon"],
                   source="ERA5 via ARCO-ERA5, 2023-07-01 00–01 UTC, 0–60°N 130°W–10°W, 37 pressure levels",
                   description="4-D field spanning four orders of magnitude from the boundary layer to the stratosphere.")


def _goes_file(product, band=None, n=1, hours=(18,)):
    import s3fs

    fs = s3fs.S3FileSystem(anon=True)
    files = sorted(f for h in hours for f in fs.ls(f"noaa-goes19/{product}/2026/150/{h:02d}"))
    if band:
        files = [f for f in files if f"M6C{band:02d}_" in f]
    return fs, files[:n]


def goes_rad():
    import netCDF4

    fs, files = _goes_file("ABI-L1b-RadC", band=2)
    with fs.open(files[0], "rb") as f:
        with netCDF4.Dataset("mem", memory=f.read()) as nc:
            v = nc["Rad"]
            v.set_auto_maskandscale(False)
            a = np.asarray(v[:])
    a = a[:4096, 2048 : 2048 + 4096]
    return np.ascontiguousarray(a.astype(np.int16)), dict(
        title="GOES-19 ABI band 2 radiance counts (int16, 12-bit)", kind="real", units="scaled radiance (raw counts)", dims=["y", "x"],
        source=f"NOAA GOES-19 ABI L1b CONUS, band 2 (0.64 µm, 0.5 km), {files[0].split('/')[-1]}; 4096×4096 subset",
        description="Visible-band raw counts as stored in the file (12 significant bits): clouds, land texture and sensor noise.")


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
                   source="NOAA GOES-19 ABI L2 ACHA CONUS, 64 consecutive 5-min scans from 2026-05-30 16 UTC (~5.3 h)",
                   description="Retrieval only exists where there are clouds: large fill-value areas, sharp cloud edges, packed 16-bit integers.")


def _cog(url, window=None):
    import rasterio
    from rasterio.windows import Window

    with rasterio.Env(AWS_NO_SIGN_REQUEST="YES", GDAL_DISABLE_READDIR_ON_OPEN="EMPTY_DIR"):
        with rasterio.open(url) as src:
            w = Window(*window) if window else None
            return src.read(1, window=w)


S2 = "/vsis3/sentinel-cogs/sentinel-s2-l2a-cogs/13/S/DV/2025/7/S2B_13SDV_20250701_0_L2A"


def s2_b04():
    a = _cog(f"{S2}/B04.tif", (2000, 2000, 4096, 4096))
    return a.astype(np.uint16), dict(title="Sentinel-2 L2A band 4 (red) reflectance (uint16)", kind="real", units="reflectance × 10⁴ (+1000 offset)", dims=["y", "x"],
                                     source="Sentinel-2B L2A tile 13SDV, 2025-07-01 (sentinel-cogs on AWS), 4096×4096 subset at 10 m",
                                     description="New Mexico/Colorado landscape: textured reflectance, sharp field edges, 16-bit integers.")


def s2_scl():
    a = _cog(f"{S2}/SCL.tif")
    return a.astype(np.uint8), dict(title="Sentinel-2 scene classification (uint8 categories)", kind="real", units="class", dims=["y", "x"],
                                    source="Sentinel-2B L2A tile 13SDV, 2025-07-01, full 20 m SCL layer (5490×5490)",
                                    description="12 categorical classes (vegetation, soil, cloud, shadow, water, nodata …) in patches.")


def dem():
    a = _cog("/vsis3/copernicus-dem-30m/Copernicus_DSM_COG_10_N46_00_E007_00_DEM/Copernicus_DSM_COG_10_N46_00_E007_00_DEM.tif")
    return a.astype(np.float32), dict(title="Copernicus DEM GLO-30, Swiss Alps tile (float32)", kind="real", units="m", dims=["lat", "lon"],
                                      source="Copernicus DSM COG 10 N46 E007 (copernicus-dem-30m on AWS), 3600×3600",
                                      description="Steep terrain (≈ 400–4600 m): rough at pixel scale, float32 values stored at full precision.")


def mur_sst():
    import xarray as xr

    ds = xr.open_zarr("s3://mur-sst/zarr-v1", storage_options={"anon": True}, consolidated=True)
    v = ds["analysed_sst"].sel(time="2018-08-01T09:00:00").isel(lat=slice(11000, 13048), lon=slice(16500, 20596))
    a = v.values.astype(np.float32)
    return a, dict(title="MUR SST analysis, Mediterranean/N. Atlantic (float32, NaN over land)", kind="real", units="K", dims=["lat", "lon"],
                   source="NASA JPL MUR v4.1 (s3://mur-sst/zarr-v1), 2018-08-01, 0.01° 2048×4096 window",
                   description="Smooth SST stored as packed int16 (0.001 K steps) and decoded to float32, with land as NaN.")


def ghcn_tmax():
    import pandas as pd
    import s3fs

    fs = s3fs.S3FileSystem(anon=True)
    with fs.open("noaa-ghcn-pds/csv.gz/by_year/2023.csv.gz", "rb") as f:
        df = pd.read_csv(f, compression="gzip", header=None, usecols=[0, 1, 2, 3], names=["id", "date", "el", "v"],
                         dtype={"id": "category", "date": np.int32, "el": "category", "v": np.int32})
    tx = df[df.el == "TMAX"].sort_values(["id", "date"], kind="stable")
    a = tx.v.to_numpy().astype(np.int16)[: 16 << 20]
    return a, dict(title="GHCN-Daily 2023 TMAX, all stations concatenated (int16, 0.1 °C)", kind="real", units="0.1 °C", dims=["station·day"],
                   source="NOAA GHCN-Daily by_year/2023 (noaa-ghcn-pds on AWS), TMAX sorted by station then date",
                   description="Many short daily series end to end: seasonal cycles, station-to-station jumps, integer tenths of a degree.")


def cmip6_tos():
    import xarray as xr

    ds = xr.open_zarr("gs://cmip6/CMIP6/CMIP/NOAA-GFDL/GFDL-ESM4/historical/r1i1p1f1/Omon/tos/gn/v20190726", storage_options={"token": "anon"}, consolidated=True)
    a = ds["tos"].isel(time=slice(-20, None)).values.astype(np.float32)
    return a, dict(title="CMIP6 GFDL-ESM4 monthly SST, 20 months (float32, NaN over land)", kind="real", units="°C", dims=["time", "y", "x"],
                   source="CMIP6 GFDL-ESM4 historical r1i1p1f1 Omon tos (gs://cmip6), last 20 months of 2014, native 0.5° ocean grid",
                   description="Model output on a tripolar ocean grid: smooth, full-precision float32, land as NaN.")


REAL = {
    "real_era5_t2m_f32": era5_t2m,
    "real_era5_tp_f32": era5_tp,
    "real_era5_q4d_f32": era5_q,
    "real_goes_rad_i16": goes_rad,
    "real_goes_acha_u16": goes_acha,
    "real_s2_b04_u16": s2_b04,
    "real_s2_scl_u8": s2_scl,
    "real_dem_f32": dem,
    "real_mur_sst_f32": mur_sst,
    "real_ghcn_tmax_i16": ghcn_tmax,
    "real_cmip6_tos_f32": cmip6_tos,
}


# ------------------------------------------------------------------------------------------ checkpoint 4: larger arrays (≥ 240 MB)


def big_era5_t():
    ds = _era5()
    v = ds["temperature"].sel(time=slice("2023-07-01T00", "2023-07-01T01"))
    a = v.values.astype(np.float32)
    return a, dict(title="ERA5 temperature on 37 levels, 2 hours, global (float32, ~307 MB)", kind="large", units="K", dims=["time", "level", "lat", "lon"],
                   source="ERA5 via ARCO-ERA5, 2023-07-01 00–01 UTC, 0.25° global, 37 pressure levels",
                   description="A full 4-D model-level-style cube: smooth in the horizontal, strong vertical structure.")


def big_s2():
    b4 = _cog(f"{S2}/B04.tif")
    b8 = _cog(f"{S2}/B08.tif")
    a = np.stack([b4, b8]).astype(np.uint16)
    return a, dict(title="Sentinel-2 L2A full tile, bands 4 and 8 (uint16, ~482 MB)", kind="large", units="reflectance × 10⁴ (+1000 offset)", dims=["band", "y", "x"],
                   source="Sentinel-2B L2A tile 13SDV, 2025-07-01 (sentinel-cogs on AWS), 10980×10980 at 10 m",
                   description="A complete 10 m tile, red and near-infrared.")


def big_mur():
    import xarray as xr

    ds = xr.open_zarr("s3://mur-sst/zarr-v1", storage_options={"anon": True}, consolidated=True)
    v = ds["analysed_sst"].sel(time="2018-08-01T09:00:00").isel(lat=slice(5000, 13192), lon=slice(14000, 22192))
    a = v.values.astype(np.float32)
    return a, dict(title="MUR SST analysis, 8192×8192 window (float32, NaN over land, ~268 MB)", kind="large", units="K", dims=["lat", "lon"],
                   source="NASA JPL MUR v4.1 (s3://mur-sst/zarr-v1), 2018-08-01, 0.01°",
                   description="Atlantic, Europe and Africa at 1 km: land NaN, packed 0.001 K values.")


LARGE = {
    "big_era5_t_f32": big_era5_t,
    "big_s2_u16": big_s2,
    "big_mur_sst_f32": big_mur,
}

