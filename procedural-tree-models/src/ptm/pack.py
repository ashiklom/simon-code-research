"""Compose every fitted tree with native and shared materials and pack it as 3D Tiles.

``python -m ptm.pack [--ids a,b] [--jobs 4]`` reads ``data/fit``, writes ``data/tiles/<id>/{native,shared}/``
and the composed meshes for the thumbnail renderer, ``data/composed/<id>.<mode>.tmsh``.
"""
import argparse
import json
import subprocess
import time
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import numpy as np

from . import tmsh
from .compose import compose
from .measure import measure

ROOT = Path(__file__).resolve().parents[2]
FIT, TILES, COMP, TEX = (ROOT / "data" / d for d in ("fit", "tiles", "composed", "tex"))
SPECS = {r["specimen"]: r for r in json.loads((ROOT / "results/specimens.json").read_text())}
DENSITY = {"sparse": 0.6, "dense": 1.5}  # the shared foliage follows the variant, since its amount is otherwise fixed per species
_node = None


def thickness(w):
    """Radius per wood triangle: the tool's own where it gives one, else surface area over length of the piece."""
    p, i, c = w["pos"], w["idx"].astype(np.int64), w["comp"]
    if w["rad"] is not None:
        return np.asarray(w["rad"]).reshape(-1)[i].mean(1)
    ar = np.linalg.norm(np.cross(p[i[:, 1]] - p[i[:, 0]], p[i[:, 2]] - p[i[:, 0]]), axis=1) / 2
    n = c.max() + 1
    lo, hi = np.full((n, 3), np.inf), np.full((n, 3), -np.inf)
    np.minimum.at(lo, c, p[i].min(1))
    np.maximum.at(hi, c, p[i].max(1))
    return (np.bincount(c, ar, n) / (2 * np.pi * np.linalg.norm(hi - lo, axis=1) + 1e-9))[c]


def write_composed(path, parts, extra):
    w, l = parts["wood"], parts["leaf"]
    arr = dict(wood_thick=thickness(w).astype(np.float32)[:, None])
    for k, p in (("wood", w), ("leaf", l)):
        arr.update({f"{k}_pos": p["pos"].astype(np.float32), f"{k}_nrm": p["nrm"].astype(np.float32), f"{k}_uv": p["uv"].astype(np.float32), f"{k}_idx": p["idx"].reshape(-1, 3).astype(np.uint32), f"{k}_shade": np.asarray(p["shade"], np.float32).reshape(-1, 1)})
    normal = w["tex"] and (TEX / f"{w['tex']}_n.webp").exists()
    tmsh.write(path, arr, dict(extra, wood=dict(tex=w["tex"], tint=w["tint"], normalTex=f"{w['tex']}_n" if normal else None),
                               leaf=dict(tex=l["tex"], tint=l["tint"], cutoff=l["cutoff"], vpl=int(l["vpl"]), tpl=int(l["tpl"]))))


def node():
    global _node
    if _node is None:
        _node = subprocess.Popen(["node", "js/pack.mjs"], cwd=ROOT, stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
    return _node


def pack(tid):
    f = json.loads((FIT / f"{tid}.json").read_text())
    a, meta = tmsh.read(FIT / f"{tid}.tmsh")
    s, m, t = SPECS[f"{f['species']}-{f['stage']}"], f["final"], f["target"]
    props = dict(id=tid, tree_id=s["tree_id"], simulated="simulated survey record, not a real tree", common_name=s["common_name"], scientific_name=s["scientific_name"], size_class=s["size_class"],
                 survey_dbh_cm=s["dbh_cm"], survey_height_m=s["height_m"], survey_crown_diameter_m=s["crown_diameter_m"], survey_crown_base_height_m=s["crown_base_height_m"],
                 condition=s["condition"], setting=s["setting"], tool=f["tool"], variant=f["variant"],
                 model_dbh_cm=round(m["dbh"] * 100, 1), model_height_m=round(m["H"], 2), model_crown_diameter_m=round(m["cd"], 2), model_crown_base_height_m=round(m["cb"], 2))
    out = dict(id=tid, modes={})
    for mode in ("native", "shared"):
        c = compose(a, meta, f["species"], f["stage"], mode, f["seed"], DENSITY.get(f["variant"], 1.0))
        path = COMP / f"{tid}.{mode}.tmsh"
        l, w = c["leaf"], c["wood"]
        got = measure(dict(a, wood_pos=w["pos"], wood_idx=w["idx"], leaf_pos=l["pos"]))
        write_composed(path, c, dict(id=tid, H=t["H"], cd=t["cd"], evergreen=f["species"] == "PIST"))
        p = node()
        p.stdin.write(json.dumps(dict(mesh=str(path), out=str(TILES / tid / mode), lon=s["lon"], lat=s["lat"], props=dict(props, materials=mode))) + "\n")
        p.stdin.flush()
        r = json.loads(p.stdout.readline())
        if not r["ok"]:
            raise RuntimeError(f"{tid} {mode}: {r['error']}")
        out["modes"][mode] = dict(lod=r["lod"], measured={k: round(float(v), 3) for k, v in got.items()}, raw=dict(wood=len(w["idx"]), leaf=len(l["idx"])))
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--ids")
    ap.add_argument("--jobs", type=int, default=4)
    o = ap.parse_args()
    COMP.mkdir(parents=True, exist_ok=True)
    ids = o.ids.split(",") if o.ids else sorted(p.stem for p in FIT.glob("*.json"))
    dst = ROOT / "data/pack.json"
    res = json.loads(dst.read_text()) if dst.exists() else {}
    t0 = time.time()
    with ProcessPoolExecutor(o.jobs) as ex:
        for i, r in enumerate(ex.map(pack, ids)):
            res[r["id"]] = r["modes"]
    dst.write_text(json.dumps(res, indent=1))
    size = sum(x["bytes"] for i in ids for md in res[i].values() for x in md["lod"])
    print(f"{len(ids)} trees packed in {time.time() - t0:.0f} s, {size / 1e6:.1f} MB")


if __name__ == "__main__":
    main()
