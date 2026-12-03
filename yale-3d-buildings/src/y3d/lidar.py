"""Lidar processing: reproject the CT 2023 tiles to UTM metres, build rasters, and compute
per-footprint height statistics for every footprint source."""
import json
import sys
from concurrent.futures import ProcessPoolExecutor

import geopandas as gpd
import laspy
import numpy as np
import pandas as pd
import rasterio
from pyproj import CRS, Transformer
from rasterio import features
from rasterio.transform import from_origin
from rasterio.warp import Resampling, reproject
from shapely.geometry import box

from .config import BBOX, CRS_CT, CRS_M, FT, RAW, WORK

OUT = WORK / "lidar"
RES = 0.5  # raster cell size, metres
PAD = 30.0


def grid():
    bb = gpd.GeoSeries([box(*BBOX)], crs=4326).to_crs(CRS_M).total_bounds
    x0, y0 = np.floor(bb[0] - PAD), np.floor(bb[1] - PAD)
    x1, y1 = np.ceil(bb[2] + PAD), np.ceil(bb[3] + PAD)
    w, h = int((x1 - x0) / RES), int((y1 - y0) / RES)
    return from_origin(x0, y1, RES, RES), w, h, (x0, y0, x1, y1)


def process_tile(path):
    """One tile -> (building-class max grid, all-surface max grid, counts) on the common grid
    window, plus a reprojected LAZ holding only ground + building points (input for roofer)."""
    tr, w, h, (x0, y0, x1, y1) = grid()
    las = laspy.read(path)
    cls = np.asarray(las.classification)
    keep = (cls != 7) & (cls != 18) & (np.asarray(las.withheld) == 0)
    t = Transformer.from_crs(CRS_CT, CRS_M, always_xy=True)
    x, y = t.transform(np.asarray(las.x)[keep], np.asarray(las.y)[keep])
    z = (np.asarray(las.z)[keep] * FT).astype(np.float32)  # NAVD88 ftUS -> m
    cls = cls[keep]
    rn = np.asarray(las.return_number)[keep]
    inb = (x >= x0) & (x < x1) & (y >= y0) & (y < y1)
    x, y, z, cls, rn = x[inb], y[inb], z[inb], cls[inb], rn[inb]
    name = path.stem
    if len(x) == 0:
        return name, None
    col = ((x - x0) / RES).astype(np.int32)
    row = ((y1 - y) / RES).astype(np.int32)
    c0, c1, r0, r1 = col.min(), col.max() + 1, row.min(), row.max() + 1
    shp = (r1 - r0, c1 - c0)
    idx = (row - r0) * shp[1] + (col - c0)

    def maxgrid(mask):
        g = np.full(shp[0] * shp[1], -9999, np.float32)
        np.maximum.at(g, idx[mask], z[mask])
        return g.reshape(shp)

    b = cls == 6
    out = {
        "win": (int(r0), int(r1), int(c0), int(c1)),
        "bldg": maxgrid(b),
        "surf": maxgrid(rn == 1),
        "nbldg": np.bincount(idx[b], minlength=shp[0] * shp[1]).reshape(shp).astype(np.uint16),
        "n": len(x), "n_bldg": int(b.sum()), "n_ground": int((cls == 2).sum()),
        "class_counts": {int(k): int(v) for k, v in zip(*np.unique(cls, return_counts=True))},
    }
    np.savez_compressed(OUT / "tiles" / f"{name}.npz", **{k: v for k, v in out.items() if k in ("bldg", "surf", "nbldg")},
                        win=np.array(out["win"]))
    # ground + building points only, UTM metres
    m = (cls == 6) | (cls == 2)
    hdr = laspy.LasHeader(point_format=6, version="1.4")
    hdr.scales = [0.001, 0.001, 0.001]
    hdr.offsets = [np.floor(x0), np.floor(y0), 0]
    hdr.add_crs(CRS.from_user_input(CRS_M))
    o = laspy.LasData(hdr)
    o.x, o.y, o.z = x[m], y[m], z[m]
    o.classification = cls[m]
    o.return_number = rn[m]
    o.number_of_returns = np.asarray(las.number_of_returns)[keep][inb][m]
    o.intensity = np.asarray(las.intensity)[keep][inb][m]
    o.write(OUT / "gb" / f"{name}.laz")
    # building points for per-footprint statistics
    np.save(OUT / "bpts" / f"{name}.npy", np.column_stack([x[b], y[b], z[b]]).astype(np.float64))
    return name, {k: v for k, v in out.items() if k in ("n", "n_bldg", "n_ground", "class_counts")}


def rasters():
    for d in ("tiles", "gb", "bpts"):
        (OUT / d).mkdir(parents=True, exist_ok=True)
    paths = sorted((RAW / "lidar" / "laz").glob("*.laz"))
    todo = [p for p in paths if not (OUT / "bpts" / f"{p.stem}.npy").exists()]
    stats_p = OUT / "tile_stats.json"
    stats = json.loads(stats_p.read_text()) if stats_p.exists() else {}
    with ProcessPoolExecutor(3) as ex:
        for name, st in ex.map(process_tile, todo):
            print("tile", name, st and st["n"], flush=True)
            if st:
                stats[name] = st
            stats_p.write_text(json.dumps(stats, indent=1))
    tr, w, h, bounds = grid()
    bldg = np.full((h, w), -9999, np.float32)
    surf = np.full((h, w), -9999, np.float32)
    nb = np.zeros((h, w), np.uint32)
    for p in sorted((OUT / "tiles").glob("*.npz")):
        d = np.load(p)
        r0, r1, c0, c1 = d["win"]
        bldg[r0:r1, c0:c1] = np.maximum(bldg[r0:r1, c0:c1], d["bldg"])
        surf[r0:r1, c0:c1] = np.maximum(surf[r0:r1, c0:c1], d["surf"])
        nb[r0:r1, c0:c1] += d["nbldg"]
    # ground: the state's own 2023 bare-earth DEM tiles (ftUS), warped to the grid
    dem = np.full((h, w), np.nan, np.float32)
    for p in sorted((RAW / "lidar" / "dem").glob("*.tif")) + sorted((RAW / "lidar" / "dem").glob("*.img")):
        with rasterio.open(p) as src:
            tmp = np.full((h, w), np.nan, np.float32)
            reproject(rasterio.band(src, 1), tmp, dst_transform=tr, dst_crs=CRS_M, src_crs=CRS_CT,
                      src_nodata=src.nodata, dst_nodata=np.nan, resampling=Resampling.bilinear)
            dem = np.where(np.isnan(dem), tmp, dem)
    dem *= FT
    prof = dict(driver="GTiff", width=w, height=h, count=1, crs=CRS_M, transform=tr, compress="deflate",
                tiled=True, predictor=2)
    for nm, a, dt, nd in (("dsm_bldg", bldg, "float32", -9999), ("dsm_surf", surf, "float32", -9999),
                          ("dem", dem, "float32", np.nan), ("n_bldg", nb.astype(np.uint16), "uint16", None)):
        with rasterio.open(OUT / f"{nm}.tif", "w", dtype=dt, nodata=nd, **prof) as dst:
            dst.write(a, 1)
    print("rasters written", w, h)


RECLASS = (1, 3, 4, 5)  # unclassified and vegetation classes
MIN_ROOF_H = 2.5


def _yale_tile(path):
    """Roof points for the Yale-footprint models. The state's building class misses parts of some
    roofs (about a third of Kroon Hall is classified as high vegetation), and the state footprints,
    traced from that class, inherit the gaps. Yale's footprints are trusted instead: inside them,
    single-return points of the unclassified/vegetation classes at least 2.5 m above the bare-earth
    DEM are treated as roof. (Tree canopy mostly gives multiple returns; roofs give one.)"""
    tr, w, h, (x0, y0, x1, y1) = grid()
    las = laspy.read(path)
    cls = np.asarray(las.classification)
    keep = (cls != 7) & (cls != 18) & (np.asarray(las.withheld) == 0)
    t = Transformer.from_crs(CRS_CT, CRS_M, always_xy=True)
    x, y = t.transform(np.asarray(las.x)[keep], np.asarray(las.y)[keep])
    z = (np.asarray(las.z)[keep] * FT).astype(np.float32)
    cls, rn, nr = cls[keep], np.asarray(las.return_number)[keep], np.asarray(las.number_of_returns)[keep]
    it = np.asarray(las.intensity)[keep]
    inb = (x >= x0) & (x < x1) & (y >= y0) & (y < y1)
    x, y, z, cls, rn, nr, it = x[inb], y[inb], z[inb], cls[inb], rn[inb], nr[inb], it[inb]
    if len(x) == 0:
        return path.stem, 0, 0
    g = gpd.read_parquet(WORK / "footprints" / "yale.parquet")
    mask = features.rasterize(((geom, 1) for geom in g.geometry), out_shape=(h, w), transform=tr, fill=0,
                              dtype="uint8", all_touched=False)
    with rasterio.open(OUT / "dem.tif") as src:
        dem = src.read(1)
    col = np.clip(((x - x0) / RES).astype(np.int64), 0, w - 1)
    row = np.clip(((y1 - y) / RES).astype(np.int64), 0, h - 1)
    add = (mask[row, col] == 1) & np.isin(cls, RECLASS) & (nr == 1) & (z - dem[row, col] >= MIN_ROOF_H)
    roof = (cls == 6) | add
    m = roof | (cls == 2)
    hdr = laspy.LasHeader(point_format=6, version="1.4")
    hdr.scales = [0.001, 0.001, 0.001]
    hdr.offsets = [np.floor(x0), np.floor(y0), 0]
    hdr.add_crs(CRS.from_user_input(CRS_M))
    o = laspy.LasData(hdr)
    o.x, o.y, o.z = x[m], y[m], z[m]
    o.classification = np.where(add, 6, cls)[m]
    o.return_number, o.number_of_returns, o.intensity = rn[m], nr[m], it[m]
    o.write(OUT / "gb_yale" / f"{path.stem}.laz")
    np.save(OUT / "bpts_yale" / f"{path.stem}.npy", np.column_stack([x[roof], y[roof], z[roof]]).astype(np.float64))
    return path.stem, int((cls == 6).sum()), int(add.sum())


def yale_points():
    for d in ("gb_yale", "bpts_yale"):
        (OUT / d).mkdir(parents=True, exist_ok=True)
    paths = sorted((RAW / "lidar" / "laz").glob("*.laz"))
    tot = 0
    with ProcessPoolExecutor(3) as ex:
        for name, nb, na in ex.map(_yale_tile, paths):
            print("tile", name, "building-class", nb, "reclassified", na, flush=True)
            tot += na
    # rasters of the Yale roof-point set (max height and count per 0.5 m cell)
    tr, w, h, (x0, y0, x1, y1) = grid()
    dsm = np.full(h * w, -9999, np.float32)
    cnt = np.zeros(h * w, np.uint32)
    for p in sorted((OUT / "bpts_yale").glob("*.npy")):
        a = np.load(p)
        idx = ((y1 - a[:, 1]) / RES).astype(np.int64) * w + ((a[:, 0] - x0) / RES).astype(np.int64)
        np.maximum.at(dsm, idx, a[:, 2].astype(np.float32))
        cnt += np.bincount(idx, minlength=h * w).astype(np.uint32)
    prof = dict(driver="GTiff", width=w, height=h, count=1, crs=CRS_M, transform=tr, compress="deflate",
                tiled=True, predictor=2)
    with rasterio.open(OUT / "dsm_yale.tif", "w", dtype="float32", nodata=-9999, **prof) as dst:
        dst.write(dsm.reshape(h, w), 1)
    with rasterio.open(OUT / "n_yale.tif", "w", dtype="uint16", nodata=None, **prof) as dst:
        dst.write(np.minimum(cnt, 65535).astype(np.uint16).reshape(h, w), 1)
    print("reclassified roof points inside Yale footprints:", tot)


def footprint_stats(key):
    """Height statistics of lidar building-class points inside each footprint of a source."""
    g = gpd.read_parquet(WORK / "footprints" / f"{key}.parquet")
    tr, w, h, (x0, y0, x1, y1) = grid()
    fine = 0.25
    W, H = int((x1 - x0) / fine), int((y1 - y0) / fine)
    ftr = from_origin(x0, y1, fine, fine)
    lab = features.rasterize(((geom, i + 1) for i, geom in enumerate(g.geometry)), out_shape=(H, W),
                             transform=ftr, fill=0, dtype="int32")
    ids, zs = [], []
    yale = key == "yale" and (OUT / "n_yale.tif").exists()  # Yale footprints: building class + reclassified roof points
    for p in sorted((OUT / ("bpts_yale" if yale else "bpts")).glob("*.npy")):
        a = np.load(p)
        c = ((a[:, 0] - x0) / fine).astype(np.int64)
        r = ((y1 - a[:, 1]) / fine).astype(np.int64)
        ok = (c >= 0) & (c < W) & (r >= 0) & (r < H)
        li = lab[r[ok], c[ok]]
        m = li > 0
        ids.append(li[m] - 1)
        zs.append(a[ok, 2][m].astype(np.float32))
    ids, zs = np.concatenate(ids), np.concatenate(zs)
    order = np.lexsort((zs, ids))
    ids, zs = ids[order], zs[order]
    starts = np.searchsorted(ids, np.arange(len(g)))
    ends = np.searchsorted(ids, np.arange(len(g)), side="right")
    with rasterio.open(OUT / "dem.tif") as src:
        dem = src.read(1)
    # ground: 5th percentile of bare-earth DEM in the footprint buffered by 2 m
    glab = features.rasterize(((geom, i + 1) for i, geom in enumerate(g.geometry.buffer(2))),
                              out_shape=dem.shape, transform=tr, fill=0, dtype="int32", all_touched=True)
    rows = []
    cellarea = RES * RES
    with rasterio.open(OUT / ("n_yale.tif" if yale else "n_bldg.tif")) as src:
        nb = src.read(1)
    lab05 = features.rasterize(((geom, i + 1) for i, geom in enumerate(g.geometry)), out_shape=dem.shape,
                               transform=tr, fill=0, dtype="int32")
    cov_cells = np.bincount(lab05[(nb > 0)], minlength=len(g) + 1)[1:]
    all_cells = np.bincount(lab05.ravel(), minlength=len(g) + 1)[1:]
    go = np.argsort(glab.ravel(), kind="stable")
    gl = glab.ravel()[go]
    gs = np.searchsorted(gl, np.arange(1, len(g) + 1))
    ge = np.searchsorted(gl, np.arange(1, len(g) + 1), side="right")
    demf = dem.ravel()
    for i in range(len(g)):
        z = zs[starts[i]:ends[i]]
        dv = demf[go[gs[i]:ge[i]]]
        dv = dv[np.isfinite(dv)]
        gr = float(np.percentile(dv, 5)) if len(dv) else np.nan
        rec = {"sid": g.sid.iloc[i], "ground_m": gr, "n_pts": int(len(z)),
               "lidar_cover": float(cov_cells[i] / all_cells[i]) if all_cells[i] else 0.0}
        if len(z) >= 10:
            q = np.percentile(z, [50, 70, 90, 99])
            rec.update(z_p50=q[0], z_p70=q[1], z_p90=q[2], z_p99=q[3], z_min=float(z[0]))
        rows.append(rec)
    df = pd.DataFrame(rows)
    for k in ("p50", "p70", "p90", "p99"):
        df[f"h_{k}"] = (df[f"z_{k}"] - df["ground_m"]).round(2)
    df["h_eave"] = (df["z_min"] - df["ground_m"]).round(2)
    df.to_parquet(OUT / f"stats_{key}.parquet")
    print(key, "footprints with lidar stats:", int(df.h_p70.notna().sum()), "of", len(df),
          "median h_p70", round(float(df.h_p70.median()), 2))
    return df


def copc_subset(half=500.0, step=8):
    """A thinned COPC file of ground + building points for ~1 km2 of central campus, for the
    point-cloud overlay on the Giro3D page."""
    import pdal
    from pyproj import Transformer as T
    from .config import SITE_DATA
    cx, cy = T.from_crs(4326, CRS_M, always_xy=True).transform(-72.9285, 41.3105)
    b = (cx - half, cy - half, cx + half, cy + half)
    files = []
    for p in sorted((OUT / "gb").glob("*.laz")):
        h = laspy.open(p).header
        if h.maxs[0] >= b[0] and h.mins[0] <= b[2] and h.maxs[1] >= b[1] and h.mins[1] <= b[3]:
            files.append(str(p))
    out = SITE_DATA / "lidar" / "campus.copc.laz"
    out.parent.mkdir(parents=True, exist_ok=True)
    stages = [{"type": "readers.las", "filename": f} for f in files] + [
        {"type": "filters.merge"},
        {"type": "filters.crop", "bounds": f"([{b[0]},{b[2]}],[{b[1]},{b[3]}])"},
        {"type": "filters.decimation", "step": step},
        {"type": "writers.copc", "filename": str(out), "a_srs": CRS_M},
    ]
    n = pdal.Pipeline(json.dumps(stages)).execute()
    print("copc:", n, "points,", round(out.stat().st_size / 1e6, 1), "MB, from", len(files), "tiles")


def main(args):
    if "copc" in args:
        return copc_subset()
    if "yale" in args:
        yale_points()
        return footprint_stats("yale")
    if not args or "rasters" in args:
        rasters()
    if not args:
        yale_points()
    if not args or "stats" in args:
        for key in ("ct", "yale", "ms", "overture", "osm", "usa", "nh3d"):
            footprint_stats(key)


if __name__ == "__main__":
    main(sys.argv[1:])
