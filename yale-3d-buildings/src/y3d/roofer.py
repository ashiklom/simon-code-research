"""LoD1.2 / 1.3 / 2.2 reconstruction with 3DBAG's roofer (https://github.com/3DBAG/roofer),
run from its Docker image, and conversion of its CityJSONSeq output to our mesh models."""
import json
import subprocess
import sys

import geopandas as gpd
import mapbox_earcut as earcut
import numpy as np
import pandas as pd

from . import mesh
from .config import WORK
from .models import _link, _local_centroids, save

IMAGE = "3dgi/roofer@sha256:d935fafb7a1dab3a85555bc7db89416b5613b010f384bf0b28782a9bbb3ce421"  # v1.1.0-beta.2
R = WORK / "roofer"


def run(key="ct"):
    """key 'ct': state footprints + building-class points. key 'yale': Yale's footprints + the
    Yale roof-point set (building class plus reclassified roof points, see lidar._yale_tile)."""
    R.mkdir(parents=True, exist_ok=True)
    if key == "ct":
        b = gpd.read_parquet(WORK / "footprints" / "buildings.parquet")[["bldg_id", "geometry"]]
        idc, pts, out = "bldg_id", "gb", R / "out"
    else:
        b = gpd.read_parquet(WORK / "footprints" / "yale.parquet")[["sid", "geometry"]]
        idc, pts, out = "sid", "gb_yale", R / "out_yale"
    b.to_file(R / f"{key}.gpkg", layer=key, driver="GPKG")
    out.mkdir(exist_ok=True)
    for p in out.glob("*.jsonl"):
        p.unlink()
    subprocess.run(["docker", "run", "--rm", "-v", f"{WORK / 'lidar' / pts}:/pc:ro", "-v", f"{R}:/w", IMAGE,
                    "--lod12", "--lod13", "--lod22", "--id-attribute", idc, "-j", "4",
                    "/pc", f"/w/{key}.gpkg", f"/w/{out.name}"], check=True)


def tri_polygon(rings):
    """Triangulate a planar 3D polygon (list of rings of xyz) -> (V, F)."""
    pts = np.vstack(rings)
    if len(pts) < 3:
        return None
    # Newell normal, then project to the dominant plane
    ext = rings[0]
    nrm = np.zeros(3)
    for i in range(len(ext)):
        a, b = ext[i], ext[(i + 1) % len(ext)]
        nrm += np.cross(a, b)
    ax = int(np.argmax(np.abs(nrm)))
    if abs(nrm[ax]) < 1e-9:
        return None
    keep = [i for i in range(3) if i != ax]
    p2 = pts[:, keep].astype(np.float64)
    ends = np.cumsum([len(r) for r in rings]).astype(np.uint32)
    f = earcut.triangulate_float64(p2, ends).reshape(-1, 3)
    if not len(f):
        return None
    # earcut output winding follows the 2D projection; flip to match the 3D normal
    a, b, c = pts[f[:, 0]], pts[f[:, 1]], pts[f[:, 2]]
    flip = np.einsum("ij,j->i", np.cross(b - a, c - a), nrm) < 0
    f[flip] = f[flip][:, ::-1]
    return pts, f


def convert(key="ct"):
    files = sorted((R / ("out" if key == "ct" else "out_yale")).glob("*.city.jsonl"))
    ct = gpd.read_parquet(WORK / "footprints" / "buildings.parquet")
    st = pd.read_parquet(WORK / "lidar" / f"stats_{key}.parquet")
    src = gpd.read_parquet(WORK / "footprints" / f"{key}.parquet")  # the layer's own columns, kept as src_*
    if key == "ct":
        base = ct[["sid", "bldg_id", "name", "area_m2", "geometry"]]
        idc = "bldg_id"
    else:
        base = _link(src[["sid", "name", "area_m2", "geometry"]].copy(), ct)
        idc = "sid"
    base = base.merge(st, on="sid", how="left").merge(
        src[["sid"] + [c for c in src.columns if c.startswith("src_")]], on="sid", how="left")
    base["cx"], base["cy"] = _local_centroids(base)
    base = base.set_index(idc)
    lods = {"1.2": f"{key}-lod12", "1.3": f"{key}-lod13", "2.2": f"{key}-lod22"}
    meshes = {k: {} for k in lods}
    attrs = {}
    for fp in files:
        with open(fp) as f:
            meta = json.loads(f.readline())
            sc, tl = np.array(meta["transform"]["scale"]), np.array(meta["transform"]["translate"])
            for line in f:
                d = json.loads(line)
                V = np.array(d["vertices"], float) * sc + tl
                # UTM -> local frame (x, y); z stays in metres NAVD88 until the ground is subtracted
                x, y = mesh._T.transform(V[:, 0], V[:, 1])
                V = np.column_stack([x, y, V[:, 2]])
                bid = d["id"]
                a = d["CityObjects"][bid]["attributes"]
                attrs[bid] = a
                g0 = a.get("rf_h_ground", 0.0)
                parts = {k: [] for k in lods}
                for oid, o in d["CityObjects"].items():
                    if o["type"] != "BuildingPart":
                        continue
                    for g in o["geometry"]:
                        if g["lod"] not in lods or g["type"] != "Solid":
                            continue
                        sem = g.get("semantics", {})
                        stypes = [s["type"] for s in sem.get("surfaces", [])]
                        vals = sem.get("values", [[None] * len(sh) for sh in g["boundaries"]])
                        for shell, sv in zip(g["boundaries"], vals):
                            for surf, si in zip(shell, sv):
                                if si is not None and stypes[si] == "GroundSurface":
                                    continue
                                rings = [V[np.array(r)] - [0, 0, g0] for r in surf if len(r) >= 3]
                                if not rings:
                                    continue
                                t = tri_polygon(rings)
                                if t:
                                    parts[g["lod"]].append(t)
                for k in lods:
                    meshes[k][bid] = mesh.merge(parts[k])
    A = pd.DataFrame.from_dict(attrs, orient="index").drop(columns=[idc])
    A.index.name = idc
    A.to_parquet(R / ("attributes.parquet" if key == "ct" else "attributes_yale.parquet"))
    for lod, model in lods.items():
        feats = base.join(A, how="left").reset_index()
        feats["height_m"] = (feats["rf_h_roof_70p"] - feats["rf_h_ground"]).round(2) if lod != "2.2" else \
            (feats["rf_h_roof_max"] - feats["rf_h_ground"]).round(2)
        feats["height_from"] = f"roofer LoD{lod} from 2023 lidar" + ("" if lod != "2.2" else " (height = highest roof point)")
        feats["height_missing"] = feats["rf_success"] != True  # noqa: E712
        feats["lidar_h_p70"] = feats["h_p70"]
        ms = [meshes[lod].get(b, (np.zeros((0, 3)), np.zeros((0, 3), int))) for b in feats[idc]]
        save(model, feats.drop(columns=["geometry"] + [c for c in feats.columns if c.startswith("z_")]), ms)


if __name__ == "__main__":
    args = sys.argv[1:]
    for k in [a for a in args if a in ("ct", "yale")] or ["ct", "yale"]:
        if "run" in args:
            run(k)
        convert(k)
