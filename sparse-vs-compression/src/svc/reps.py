"""All representations of a whole array.

- dense:   dense array + a general or numeric compressor (adapters vendored from compression-exploration/src/cx/codecs.py)
- entropy: dense array + a plain order-0 entropy coder (Huffman, rANS): the "just Huffman" baseline
- chunked: Zarr v3 with small chunks that are not written when they hold only the background (write_empty_chunks=False)
- table / tree / maskval: explicit sparse layouts from existing libraries (scipy, pydata sparse, Parquet, TileDB, CF gather in
  netCDF-4, Binsparse, LERC valid mask, OpenVDB)

Positions-only and values-only coders (components) are in components.py; mask + values layouts are their sums.
"""

from __future__ import annotations

import pickle

import numpy as np

from . import coders as K
from .common import Encoded, Rep, enc_bytes, enc_path, fresh, gather, scatter, value_mask, workdir


def _ic():
    import imagecodecs

    return imagecodecs


def as_2d(a: np.ndarray) -> np.ndarray:
    return a if a.ndim == 2 else a.reshape(-1, a.shape[-1])


# ============================================================================================ dense


def _bytes_rep(key, name, enc_fn, dec_fn, impl, family="dense", note=""):
    def enc(a, bg):
        return enc_bytes(enc_fn(np.ascontiguousarray(a).reshape(-1).view(np.uint8)))

    def dec(e, dtype, shape, bg):
        return np.frombuffer(dec_fn(e.payload), np.uint8).view(dtype).reshape(shape)

    return Rep(key, name, family, impl, enc, dec, note=note)


def _ic_rep(key, name, codec, level=None, **kw):
    ic = _ic()
    e, d = getattr(ic, codec + "_encode"), getattr(ic, codec + "_decode")
    lv = {} if level is None else {"level": level}
    return _bytes_rep(key, name, lambda x: e(x, **lv, **kw), d, f"lib{codec} (imagecodecs)")


def _blosc2_rep(key, name, filters):
    import blosc2

    F = {"shuffle": blosc2.Filter.SHUFFLE, "bitshuffle": blosc2.Filter.BITSHUFFLE, "bytedelta": blosc2.Filter.BYTEDELTA}

    def enc(a, bg):
        raw = np.ascontiguousarray(a).reshape(-1).view(np.uint8)
        step = (256 << 20) // a.itemsize * a.itemsize
        parts = [blosc2.compress2(raw[i : i + step], typesize=a.itemsize, clevel=5, codec=blosc2.Codec.ZSTD,
                                  filters=[F[f] for f in filters], nthreads=1) for i in range(0, raw.size, step)]
        return enc_bytes(pickle.dumps(parts, protocol=5))

    def dec(e, dtype, shape, bg):
        raw = b"".join(blosc2.decompress2(p, nthreads=1) for p in pickle.loads(e.payload))
        return np.frombuffer(raw, dtype).reshape(shape)

    return Rep(key, name, "dense", "c-blosc2 (1 thread, clevel 5)", enc, dec)


def _pcodec_rep():
    import pcodec

    def enc(a, bg):
        return enc_bytes(pcodec.standalone.simple_compress(np.ascontiguousarray(a).reshape(-1), pcodec.ChunkConfig(compression_level=8)))

    def dec(e, dtype, shape, bg):
        return np.asarray(pcodec.standalone.simple_decompress(e.payload)).reshape(shape)

    return Rep("pcodec", "pcodec (level 8)", "dense", "pcodec (PyPI)", enc, dec)


def _jxl_rep():
    ic = _ic()

    def enc(a, bg):
        return enc_bytes(ic.jpegxl_encode(np.ascontiguousarray(as_2d(a)), lossless=True))

    def dec(e, dtype, shape, bg):
        return np.asarray(ic.jpegxl_decode(e.payload)).reshape(shape).astype(dtype, copy=False)

    def acc(a, bg):
        return None if a.dtype in (np.float32, np.uint8, np.uint16) else "float32 or ≤16-bit unsigned only"

    return Rep("jxl", "JPEG XL lossless", "dense", "libjxl (imagecodecs)", enc, dec, accepts=acc,
               note="rows = all leading dimensions × lat; one 2-D image")


def _lerc_dense_rep():
    ic = _ic()

    def enc(a, bg):
        return enc_bytes(ic.lerc_encode(np.ascontiguousarray(as_2d(a)), level=0.0))

    def dec(e, dtype, shape, bg):
        return np.asarray(ic.lerc_decode(e.payload)).reshape(shape).astype(dtype, copy=False)

    def acc(a, bg):
        return "NaN needs LERC's mask (see lerc-mask)" if a.dtype.kind == "f" and np.isnan(a).any() else None

    return Rep("lerc0", "LERC lossless (no mask)", "dense", "LERC 4 (imagecodecs)", enc, dec, accepts=acc,
               note="maxZError = 0 is value-exact but stores −0.0 as +0.0")


def build_dense() -> list[Rep]:
    return [
        _ic_rep("zstd-3", "zstd (level 3)", "zstd", 3),
        _ic_rep("zstd-19", "zstd (level 19)", "zstd", 19),
        _ic_rep("deflate-6", "DEFLATE (level 6)", "deflate", 6),
        _ic_rep("brotli-6", "Brotli (level 6)", "brotli", 6),
        _ic_rep("bzip2-9", "bzip2 (BWT)", "bz2", 9),
        _ic_rep("lzma-6", "LZMA / xz (level 6)", "lzma", 6),
        _blosc2_rep("shuffle+zstd", "byte shuffle + zstd", ["shuffle"]),
        _blosc2_rep("bitshuffle+zstd", "bit shuffle + zstd", ["bitshuffle"]),
        _blosc2_rep("bytedelta+zstd", "shuffle + bytedelta + zstd", ["shuffle", "bytedelta"]),
        _pcodec_rep(),
        _jxl_rep(),
        _lerc_dense_rep(),
    ]


# ============================================================================================ entropy only


def build_entropy() -> list[Rep]:
    def r(key, name, e, d, note=""):
        def enc(a, bg):
            b, parts = e(a)
            return Encoded(b, len(b), parts)

        def dec(x, dtype, shape, bg):
            return d(x.payload, dtype, shape)

        return Rep(key, name, "entropy", "this experiment (numba) / constriction", enc, dec, note=note)

    return [
        r("huff-bytes", "Huffman on bytes", lambda a: K.huff_bytes_encode(a, False), lambda b, dt, sh: K.huff_bytes_decode(b, dt, sh, False),
          "one model over all bytes; ≥ 1 bit per byte, so ≤ 8× for any input"),
        r("shuffle+huff", "byte shuffle + Huffman", lambda a: K.huff_bytes_encode(a, True), lambda b, dt, sh: K.huff_bytes_decode(b, dt, sh, True),
          "one model per byte position; still ≥ 1 bit per byte"),
        r("huff-values", "Huffman on whole values", lambda a: K.huff_values_encode(a), lambda b, dt, sh: K.huff_values_decode(b, dt, sh),
          "one symbol per distinct value; ≥ 1 bit per cell, so ≤ 32× for float32; the table of distinct values is counted"),
        r("huff-values+zstd", "Huffman on values + zstd (SZ3 back end)", lambda a: K.huff_values_encode(a, True),
          lambda b, dt, sh: K.huff_values_decode(b, dt, sh, True), "zstd after Huffman removes the 1-bit floor by matching runs of zero codes"),
        r("ans-values", "rANS on whole values", K.ans_values_encode, K.ans_values_decode,
          "order-0 arithmetic-style coding: no 1-bit floor; reaches the order-0 entropy plus the table"),
        r("shuffle+ans", "byte shuffle + rANS", K.ans_bytes_encode, K.ans_bytes_decode),
    ]


# ============================================================================================ chunked (Zarr, empty chunks skipped)


def _zarr_rep(chunks2d, shard: bool):
    import zarr
    from zarr.codecs import ZstdCodec

    tag = f"{chunks2d[0]}x{chunks2d[1]}"
    key = f"zarr-{tag}" + ("-shard" if shard else "")

    def enc(a, bg):
        p = fresh(workdir() / f"{key}.zarr")
        chunks = (1, *chunks2d) if a.ndim == 3 else chunks2d
        chunks = tuple(min(c, s) for c, s in zip(chunks, a.shape))
        kw = {}
        if shard:
            kw["shards"] = tuple(-(-s // c) * c for s, c in zip(a.shape, chunks))
        z = zarr.create_array(store=str(p), shape=a.shape, chunks=chunks, dtype=a.dtype, fill_value=bg, compressors=ZstdCodec(level=3),
                              config={"write_empty_chunks": False}, zarr_format=3, **kw)
        z[...] = a
        e = enc_path(p)
        nfiles = sum(1 for f in p.rglob("c/**/*") if f.is_file()) if (p / "c").exists() else 0
        e.extra["files"] = nfiles
        return e

    def dec(e, dtype, shape, bg):
        return zarr.open_array(str(e.payload), mode="r")[...]

    name = f"Zarr v3, {tag} chunks" + (", one shard" if shard else "") + ", empty chunks skipped"
    return Rep(key, name, "chunked", "zarr-python 3 (zstd 3)", enc, dec,
               note="chunks equal to the fill value are not stored" + ("; inner chunks in one shard, empty ones absent from the index" if shard else ""))


def build_chunked() -> list[Rep]:
    return [_zarr_rep((32, 32), False), _zarr_rep((128, 128), False), _zarr_rep((512, 512), False),
            _zarr_rep((32, 32), True), _zarr_rep((128, 128), True)]


# ============================================================================================ sparse tables / formats


def _shape2(shape):
    return int(np.prod(shape[:-1])), int(shape[-1])


def _scipy_rep(fmt):
    import scipy.sparse as ss

    def enc(a, bg):
        idx, vals = gather(a, bg)
        R, C = _shape2(a.shape)
        m = ss.coo_array((vals, (idx // C, idx % C)), shape=(R, C))
        if fmt == "csr":
            m = m.tocsr()
        p = fresh(workdir() / f"scipy-{fmt}.npz")
        ss.save_npz(p, m, compressed=True)
        return enc_path(p)

    def dec(e, dtype, shape, bg):
        m = ss.load_npz(e.payload).tocoo()
        C = shape[-1]
        return scatter(shape, dtype, bg, m.row.astype(np.int64) * C + m.col, m.data)

    return Rep(f"scipy-{fmt}", f"scipy.sparse {fmt.upper()} (2-D view, save_npz)", "table", "scipy.sparse (zip DEFLATE)", enc, dec, sparse=True,
               note="2-D view: rows = all leading dimensions × lat; scipy assumes a zero background, the background is re-applied on read")


def _pydata_rep(fmt):
    import sparse

    def enc(a, bg):
        idx, vals = gather(a, bg)
        coords = np.stack(np.unravel_index(idx, a.shape))
        m = sparse.COO(coords, vals, shape=a.shape, fill_value=a.dtype.type(bg), sorted=True, has_duplicates=False)
        if fmt == "gcxs":
            m = sparse.GCXS(m)
        p = fresh(workdir() / f"pydata-{fmt}.npz")
        sparse.save_npz(str(p), m, compressed=True)
        return enc_path(p)

    def dec(e, dtype, shape, bg):
        m = sparse.load_npz(str(e.payload))
        if not isinstance(m, sparse.COO):
            m = m.tocoo()
        idx = np.ravel_multi_index(tuple(m.coords), shape)
        return scatter(shape, dtype, bg, idx, m.data)

    return Rep(f"pydata-{fmt}", f"pydata/sparse {fmt.upper()} (n-D, save_npz)", "table", "sparse (zip DEFLATE)", enc, dec, sparse=True,
               note="int64 coordinates as the library stores them" if fmt == "coo" else "generalized CSR: compressed along the first axis")


def _parquet_rep(variant):
    import pyarrow as pa
    import pyarrow.parquet as pq

    from .common import min_uint

    def enc(a, bg):
        idx, vals = gather(a, bg)
        if variant == "linear":
            t = pa.table({"idx": pa.array(idx.astype(min_uint(max(a.size - 1, 1)))), "value": pa.array(vals)})
        else:
            cols = np.unravel_index(idx, a.shape)
            names = ["t", "y", "x"][-a.ndim:] if a.ndim <= 3 else [f"d{i}" for i in range(a.ndim)]
            t = pa.table({**{n: pa.array(c.astype(min_uint(max(s - 1, 1)))) for n, c, s in zip(names, cols, a.shape)}, "value": pa.array(vals)})
        p = fresh(workdir() / f"parquet-{variant}.parquet")
        if variant == "default":
            pq.write_table(t, p)
        elif variant == "zstd":
            pq.write_table(t, p, compression="zstd")
        else:
            enc_ = {n: "DELTA_BINARY_PACKED" for n in t.column_names if n != "value"}
            if a.dtype.kind == "f":
                enc_["value"] = "BYTE_STREAM_SPLIT"
            pq.write_table(t, p, compression="zstd", use_dictionary=False, column_encoding=enc_)
        e = enc_path(p)
        md = pq.ParquetFile(p).metadata
        pos = val = 0
        for rg in range(md.num_row_groups):
            for ci in range(md.num_columns):
                c = md.row_group(rg).column(ci)
                if c.path_in_schema == "value":
                    val += c.total_compressed_size
                else:
                    pos += c.total_compressed_size
        e.parts = {"positions": pos, "values": val}
        return e

    def dec(e, dtype, shape, bg):
        t = pq.read_table(e.payload)
        vals = t.column("value").to_numpy()
        if "idx" in t.column_names:
            idx = t.column("idx").to_numpy().astype(np.int64)
        else:
            idx = np.ravel_multi_index(tuple(t.column(n).to_numpy().astype(np.int64) for n in t.column_names if n != "value"), shape)
        return scatter(shape, dtype, bg, idx, vals)

    names = {"default": "Parquet (t, y, x, value), pyarrow defaults (dictionary + Snappy)",
             "zstd": "Parquet (t, y, x, value), dictionary + zstd",
             "tuned": "Parquet (t, y, x, value), delta-coded coordinates, byte-stream-split values, zstd",
             "linear": "Parquet (linear index, value), delta + byte-stream-split, zstd"}
    return Rep(f"parquet-{variant}", names[variant], "table", "pyarrow", enc, dec, sparse=True,
               note="rows sorted in row-major order; smallest unsigned type per coordinate column")


def _tiledb_rep(order):
    import tiledb

    def enc(a, bg):
        idx, vals = gather(a, bg)
        p = fresh(workdir() / f"tiledb-{order}")
        ctx = tiledb.Ctx({"sm.compute_concurrency_level": "1", "sm.io_concurrency_level": "1"})
        names = ["t", "y", "x"][-a.ndim:]
        tiles = [1, 256, 256][-a.ndim:]
        dims = [tiledb.Dim(name=n, domain=(0, s - 1), tile=min(tl, s), dtype=np.int32,
                           filters=tiledb.FilterList([tiledb.DoubleDeltaFilter(), tiledb.ZstdFilter(level=3)]))
                for n, s, tl in zip(names, a.shape, tiles)]
        attr = tiledb.Attr(name="v", dtype=a.dtype, filters=tiledb.FilterList([tiledb.ByteShuffleFilter(), tiledb.ZstdFilter(level=3)]))
        schema = tiledb.ArraySchema(domain=tiledb.Domain(*dims, ctx=ctx), attrs=[attr], sparse=True, cell_order=order,
                                    tile_order="row-major", capacity=100_000, ctx=ctx)
        tiledb.Array.create(str(p), schema, ctx=ctx)
        coords = np.unravel_index(idx, a.shape)
        with tiledb.open(str(p), "w", ctx=ctx) as A:
            A[tuple(c.astype(np.int32) for c in coords)] = {"v": vals}
        return enc_path(p)

    def dec(e, dtype, shape, bg):
        ctx = tiledb.Ctx({"sm.compute_concurrency_level": "1", "sm.io_concurrency_level": "1"})
        with tiledb.open(str(e.payload), "r", ctx=ctx) as A:
            r = A.query(order="U")[:]
        names = ["t", "y", "x"][-len(shape):]
        idx = np.ravel_multi_index(tuple(r[n].astype(np.int64) for n in names), shape)
        return scatter(shape, dtype, bg, idx, r["v"])

    return Rep(f"tiledb-{order}", f"TileDB sparse array, {order} cell order", "table", "TileDB-Py (1 thread)", enc, dec, sparse=True,
               note="coordinates: double-delta + zstd; values: byte shuffle + zstd; space tiles 1×256×256, 100k cells per data tile")


def _netcdf_gather_rep(comp):
    import netCDF4

    def enc(a, bg):
        idx, vals = gather(a, bg)
        p = fresh(workdir() / f"gather-{comp}.nc")
        names = ["time", "lat", "lon"][-a.ndim:]
        with netCDF4.Dataset(p, "w") as nc:
            for n, s in zip(names, a.shape):
                nc.createDimension(n, s)
            nc.createDimension("cell", max(idx.size, 1))
            kw = dict(compression=comp, complevel=4 if comp == "zlib" else 3, shuffle=True)
            it = "u4" if a.size < 2**32 else "u8"
            iv = nc.createVariable("cell", it, ("cell",), **kw)
            iv.compress = " ".join(names)
            vv = nc.createVariable("value", a.dtype, ("cell",), **kw)
            vv.set_auto_maskandscale(False)
            vv.setncattr("background_value", a.dtype.type(bg))
            vv.setncattr("n_cells", np.int64(idx.size))  # the 'cell' dimension cannot be 0 long here
            if idx.size:
                iv[:] = idx
                vv[:] = vals
        return enc_path(p)

    def dec(e, dtype, shape, bg):
        with netCDF4.Dataset(e.payload) as nc:
            nc.set_auto_maskandscale(False)
            n = int(nc["value"].getncattr("n_cells")) if "n_cells" in nc["value"].ncattrs() else nc.dimensions["cell"].size
            idx = np.asarray(nc["cell"][:n]).astype(np.int64)
            vals = np.asarray(nc["value"][:n])
        return scatter(shape, dtype, bg, idx, vals)

    name = ("netCDF-4, CF compression by gathering (zlib 4 + shuffle)" if comp == "zlib" else
            "netCDF-4, CF compression by gathering (zstd 3; the requested shuffle is silently not applied)")
    note = "CF-conventions list of linear indices into (time, lat, lon) plus one value per listed cell"
    if comp == "zstd":
        note += ("; netCDF4-python 1.7.5 / netcdf-c 4.10.1 write only the zstd filter (HDF5 filter 32015) when asked for "
                 "compression='zstd', shuffle=True, so this is zstd without shuffle")
    return Rep(f"cf-gather-{comp}", name, "table", "netCDF4-python / HDF5", enc, dec, sparse=True, note=note)


def _binsparse_rep(fmt, container):
    import binsparse
    from binsparse.conversions import scipy as bsc
    from binsparse.conversions import sparse as bsp

    def enc(a, bg):
        idx, vals = gather(a, bg)
        if fmt == "coo-nd":
            import sparse

            coords = np.stack(np.unravel_index(idx, a.shape)).astype(np.uint32 if max(a.shape) < 2**32 else np.uint64)
            t = bsp.from_sparse(sparse.COO(coords, vals, shape=a.shape, fill_value=a.dtype.type(bg), sorted=True, has_duplicates=False))
        else:
            import scipy.sparse as ss

            R, C = _shape2(a.shape)
            m = ss.coo_array((vals, (idx // C, idx % C)), shape=(R, C))
            if fmt == "csr":
                m = m.tocsr()
            t = bsc.from_scipy(m)
        p = fresh(workdir() / f"binsparse-{fmt}.{container}")
        if container == "h5":
            import h5py

            class GzipH5(binsparse.HDF5BinsparseContainer):
                def _write_buffer(self, key, value):
                    if key in self.group:
                        del self.group[key]
                    self.group.create_dataset(key, data=value, compression="gzip", compression_opts=4, shuffle=True,
                                              chunks=(min(value.size, 1 << 18),) if value.ndim == 1 and value.size else None)

            with h5py.File(p, "w") as f:
                t.serialize(GzipH5(f))
        else:
            binsparse.save_binsparse(t, str(p))
        return enc_path(p)

    def dec(e, dtype, shape, bg):
        t = binsparse.load_binsparse(str(e.payload))
        if fmt == "coo-nd":
            m = bsp.to_sparse(t)
            idx = np.ravel_multi_index(tuple(m.coords.astype(np.int64)), shape)
            return scatter(shape, dtype, bg, idx, m.data)
        m = bsc.to_scipy(t).tocoo()
        return scatter(shape, dtype, bg, m.row.astype(np.int64) * shape[-1] + m.col, m.data)

    cname = {"zarr": "Zarr v3 (zarr-python default zstd)", "h5": "HDF5 (gzip 4 + shuffle)"}[container]
    fname = {"coo": "COO matrix (2-D view)", "csr": "CSR matrix (2-D view)", "coo-nd": "n-D COO tensor"}[fmt]
    return Rep(f"binsparse-{fmt}-{container}", f"Binsparse {fname}, {cname}", "table", "binsparse (reference Python implementation)", enc, dec,
               sparse=True, note="Binsparse spec: JSON descriptor + one binary array per index/pointer/value buffer")


def _lerc_mask_rep():
    import lerc

    def enc(a, bg):
        x = np.ascontiguousarray(a.reshape(-1, *a.shape[-2:]))
        m = value_mask(x, bg)
        y = np.where(m, x, np.zeros(1, x.dtype))
        res, nbytes, blob = lerc.encode(y, 1, True, m.astype(np.uint8), 0.0, 1)
        if res:
            raise RuntimeError(f"lerc.encode {res}")
        return enc_bytes(bytes(blob[:nbytes]))

    def dec(e, dtype, shape, bg):
        res, arr, mask = lerc.decode(e.payload)[:3]
        if res:
            raise RuntimeError(f"lerc.decode {res}")
        n = int(np.prod(shape))
        if mask is None:  # LERC drops the mask when every cell is valid
            return np.asarray(arr).astype(dtype, copy=False).reshape(shape)
        mk = np.asarray(mask).astype(bool)
        if mk.size != n:  # LERC keeps a single band's mask when the mask is the same in every band
            mk = np.broadcast_to(mk.reshape(-1, *shape[-2:])[:1], (n // (shape[-2] * shape[-1]), *shape[-2:]))
        mk = mk.reshape(shape)
        out = np.full(shape, bg, dtype)
        if mk.any():
            out[mk] = np.asarray(arr).reshape(shape)[mk].astype(dtype)
        return out

    return Rep("lerc-mask", "LERC lossless with valid-pixel mask", "maskval", "LERC 4 (pylerc)", enc, dec, sparse=True,
               note="one mask per band (time step), run-length coded by LERC; −0.0 becomes +0.0")


def _openvdb_rep():
    import openvdb

    def enc(a, bg):
        g = openvdb.FloatGrid(float(bg))
        g.copyFromArray(np.ascontiguousarray(a.astype(np.float32)), (0, 0, 0), 0.0)
        g.name = "v"
        p = fresh(workdir() / "grid.vdb")
        openvdb.write(str(p), grids=[g])
        e = enc_path(p)
        e.extra["active"] = int(g.activeVoxelCount())
        return e

    def dec(e, dtype, shape, bg):
        g = openvdb.read(str(e.payload), "v")
        out = np.full(shape, bg, np.float32)
        g.copyToArray(out, (0, 0, 0))
        return out.astype(dtype, copy=False)

    def acc(a, bg):
        if a.dtype != np.float32 or a.ndim != 3:
            return "float32 3-D only"
        if not (bg == 0 or bg == bg) or np.isnan(bg):
            return "background must be a number"
        return None

    return Rep("openvdb", "OpenVDB FloatGrid (sparse voxel tree)", "tree", "OpenVDB (Python bindings)", enc, dec, accepts=acc, sparse=True,
               note="voxels equal to the background (tolerance 0) are inactive; 8³ leaf nodes with active masks; file written with its default (Blosc) compression")


def build_sparse() -> list[Rep]:
    return [
        _scipy_rep("coo"), _scipy_rep("csr"), _pydata_rep("coo"), _pydata_rep("gcxs"),
        _parquet_rep("default"), _parquet_rep("zstd"), _parquet_rep("tuned"), _parquet_rep("linear"),
        _tiledb_rep("row-major"), _tiledb_rep("hilbert"),
        _netcdf_gather_rep("zlib"), _netcdf_gather_rep("zstd"),
        _binsparse_rep("coo", "zarr"), _binsparse_rep("csr", "zarr"), _binsparse_rep("coo-nd", "zarr"), _binsparse_rep("coo-nd", "h5"),
        _lerc_mask_rep(), _openvdb_rep(),
    ]


def build_all() -> dict[str, Rep]:
    out = {}
    for b in (build_dense, build_entropy, build_chunked, build_sparse):
        for r in b():
            out[r.key] = r
    return out
