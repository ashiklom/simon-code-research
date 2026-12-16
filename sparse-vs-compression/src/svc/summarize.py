"""Collect results/raw/*.jsonl into results/*.csv and the site's JSON (site/public/data/)."""

from __future__ import annotations

import json
import math
from pathlib import Path

import numpy as np
import pandas as pd

from . import data as D

ROOT = Path(__file__).resolve().parents[2]
RES = ROOT / "results"
RAW = RES / "raw"
SITE = ROOT / "site" / "public" / "data"

HEADER = 16  # bytes a mask + values layout needs on top of its two parts (shape, background, part lengths)

# Display names and grouping for the summary families
FAMILY_NAMES = {
    "dense": "Dense + compressor",
    "entropy": "Dense + order-0 entropy coder (Huffman, rANS)",
    "chunked": "Zarr, empty chunks skipped",
    "sparsefmt": "Sparse formats (existing libraries)",
    "maskval": "Mask + values (existing coders)",
    "novel": "New sparse layouts (this experiment)",
    "novel-dense": "Dense rank coding (new, control)",
}
NOVEL_POS = {"ctx-ac"}


def group_of(key: str, family: str) -> str:
    if family in ("table", "tree") or key == "lerc-mask":
        return "sparsefmt"
    if key == "dense-rank":
        return "novel-dense"
    return family


BUNDLE = RES / "raw_records.jsonl.gz"


def raw_lines() -> dict[str, list[str]]:
    """Every raw JSONL file (git-ignored results/raw/) by name; falls back to the committed gzip bundle, and refreshes it."""
    import gzip

    files = sorted(RAW.glob("*.jsonl")) if RAW.exists() else []
    if files:
        out = {p.stem: [l for l in p.read_text().splitlines() if l.strip()] for p in files}
        with gzip.open(BUNDLE, "wt") as f:
            for name, lines in out.items():
                for l in lines:
                    f.write(json.dumps({"file": name, "rec": json.loads(l)}) + "\n")
        return out
    out: dict[str, list[str]] = {}
    with gzip.open(BUNDLE, "rt") as f:
        for l in f:
            r = json.loads(l)
            out.setdefault(r["file"], []).append(json.dumps(r["rec"]))
    return out


def load_raw(lines) -> pd.DataFrame:
    rows = [json.loads(l) for name, ls in lines.items() if name not in ("lossy", "access") for l in ls]
    return pd.DataFrame(rows)


def meta_table() -> pd.DataFrame:
    floors = json.loads((RES / "floors.json").read_text())
    rows = []
    for n in D.available():
        m = json.loads((D.DATA / f"{n}.json").read_text())
        f = floors.get(n, {})
        sw = m.get("sweep") or {}
        rows.append(dict(dataset=n, title=m["title"], kind=m["kind"], units=m.get("units"), shape="×".join(map(str, m["shape"])),
                         dtype=m["dtype"], raw_bytes=m["nbytes"], background=m["background"], source=m.get("source", ""),
                         description=m.get("description", ""), zf=1 - f.get("mask", {}).get("value_frac", math.nan),
                         sweep_zf=sw.get("zf"), sweep_layout=sw.get("layout"), sweep_values=sw.get("values"),
                         **{f"mask_{k}": v for k, v in f.get("mask", {}).items()},
                         **{f"vals_{k}": v for k, v in f.get("values", {}).items()}))
    return pd.DataFrame(rows)


def compose_maskval(comp: pd.DataFrame, meta: pd.DataFrame) -> pd.DataFrame:
    """Every positions coder × values coder: size = sum + header; time = extract + encoders, decoders + scatter."""
    out = []
    raw = meta.set_index("dataset")["raw_bytes"]
    for ds, g in comp.groupby("dataset"):
        ex = g[g.part == "extract"].enc_s.iloc[0] if (g.part == "extract").any() else 0.0
        sc = g[g.part == "scatter"].dec_s.iloc[0] if (g.part == "scatter").any() else 0.0
        P = g[(g.part == "positions") & g.bytes.notna()]
        V = g[(g.part == "values") & g.bytes.notna()]
        for _, p in P.iterrows():
            for _, v in V.iterrows():
                b = p.bytes + v.bytes + HEADER
                te = ex + p.enc_s + v.enc_s
                td = p.dec_s + v.dec_s + sc
                out.append(dict(dataset=ds, key=f"mv:{p.key}|{v.key}", pos=p.key, val=v.key, bytes=b,
                                family="novel" if p.key in NOVEL_POS else "maskval", pos_bytes=p.bytes, val_bytes=v.bytes,
                                ratio=raw[ds] / b, enc_s=te, dec_s=td, enc_mbps=raw[ds] / te / 1e6, dec_mbps=raw[ds] / td / 1e6,
                                bitexact=bool(p.bitexact) and bool(v.bitexact)))
    return pd.DataFrame(out)


def main():
    lines = raw_lines()
    df = load_raw(lines)
    meta = meta_table()
    RES.mkdir(exist_ok=True)
    SITE.mkdir(parents=True, exist_ok=True)
    reps = df[df.kind == "rep"].copy()
    comp = df[df.kind == "component"].copy()
    for c in ("bytes", "ratio", "enc_s", "dec_s", "enc_mbps", "dec_mbps"):
        if c not in reps:
            reps[c] = np.nan
    for c in ("na", "error", "bitexact"):
        if c not in reps:
            reps[c] = None
    reps["pos_bytes"] = reps["parts"].map(lambda p: p.get("positions") if isinstance(p, dict) else None)
    reps["val_bytes"] = reps["parts"].map(lambda p: p.get("values") if isinstance(p, dict) else None)
    reps["family"] = [group_of(k, f) for k, f in zip(reps.key, reps.family)]
    reps["mode"] = reps["extra"].map(lambda e: e.get("mode") if isinstance(e, dict) else None) if "extra" in reps else None
    mv = compose_maskval(comp, meta)

    keep = ["dataset", "key", "family", "sparse", "bytes", "ratio", "enc_s", "dec_s", "enc_mbps", "dec_mbps", "bitexact", "pos_bytes",
            "val_bytes", "mode", "na", "error"]
    reps[keep].sort_values(["dataset", "family", "key"]).to_csv(RES / "records.csv", index=False, float_format="%.6g")
    comp_keep = ["dataset", "part", "key", "bytes", "enc_s", "dec_s", "bitexact", "na", "error"]
    comp.reindex(columns=comp_keep).to_csv(RES / "components.csv", index=False, float_format="%.6g")
    mv.to_csv(RES / "maskval.csv", index=False, float_format="%.6g")
    meta.to_csv(RES / "datasets.csv", index=False, float_format="%.6g")

    failures = reps[(reps.bitexact == False) | reps.error.notna()]  # noqa: E712
    failures[["dataset", "key", "bitexact", "error"]].to_csv(RES / "failures.csv", index=False)

    # best per family per dataset (bit-exact only)
    ok = reps[reps.bitexact == True]  # noqa: E712
    allr = pd.concat([ok.assign(source="rep"), mv[mv.bitexact].assign(sparse=True, source="maskval")], ignore_index=True)
    best = allr.loc[allr.groupby(["dataset", "family"]).bytes.idxmin()]
    best = best[["dataset", "family", "key", "bytes", "ratio", "enc_mbps", "dec_mbps", "pos_bytes", "val_bytes"]]
    best.to_csv(RES / "best_by_family.csv", index=False, float_format="%.6g")

    # ---- site JSON
    def recs(x: pd.DataFrame, cols):
        x = x[cols].replace({np.nan: None})
        return json.loads(x.to_json(orient="records", double_precision=6))

    (SITE / "datasets.json").write_text(json.dumps(recs(meta, list(meta.columns)), indent=0))
    names = {}
    from .components import build_positions, build_values
    from .novel import build_novel, build_novel_positions
    from .reps import build_all

    for k, r in {**build_all(), **build_novel()}.items():
        names[k] = dict(name=r.name, family=r.family, impl=r.impl, note=r.note, sparse=r.sparse)
    pos_names = {c.key: dict(name=c.name, impl=c.impl, note=c.note) for c in build_positions() + build_novel_positions()}
    val_names = {c.key: dict(name=c.name, impl=c.impl, note=c.note) for c in build_values()}
    (SITE / "reps.json").write_text(json.dumps(dict(reps=names, positions=pos_names, values=val_names, families=FAMILY_NAMES), indent=0))
    (SITE / "records.json").write_text(json.dumps(recs(reps, keep), indent=0))
    comp_ok = comp.reindex(columns=comp_keep)
    (SITE / "components.json").write_text(json.dumps(recs(comp_ok, comp_keep), indent=0))
    # mask+values: keep the best values coder for each positions coder and vice versa (the full grid is in results/maskval.csv)
    if len(mv):
        mvb = pd.concat([mv.loc[mv.groupby(["dataset", "pos"]).bytes.idxmin()], mv.loc[mv.groupby(["dataset", "val"]).bytes.idxmin()]]).drop_duplicates("key")
        (SITE / "maskval.json").write_text(json.dumps(recs(mvb, list(mvb.columns)), indent=0))
    (SITE / "best.json").write_text(json.dumps(recs(best, list(best.columns)), indent=0))

    # ---- phases 5 and 6
    for name in ("lossy", "access"):
        if name in lines:
            x = pd.DataFrame([json.loads(l) for l in lines[name]])
            if name == "lossy":
                x["pos_bytes"] = x.parts.map(lambda d: d.get("positions") if isinstance(d, dict) else None)
                x["val_bytes"] = x.parts.map(lambda d: d.get("values") if isinstance(d, dict) else None)
                x["mode"] = x.parts.map(lambda d: d.get("mode") if isinstance(d, dict) else None)
                x = x.drop(columns=["parts"])
            x.drop(columns=["id"]).to_csv(RES / f"{name}.csv", index=False, float_format="%.6g")
            (SITE / f"{name}.json").write_text(json.dumps(recs(x.drop(columns=["id"]), [c for c in x.columns if c != "id"]), indent=0))
    print(f"{len(reps)} records, {len(comp)} components, {len(mv)} mask+values combinations, {len(failures)} failures/errors")
    if len(failures):
        print(failures[["dataset", "key", "bitexact", "error"]].to_string())


if __name__ == "__main__":
    main()
