"""Phase 6: what reading costs, for the best format of each family.

Jobs:
- `full`: decode the whole array (dense result);
- `stats`: count of wet cells, sum, and count above the 90th percentile of wet values, without building the dense array
  where the format allows it (sparse formats read only the values; dense formats must decode everything);
- `step`: one time step (t = T // 2);
- `box`: a 256 × 256 window at the centre, all time steps.

For each job: CPU seconds (single thread), bytes and requests a remote reader would need, and a modelled time
(requests × latency + bytes / bandwidth, requests in sequence) for a remote client (80 ms, 12.5 MB/s) and an in-region one
(20 ms, 100 MB/s): the same latency model as partial-chunk-reads. A single-blob format needs one request for all of it.
"""

from __future__ import annotations

import json
import time
from pathlib import Path

import numpy as np

from .common import dir_size, value_mask
from .data import load

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "results" / "raw" / "access.jsonl"
DATASETS = ["mrms_rate", "era5_tp_wet01", "sim_precip3d"]
NETS = {"remote": (0.080, 12.5e6), "region": (0.020, 100e6)}
FORMATS = ["pcodec", "bzip2-9", "zarr-128x128", "parquet-tuned", "parquet-tuned-64k", "tiledb-row-major", "ctx+pcodec", "ctx+pred"]


def _model(nbytes, nreq):
    return {f"t_{k}": nreq * lat + nbytes / bw for k, (lat, bw) in NETS.items()}


def _thr(a, bg):
    v = a[value_mask(a, bg)]
    return float(np.quantile(v, 0.9)) if v.size else 0.0


def _stats(vals, thr):
    return int(vals.size), float(vals.astype(np.float64).sum()), int(np.count_nonzero(vals > thr))


def _sel(shape, job):
    T, Y, X = shape
    if job == "step":
        return (slice(T // 2, T // 2 + 1), slice(None), slice(None))
    cy, cx = Y // 2, X // 2
    return (slice(None), slice(cy - 128, cy + 128), slice(cx - 128, cx + 128))


def run_format(key, a, bg, thr):
    """Yield (job, cpu_s, bytes, requests, result_check) for one format."""
    from .novel import build_novel, ctx_mask_decode
    from .reps import build_all

    reps = {**build_all(), **build_novel()}
    out = []
    if key == "parquet-tuned-64k":
        import pyarrow as pa
        import pyarrow.parquet as pq

        from .common import gather, min_uint, workdir

        idx, vals = gather(a, bg)
        cols = np.unravel_index(idx, a.shape)
        t = pa.table({**{n: pa.array(c.astype(min_uint(max(s - 1, 1)))) for n, c, s in zip("tyx", cols, a.shape)}, "value": pa.array(vals)})
        p = workdir() / "pq64k.parquet"
        enc_ = {n: "DELTA_BINARY_PACKED" for n in "tyx"}
        enc_["value"] = "BYTE_STREAM_SPLIT"
        pq.write_table(t, p, compression="zstd", use_dictionary=False, column_encoding=enc_, row_group_size=65536)
        path = p
    else:
        e = reps[key].enc(a, bg)
        path = e.payload
    size = e.size if key != "parquet-tuned-64k" else dir_size(path)

    def timed(fn):
        t0 = time.perf_counter()
        r = fn()
        return r, time.perf_counter() - t0

    # ---- full
    if key == "parquet-tuned-64k":
        import pyarrow.parquet as pq

        def full():
            tb = pq.read_table(path)
            o = np.full(a.shape, bg, a.dtype)
            o[tuple(tb.column(n).to_numpy().astype(np.int64) for n in "tyx")] = tb.column("value").to_numpy()
            return o
    else:
        def full():
            return reps[key].dec(e, a.dtype, a.shape, bg)

    r, t = timed(full)
    assert np.array_equal(r.view(np.uint32), a.view(np.uint32)), key
    is_path = isinstance(path, (str, Path))
    nfiles = sum(1 for f in Path(path).rglob("*") if f.is_file()) if is_path and Path(path).is_dir() else 1
    out.append(("full", t, size, nfiles, True))

    # ---- stats
    truth = _stats(a[value_mask(a, bg)], thr)
    if key.startswith("parquet"):
        import pyarrow.parquet as pq

        def st():
            return _stats(pq.read_table(path, columns=["value"]).column("value").to_numpy(), thr)

        md = pq.ParquetFile(path).metadata
        vb = sum(md.row_group(i).column(md.num_columns - 1).total_compressed_size for i in range(md.num_row_groups))
        r, t = timed(st)
        out.append(("stats", t, vb, md.num_row_groups + 1, r == truth))
    elif key.startswith("tiledb"):
        import tiledb

        def st():
            with tiledb.open(str(path)) as A:
                return _stats(A.query(attrs=["v"], dims=[])[:]["v"], thr)

        tiledb.stats_enable()
        tiledb.stats_reset()
        r, t = timed(st)
        c = json.loads(tiledb.stats_dump(json=True, print_out=False))["counters"]
        tiledb.stats_disable()
        out.append(("stats", t, c.get("Context.VFS.read_byte_num", 0), c.get("Context.VFS.read_ops_num", 0), r == truth))
    elif key == "ctx+pcodec":
        import pcodec

        from . import coders as K

        def st():
            _, vb = K.unframe(e.payload)
            return _stats(np.asarray(pcodec.standalone.simple_decompress(vb)), thr)

        r, t = timed(st)
        out.append(("stats", t, size, 1, r == truth))
    else:  # dense blobs, zarr and ctx+pred need the full decode (ctx+pred: values are predicted from their neighbours)
        def st():
            d = full()
            return _stats(d[value_mask(d, bg)], thr)

        r, t = timed(st)
        out.append(("stats", t, size, nfiles, r == truth))

    # ---- subsets
    for job in ("step", "box"):
        sel = _sel(a.shape, job)
        want = a[sel]
        if key.startswith("zarr"):
            import zarr

            z = zarr.open_array(str(path), mode="r")
            ch = z.chunks
            ranges = [range((s.start or 0) // c, ((s.stop or n) - 1) // c + 1) for s, c, n in zip(sel, ch, a.shape)]
            keys = [(i, j, k) for i in ranges[0] for j in ranges[1] for k in ranges[2]]
            nb = sum((Path(path) / "c" / str(i) / str(j) / str(k)).stat().st_size for i, j, k in keys
                     if (Path(path) / "c" / str(i) / str(j) / str(k)).exists())
            r, t = timed(lambda: z[sel])
            out.append((job, t, nb, len(keys), np.array_equal(r, want)))
        elif key.startswith("parquet"):
            import pyarrow.parquet as pq

            pf = pq.ParquetFile(path)
            md = pf.metadata
            names = [md.schema.column(i).name for i in range(md.num_columns)]
            lim = {n: ((s.start or 0), (s.stop or a.shape[i]) - 1) for i, (n, s) in enumerate(zip("tyx", sel))}
            rgs = []
            for g in range(md.num_row_groups):
                rg = md.row_group(g)
                keep = True
                for ci, n in enumerate(names):
                    if n in lim and rg.column(ci).statistics is not None and rg.column(ci).statistics.has_min_max:
                        lo, hi = rg.column(ci).statistics.min, rg.column(ci).statistics.max
                        if hi < lim[n][0] or lo > lim[n][1]:
                            keep = False
                if keep:
                    rgs.append(g)
            nb = sum(md.row_group(g).column(c).total_compressed_size for g in rgs for c in range(md.num_columns))

            def sub():
                o = np.full(want.shape, bg, a.dtype)
                if rgs:
                    tb = pf.read_row_groups(rgs)
                    c = [tb.column(n).to_numpy().astype(np.int64) for n in "tyx"]
                    v = tb.column("value").to_numpy()
                    m = np.ones(v.size, bool)
                    for ax, s in enumerate(sel):
                        lo, hi = lim["tyx"[ax]]
                        m &= (c[ax] >= lo) & (c[ax] <= hi)
                    o[tuple(c[ax][m] - lim["tyx"[ax]][0] for ax in range(3))] = v[m]
                return o

            r, t = timed(sub)
            out.append((job, t, nb + 8, len(rgs) * md.num_columns + 1, np.array_equal(r.view(np.uint32), want.view(np.uint32))))
        elif key.startswith("tiledb"):
            import tiledb

            def sub():
                with tiledb.open(str(path)) as A:
                    q = A.query(dims=["t", "y", "x"])[sel]
                o = np.full(want.shape, bg, a.dtype)
                o[tuple(q[n].astype(np.int64) - (s.start or 0) for n, s in zip("tyx", sel))] = q["v"]
                return o

            tiledb.stats_enable()
            tiledb.stats_reset()
            r, t = timed(sub)
            c = json.loads(tiledb.stats_dump(json=True, print_out=False))["counters"]
            tiledb.stats_disable()
            out.append((job, t, c.get("Context.VFS.read_byte_num", 0), c.get("Context.VFS.read_ops_num", 0),
                        np.array_equal(r.view(np.uint32), want.view(np.uint32))))
        else:  # one blob: read and decode all of it
            r, t = timed(lambda: full()[sel])
            out.append((job, t, size, 1, np.array_equal(r.view(np.uint32), want.view(np.uint32))))
    return size, out


def main(datasets=None):
    from .bench import _clean

    done = set()
    if OUT.exists():
        done = {json.loads(l)["id"] for l in OUT.read_text().splitlines() if l.strip()}
    f = OUT.open("a")
    for n in datasets or DATASETS:
        a, meta = load(n)
        bg = meta["background"]
        thr = _thr(a, bg)
        for key in FORMATS:
            if f"{n}|{key}|full" in done:
                continue
            size, res = run_format(key, a, bg, thr)
            for job, t, nb, nreq, ok in res:
                rec = dict(id=f"{n}|{key}|{job}", dataset=n, key=key, job=job, size=size, cpu_s=t, bytes=int(nb), requests=int(nreq), ok=bool(ok),
                           **_model(nb, nreq))
                f.write(json.dumps(rec) + "\n")
                f.flush()
                print(f"{n:16s} {key:18s} {job:6s} cpu {t:7.3f}s bytes {nb:10d} req {nreq:5d} remote {rec['t_remote']:6.2f}s ok {ok}", flush=True)
            _clean()
