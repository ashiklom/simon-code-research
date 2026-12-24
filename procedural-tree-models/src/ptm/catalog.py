"""Summaries the site reads: ``results/catalog.json`` (one row per tree) and ``results/params/<species>-<stage>.json``.

``python -m ptm.catalog [--sheets]``; ``--sheets`` also renders the thumbnail sheets to ``data/thumbs/<species>-<view>.webp``
(columns: tools; rows: juvenile, mid, mature, then the four variants of the mature tree).
"""
import argparse
import json
import subprocess
import tempfile
from pathlib import Path

from PIL import Image

from .fit import TOOLS

ROOT = Path(__file__).resolve().parents[2]
ROWS = [("juvenile", "base"), ("mid", "base"), ("mature", "base"), ("mature", "seed"), ("mature", "sparse"), ("mature", "dense"), ("mature", "dbhonly")]
SPECIES = ["ACPL", "QUPA", "GLTR", "ACRU", "QURU", "PIST"]
VIEWS = {"native": ("native", {}), "shared": ("shared", {}), "winter": ("shared", {"winter": True})}
CELL = 300


def rnd(o, n=4):
    if isinstance(o, float):
        return round(o, n)
    if isinstance(o, dict):
        return {k: rnd(v, n) for k, v in o.items()}
    return [rnd(v, n) for v in o] if isinstance(o, list) else o


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--sheets", action="store_true")
    o = ap.parse_args()
    packed = json.loads((ROOT / "data/pack.json").read_text())
    rows, params = [], {}
    for sp in SPECIES:
        for st, va in ROWS:
            for t in TOOLS:
                f = json.loads((ROOT / f"data/fit/{sp}-{st}-{t}-{va}.json").read_text())
                p = packed[f["id"]]
                rows.append(dict(
                    id=f["id"], species=sp, stage=st, tool=t, variant=va, tree_id=f["tree_id"], target=f["target"], model=f["final"], error=f["final_error"], fit_error=f["fit_error"], scale=f["scale"],
                    iterations=f["iterations"], gen_ms=f["gen_ms"], raw=f["raw"],
                    tris={m: [x["wood"] + x["leaf"] for x in p[m]["lod"]] for m in p}, bytes={m: [x["bytes"] for x in p[m]["lod"]] for m in p},
                    shared=p["shared"]["measured"]))
                params.setdefault(sp, {})[f["id"]] = dict(seed=f["seed"], ask=f["ask"], params=f["params"])
    (ROOT / "results/catalog.json").write_text("[\n" + ",\n".join(json.dumps(rnd(r), separators=(",", ":")) for r in rows) + "\n]\n")
    (ROOT / "results/params").mkdir(exist_ok=True)
    for sp, v in params.items():
        (ROOT / f"results/params/{sp}.json").write_text("{\n" + ",\n".join(f'"{k}": {json.dumps(rnd(x), separators=(",", ":"))}' for k, x in v.items()) + "\n}\n")
    print(len(rows), "trees in the catalog")
    if o.sheets:
        (ROOT / "data/thumbs").mkdir(exist_ok=True)
        with tempfile.TemporaryDirectory() as tmp:
            jobs = [dict(mesh=f"data/composed/{sp}-{st}-{t}-{va}.{mode}.tmsh", out=f"{tmp}/{sp}-{view}-{r}-{c}.webp", bg=None, **opt)
                    for sp in SPECIES for view, (mode, opt) in VIEWS.items() for r, (st, va) in enumerate(ROWS) for c, t in enumerate(TOOLS)]
            subprocess.run(["node", "js/render.mjs", str(CELL), "4"], input="\n".join(map(json.dumps, jobs)), text=True, cwd=ROOT, check=True)
            for sp in SPECIES:
                for view in VIEWS:
                    im = Image.new("RGBA", (CELL * len(TOOLS), CELL * len(ROWS)))
                    for r in range(len(ROWS)):
                        for c in range(len(TOOLS)):
                            im.paste(Image.open(f"{tmp}/{sp}-{view}-{r}-{c}.webp"), (c * CELL, r * CELL))
                    im.save(ROOT / f"data/thumbs/{sp}-{view}.webp", quality=80, method=5)


if __name__ == "__main__":
    main()
