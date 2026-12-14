"""Turn results/raw/*.jsonl into committed summaries (results/*.csv) and compact site data (site/public/data/*.json)."""

from __future__ import annotations

import csv
import json
import math
import platform
from pathlib import Path

import numpy as np

from . import codecs as C
from .bench import DATA, RAW, ROOT, TOLS

RES = ROOT / "results"
SITE = ROOT / "site" / "public"

# ------------------------------------------------------------------------------------------------ matrix taxonomy
# Rows = lossy stage, columns = lossless (encoding) stage. Integrated codecs are placed in the cell of the two stages they combine.

ROW_GROUPS = [
    ("none", [("none", "none (lossless)", "")]),
    ("rounding / casting (array → array, composable)", [
        ("bitround", "BitRound", "round mantissa to k bits (nearest, ties to even)"),
        ("bitgroom", "BitGroom", "alternately shave/set bits beyond the digits kept"),
        ("gbr", "Granular BitRound", "BitRound with per-value keepbits for nsd digits"),
        ("digitround", "DigitRound", "keep bits for nsd digits given each value's exponent"),
        ("bitshave", "BitShave / truncation", "zero the dropped mantissa bits"),
        ("xbitinfo", "xbitinfo keepbits", "BitRound with keepbits from real bitwise information"),
        ("quantize", "Quantize (2⁻ⁿ step)", "round to an absolute power-of-two step"),
        ("half", "float16 / bfloat16 cast", "drop to a 16-bit float"),
    ]),
    ("quantization to integers", [
        ("scaleoffset", "uniform quantization (scale–offset)", "round to multiples of 2·eb; store integers"),
        ("jpegls-near", "JPEG-LS NEAR quantization", "quantize the prediction residual to ±NEAR inside the coder"),
    ]),
    ("prediction + quantization (integrated)", [
        ("sz3-pred", "SZ3 interpolation predictor", "spline interpolation across levels, error-bounded residual quantization"),
        ("sz3-lorenzo", "SZ2-style Lorenzo / regression", "Lorenzo or block-regression prediction, residual quantization"),
        ("lerc-block", "LERC block quantization", "per-block min + uniform quantization to maxZError"),
    ]),
    ("transform + coefficient truncation (integrated)", [
        ("zfp", "ZFP block transform", "4ᵈ blocks, block-floating-point, lifted transform, bit-plane truncation"),
        ("cdf97", "CDF 9/7 wavelet", "multi-level wavelet with quantized or truncated coefficients"),
        ("dct8", "8×8 DCT (JPEG)", "DCT on 8×8 blocks with a quantization table"),
        ("vardct", "JPEG XL VarDCT", "variable-size DCT with perceptual quantization"),
        ("tucker", "Tucker / HOSVD (TTHRESH)", "tensor decomposition, core coefficients bit-plane coded"),
    ]),
]
EXTRA_COLS = [
    ("speck", "SPECK (SPERR)", "native"),
    ("ebcc-res", "J2K + residual coding (EBCC)", "native"),
    ("tthresh-bp", "bit planes + RLE + AC (TTHRESH)", "native"),
    ("jpeg-huff", "JPEG Huffman", "native"),
]
# native codec key -> (row, col)
NATIVE_CELL = {
    "sz3": ("sz3-pred", "huffzstd"),
    "sz3-lr": ("sz3-lorenzo", "huffzstd"),
    "sz3-nopred": ("scaleoffset", "huffzstd"),
    "zfp-acc": ("zfp", "zfp-rev"),
    "zfp-prec": ("zfp", "zfp-rev"),
    "zfp-rate": ("zfp", "zfp-rev"),
    "sperr": ("cdf97", "speck"),
    "ebcc": ("cdf97", "ebcc-res"),
    "tthresh": ("tucker", "tthresh-bp"),
    "lerc": ("lerc-block", "lerc0"),
    "fpzip-lossy": ("bitshave", "fpzip"),
    "jpeg": ("dct8", "jpeg-huff"),
    "jpeg12": ("dct8", "jpeg-huff"),
    "jpegls-near": ("jpegls-near", "jpegls"),
    "j2k-lossy": ("cdf97", "j2k-rev"),
    "htj2k-lossy": ("cdf97", "htj2k-rev"),
    "jxl-lossy": ("vardct", "jxl-lossless"),
}

NOT_TESTED = [
    ("MGARD", "multigrid error-bounded lossy", "no conda-forge/PyPI build for Python 3.13; source build needs CUDA-less MGARD-X + adios-style deps"),
    ("Gorilla / Chimp / Chimp128", "XOR float time-series encoding", "no maintained Python binding; explained on the explainer page (XOR widget)"),
    ("Elf / BUFF", "erasing-based / decomposed float encoding", "Java/Rust research code only, no Python binding"),
    ("OpenZL", "format-aware compression graphs (Meta, 2025)", "the imagecodecs build here was compiled without it; no PyPI wheel"),
    ("LZO, LZFSE, LZHAM", "LZ variants", "the imagecodecs build here was compiled without them; not used by scientific formats"),
    ("ALP (C++/Rust)", "adaptive lossless floating point", "only a pure-Python port (alp-codec) installs here; it is benchmarked for size, its speed is not representative"),
    ("ndzip", "block Lorenzo + bit transposition (GPU/CPU)", "C++/CUDA, no Python binding on conda-forge/PyPI"),
    ("SZx, cuSZ, FZ-GPU", "SZ variants for speed / GPU", "no Python binding; GPU-only for cuSZ/FZ-GPU"),
    ("QOI, AVIF lossless", "image codecs", "8-bit RGB(A) only (QOI) or AV1 tools not built; PNG/WebP cover the 8-bit image case"),
    ("GRIB2 CCSDS / JPEG2000 / PNG packing", "GRIB2 packings", "same algorithms as the AEC, J2K and PNG columns plus GRIB2 simple-packing quantization; GRIB2 simple/complex packing are tested"),
    ("HDF5 scale-offset filter", "integer bit packing", "same algorithm as the scale–offset row followed by minimum-bit packing"),
    ("Zopfli", "optimal DEFLATE encoder", "DEFLATE algorithm; libdeflate level 12 already searches near-optimal parses at a fraction of the time"),
]


RAW_BUNDLE = RES / "raw_records.jsonl.gz"  # committed copy of results/raw/*.jsonl (git-ignored working files)



TIMING_NOTE = (
    "Most cells were timed on an Intel Xeon @ 2.10 GHz. The cells re-run after the integer-bound and NaN fixes (scale–offset, the re-implemented SZ3 and Lorenzo predictors and LERC-style blocks on the integer datasets, and native SZ3 on the datasets with NaN) were timed later on an Intel Xeon @ 2.30 GHz that runs unchanged codecs about 1.5× faster (1.2–2×). Compare those cells' speeds with others with care; ratios and errors are unaffected."
)

def _load_raw():
    import gzip

    files = sorted(RAW.glob("*.jsonl"))
    lines = [ln for p in files for ln in p.read_text().splitlines()] if files else gzip.open(RAW_BUNDLE, "rt").read().splitlines()
    recs = []
    for line in lines:
        try:
            recs.append(json.loads(line))
        except Exception:
            pass
    if files:  # refresh the bundle (deterministic gzip: no timestamp)
        with RAW_BUNDLE.open("wb") as fh, gzip.GzipFile(fileobj=fh, mode="wb", mtime=0) as gz:
            gz.write(("\n".join(json.dumps(r, separators=(",", ":")) for r in recs) + "\n").encode())
    return recs


def _cell(r):
    k = r.get("kind")
    if k == "lossless":
        return "none", r["col"]
    if k in ("chain", "novel"):
        return r["row"], r.get("col", "*")
    nk = r.get("native")
    return NATIVE_CELL.get(nk, (r.get("row"), r.get("col")))


def _pipeline_label(r):
    def f(p):
        if p is None:
            return ""
        if isinstance(p, float):
            return f"{p:.3g}"
        return str(p)

    k = r.get("kind")
    if k == "lossless":
        lv = r.get("col_level")
        return r["col"] + (f"-{lv}" if lv is not None else "")
    if k == "chain":
        return f"{r['row']}({f(r.get('row_param'))}) → {r.get('col')}"
    if k == "novel":
        return f"new: {r['row']}({f(r.get('row_param'))}) → {r.get('col')}"
    return f"{r.get('native')}({f(r.get('row_param'))})"


def _num(x):
    if x is None:
        return None
    if x == "inf":
        return math.inf
    return float(x)


TYPE_REFUSALS = ("must be a floating type", "data type not supported", "Unsupported dtype")
# errors that are documented limits of a codec, not failures: map to N/A with a readable reason
LIMIT_REFUSALS = {
    "bitspersample=12 out of range": "12-bit JPEG needs samples wider than 8 bits",
    "value range too wide for a Huffman alphabet": "value range too wide for a Huffman alphabet, even with an escape symbol",
}


def flatten(recs):
    # ratios and speeds are relative to the original array.  Records written before bench.run_lossless took
    # nbytes_orig stored the size of the lossy stage's output (e.g. int16 codes from float32 data); use the
    # dataset's original size, which every lossless-row record carries.
    orig = {r["dataset"]: r["nbytes_in"] for r in recs if r.get("kind") == "lossless" and r.get("nbytes_in")}
    rows = []
    for r in recs:
        if r.get("kind") in ("chain", "novel") and r.get("dataset") in orig and r.get("nbytes_in") != orig[r["dataset"]]:
            r = {**r, "nbytes_in": orig[r["dataset"]]}
        if r.get("error") and any(t in r["error"] for t in TYPE_REFUSALS):
            r = {**r, "na": f"{r.get('q_dtype') or 'this type'} not supported ({r['error'][:60]})", "error": None}
        elif r.get("error") == "lossless stage did not round-trip exactly" and r.get("col") == "lerc0" and r.get("row") == "quantize":
            # verified: the only difference is −0.0 → +0.0 (values equal); count it as measured, caveat in the LERC note
            r = {**r, "error": None, "stage_exact": True, "caveat": "value-exact; LERC stores −0.0 as +0.0"}
        elif r.get("error") and any(t in r["error"] for t in LIMIT_REFUSALS):
            r = {**r, "na": next(v for t, v in LIMIT_REFUSALS.items() if t in r["error"]), "error": None}
        row, col = _cell(r)
        out = dict(dataset=r.get("dataset"), kind=r.get("kind"), row=row, col=col, native=r.get("native"),
                   row_param=r.get("row_param"), col_level=r.get("col_level"), pipeline=_pipeline_label(r),
                   na=r.get("na"), error=r.get("error"))
        if r.get("bytes") and not r.get("na"):
            nb = r["nbytes_in"]
            te = r["t_enc"] + r.get("t_lossy_enc", 0.0)
            td = r["t_dec"] + r.get("t_lossy_dec", 0.0)
            out.update(bytes=r["bytes"], nbytes_in=nb, ratio=nb / r["bytes"], bits_per_value=8 * r["bytes"] / r["nvalues"],
                       enc_mbps=nb / 1e6 / te if te > 0 else None, dec_mbps=nb / 1e6 / td if td > 0 else None)
            if r["kind"] == "lossless" and r["col"] == "none":
                out.update(enc_mbps=None, dec_mbps=None)  # a no-op: its "speed" is meaningless
            if r["kind"] == "lossless":
                ex = bool(r.get("stage_exact"))
                out.update(bitexact=ex, rel_maxabs=0.0 if ex else None, maxabs=0.0 if ex else None, psnr=math.inf if ex else None, nan_mismatch=0)
            else:
                out.update(bitexact=r.get("bitexact"), rel_maxabs=_num(r.get("rel_maxabs")), maxabs=_num(r.get("maxabs")),
                           rmse=_num(r.get("rmse")), psnr=_num(r.get("psnr")), nan_mismatch=r.get("nan_mismatch", 0))
                if r["kind"] == "chain" and not r.get("stage_exact", True):
                    out["error"] = out["error"] or "lossless stage not exact"
        rows.append(out)
    return rows


def tol_of(fr):
    """Tightest tolerance in TOLS that this record satisfies (0 for bit-exact), or None."""
    if fr.get("error") or fr.get("ratio") is None:
        return None
    if fr.get("bitexact"):
        return 0.0
    if fr.get("nan_mismatch"):
        return None
    e = fr.get("rel_maxabs")
    if e is None or not math.isfinite(e):
        return None
    best = None
    for t in TOLS:
        if e <= t * (1 + 1e-9):
            best = t
    return best


def write_csv(path, rows, fields):
    import gzip
    import io

    if path.suffix == ".gz":  # deterministic gzip (no timestamp) so unchanged results give unchanged files
        buf = io.StringIO()
        _write_rows(buf, rows, fields)
        with path.open("wb") as fh, gzip.GzipFile(fileobj=fh, mode="wb", mtime=0) as gz:
            gz.write(buf.getvalue().encode())
        return
    with path.open("w", newline="") as f:
        _write_rows(f, rows, fields)


def _write_rows(f, rows, fields):
    w = csv.DictWriter(f, fieldnames=fields, extrasaction="ignore")
    w.writeheader()
    for r in rows:
        w.writerow({k: (f"{v:.6g}" if isinstance(v, float) and math.isfinite(v) else v) for k, v in r.items()})


def implementations():
    out = []
    for c in C.build_lossless().values():
        out.append(dict(stage="lossless", key=c.key, algorithm=c.name, family=c.family, implementation=c.impl,
                        levels=" ".join(map(str, c.levels)) if c.levels else "", alternatives=c.alternatives, note=c.note))
    for r in C.build_lossy().values():
        out.append(dict(stage="lossy", key=r.key, algorithm=r.name, family=r.family, implementation=r.impl, alternatives=r.alternatives, note=r.note))
    for n in C.build_native().values():
        out.append(dict(stage="integrated", key=n.key, algorithm=n.name, family=f"{n.row} + {n.col}", implementation=n.impl,
                        levels=n.bound_kind, alternatives=n.alternatives, note=n.note))
    from .novel import build_novel

    for r in build_novel().values():
        out.append(dict(stage="new (checkpoint 3)", key=r.key, algorithm=r.name, family=r.family, implementation=r.impl, note=r.note))
    for k, (nm, impl, bits, grid, *_rest) in C.build_lossy_image().items():
        out.append(dict(stage="integrated", key=k, algorithm=nm, family="image", implementation=impl, levels=_rest[-1],
                        note=f"runs on {bits}-bit integer images (float data quantized to a {bits}-bit grid first)"))
    return out


def env_info():
    import importlib.metadata as md

    pk = {}
    for name in ["numpy", "imagecodecs", "numcodecs", "zarr", "pcodec", "pysz", "fpzip", "blosc2", "xbitinfo", "eccodes",
                 "numcodecs-wasm-sperr", "numcodecs-wasm-tthresh", "numcodecs-wasm-ebcc", "alp-codec", "numba"]:
        try:
            pk[name] = md.version(name)
        except Exception:
            pass
    try:
        import imagecodecs

        libs = imagecodecs.version(astype=dict)
        pk["imagecodecs-libs"] = {k: v for k, v in libs.items() if k in ("libdeflate", "zstd", "lz4", "brotli", "bz2", "lzma", "snappy", "lzf", "aec",
                                                                       "zfp", "lerc", "jpeg8", "charls", "openjpeg", "openjph", "jpegxl", "png", "webp", "libdeflate")}
    except Exception:
        pass
    cpu = ""
    try:
        for line in Path("/proc/cpuinfo").read_text().splitlines():
            if line.startswith("model name"):
                cpu = line.split(":", 1)[1].strip()
                break
    except Exception:
        pass
    return dict(python=platform.python_version(), machine=platform.machine(), cpu=cpu, packages=pk,
                timing="single thread per process, pinned to one core; steps slower than 0.1 s timed once, faster steps the median of up to 3 repeats after a warm-up")


def thumbnail(name, a, meta, out: Path):
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    fig = plt.figure(figsize=(3.2, 2.0), dpi=100)
    ax = fig.add_axes([0, 0, 1, 1])
    ax.set_axis_off()
    if a.ndim == 1:
        n = a.size
        x = a[: min(n, 4000)].astype(np.float64)
        ax.plot(x, lw=0.6, color="#2b6cb0")
        ax.set_xlim(0, len(x))
    else:
        x = a
        while x.ndim > 2:
            x = x[x.shape[0] // 2] if x.ndim > 3 or x.shape[0] > 1 else x[0]
        step = max(1, int(math.ceil(max(x.shape) / 320)))
        x = x[::step, ::step].astype(np.float64)
        fill = None
        if a.dtype.kind in "iu" and a.dtype.itemsize >= 2 and np.any(x == np.iinfo(a.dtype).max):
            fill = np.iinfo(a.dtype).max
        if fill is not None:
            x = np.where(x == fill, np.nan, x)
        fin = np.isfinite(x)
        if a.dtype == np.uint8:
            cmap, vmin, vmax = "tab20", 0, 20
        else:
            cmap = "viridis"
            v = x[fin]
            if v.size and meta.get("kind") != "worst":
                vmin, vmax = np.percentile(v, [1, 99])
            elif v.size:
                vmin, vmax = v.min(), v.max()
            else:
                vmin, vmax = 0, 1
            if name == "wc_dynrange_f32" and v.size:
                x = np.sign(x) * np.log10(np.abs(x) + 1e-38)
                vmin, vmax = np.nanpercentile(x, [1, 99])
        cm = plt.get_cmap(cmap).copy()
        cm.set_bad("#bbbbbb")
        ax.imshow(np.ma.masked_invalid(x), cmap=cm, vmin=vmin, vmax=vmax, interpolation="nearest", aspect="auto")
    import io

    from PIL import Image

    buf = io.BytesIO()
    fig.savefig(buf, format="png")
    plt.close(fig)
    Image.open(buf).convert("RGB").save(out, format="WEBP", quality=82, method=6)


def main(no_novel: bool = False):
    """no_novel: leave out the new combinations (checkpoint 3) and the standalone Huffman+zstd column, i.e. publish only
    what existing software can do (checkpoint 2)."""
    RES.mkdir(exist_ok=True)
    (SITE / "data").mkdir(parents=True, exist_ok=True)
    (SITE / "thumbs").mkdir(parents=True, exist_ok=True)
    recs = _load_raw()
    if no_novel:
        recs = [r for r in recs if r.get("kind") != "novel" and not (r.get("kind") in ("chain", "lossless") and r.get("col") == "huffzstd")]
    flat = flatten(recs)
    for fr in flat:
        fr["tol"] = tol_of(fr)

    fields = ["dataset", "kind", "pipeline", "row", "col", "native", "row_param", "col_level", "bytes", "nbytes_in", "ratio", "bits_per_value",
              "enc_mbps", "dec_mbps", "bitexact", "rel_maxabs", "maxabs", "rmse", "psnr", "nan_mismatch", "tol", "na", "error"]
    write_csv(RES / "records.csv.gz", flat, fields)

    impl = [r for r in implementations() if not (no_novel and r["stage"].startswith("new"))]
    write_csv(RES / "implementations.csv", impl, ["stage", "key", "algorithm", "family", "implementation", "levels", "alternatives", "note"])
    write_csv(RES / "not_tested.csv", [dict(algorithm=a, kind=k, reason=r) for a, k, r in NOT_TESTED], ["algorithm", "kind", "reason"])

    # lossless leaderboard: ratio per dataset x codec at the default level
    L = C.build_lossless()
    defaults = {k: c.default_level for k, c in L.items()}
    lb = []
    for fr in flat:
        if fr["kind"] == "lossless" and fr.get("ratio") and fr["col_level"] == defaults.get(fr["col"]):
            lb.append(fr)
    write_csv(RES / "lossless_default_level.csv", lb, ["dataset", "col", "col_level", "ratio", "enc_mbps", "dec_mbps", "bitexact", "error"])

    # best pipeline per (dataset, tolerance, cell)
    best = {}
    for fr in flat:
        t = fr["tol"]
        if t is None:
            continue
        for T in [0.0] + TOLS:
            if (T == 0.0 and t != 0.0) or (T > 0 and not (t == 0.0 or t <= T)):
                continue
            k = (fr["dataset"], T, fr["row"], fr["col"])
            if k not in best or fr["ratio"] > best[k]["ratio"]:
                best[k] = fr
    write_csv(RES / "best_by_cell.csv", [dict(tolerance=k[1], **v) for k, v in sorted(best.items(), key=lambda kv: kv[0][:2])],
              ["dataset", "tolerance", "row", "col", "pipeline", "ratio", "enc_mbps", "dec_mbps", "rel_maxabs", "psnr"])

    # ---------------------------------------------------------------- site data (compact, columnar)
    strings: list[str] = []
    sidx: dict[str, int] = {}

    def S(x):
        if x is None:
            return -1
        x = str(x)
        if x not in sidx:
            sidx[x] = len(strings)
            strings.append(x)
        return sidx[x]

    def r4(x, d=4):
        if x is None or (isinstance(x, float) and not math.isfinite(x)):
            return None if x is None or math.isnan(x) else ("inf" if x > 0 else "-inf")
        return float(f"{x:.{d}g}")

    cols = ["ds", "kind", "row", "col", "pipe", "param", "ratio", "enc", "dec", "rel", "psnr", "exact", "nanmis", "tol", "na", "err"]
    data = []
    for fr in flat:
        p = fr.get("row_param")
        if p is None and fr["kind"] == "lossless":
            p = fr.get("col_level")
        data.append([S(fr["dataset"]), S(fr["kind"]), S(fr["row"]), S(fr["col"]), S(fr["pipeline"]), S(p), r4(fr.get("ratio")), r4(fr.get("enc_mbps"), 3),
                     r4(fr.get("dec_mbps"), 3), r4(fr.get("rel_maxabs"), 3), r4(fr.get("psnr"), 4), 1 if fr.get("bitexact") else 0,
                     fr.get("nan_mismatch") or 0, fr.get("tol"), S(fr.get("na")), S(fr.get("error"))])
    (SITE / "data" / "results.json").write_text(json.dumps(dict(columns=cols, strings=strings, rows=data, tols=TOLS), separators=(",", ":")))

    # matrix definition
    R = C.build_lossy()
    N = C.build_native()
    IMG = C.build_lossy_image()
    colinfo = [dict(key=k, name=c.name, family=c.family, impl=c.impl, chain=k in C.CHAIN_COLUMNS, note=c.note) for k, c in L.items()]
    colinfo += [dict(key=k, name=nm, family=fam, impl="", chain=False, note="integrated coder; only reachable through its own lossy stage") for k, nm, fam in EXTRA_COLS]
    rows = []
    for g, items in ROW_GROUPS:
        for k, nm, desc in items:
            info = dict(key=k, name=nm, group=g, desc=desc)
            if k in R:
                info.update(impl=R[k].impl, alternatives=R[k].alternatives, note=R[k].note)
            rows.append(info)
    natives = []
    for k, n in N.items():
        r, c = NATIVE_CELL[k]
        natives.append(dict(key=k, name=n.name, row=r, col=c, impl=n.impl, param=n.bound_kind, note=n.note))
    for k, (nm, img_impl, bits, grid, *rest) in IMG.items():
        r, c = NATIVE_CELL[k]
        natives.append(dict(key=k, name=nm, row=r, col=c, impl=img_impl, param=rest[-1], note=f"{bits}-bit integer image input"))
    novel = {}
    for fr in flat:
        if fr["kind"] == "novel" and fr.get("ratio"):
            novel.setdefault((fr["row"], fr["col"]), dict(row=fr["row"], col=fr["col"], name=fr["pipeline"].split("(")[0].removeprefix("new: ")))
    (SITE / "data" / "matrix.json").write_text(json.dumps(dict(rows=rows, cols=colinfo, natives=natives, chain_cols=C.CHAIN_COLUMNS,
                                                               novel=list(novel.values())), indent=0))

    # datasets
    dsl = []
    for p in sorted(DATA.glob("*.json")) + sorted((DATA / "large").glob("*.json")):
        meta = json.loads(p.read_text())
        name = p.stem
        npy = p.with_suffix(".npy")
        if npy.exists():
            thumb = SITE / "thumbs" / f"{name}.webp"
            if not thumb.exists():
                thumbnail(name, np.load(npy, mmap_mode="r"), meta, thumb)
        dsl.append(meta)
    order = {"realistic": 0, "real": 1, "worst": 2, "large": 3}
    dsl.sort(key=lambda m: (order.get(m.get("kind"), 3), m["name"]))
    (SITE / "data" / "datasets.json").write_text(json.dumps(dsl, indent=0, ensure_ascii=False))
    (SITE / "data" / "implementations.json").write_text(json.dumps(dict(impl=impl, not_tested=[dict(algorithm=a, kind=k, reason=r) for a, k, r in NOT_TESTED],
                                                                       notes=C.IMPLEMENTATION_NOTES), indent=0, ensure_ascii=False))
    env = env_info()
    env["timing_note"] = TIMING_NOTE
    (RES / "env.json").write_text(json.dumps(env, indent=1))
    (SITE / "data" / "env.json").write_text(json.dumps(env, indent=1))
    n_ok = sum(1 for f in flat if f.get("ratio"))
    print(f"{len(flat)} records ({n_ok} measured) from {len({f['dataset'] for f in flat})} datasets")
    for f in sorted({f["dataset"] for f in flat}):
        errs = [x for x in flat if x["dataset"] == f and x.get("error")]
        if errs:
            print(f"  {f}: {len(errs)} errors, e.g. {errs[0]['pipeline']}: {errs[0]['error'][:100]}")


if __name__ == "__main__":
    main()
