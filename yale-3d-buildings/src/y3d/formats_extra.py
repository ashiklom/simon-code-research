"""Sizes of storage formats that no viewer page loads: compressed single GLBs (Draco, meshopt),
FlatGeobuf, GeoParquet and CityJSONSeq -> results/format_extra.json. Files stay in data/work/formats/."""
import gzip
import json
import subprocess
import time

import geopandas as gpd
import pandas as pd

from .config import RESULTS, ROOT, WORK
from .export import FOOT, MOD, OFFSITE
from .models import MODELS

TOOLS = ROOT / "tools"


def size(p):
    return {"bytes": p.stat().st_size, "gzip_bytes": len(gzip.compress(p.read_bytes(), 6))}


def glb_info(p):
    """Which extensions and vertex attributes survive in a GLB (first primitive)."""
    import struct
    b = p.read_bytes()
    n = struct.unpack("<I", b[12:16])[0]
    j = json.loads(b[20:20 + n])
    prim = j["meshes"][0]["primitives"][0]
    attrs = set(prim["attributes"]) | set(prim.get("extensions", {}).get("KHR_draco_mesh_compression", {}).get("attributes", {}))
    return {"extensions": sorted(j.get("extensionsUsed", [])), "feature_ids_kept": "_FEATURE_ID_0" in attrs,
            "metadata_kept": "EXT_structural_metadata" in j.get("extensions", {})}


def run(cmd):
    t0 = time.time()
    r = subprocess.run(cmd, cwd=TOOLS, capture_output=True, text=True)
    return r.returncode == 0, round(time.time() - t0, 2), (r.stderr or r.stdout)[-300:]


def main():
    out = {}
    for model in MODELS:
        src = OFFSITE / "glb" / f"{model}.glb"
        if not src.exists():
            continue
        o = {"glb": {**size(src), **glb_info(src)}}
        for name, cmd in (
            ("glb_draco", ["npx", "gltf-pipeline", "-i", str(src), "-o", "{dst}", "-d"]),
            ("glb_meshopt", ["npx", "gltfpack", "-i", str(src), "-o", "{dst}", "-cc", "-kn", "-ke"]),
            ("glb_quantized", ["npx", "gltfpack", "-i", str(src), "-o", "{dst}", "-kn", "-ke"]),
        ):
            dst = OFFSITE / name / f"{model}.glb"
            dst.parent.mkdir(parents=True, exist_ok=True)
            ok, secs, msg = run([c.replace("{dst}", str(dst)) for c in cmd])
            o[name] = {"seconds": secs, **size(dst), **glb_info(dst)} if ok and dst.exists() else {"error": msg}
        # 2D footprints + the model's feature table
        feats = pd.read_parquet(MOD / f"{model}.parquet")
        g = gpd.read_parquet(WORK / "footprints" / f"{FOOT[model]}.parquet")[["sid", "geometry"]].merge(
            feats.drop(columns=[c for c in ("cx", "cy", "z_min") if c in feats]), on="sid")
        for c in g.columns:
            if g[c].dtype == object and c != "geometry":
                g[c] = g[c].astype("string")
        for name, ext, kw in (("flatgeobuf", "fgb", {"driver": "FlatGeobuf"}), ("geoparquet", "parquet", None)):
            dst = OFFSITE / name / f"{model}.{ext}"
            dst.parent.mkdir(parents=True, exist_ok=True)
            t0 = time.time()
            if kw:
                g.to_file(dst, **kw)
            else:
                g.to_parquet(dst, compression="zstd")
            o[name] = {"seconds": round(time.time() - t0, 2), **size(dst), "features": len(g)}
        out[model] = o
        print(model, {k: round(v.get("bytes", 0) / 1e6, 2) for k, v in o.items()})
    # roofer's native output: one CityJSONSeq with LoD1.2, 1.3 and 2.2 solids for every building
    cj = next((WORK / "roofer" / "out").glob("*.city.jsonl"))
    out["roofer_cityjsonseq"] = {**size(cj), "features": sum(1 for _ in cj.open()) - 1,
                                 "note": "LoD1.2 + 1.3 + 2.2 solids and attributes for all buildings in one file"}
    (RESULTS / "format_extra.json").write_text(json.dumps(out, indent=1))


if __name__ == "__main__":
    main()
