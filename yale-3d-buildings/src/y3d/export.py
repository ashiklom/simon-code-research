"""Export models to web formats under site/public/data/ and record sizes/timings.

  tiles3d/<model>/      3D Tiles 1.1: tileset.json + GLB tiles with EXT_mesh_features and
                        EXT_structural_metadata; tileset_utm.json is the same content with a
                        UTM 18N root transform (for engines that work in a projected CRS)
  b3dm/<model>/         3D Tiles 1.0: b3dm tiles with batch tables
  glb/<model>.glb       one glTF for the whole model
  geojson/<model>.geojson  footprints + height (for 2.5D extrusion renderers)
  features/<model>.json    full per-feature attribute table (looked up by fid on click)
  attributes.json          canonical per-building attributes keyed by bldg_id
  manifest.json            model list, origin, formats
"""
import gzip
import json
import shutil
import subprocess
import sys
import zipfile
import time

import geopandas as gpd
import numpy as np
import pandas as pd

from . import gltf
from .config import BBOX, ORIGIN_LAT, ORIGIN_LON, RESULTS, ROOT, SITE_DATA, WORK
from .models import MODELS

MOD = WORK / "models"
FP = WORK / "footprints"
CELL = 600.0  # tile size in metres
CORE = ["fid", "bldg_id", "name", "height_m"]  # embedded natively in every format
COLORS = {"ct-lod1": "#4c78a8", "ct-lod12": "#72b7b2", "ct-lod13": "#54a24b", "ct-lod22": "#e45756",
          "ct-dsm": "#b279a2", "ct-3d": "#e8739a", "yale-lod1": "#00356b", "yale-lod12": "#286dc0", "yale-lod13": "#2f9e8f",
          "yale-lod22": "#c2410c", "yale-dsm": "#7e3f98", "nh3d": "#f58518", "ms": "#eeca3b",
          "overture": "#9d755d", "osm": "#7fb069", "usa": "#bab0ac"}
# which source footprints + height column draw each model in 2.5D renderers
FOOT = {"ct-lod1": "ct", "ct-lod12": "ct", "ct-lod13": "ct", "ct-lod22": "ct", "ct-dsm": "ct", "ct-3d": "ct3d",
        "yale-lod1": "yale", "yale-lod12": "yale", "yale-lod13": "yale", "yale-lod22": "yale", "yale-dsm": "yale", "nh3d": "nh3d", "ms": "ms", "overture": "overture", "osm": "osm", "usa": "usa"}


def clean(v):
    if v is None:
        return None
    if isinstance(v, (float, np.floating)):
        return None if not np.isfinite(v) else round(float(v), 3)
    if isinstance(v, (np.integer,)):
        return int(v)
    if isinstance(v, (np.bool_,)):
        return bool(v)
    if isinstance(v, (pd.Timestamp,)):
        return str(v)
    if v is pd.NA or v is pd.NaT:
        return None
    return v


def load(model):
    d = np.load(MOD / f"{model}.npz")
    f = pd.read_parquet(MOD / f"{model}.parquet")
    return d["V"], d["N"], d["FID"], d["F"], f


def tile_split(V, FID, F, feats):
    """Group features into CELL-sized tiles by centroid; yields (key, feature rows, vertex
    mask->subset arrays)."""
    tx = np.floor(feats["cx"].values / CELL).astype(int)
    ty = np.floor(feats["cy"].values / CELL).astype(int)
    tri_f = FID[F[:, 0]]
    for key in sorted(set(zip(tx, ty))):
        rows = np.where((tx == key[0]) & (ty == key[1]))[0]
        local = np.full(len(feats), -1, np.int64)
        local[rows] = np.arange(len(rows))
        tsel = local[tri_f] >= 0
        if not tsel.any():
            continue
        Ft = F[tsel]
        used, inv = np.unique(Ft, return_inverse=True)
        yield key, rows, used, inv.reshape(-1, 3)


def table_for(feats, rows):
    t = {}
    for c in CORE:
        vals = [clean(v) for v in feats[c].values[rows]]
        if c == "fid":
            vals = [int(v) for v in vals]
        elif c == "height_m":
            vals = [None if v is None else float(v) for v in vals]
        else:
            vals = ["" if v is None else str(v) for v in vals]
        t[c] = vals
    return t


B3DM_ON_SITE = ("ct-lod1", "ct-lod22", "nh3d")
OFFSITE = WORK / "formats"


def export_tiles(model, V, N, FID, F, feats):
    out = {}
    for fmt in ("tiles3d", "b3dm"):
        # every model is written and measured in both versions, but only a few b3dm copies are
        # published: the geometry is byte-for-byte the same as in the 1.1 tiles
        d = (SITE_DATA if fmt == "tiles3d" or model in B3DM_ON_SITE else OFFSITE) / fmt / model
        shutil.rmtree(d, ignore_errors=True)
        d.mkdir(parents=True)
        t0 = time.time()
        children = []
        for key, rows, used, Fl in tile_split(V, FID, F, feats):
            Vt, Nt = V[used], N[used]
            local = np.full(len(feats), 0, np.int64)
            local[rows] = np.arange(len(rows))
            ids = local[FID[used]]
            lo, hi = Vt.min(axis=0), Vt.max(axis=0)
            c = ((lo + hi) / 2).astype(float)
            half = np.maximum((hi - lo) / 2, 0.5).astype(float)
            tbl = table_for(feats, rows)
            idx = None if (len(Fl) * 3 == len(Vt) and (Fl.ravel() == np.arange(len(Vt))).all()) else Fl
            name = f"{key[0]}_{key[1]}"
            if fmt == "tiles3d":
                (d / f"{name}.glb").write_bytes(gltf.build_glb(Vt, Nt, ids, tbl, center=c, F=idx))
                uri = f"{name}.glb"
            else:
                (d / f"{name}.b3dm").write_bytes(gltf.build_b3dm(Vt, Nt, ids, tbl, center=c, F=idx))
                uri = f"{name}.b3dm"
            children.append({
                "boundingVolume": {"box": [*c, half[0], 0, 0, 0, half[1], 0, 0, 0, half[2]]},
                "geometricError": 0, "content": {"uri": uri}})
        lo, hi = V.min(axis=0).astype(float), V.max(axis=0).astype(float)
        c, half = (lo + hi) / 2, (hi - lo) / 2
        root = {"boundingVolume": {"box": [*c, half[0], 0, 0, 0, half[1], 0, 0, 0, half[2]]},
                "geometricError": 200, "refine": "ADD", "children": children}
        ts = {"asset": {"version": "1.1" if fmt == "tiles3d" else "1.0"}, "geometricError": 500,
              "root": dict(root, transform=gltf.enu_to_ecef())}
        (d / "tileset.json").write_text(json.dumps(ts))
        ts["root"] = dict(root, transform=gltf.enu_to_utm())
        (d / "tileset_utm.json").write_text(json.dumps(ts))
        out[fmt] = {"seconds": round(time.time() - t0, 2), **dir_size(d, exclude="tileset_utm.json")}
    return out


def dir_size(path, exclude=None):
    files = [p for p in ([path] if path.is_file() else path.rglob("*")) if p.is_file() and p.name != exclude]
    raw = sum(p.stat().st_size for p in files)
    gz = sum(len(gzip.compress(p.read_bytes(), 6)) for p in files)
    return {"files": len(files), "bytes": raw, "gzip_bytes": gz}


def export_i3s(model):
    """3D Tiles -> I3S with loaders.gl tile-converter 4.5.5 (uncompressed geometry: its Draco
    worker does not load under Node 22), then unpack the SLPK into a static, REST-shaped tree:
    <model>/SceneServer/layers/0/{index.html, nodepages/0, nodes/N/geometries/0, ...}.
    'index.html' holds JSON: on a static host a request for .../layers/0 is answered with that
    directory's index.html, which is how the extension-less I3S resource URLs are satisfied."""
    work = WORK / "i3s"
    work.mkdir(parents=True, exist_ok=True)
    slpk = work / f"{model}.slpk"
    slpk.unlink(missing_ok=True)
    t0 = time.time()
    r = subprocess.run(["npx", "tile-converter", "--input-type", "3DTILES", "--tileset",
                        str(SITE_DATA / "tiles3d" / model / "tileset.json"), "--name", model,
                        "--output", str(work), "--metadata-class", "building", "--no-draco", "--quiet"],
                       cwd=ROOT / "tools", capture_output=True, text=True)
    if not slpk.exists():
        raise RuntimeError(f"tile-converter failed for {model}: {r.stdout[-500:]} {r.stderr[-500:]}")
    secs = round(time.time() - t0, 2)
    out = SITE_DATA / "i3s" / model
    shutil.rmtree(out, ignore_errors=True)
    lyr = out / "SceneServer" / "layers" / "0"
    z = zipfile.ZipFile(slpk)

    def rd(n):
        b = z.read(n)
        return gzip.decompress(b) if b[:2] == b"\x1f\x8b" else b

    layer = json.loads(rd("3dSceneLayer.json.gz"))
    pages = {n: json.loads(rd(n)) for n in z.namelist() if n.startswith("nodepages/")}
    # The converter turns ellipsoidal heights into geoid (EGM2008) heights, which lifts the
    # buildings ~30 m off the flat z=0 ground used by every other format here: shift back.
    ts = json.loads((SITE_DATA / "tiles3d" / model / "tileset.json").read_text())
    dz = pages["nodepages/0.json.gz"]["nodes"][0]["obb"]["center"][2] - ts["root"]["boundingVolume"]["box"][2]
    for pg in pages.values():
        for n in pg["nodes"]:
            n["obb"]["center"][2] -= dz
    for k in ("zmin", "zmax"):
        if k in layer.get("fullExtent", {}):
            layer["fullExtent"][k] -= dz
    # converter quirk: baseColorFactor is written 0-255 (spec: 0-1) and metallic 1
    for md in layer.get("materialDefinitions", []):
        pbr = md.setdefault("pbrMetallicRoughness", {})
        pbr["baseColorFactor"] = [1, 1, 1, 1]
        pbr["metallicFactor"] = 0
    for n in z.namelist():
        if n in ("3dSceneLayer.json.gz", "metadata.json") or n.startswith(("nodepages/", "@")) or "3dNodeIndexDocument" in n:
            continue
        # every resource becomes <path>/index.html: clients ask for .../geometries/0 or
        # .../geometries/0/ (Cesium), and a static host answers both from the directory index
        dst = lyr / n.replace(".bin.gz", "").replace(".json.gz", "").replace(".bin", "").replace(".json", "") / "index.html"
        dst.parent.mkdir(parents=True, exist_ok=True)
        dst.write_bytes(rd(n))
    for n, pg in pages.items():
        dst = lyr / n.replace(".json.gz", "") / "index.html"  # some clients ask for nodepages/0/
        dst.parent.mkdir(parents=True, exist_ok=True)
        dst.write_text(json.dumps(pg, separators=(",", ":")))
    (lyr / "index.html").write_text(json.dumps(layer, separators=(",", ":")))
    (out / "SceneServer" / "index.html").write_text(json.dumps(
        {"serviceName": model, "name": model, "currentVersion": 10.7, "serviceVersion": "1.8",
         "supportedBindings": ["REST"], "layers": [layer]}, separators=(",", ":")))
    return {"seconds": secs, **dir_size(out), "slpk_bytes": slpk.stat().st_size, "geoid_shift_m": round(dz, 3)}


def export_model(model):
    V, N, FID, F, feats = load(model)
    sizes = export_tiles(model, V, N, FID, F, feats)
    # single GLB
    t0 = time.time()
    p = OFFSITE / "glb" / f"{model}.glb"  # measured, not published: no viewer page loads it
    p.parent.mkdir(parents=True, exist_ok=True)
    idx = None if (len(F) * 3 == len(V) and (F.ravel() == np.arange(len(V))).all()) else F
    p.write_bytes(gltf.build_glb(V, N, FID, table_for(feats, np.arange(len(feats))), F=idx))
    sizes["glb"] = {"seconds": round(time.time() - t0, 2), **dir_size(p)}
    # feature table
    drop = {"cx", "cy", "z_min"}
    cols = [c for c in feats.columns if c not in drop]
    p = SITE_DATA / "features" / f"{model}.json"
    p.parent.mkdir(parents=True, exist_ok=True)
    rows = [[clean(v) for v in r] for r in feats[cols].itertuples(index=False, name=None)]
    p.write_text(json.dumps({"columns": cols, "rows": rows}, separators=(",", ":"), default=str))
    sizes["features_json"] = dir_size(p)
    # footprints for 2.5D renderers
    t0 = time.time()
    g = gpd.read_parquet(FP / f"{FOOT[model]}.parquet")[["sid", "geometry"]]
    g = g.merge(feats[["sid", "fid", "bldg_id", "name", "height_m", "height_missing"]], on="sid")
    g["height_m"] = g["height_m"].where(~g["height_missing"], 0.3).round(2)
    g = g.drop(columns="sid").to_crs(4326)
    g["geometry"] = g.geometry.set_precision(1e-7)
    p = SITE_DATA / "geojson" / f"{model}.geojson"
    p.parent.mkdir(parents=True, exist_ok=True)
    g.to_file(p, driver="GeoJSON", COORDINATE_PRECISION=7)
    sizes["geojson"] = {"seconds": round(time.time() - t0, 2), **dir_size(p)}
    # vector tiles of the same footprints (tippecanoe -> PMTiles), z12-16, nothing dropped
    t0 = time.time()
    pm = SITE_DATA / "pmtiles" / f"{model}.pmtiles"
    pm.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(["tippecanoe", "-q", "-f", "-o", str(pm), "-l", "buildings", "-Z12", "-z16",
                    "--no-feature-limit", "--no-tile-size-limit", "--no-tiny-polygon-reduction", str(p)],
                   check=True)
    sizes["pmtiles"] = {"seconds": round(time.time() - t0, 2), **dir_size(pm)}
    has_i3s = not model.endswith("-dsm")  # unindexed I3S geometry for the 1.3M-triangle mesh would be >100 MB
    if has_i3s:
        sizes["i3s"] = export_i3s(model)
    info = {"id": model, "i3s": has_i3s, "b3dm": model in B3DM_ON_SITE, "title": MODELS[model], "color": COLORS[model], "features": int(len(feats)),
            "triangles": int(len(F)), "vertices": int(len(V)),
            "with_height": int((~feats["height_missing"]).sum()),
            "extrudable": not model.endswith(("-lod12", "-lod13", "-lod22", "-dsm"))}
    print(model, {k: round(v["bytes"] / 1e6, 2) for k, v in sizes.items()})
    return info, sizes


def export_attributes():
    b = gpd.read_parquet(FP / "buildings.parquet")
    st = pd.read_parquet(WORK / "lidar" / "stats_ct.parquet")
    b = pd.DataFrame(b.drop(columns="geometry")).merge(st, on="sid", how="left")
    extra = pd.read_csv(ROOT / "yale_attributes.csv", dtype=str)
    out = {}
    for r in b.to_dict("records"):
        a = {
            "name": r["name"], "address": r["address"], "is_yale": bool(r["is_yale"]),
            "footprint_area_m2": r["area_m2"],
            "ct": {k[4:]: r[k] for k in r if k.startswith("src_")},
            "yale": {"facid": r["yale_facid"], "name": r["yale_name"], "abbrev": r["yale_abbrev"],
                     "address": r["yale_address"], "type": r["yale_type"], "keywords": r["yale_keywords"],
                     "accessible": r["yale_accessible"],
                     "facilities": json.loads(r["yale_facilities"]) if isinstance(r["yale_facilities"], str) else []},
            "osm": {k[4:]: r[k] for k in r if k.startswith("osm_")},
            "usa_structures": {k[4:]: r[k] for k in r if k.startswith("usa_")},
            "lidar": {"ground_elev_m": r["ground_m"], "height_p50_m": r["h_p50"], "height_p70_m": r["h_p70"],
                      "height_p90_m": r["h_p90"], "height_p99_m": r["h_p99"], "building_points": r["n_pts"],
                      "coverage": r["lidar_cover"]},
        }
        # user-supplied attributes: rows keyed by bldg_id, or by yale_facid (applied to every
        # building that contains that facility)
        facids = {str(f["facid"]) for f in a["yale"]["facilities"] if f["facid"] is not None}
        if pd.notna(r["yale_facid"]):
            facids.add(str(int(r["yale_facid"])))
        m = extra[(extra.bldg_id == r["bldg_id"]) | extra.yale_facid.isin(facids)]
        if len(m):
            a["yale_extra"] = dict(zip(m.attribute, m.value))

        def scrub(o):
            if isinstance(o, dict):
                o = {k: scrub(v) for k, v in o.items()}
                return {k: v for k, v in o.items() if v not in (None, {}, [])}
            if isinstance(o, list):
                return [scrub(v) for v in o]
            return clean(o)
        out[r["bldg_id"]] = scrub(a)
    p = SITE_DATA / "attributes.json"
    p.write_text(json.dumps(out, separators=(",", ":"), default=str))
    print("attributes.json", round(p.stat().st_size / 1e6, 2), "MB,", len(out), "buildings")


def main(args):
    SITE_DATA.mkdir(parents=True, exist_ok=True)
    RESULTS.mkdir(exist_ok=True)
    models = [m for m in MODELS if (MOD / f"{m}.npz").exists() and (not args or m in args)]
    mp = SITE_DATA / "manifest.json"
    sp = RESULTS / "format_sizes.json"
    man = json.loads(mp.read_text()) if mp.exists() else {"models": []}
    sizes = json.loads(sp.read_text()) if sp.exists() else {}
    infos = {m["id"]: m for m in man["models"]}
    for m in models:
        infos[m], s = export_model(m)
        sizes.setdefault(m, {}).update(s)
    export_attributes()
    man = {"origin": {"lon": ORIGIN_LON, "lat": ORIGIN_LAT}, "bbox": BBOX, "crs_projected": "EPSG:6347",
           "utm_origin": gltf.enu_to_utm()[12:14],
           "models": [infos[m] for m in MODELS if m in infos]}
    mp.write_text(json.dumps(man, indent=1))
    sp.write_text(json.dumps(sizes, indent=1))


if __name__ == "__main__":
    main(sys.argv[1:])
