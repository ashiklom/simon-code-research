"""Byte maps for the site and the smaller probes that do not fit the benchmark grid.

`pcr extra` writes results/bytemaps.json and results/extra.json (both committed).
"""

from __future__ import annotations

import io
import json
import struct
import traceback
from pathlib import Path

import numpy as np

from . import data
from .bench import FIRST, R, blosc_values, block_mean, err_array, frange, grib_stats, j2k_ov, lerc_stats, pco_stats, shuffle_prefix_values
from .co import block, hist, levels, planes, wavelet
from .encodings import E
from .probes import bloscfmt, bytestream as bs, others, pcofmt, zstdfmt
from .store import PROFILES, RangeStore, Reader, model_time
from .util import Container

RES = Path(__file__).resolve().parents[2] / "results"
MAX_SEG = 300


# ---- layouts: labelled byte ranges [name, offset, length, kind] ---------------------------------------------------------------
# kinds: header (fixed header / index), meta (codec metadata usable for queries), coarse (most significant / coarsest
# data), data (everything else)


def lay_container(blob, kinds):
    c = Container(Reader(RangeStore(blob)))
    out = []
    for name, off, n in c.layout():
        k = "header" if name == "header" else next((v for p, v in kinds if name.startswith(p)), "data")
        out.append([name, off, n, k])
    return out


def lay_zstd(blob, plane_bytes=None, base=0):
    out = []
    fh = zstdfmt.frame_header(blob[base : base + 18])[0]
    out.append(["frame header", base, fh, "header"])
    sub = blob[base:]
    done = 0
    for i, b in enumerate(zstdfmt.walk(lambda o, n: sub[o : o + n], len(sub))):
        name = f"block {i} ({b['type']}" + (f", literals: {b['lit']})" if "lit" in b else ")")
        kind = "data"
        if plane_bytes:
            p = done // plane_bytes
            name = f"block {i}: byte plane {p}"
            kind = "coarse" if p == 0 else "data"
            done += 131072
        tb = b.get("table_bytes")
        if tb and not plane_bytes:
            out.append([f"block {i} header + Huffman table", base + b["off"], 3 + 5 + tb, "meta"])
            out.append([name, base + b["off"] + 8 + tb, b["size"] - 5 - tb, kind])
        else:
            out.append([name, base + b["off"], 3 + b["size"], kind])
    end = out[-1][1] + out[-1][2]
    if end < len(blob):
        out.append(["checksum / trailer", end, len(blob) - end, "header"])
    return out


def lay_blosc(blob):
    c = bloscfmt.Chunk(Reader(RangeStore(blob)))
    out = [["header", 0, 16, "header"], ["bstarts (block offsets)", 16, 4 * c.nblocks, "header"]]
    for i in np.argsort(c.bstarts):
        out.append([f"block {int(i)} ({c.typesize} byte streams)", int(c.bstarts[i]), int(c.bends[i] - c.bstarts[i]), "data"])
    return out


def lay_pco(blob):
    m = pcofmt.parse_first_chunk(blob[: min(len(blob), 1 << 20)])
    return [["header + chunk metadata (bins)", 0, m["end"], "meta"], ["pages (bin indices and offsets interleaved)", m["end"], len(blob) - m["end"], "data"]]


def lay_lerc(blob):
    h = others.lerc_header(Reader(RangeStore(blob)))
    return [["blob header (zMin, zMax, valid count)", 0, h["header_bytes"], "meta"], ["mask + blocks (block headers interleaved)", h["header_bytes"], len(blob) - h["header_bytes"], "data"]]


def lay_grib(blob):
    g = others.grib_groups(Reader(RangeStore(blob)))
    out = [["sections 0-6", 0, g["sec7_off"], "header"]]
    if "front_bytes" in g:
        s = g["data_off"] - g["front_bytes"]
        out += [["section 7 header", g["sec7_off"], s - g["sec7_off"], "header"], ["group references, widths, lengths", s, g["front_bytes"], "meta"],
                ["packed values", g["data_off"], len(blob) - g["data_off"], "data"]]
    else:
        out.append(["section 7", g["sec7_off"], len(blob) - g["sec7_off"], "data"])
    return out


def lay_j2k(blob):
    start, lens, numres = others.j2k_index(blob[:16384])
    out = [["main header (with TLM index)", 0, start, "header"]]
    p = start
    for i, n in enumerate(lens):
        out.append([f"tile-part {i}: resolution 1/{1 << (numres - 1 - i)}" if i < numres - 1 else f"tile-part {i}: full resolution", p, n, "coarse" if i < numres - 3 else "data"])
        p += n
    if p < len(blob):
        out.append(["EOC", p, len(blob) - p, "header"])
    return out


def _thin(segs):
    """Merge runs of small same-kind segments so a map has at most MAX_SEG entries."""
    if len(segs) <= MAX_SEG:
        return segs
    per = -(-len(segs) // MAX_SEG)
    out, i = [], 0
    while i < len(segs):
        j = i
        while j + 1 < len(segs) and j + 1 - i < per and segs[j + 1][3] == segs[i][3] and segs[j + 1][1] == segs[j][1] + segs[j][2]:
            j += 1
        if j > i:
            out.append([f"{segs[i][0]} … {segs[j][0]}", segs[i][1], segs[j][1] + segs[j][2] - segs[i][1], segs[i][3]])
        else:
            out.append(segs[i])
        i = j + 1
    return out


def _reads(fn, blob):
    s = RangeStore(blob)
    fn(s)
    log = s.log
    if len(log) > 400:  # merge for display only; counts are kept
        log = log[:400]
    return dict(reads=[[o, n, r] for o, n, r in log], requests=s.requests, rounds=s.rounds, bytes=s.bytes_read, t_in=model_time(s.log, "in-region"), t_remote=model_time(s.log, "remote"))


def _specs(a):
    n = a.size
    co = lambda kinds: (lambda b: lay_container(b, kinds))
    specs = [
        ("zstd", lay_zstd, [("U3 value present? literal Huffman tables", lambda s: bs.zstd_literal_set(R(s)))]),
        ("shuffle-zstd-be", lambda b: lay_zstd(b, plane_bytes=n), [("U4 top byte plane (prefix stream decode)", lambda s: shuffle_prefix_values(s, a, 1))]),
        ("shuffle-zstd-le", lambda b: lay_zstd(b, plane_bytes=n), [("U4 top byte plane needs the whole stream (it is last)", lambda s: s.get(0, s.size))]),
        ("blosc-zstd-be", lay_blosc, [("U4 top byte stream of every block", lambda s: blosc_values(s, a, 1, ">"))]),
        ("blosc-zstd-le", lay_blosc, [("U4 top byte stream of every block (hop over low streams)", lambda s: blosc_values(s, a, 1, "<"))]),
        ("pcodec", lay_pco, [("U2 bins of the first pcodec chunk (residual domain: not usable)", lambda s: pcofmt.read_meta(R(s)))]),
        ("pcodec-classic", lay_pco, [("U2/U3 bins in chunk metadata", pco_stats)]),
        ("lerc", lay_lerc, [("U2/U3 blob header", lerc_stats)]),
        ("grib-complex", lay_grib, [("U2/U3 group references, widths, lengths", grib_stats)]),
        ("j2k", lay_j2k, [("U1 overview 8x", lambda s: j2k_ov(s, 3)), ("U1 overview 32x", lambda s: j2k_ov(s, 5)), ("U1 overview 2x", lambda s: j2k_ov(s, 1))]),
        ("co-planes", co([("p0", "coarse")]), [("U4 top byte plane", lambda s: planes.decode(R(s), 1)), ("U4 top two byte planes", lambda s: planes.decode(R(s), 2))]),
        ("co-hist", co([("table", "meta"), ("sums", "meta"), ("idx", "coarse")]),
         [("U2 bin table + sums", lambda s: hist.stats(R(s), True)), ("U4 bin index stream", lambda s: hist.coarse(R(s)))]),
        ("co-block", co([("mins", "meta"), ("widths", "meta"), ("nvalid", "meta"), ("means", "meta")]),
         [("U1 overview 8x / U2 stats: front index", lambda s: block.stats(R(s))), ("U3 zone map: min + width only", lambda s: block.value_filter(R(s))),
          ("window 256x256", lambda s: block.window(R(s), 384, 384, 256, 256)),
          ("find top 1 %", lambda s: block.find(R(s), float(np.nanquantile(a.astype(np.float64), 0.99)), np.inf))]),
        ("co-levels-eb" if a.dtype.kind == "f" else "co-levels", co([("L1", "data"), ("L2", "data"), ("L", "coarse")]),
         [("U1 overview 8x", lambda s: levels.decode(R(s), 3)), ("U1 overview 2x", lambda s: levels.decode(R(s), 1))]),
        ("co-wavelet-haar", co([("LL", "coarse"), ("cnt", "coarse"), ("D1", "data"), ("D2", "data"), ("D", "coarse")]),
         [("U1 overview 8x", lambda s: wavelet.overview(R(s), 3)), ("U1 overview 2x", lambda s: wavelet.overview(R(s), 1)), ("U2 mean and SD", lambda s: wavelet.stats(R(s)))]),
    ]
    return specs


def bytemaps():
    out = []
    for name in ("real_era5_t2m_f32", "real_dem_f32", "real_s2_b04_u16", "real_s2_scl_u8"):
        a = data.load(name, "small")
        rng = frange(a)
        eb = 1e-3 * rng if a.dtype.kind == "f" else 0.0
        specs = _specs(a)
        for key, lay, uses in specs:
            if not E[key].accepts(a) and key + "-eb" in E:
                key += "-eb"
            e = E[key]
            if not e.accepts(a):
                continue
            try:
                blob = e.encode(a, eb)
                segs = _thin(lay(blob))
                rec = dict(dataset=name, codec=key, label=e.label, mine=e.mine, size=len(blob), raw=a.nbytes, segments=segs, uses=[])
                for label, fn in uses:
                    try:
                        rec["uses"].append(dict(label=label, **_reads(fn, blob)))
                    except Exception as ex:  # noqa: BLE001
                        rec["uses"].append(dict(label=label, error=f"{type(ex).__name__}: {ex}"[:200]))
                out.append(rec)
            except Exception as ex:  # noqa: BLE001
                print("bytemap failed", name, key, ex)
                traceback.print_exc()
    return out


# ---- extra probes ----------------------------------------------------------------------------------------------------------


def seekable_planes(a):
    """Seekable zstd (stock format, pyzstd writer): big-endian byte planes, one frame per plane; the seek table is at
    the END, so a reader needs a tail read first (like a Parquet footer), then one read for the planes it wants."""
    import pyzstd
    import zstandard

    n = a.size
    raw = bs._shuffled(a, ">")
    f = io.BytesIO()
    with pyzstd.SeekableZstdFile(f, "w", level_or_option=3, max_frame_content_size=n) as w:
        for i in range(a.itemsize):
            w.write(raw[i * n : (i + 1) * n])
            w.flush(w.FLUSH_FRAME)
    blob = f.getvalue()
    plain = bs.enc_shuffle_zstd(a, ">")
    res = dict(bytes=len(blob), bytes_plain_shuffle_zstd=len(plain), levels=[])
    for k in range(1, a.itemsize):
        s = RangeStore(blob)
        tail = s.get(max(0, s.size - 4096), 4096)
        nframes, desc, magic = struct.unpack("<IBI", tail[-9:])
        assert magic == 0x8F92EAB1
        esz = 12 if desc & 0x80 else 8
        ent = tail[-9 - nframes * esz : -9]
        csz = [struct.unpack_from("<II", ent, i * esz)[0] for i in range(nframes)]
        dsz = [struct.unpack_from("<II", ent, i * esz)[1] for i in range(nframes)]
        assert dsz[:k] == [n] * k
        body = s.get(0, sum(csz[:k]))
        pl, p = [], 0
        for c in csz[:k]:
            pl.append(np.frombuffer(zstandard.ZstdDecompressor().decompress(body[p : p + c], max_output_size=n), np.uint8))
            p += c
        v = bs.planes_to_values(np.stack(pl), a.dtype, a.shape)
        ref = bs.planes_to_values(np.frombuffer(raw, np.uint8).reshape(a.itemsize, n)[:k], a.dtype, a.shape)
        res["levels"].append(dict(bytes_kept=k, frac=s.bytes_read / s.size, requests=s.requests, rounds=s.rounds, equal_to_truncation=bool(np.array_equal(v, ref, equal_nan=True)),
                                  **{f"err_{kk}": vv for kk, vv in err_array(v, a, frange(a)).items() if kk in ("rmse", "maxerr", "bias")}))
    return res


def jxl_curve(a):
    out = {}
    full = None
    for prog in (True, False):
        blob = others.jxl_encode(a, 0.0, progressive=prog)
        if full is None:
            full = others.jxl_decode(blob)
            assert np.array_equal(full, a)
        pts = []
        for fr in (0.02, 0.05, 0.1, 0.15, 0.25, 0.35, 0.5, 0.75, 1.0):
            d = others.jxl_decode(blob[: int(len(blob) * fr)], partial=True) if fr < 1 else others.jxl_decode(blob)
            if d is None or d.shape != a.shape:
                pts.append(dict(frac=fr, decoded=False))
                continue
            e = err_array(d, a, frange(a))
            # how much of the image is non-trivial (a non-progressive prefix gives the top rows only)
            rows = int((np.abs(d.astype(np.float64) - a) .mean(axis=1) < 0.25 * frange(a)).sum())
            pts.append(dict(frac=fr, decoded=True, rmse=e.get("rmse"), maxerr=e.get("maxerr"), rows_ok=rows / a.shape[0]))
        out["progressive" if prog else "default"] = dict(bytes=len(blob), ratio=a.nbytes / len(blob), points=pts)
    return out


def sz3_prefix(a, eb):
    import zstandard

    blob = others.sz3_encode(a, eb)
    off = blob.find(b"\x28\xb5\x2f\xfd")
    fh, content, _ = zstdfmt.frame_header(blob[off : off + 18])
    pts = []
    for fr in (0.1, 0.25, 0.5, 0.75, 0.9, 1.0):
        d = zstandard.ZstdDecompressor().decompressobj()
        try:
            got = len(d.decompress(blob[off : off + int((len(blob) - off) * fr)]))
        except Exception:  # noqa: BLE001
            got = -1
        pts.append(dict(frac=fr, decoded_bytes=got))
    blocks = list(zstdfmt.walk(lambda o, n: blob[off + o : off + o + n], len(blob) - off))
    return dict(bytes=len(blob), zstd_offset=off, zstd_content_size=content, zstd_blocks=len(blocks), prefix=pts,
                note="payload = one zstd frame; Huffman tree and codes are inside it, the SZ3 config after it")


def bitshuffle_layout(a):
    """bitshuffle + LZ4 as numcodecs / the Python package write it: blocks of 8192 uncompressed bytes, each prefixed by
    its compressed size (big-endian u32).  (The HDF5 filter adds a 12-byte header: total size + block size.)"""
    import bitshuffle

    blob = bytes(bitshuffle.compress_lz4(np.ascontiguousarray(a)))
    bsz = 8192
    p, sizes = 0, []
    while p < len(blob) and len(sizes) * bsz < a.nbytes:
        (c,) = struct.unpack(">I", blob[p : p + 4])
        sizes.append(c)
        p += 4 + c
    assert p == len(blob), (p, len(blob))
    # plane order inside a block: one block in which only the top bit varies
    u = np.zeros(bsz // a.itemsize, f"u{a.itemsize}")
    u[::3] = 1 << (8 * a.itemsize - 1)
    sh = np.frombuffer(bitshuffle.bitshuffle(u, bsz // a.itemsize), np.uint8)
    nz = np.flatnonzero(sh)
    nb = 8 * a.itemsize
    order = "least-significant bit plane first" if nz.min() >= len(sh) * (nb - 1) // nb else ("most-significant bit plane first" if nz.max() < len(sh) // nb else "mixed")
    return dict(bytes=len(blob), block_bytes_uncompressed=bsz, n_blocks=len(sizes), hops_to_reach_last_block=len(sizes), median_block=int(np.median(sizes)), plane_order=order,
                note="each block is one LZ4 stream prefixed by its size: no index, so reaching block i needs i hops; planes inside a block are not separately addressable")


def blosc2_special():
    import blosc2

    out = []
    for label, arr in (("zeros", np.zeros((1024, 1024), np.float32)), ("NaN", np.full((1024, 1024), np.nan, np.float32)), ("repeated value 7.5", np.full((1024, 1024), 7.5, np.float32)),
                       ("random", np.random.default_rng(0).random((1024, 1024), np.float32))):
        c = blosc2.compress2(arr, typesize=4)
        # 32-byte extended header: byte 31 = blosc2_flags, bits 4-6 = special value type
        sp = (c[31] >> 4) & 7 if len(c) >= 32 else None
        out.append(dict(input=label, cbytes=len(c), special_type=int(sp) if sp is not None else None))
    names = {0: "none", 1: "zeros", 2: "NaN", 3: "repeated value", 4: "uninit"}
    for o in out:
        o["special_name"] = names.get(o["special_type"], "?")
    return out


def zfp_window(a, rate=8):
    """Fixed-rate ZFP: block (i, j) of a 2-D array starts at bit header + (i*W/4 + j)*16*rate.  A window is assembled
    from range reads into a valid stream for a smaller array and decoded with stock zfp."""
    H, W = a.shape
    blob = others.zfp_encode(a, rate=rate)
    full = others.zfp_decode(blob)
    bb = 16 * rate // 8  # bytes per 4x4 block
    hdr = 12  # 96-bit header (magic, shape, mode); the stream is then padded to a 64-bit word at the END
    y0, x0, h, w = (H // 2 // 64) * 64, (W // 2 // 64) * 64, 256, 256
    head = others.zfp_encode(np.zeros((h, w), a.dtype), rate=rate)[:hdr]
    s = RangeStore(blob)
    r = Reader(s, first=FIRST)
    ranges = [(hdr + ((y0 // 4 + i) * (W // 4) + x0 // 4) * bb, (w // 4) * bb) for i in range(h // 4)]
    r.fetch_many(ranges)
    body = b"".join(r.read(o, n) for o, n in ranges)
    try:
        win = others.zfp_decode(head + body + bytes(-(hdr + len(body)) % 8))
        ok = bool(np.array_equal(win, full[y0 : y0 + h, x0 : x0 + w]))
    except Exception as ex:  # noqa: BLE001
        win, ok = None, f"{type(ex).__name__}: {ex}"[:120]
    e = err_array(full, a, frange(a))
    return dict(rate=rate, bytes=len(blob), header_bytes=hdr, block_bytes=bb, window=[h, w], frac=s.bytes_read / s.size, requests=s.requests, rounds=s.rounds, window_equals_full_decode=ok,
                full_rmse=e.get("rmse"), full_maxerr=e.get("maxerr"),
                note="the DC (block mean) coefficient's bits are spread over the block's bit planes, so a DC-only read is not a byte range")


def literal_tables(a):
    """U3 on 1-byte categorical data: which values can occur, from entropy tables alone."""
    actual = set(np.unique(a).tolist())
    zb = bs.enc_zstd(a)
    s = RangeStore(zb)
    st, blocks = bs.zstd_literal_set(R(s))
    out = dict(n_values=len(actual), zstd=dict(bytes=len(zb), requests=s.requests, rounds=s.rounds, frac=s.bytes_read / len(zb), t_remote=model_time(s.log, "remote"),
                                              t_remote_full=PROFILES["remote"]["rtt"] + len(zb) / PROFILES["remote"]["bps"], blocks=blocks, reported=len(st),
                                              missed=len(actual - set(st)), extra=len(set(st) - actual)))
    db = bs.enc_deflate(a)
    s = RangeStore(db)
    st, _ = bs.deflate_first_block(R(s))
    out["deflate_first_block"] = dict(bytes=len(db), requests=s.requests, frac=s.bytes_read / len(db), reported=None if st is None else len(st),
                                      missed=None if st is None else len(actual - set(st)), extra=None if st is None else len(set(st) - actual))
    return out


def extra():
    out = {}

    def run(key, fn):
        try:
            out[key] = fn()
        except Exception as ex:  # noqa: BLE001
            traceback.print_exc()
            out[key] = dict(error=f"{type(ex).__name__}: {ex}"[:300])
        print(key, "done", flush=True)

    for name in ("real_era5_t2m_f32", "real_dem_f32", "real_s2_b04_u16", "real_goes_rad_i16"):
        a = data.load(name, "small")
        run(f"seekable_zstd/{name}", lambda: seekable_planes(a))
        run(f"bitshuffle/{name}", lambda: bitshuffle_layout(a))
    for name in ("real_s2_b04_u16", "real_s2_scl_u8", "sim_reflectance_u16"):
        a = data.load(name, "small")
        run(f"jxl_prefix/{name}", lambda: jxl_curve(a))
    for name in ("real_era5_t2m_f32", "real_dem_f32", "sim_temp_f32"):
        a = data.load(name, "small")
        run(f"sz3_prefix/{name}", lambda: sz3_prefix(a, 1e-3 * frange(a)))
    for name, size in (("real_era5_t2m_f32", "small"), ("real_dem_f32", "small"), ("real_dem_f32", "large")):
        a = data.load(name, size)
        run(f"zfp_window/{name}.{size}", lambda: zfp_window(a))
    for name in ("real_s2_scl_u8", "sim_landcover_u8"):
        for size in ("small", "large"):
            a = data.load(name, size)
            run(f"literal_tables/{name}.{size}", lambda: literal_tables(a))
    run("blosc2_special", blosc2_special)
    from . import zarr_codec

    run("zarr_codec", zarr_codec.demo)
    return out


def progressive():
    """Small PNGs of what each progressive reader returns after each step, for the slider on the site."""
    import imagecodecs

    from .bench import j2k_q_ov

    out_dir = RES.parent / "site" / "public" / "data" / "prog"
    out_dir.mkdir(parents=True, exist_ok=True)
    for f in out_dir.glob("*.png"):
        f.unlink()
    items = []
    for name in ("real_dem_f32", "real_era5_t2m_f32", "real_s2_b04_u16"):
        a = data.load(name, "small")
        rng = frange(a)
        isfl = a.dtype.kind == "f"
        eb = 1e-3 * rng if isfl else 0.0
        lo, hi = np.nanpercentile(a.astype(np.float64), [1, 99])
        sfx = "-eb" if isfl else ""

        H, W = a.shape
        y0, x0, C = (H // 2 - 128) // 64 * 64, (W // 2 - 128) // 64 * 64, 256  # the PNGs show a 256 x 256 crop of the chunk

        def png(x, f=1):
            x = np.asarray(x, np.float64)[y0 // f : (y0 + C) // f, x0 // f : (x0 + C) // f]
            u = np.clip((x - lo) / (hi - lo), 0, 1)
            return imagecodecs.png_encode((np.nan_to_num(u) * 255).astype(np.uint8))

        series = [
            ("co-wavelet-haar" + sfx, "resolution", [(f"1/{1 << k}", (lambda s, k=k: wavelet.overview(R(s), k)), 1 << k) for k in (5, 4, 3, 2, 1, 0)]),
            ("co-levels" + sfx, "resolution", [(f"1/{1 << k}", (lambda s, k=k: levels.decode(R(s), k)), 1 << k) for k in (5, 4, 3, 2, 1, 0)]),
            ("j2k-q16" if isfl else "j2k", "resolution", [(f"1/{1 << k}", (lambda s, k=k: j2k_q_ov(s, k) if isfl else j2k_ov(s, k)), 1 << k) for k in (5, 4, 3, 2, 1, 0)]),
            ("co-block" + sfx, "resolution", [("1/8 (front index)", lambda s: block.overview(R(s), 8)[0], 8), ("1/1", lambda s: block.decode(R(s)), 1)]),
            ("co-planes4", "precision", [(f"top {4 * k} bits", (lambda s, k=k: planes.decode(R(s), k)), 1) for k in range(1 if not isfl else 2, 2 * a.itemsize + 1)]),
            ("shuffle-zstd-be", "precision", [(f"top {8 * k} bits", (lambda s, k=k: shuffle_prefix_values(s, a, k)), 1) for k in range(1, a.itemsize)]),
        ]
        for key, kind, steps in series:
            if key not in E or not E[key].accepts(a):
                continue
            blob = E[key].encode(a, eb)
            rec = dict(dataset=name, codec=key, label=E[key].label, mine=E[key].mine, kind=kind, size=len(blob), raw=a.nbytes, shape=list(a.shape), crop=[y0, x0, C, C], steps=[])
            for i, (label, fn, f) in enumerate(steps):
                try:
                    s = RangeStore(blob)
                    x = np.asarray(fn(s), np.float64)
                    truth = block_mean(a, f) if f > 1 else a.astype(np.float64)
                    e = err_array(x, truth, rng)
                    fn_ = f"{name}.{key}.{i}.png"
                    (out_dir / fn_).write_bytes(png(x, f))
                    rec["steps"].append(dict(label=label, img=fn_, shape=list(x.shape), bytes=s.bytes_read, frac=s.bytes_read / len(blob), requests=s.requests, rounds=s.rounds,
                                             t_remote=model_time(s.log, "remote"), rmse=e.get("rmse"), maxerr=e.get("maxerr")))
                except Exception as ex:  # noqa: BLE001
                    print("progressive failed", name, key, label, ex)
            items.append(rec)
        (out_dir / f"{name}.truth.png").write_bytes(png(a))
    (out_dir.parent / "prog.json").write_text(json.dumps(items, separators=(",", ":"), default=float))
    print("progressive done", sum(f.stat().st_size for f in out_dir.glob("*.png")) // 1024, "KB of PNG")


def main():
    RES.mkdir(exist_ok=True)
    (RES / "bytemaps.json").write_text(json.dumps(bytemaps(), separators=(",", ":"), default=float))
    (RES / "extra.json").write_text(json.dumps(extra(), indent=1, default=float))
    progressive()
