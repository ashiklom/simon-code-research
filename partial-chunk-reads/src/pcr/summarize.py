"""results/raw/*.jsonl -> committed CSV summaries and the JSON the site reads.

`pcr summarize` writes
  results/{encodings,methods,filters,regional,headline}.csv
  site/public/data/{results,bytemaps,extra}.json
"""

from __future__ import annotations

import csv
import json
import math
import shutil
from collections import defaultdict
from pathlib import Path
from statistics import median

from .store import PROFILES

ROOT = Path(__file__).resolve().parents[2]
RAW = ROOT / "results" / "raw"
RES = ROOT / "results"
SITE = ROOT / "site" / "public" / "data"

ERR_KEYS = ["rmse", "maxerr", "bias", "nan_mismatch", "mean_err", "sd_relerr", "min_err", "max_err", "mean_bound_width", "mean_bound_ok", "n_valid_err", "unavailable",
            "count", "count_full_read", "count_truth", "exact", "cand_blocks", "read_blocks", "n_blocks", "rms_over_draws"]


def sig(x, n=4):
    if isinstance(x, bool) or x is None or isinstance(x, (int, str)):
        return x
    if isinstance(x, float):
        if not math.isfinite(x):
            return None
        return float(f"{x:.{n}g}")
    return x


def full_time(nbytes, profile):
    p = PROFILES[profile]
    return p["rtt"] + nbytes / p["bps"]


def load():
    recs = []
    for f in sorted(RAW.glob("*.jsonl")):
        for line in f.read_text().splitlines():
            recs.append(json.loads(line))
    return recs


def write_csv(path, rows, cols=None):
    cols = cols or sorted({k for r in rows for k in r})
    with open(path, "w", newline="") as f:
        w = csv.DictWriter(f, cols, extrasaction="ignore", lineterminator="\n")
        w.writeheader()
        for r in rows:
            w.writerow({k: ("" if r.get(k) is None else r.get(k)) for k in cols})


def main():
    recs = load()
    datasets = [dict(dataset=r["dataset"], size=r["size"], **{k: sig(r[k]) if not isinstance(r[k], list) else r[k] for k in ("shape", "dtype", "raw_bytes", "range", "eb", "nan_frac")})
                for r in recs if r["kind"] == "dataset"]
    enc = {}
    encodings = []
    for r in recs:
        if r["kind"] != "encoding":
            continue
        row = {k: sig(r.get(k)) for k in ("dataset", "size", "codec", "label", "cls", "mine", "lossy", "bytes", "ratio", "enc_s", "dec_s", "dec_mem_mb", "ok", "maxerr", "note", "error")}
        encodings.append(row)
        if r.get("ok"):
            enc[(r["dataset"], r["size"], r["codec"])] = r
    # best stock codec per dataset/size, lossless and lossy: the baseline a partial read has to beat
    best = {}
    for (d, s, c), r in enc.items():
        if r["mine"]:
            continue
        k = (d, s, bool(r["lossy"]))
        if k not in best or r["bytes"] < best[k]["bytes"]:
            best[k] = r

    methods, errors = [], []
    for r in recs:
        if r["kind"] != "method":
            continue
        if "error" in r:
            errors.append(r)
            continue
        e = r.get("err") or {}
        row = {k: r.get(k) for k in ("dataset", "size", "usecase", "param", "strategy", "codec", "method", "raw_bytes", "chunk_bytes", "bytes_read", "requests", "rounds")}
        row["param"] = str(row["param"])
        for k in ("t_in", "t_remote", "cpu_s", "mem_mb"):
            row[k] = sig(r.get(k))
        for k in ERR_KEYS:
            if k in e:
                row[k] = sig(e[k])
        if "vs_decimated" in e:
            row["rmse_vs_decimated"] = sig(e["vs_decimated"].get("rmse"))
        for k in ("main_bytes", "sidecar_total"):
            if k in r:
                row[k] = r[k]
        er = enc.get((r["dataset"], r["size"], r["codec"]))
        main = r.get("main_bytes") or (er["bytes"] if er else r.get("chunk_bytes")) or 0
        row["lossy"] = bool(er["lossy"]) if er else False
        row["mine"] = bool(er["mine"]) if er else False
        row["frac"] = sig(r["bytes_read"] / main) if main else None
        row["store_ratio"] = sig(r["raw_bytes"] / (main + r.get("sidecar_total", 0))) if main else None
        if er:
            for prof, key in (("in-region", "in"), ("remote", "remote")):
                own = full_time(er["bytes"], prof) + er["dec_s"]
                row[f"own_full_{key}"] = sig(own)
                row[f"total_{key}"] = sig(r[f"t_{key}"] + r["cpu_s"])
                row[f"speedup_own_{key}"] = sig(own / max(r[f"t_{key}"] + r["cpu_s"], 1e-9))
                b = best.get((r["dataset"], r["size"], row["lossy"]))
                if b:
                    row[f"speedup_best_{key}"] = sig((full_time(b["bytes"], prof) + b["dec_s"]) / max(r[f"t_{key}"] + r["cpu_s"], 1e-9))
            b = best.get((r["dataset"], r["size"], row["lossy"]))
            if b:
                row["best_codec"] = b["codec"]
                row["size_vs_best"] = sig((er["bytes"] + r.get("sidecar_total", 0)) / b["bytes"])
        methods.append(row)

    filters, regional, sizecorr, tiles = [], [], [], []
    for r in recs:
        if r["kind"] == "filter":
            tot = defaultdict(int)
            for q, g in r["by_query"].items():
                fam = "exact value" if q in ("exact value", "class value") else ("range (tails)")
                for k in ("present", "absent", "pruned", "false_neg"):
                    tot[(fam, k)] += g[k]
            for fam in sorted({f for f, _ in tot}):
                ab = tot[(fam, "absent")]
                filters.append(dict(dataset=r["dataset"], codec=r["codec"], method=r["method"], strategy=r["strategy"], query=fam, present=tot[(fam, "present")], absent=ab,
                                    pruned=tot[(fam, "pruned")], prune_rate=sig(tot[(fam, "pruned")] / ab) if ab else None, false_neg=tot[(fam, "false_neg")],
                                    requests_per_tile=sig(r["requests_per_tile"]), bytes_frac=sig(r["bytes_frac"]), unavailable=r["unavailable"]))
        elif r["kind"] == "regional":
            regional.append({k: sig(v) for k, v in r.items() if k not in ("kind", "size")})
        elif r["kind"] == "sizecorr":
            sizecorr.append({k: ([sig(x) for x in v] if isinstance(v, list) else sig(v)) for k, v in r.items() if k not in ("kind", "size")})
        elif r["kind"] in ("tiles", "tile_error"):
            tiles.append({k: v for k, v in r.items() if k != "size"})

    # headline: medians over datasets, large chunks
    groups = defaultdict(list)
    for m in methods:
        if m["size"] == "large":
            groups[(m["usecase"], m["param"], m["strategy"], m["codec"], m["method"])].append(m)

    def med(rows, k, absval=False):
        v = [abs(r[k]) if absval else r[k] for r in rows if isinstance(r.get(k), (int, float)) and not isinstance(r.get(k), bool)]
        return sig(median(v)) if v else None

    def worst(rows, k):
        v = [abs(r[k]) for r in rows if isinstance(r.get(k), (int, float)) and not isinstance(r.get(k), bool)]
        return sig(max(v)) if v else None

    headline = []
    for (uc, param, strat, codec, method), rows in sorted(groups.items()):
        headline.append(dict(usecase=uc, param=param, strategy=strat, codec=codec, method=method, n=len(rows), frac=med(rows, "frac"), requests=med(rows, "requests"), rounds=med(rows, "rounds"),
                             speedup_own_in=med(rows, "speedup_own_in"), speedup_own_remote=med(rows, "speedup_own_remote"), speedup_best_in=med(rows, "speedup_best_in"),
                             speedup_best_remote=med(rows, "speedup_best_remote"), cpu_s=med(rows, "cpu_s"), mem_mb=med(rows, "mem_mb"), size_vs_best=med(rows, "size_vs_best"),
                             rmse=med(rows, "rmse"), maxerr=med(rows, "maxerr"), bias=med(rows, "bias", True), rmse_vs_decimated=med(rows, "rmse_vs_decimated"),
                             mean_err=med(rows, "mean_err", True), mean_err_worst=worst(rows, "mean_err"), sd_relerr=med(rows, "sd_relerr", True), sd_relerr_worst=worst(rows, "sd_relerr"),
                             mean_bound_width=med(rows, "mean_bound_width"), unavailable=sum(1 for r in rows if r.get("unavailable"))))

    mcols = ["dataset", "size", "usecase", "param", "strategy", "codec", "method", "lossy", "mine", "raw_bytes", "chunk_bytes", "bytes_read", "frac", "requests", "rounds", "t_in", "t_remote", "cpu_s",
             "mem_mb", "total_in", "total_remote", "own_full_in", "own_full_remote", "speedup_own_in", "speedup_own_remote", "speedup_best_in", "speedup_best_remote", "best_codec", "size_vs_best",
             "store_ratio", "main_bytes", "sidecar_total", "rmse_vs_decimated"] + ERR_KEYS
    write_csv(RES / "methods.csv", methods, mcols)
    write_csv(RES / "encodings.csv", encodings, ["dataset", "size", "codec", "label", "cls", "mine", "lossy", "bytes", "ratio", "enc_s", "dec_s", "dec_mem_mb", "ok", "maxerr", "note", "error"])
    write_csv(RES / "filters.csv", filters, ["dataset", "codec", "method", "strategy", "query", "present", "absent", "pruned", "prune_rate", "false_neg", "requests_per_tile", "bytes_frac", "unavailable"])
    write_csv(RES / "regional.csv", regional)
    write_csv(RES / "headline.csv", headline, list(headline[0]) if headline else None)

    SITE.mkdir(parents=True, exist_ok=True)
    # the site gets compact rows: drop nulls
    slim = lambda rows: [{k: v for k, v in r.items() if v is not None and v != ""} for r in rows]
    out = dict(profiles=PROFILES, datasets=datasets, encodings=slim(encodings), methods=slim(methods), filters=slim(filters), regional=slim(regional), sizecorr=sizecorr, tiles=tiles,
               headline=slim(headline), errors=[{k: e.get(k) for k in ("dataset", "size", "usecase", "param", "codec", "method", "error")} for e in errors])
    (SITE / "results.json").write_text(json.dumps(out, separators=(",", ":")))
    for name in ("bytemaps.json", "extra.json", "pyramid.json", "precision.json", "eof.json", "eof_series.json"):
        if (RES / name).exists():
            (SITE / name).write_text(json.dumps(json.loads((RES / name).read_text()), separators=(",", ":")))
    print(f"{len(datasets)} dataset records, {len(encodings)} encodings, {len(methods)} methods, {len(errors)} method errors, {len(filters)} filter rows, {len(regional)} regional rows")
    for e in errors[:20]:
        print("  ERROR", e["dataset"], e["size"], e.get("usecase"), e.get("codec"), e.get("method"), e["error"][:150])
