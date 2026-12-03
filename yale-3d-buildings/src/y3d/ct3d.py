"""The state's own 3D buildings (CT GIS Office / Dewberry, from the 2023 lidar), delivered as a file
geodatabase of 3D polygons: one feature per building, one planar polygon per roof plane, wall and floor.
-> data/work/footprints/ct3d.parquet (roof outline per building) and the `ct-3d` model."""
import geopandas as gpd
import mapbox_earcut as earcut
import numpy as np
import pyogrio
import shapely
from pyproj import Transformer
from shapely.geometry import box

from . import mesh
from .config import BBOX, CRS_CT, CRS_M, FT, RAW, WORK

GDB = RAW / "ct3d" / "CT_3D_Buildings_Block3_2023" / "CT_3D_Buildings_Final_Delivery.gdb"
FP = WORK / "footprints"
_UTM = Transformer.from_crs(CRS_CT, CRS_M, always_xy=True)


def read():
    """Features whose extent touches the study box, from whichever layers cover it."""
    bb = gpd.GeoSeries([box(*BBOX)], crs=4326).to_crs(CRS_CT).total_bounds
    out = []
    for name, _ in pyogrio.list_layers(GDB):
        b = pyogrio.read_info(GDB, layer=name)["total_bounds"]
        if b[0] > bb[2] or b[2] < bb[0] or b[1] > bb[3] or b[3] < bb[1]:
            continue
        df = pyogrio.read_dataframe(GDB, layer=name, bbox=tuple(bb), fid_as_index=True)
        df["sid"] = [f"{name}-{i}" for i in df.index]  # the delivery has no building id: layer + row id
        out.append(df.reset_index(drop=True))
    return gpd.GeoDataFrame(np.concatenate([d[["sid", "geometry"]].values for d in out]),
                            columns=["sid", "geometry"], geometry="geometry", crs=CRS_CT)


def _tri(ring):
    """Triangulate one planar 3D ring (n,3) by projecting along its dominant normal axis."""
    p = ring[:-1] if np.allclose(ring[0], ring[-1]) else ring
    if len(p) < 3:
        return None
    nrm = np.cross(p - p[0], np.roll(p, -1, axis=0) - p[0]).sum(axis=0)  # Newell-style normal
    if not np.any(nrm):
        return None
    ax = int(np.argmax(np.abs(nrm)))
    keep = [i for i in range(3) if i != ax]
    f = earcut.triangulate_float64(np.ascontiguousarray(p[:, keep]), np.array([len(p)], np.uint32)).reshape(-1, 3)
    if not len(f):
        return None
    nrm = nrm / np.linalg.norm(nrm)
    want = nrm if abs(nrm[2]) <= 0.2 or nrm[2] > 0 else -nrm  # walls as delivered, roofs facing up
    P = p[f]
    if np.cross(P[:, 1] - P[:, 0], P[:, 2] - P[:, 0]).sum(axis=0) @ want < 0:
        f = f[:, ::-1]
    return p, f, nrm


def build():
    g = read()
    rows, meshes, outlines = [], [], []
    for sid, geom in zip(g.sid, g.geometry):
        parts, roofs, roofz, wallp = [], [], [], []
        polys = list(geom.geoms)
        zmin = min(np.asarray(p.exterior.coords)[:, 2].min() for p in polys) * FT
        zmax = max(np.asarray(p.exterior.coords)[:, 2].max() for p in polys) * FT
        for poly in polys:
            c = np.asarray(poly.exterior.coords)
            x, y = _UTM.transform(c[:, 0], c[:, 1])
            t = _tri(np.column_stack([x, y, c[:, 2] * FT]))
            if t is None:
                continue
            p, f, nrm = t
            if abs(nrm[2]) <= 0.2:
                wallp.append((p, f, nrm))
            elif p[:, 2].max() - zmin >= 0.3:  # else a floor polygon: dropped, as in every other model
                parts.append((p, f))
                roofs.append(shapely.Polygon(p[:, :2]))
                roofz.append(p[:, 2].mean())
        n_roof = len(roofs)
        # The delivery's wall winding is not consistent. Walls are oriented away from the wall
        # footprint (the polygons enclosed by the wall traces; roofs can overhang it), and walls
        # with building on both sides face the lower roof.
        if roofs and wallp:
            cen = np.array([p.mean(axis=0)[:2] for p, _, _ in wallp])
            nxy = np.array([w[2][:2] / np.linalg.norm(w[2][:2]) for w in wallp])
            segs = []
            for (p, _, _), d in zip(wallp, nxy):
                t = p[:, :2] @ np.array([-d[1], d[0]])
                segs.append(shapely.LineString([p[t.argmin(), :2], p[t.argmax(), :2]]))
            net = shapely.union_all(shapely.set_precision(np.array(segs), 0.02))
            inner = shapely.union_all(shapely.get_parts(shapely.polygonize([net])))
            tree, rz = shapely.STRtree(roofs), np.array(roofz)
            ins, low = [], []
            for sgn in (1, -1):
                q = cen + sgn * 0.2 * nxy
                ins.append(shapely.contains_xy(inner, q[:, 0], q[:, 1]))
                z = np.full(len(wallp), -np.inf)
                qi, ri = tree.query(shapely.points(q), predicate="within")
                np.maximum.at(z, qi, rz[ri])
                low.append(z)
            flip = np.where(ins[0] != ins[1], ins[0], low[0] > low[1])
            for (p, f, _), fl in zip(wallp, flip):
                parts.append((p, f[:, ::-1] if fl else f))
        n, off = 0, []
        for p, f in parts:
            off.append((p, f + n))
            n += len(p)
        parts = off
        if not parts or not roofs:
            continue
        V = np.vstack([p for p, _ in parts])
        F = np.vstack([f for _, f in parts])
        outline = shapely.union_all(shapely.make_valid(np.array(roofs))).buffer(0.05).buffer(-0.05)
        if outline.is_empty or outline.area < 1:
            continue
        rows.append({"sid": sid, "base_m": round(zmin, 2), "height_m": round(zmax - zmin, 2),
                     "n_roof_planes": n_roof})
        outlines.append(outline)
        meshes.append((V, zmin, F))
    fp = gpd.GeoDataFrame(rows, geometry=outlines, crs=CRS_M)
    fp["area_m2"] = fp.area.round(2)
    fp.to_parquet(FP / "ct3d.parquet")
    print(f"ct3d: {len(fp)} buildings of {len(g)} features, median {int(fp.n_roof_planes.median())} roof planes")
    return fp, meshes


def model(ct):
    from .lidar import footprint_stats
    from .models import _link, _with_stats, save
    fp, meshes = build()
    footprint_stats("ct3d")
    g = _link(_with_stats("ct3d"), ct)
    g = g.merge(ct[["bldg_id", "name"] + [c for c in ct.columns if c.startswith("src_")]], on="bldg_id", how="left")
    order = {s: i for i, s in enumerate(fp.sid)}
    out = []
    for s in g.sid:
        V, zmin, F = meshes[order[s]]
        xy = shapely.get_coordinates(mesh.to_local(shapely.points(V[:, :2])))
        out.append((np.column_stack([xy, V[:, 2] - zmin]), F))
    g["height_missing"] = False
    g["height_from"] = "state 3D building model (top of roof above its own base)"
    g["lidar_h_p70"] = g["h_p70"]
    save("ct-3d", g.drop(columns=[c for c in g.columns if c.startswith("z_")]), out)
