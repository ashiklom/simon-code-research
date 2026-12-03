"""Build the 3D building models. Each model is saved as
  data/work/models/<model>.npz   V (unshared verts, local ENU metres, z=0 at the building's
                                 ground), N (normals), FID (per-vertex row in the feature table)
  data/work/models/<model>.parquet  one row per feature, with all source attributes
"""
import sys

import geopandas as gpd
import numpy as np
import pandas as pd
import rasterio
import shapely
from scipy import ndimage
from scipy.spatial import Delaunay

from . import mesh
from .config import WORK
from .footprints import best_overlap
from .lidar import OUT as LID

FP = WORK / "footprints"
OUT = WORK / "models"
MISSING_H = 0.3  # slab height drawn when a source has no height for a building

MODELS = {
    "ct-lod1": "CT footprints + lidar height (LoD1)",
    "ct-lod12": "CT footprints, roofer LoD1.2",
    "ct-lod13": "CT footprints, roofer LoD1.3",
    "ct-lod22": "CT footprints, roofer LoD2.2",
    "ct-dsm": "CT footprints + lidar surface mesh (Yale buildings)",
    "ct-3d": "CT GIS Office 3D buildings (state product)",
    "yale-lod1": "Yale footprints + lidar height (LoD1)",
    "yale-lod12": "Yale footprints, roofer LoD1.2",
    "yale-lod13": "Yale footprints, roofer LoD1.3",
    "yale-lod22": "Yale footprints, roofer LoD2.2",
    "yale-dsm": "Yale footprints + lidar surface mesh",
    "nh3d": "City of New Haven roof segments",
    "ms": "Microsoft footprints + ML height",
    "overture": "Overture footprints + height",
    "osm": "OpenStreetMap footprints + tags",
    "usa": "USA Structures footprints + height",
}


def _smooth(V, F):
    """Indexed mesh with area-weighted vertex normals."""
    P = V[F]
    fn = np.cross(P[:, 1] - P[:, 0], P[:, 2] - P[:, 0])
    N = np.zeros_like(V)
    for k in range(3):
        np.add.at(N, F[:, k], fn)
    ln = np.linalg.norm(N, axis=1, keepdims=True)
    return V, N / np.where(ln > 0, ln, 1), F


def save(model, feats, meshes):
    """feats: DataFrame (one row per feature); meshes: list aligned with feats, each either
    (V, F) (flat shaded, vertices unshared) or {"smooth": (V, F), "flat": (V, F)}."""
    OUT.mkdir(parents=True, exist_ok=True)
    Vs, Ns, IDs, Fs, ntri, vol, n = [], [], [], [], [], [], 0
    for i, m in enumerate(meshes):
        parts = m if isinstance(m, dict) else {"flat": m}
        t = 0
        v = 0.0
        for kind, (V, F) in parts.items():
            if not len(F):
                continue
            v += mesh.volume(V, F)
            P, N, F2 = _smooth(V, F) if kind == "smooth" else mesh.face_normals_unshared(V, F)
            Vs.append(P)
            Ns.append(N)
            Fs.append(F2 + n)
            IDs.append(np.full(len(P), i, np.uint32))
            n += len(P)
            t += len(F2)
        ntri.append(t)
        vol.append(v)
    feats = feats.reset_index(drop=True).copy()
    feats["fid"] = np.arange(len(feats))
    feats["n_tri"] = ntri
    feats["volume_m3"] = np.round(vol, 1)
    V, N, FID, F = np.vstack(Vs), np.vstack(Ns), np.concatenate(IDs), np.vstack(Fs)
    # weld identical (feature, position, normal) vertices: flat-shaded faces of one plane
    # share their corners, which roughly halves the vertex count
    key = np.column_stack([FID, np.round(V * 1000), np.round(N * 127)]).astype(np.int64)
    _, first, inv = np.unique(key, axis=0, return_index=True, return_inverse=True)
    V, N, FID, F = V[first], N[first], FID[first], inv.ravel()[F]
    n = len(V)
    np.savez(OUT / f"{model}.npz", V=V.astype(np.float32), N=N.astype(np.float32), FID=FID,
             F=F.astype(np.uint32))
    pd.DataFrame(feats.drop(columns=[c for c in feats.columns if c == "geometry"])).to_parquet(
        OUT / f"{model}.parquet")
    print(f"{model}: {len(feats)} features, {sum(ntri):,} triangles, {n:,} vertices")


def _local_centroids(g):
    c = mesh.to_local(g.geometry.centroid.values)
    return shapely.get_x(c).round(2), shapely.get_y(c).round(2)


def _with_stats(key):
    g = gpd.read_parquet(FP / f"{key}.parquet")
    st = pd.read_parquet(LID / f"stats_{key}.parquet")
    g = g.merge(st, on="sid", how="left")
    g["cx"], g["cy"] = _local_centroids(g)
    return g


def _link(g, ct):
    """Attach the canonical bldg_id of the CT building each source polygon overlaps most."""
    m = best_overlap(g, ct, ["bldg_id"])
    g["bldg_id"] = g["sid"].map(m["bldg_id"])
    return g


def extruded(model, key, ct):
    g = _with_stats(key)
    if key == "ct":
        g = g.merge(ct[["sid", "bldg_id", "name"]].rename(columns={"name": "cname"}), on="sid")
        g["name"] = g["cname"]
        g = g.drop(columns="cname")
    else:
        g = _link(g, ct)
    if key in ("ct", "yale"):
        g["height_m"] = g["h_p70"]
        g["height_from"] = np.where(g["h_p70"].notna(), "2023 lidar, 70th percentile of building points", None)
    g["height_missing"] = ~(g["height_m"] > 0)
    h = g["height_m"].where(~g["height_missing"], MISSING_H)
    loc = mesh.to_local(g.geometry.values)
    meshes = [mesh.extrude(p, hh) for p, hh in zip(loc, h)]
    g["lidar_h_p70"] = g["h_p70"]
    save(model, g.drop(columns=[c for c in g.columns if c.startswith("z_")]), meshes)


def nh3d(ct):
    g = _link(_with_stats("nh3d"), ct)
    loc = mesh.to_local(g.geometry.values)
    meshes = []
    for p, form, h, e in zip(loc, g["src_ROOFFORM"], g["height_m"], g["eave_m"]):
        h = max(float(h), MISSING_H)
        if form in ("Gable", "Hip") and np.isfinite(e) and 0 < e < h:
            meshes.append(mesh.gable(p, float(e), h, hip=form == "Hip"))
        else:
            meshes.append(mesh.extrude(p, h))
    g["height_missing"] = False
    g["lidar_h_p70"] = g["h_p70"]
    save("nh3d", g.drop(columns=[c for c in g.columns if c.startswith("z_")]), meshes)


def dsm_mesh(ct, step=1.0, key="ct"):
    """Lidar surface model per building: building-class max-height raster (0.5 m), gap-filled,
    sampled on a `step` grid inside the footprint plus the densified outline, Delaunay
    triangulated; walls dropped from the outline to the ground. Yale buildings only (the mesh
    is ~100x heavier than LoD1)."""
    if key == "ct":
        g = _with_stats("ct")
        g = g.merge(ct[["sid", "bldg_id", "name", "is_yale"]].rename(columns={"name": "cname"}), on="sid")
        g["name"] = g["cname"]
        g = g[g.is_yale & g.h_p70.notna()].drop(columns=["cname"]).reset_index(drop=True)
    else:  # Yale's own footprints, with the Yale roof-point raster (building class + reclassified points)
        g = _link(_with_stats("yale"), ct)
        g = g[g.h_p70.notna()].reset_index(drop=True)
    with rasterio.open(LID / ("dsm_bldg.tif" if key == "ct" else "dsm_yale.tif")) as src:
        dsm = src.read(1)
        tr = src.transform
    bad = dsm < -9000
    # fill no-data cells with the nearest building-class value
    idx = ndimage.distance_transform_edt(bad, return_distances=False, return_indices=True)
    dsm = dsm[tuple(idx)]
    dsm = ndimage.median_filter(dsm, size=3)

    def sample(xy_utm):
        c = ((xy_utm[:, 0] - tr.c) / tr.a - 0.5)
        r = ((xy_utm[:, 1] - tr.f) / tr.e - 0.5)
        return ndimage.map_coordinates(dsm, [r, c], order=1, mode="nearest")

    inv = mesh.Transformer.from_crs(mesh.LOCAL, mesh.CRS_M, always_xy=True)
    meshes = []
    for poly_utm, ground in zip(g.geometry, g.ground_m):
        poly = mesh.to_local(poly_utm).simplify(0.2)
        if poly.geom_type != "Polygon" or poly.area < 4:
            meshes.append(mesh.extrude(poly, 3.0))
            continue
        dense = shapely.segmentize(poly, step)
        inner = poly.buffer(-0.6)

        def zf(xy, _inner=inner, _g=ground):
            # outline points take the height just inside the footprint (the raster cell on the
            # outline itself is often a wall/ground mix)
            pts = shapely.points(xy)
            if not _inner.is_empty:
                out = ~shapely.contains(_inner, pts)
                if out.any():
                    near = shapely.get_coordinates(shapely.shortest_line(pts[out], _inner))[1::2]
                    xy = xy.copy()
                    xy[out] = near
            u = np.column_stack(inv.transform(xy[:, 0], xy[:, 1]))
            return np.maximum(sample(u) - _g, 0.5)

        b = shapely.get_coordinates(dense)
        x0, y0, x1, y1 = poly.bounds
        gx, gy = np.meshgrid(np.arange(x0 + step / 2, x1, step), np.arange(y0 + step / 2, y1, step))
        gp = np.column_stack([gx.ravel(), gy.ravel()])
        if len(gp):
            gp = gp[shapely.contains(poly.buffer(-step * 0.4), shapely.points(gp))]
        pts = np.unique(np.vstack([b, gp]).round(3), axis=0)
        try:
            tri = Delaunay(pts).simplices
        except Exception:
            meshes.append(mesh.extrude(poly, 3.0))
            continue
        cen = pts[tri].mean(axis=1)
        tri = tri[shapely.contains(poly, shapely.points(cen))]
        # consistent upward orientation
        P = pts[tri]
        a, b = P[:, 1] - P[:, 0], P[:, 2] - P[:, 0]
        cw = (a[:, 0] * b[:, 1] - a[:, 1] * b[:, 0]) < 0
        tri[cw] = tri[cw][:, ::-1]
        top = (np.column_stack([pts, zf(pts)]), tri)
        meshes.append({"smooth": top, "flat": mesh.walls(dense, zf)})
    g["height_m"] = g["h_p70"]
    g["height_from"] = "2023 lidar surface (1 m sampling)"
    g["height_missing"] = False
    g["lidar_h_p70"] = g["h_p70"]
    save(f"{key}-dsm", g.drop(columns=[c for c in g.columns if c.startswith("z_")]), meshes)


def main(args):
    ct = gpd.read_parquet(FP / "buildings.parquet")
    todo = args or ["ct-lod1", "yale-lod1", "ms", "overture", "osm", "usa", "nh3d", "ct-dsm", "yale-dsm", "ct-3d"]
    for m in todo:
        if m == "ct-lod1":
            extruded("ct-lod1", "ct", ct)
        elif m == "yale-lod1":
            extruded("yale-lod1", "yale", ct)
        elif m in ("ms", "overture", "osm", "usa"):
            extruded(m, m, ct)
        elif m == "nh3d":
            nh3d(ct)
        elif m == "ct-dsm":
            dsm_mesh(ct)
        elif m == "yale-dsm":
            dsm_mesh(ct, key="yale")
        elif m == "ct-3d":
            from . import ct3d
            ct3d.model(ct)


if __name__ == "__main__":
    main(sys.argv[1:])
