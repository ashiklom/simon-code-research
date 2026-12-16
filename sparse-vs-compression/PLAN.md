# sparse-vs-compression: plan

## Context

Precipitation and similar fields are mostly exact zeros. Stores like Zarr, netCDF and GRIB keep them as dense
grids and let the compressor squeeze out the zeros. The question: how does an **explicit sparse representation**
(a table of (t, y, x, value) for the nonzero cells, with every other cell assumed zero) compare with that? Measure
size, speed and how the cost splits between positions and values. Start with existing sparse formats, and write new
ones only where the measurements show a gap. Result: a crossover picture (which approach wins at which zero
fraction, for clustered and for scattered zeros) and the precipitation numbers behind it.

## Where it goes: a new experiment (recommended)

- **Not `compression-exploration`.** That benchmark is built around a *lossy stage × lossless stage* matrix over 33
  general arrays, and it is finished. A sparse layout is a change of **data model** (a table, not an array), it needs
  its own axes (zero fraction, clustering, positions vs values), and it adds a dozen formats that don't fit the matrix.
  It does give the baselines: `sim_precip3d_f32` (80% zeros) is best lossless with pcodec at 5.0× (LZMA 4.6×, zstd 4.2×),
  and `real_era5_tp_f32` with bzip2 at 6.1× (LZMA 5.5×, pcodec 3.6×, zstd 3.7×).
- **Not `partial-chunk-reads`.** That one is about reading *part* of a compressed chunk. Sparse tables do allow
  subset reads, but here that is a secondary question. Its finding that "sparse fields lose" with overview predictors
  is a reason to look at sparse data on its own.
- **New experiment `sparse-vs-compression`**, standalone. Generators, loaders, codec adapters and the bench pattern are
  vendored from `compression-exploration` (with provenance notes), and its numbers are quoted as the dense baseline.

## Decisions (defaults I picked; change any on review)

- Folder `sparse-vs-compression`; pixi (conda-forge) + mise; package `svc` in `src/svc`; Vite + D3 site, as in the
  sibling experiments.
- Branch: this session's assigned branch `claude/peaceful-cerf-toifih` (instead of `exp/<folder>`). I'll ask before
  fast-forwarding `main`.
- The main track is **lossless and bit-exact** (including −0.0 and NaN). A smaller **lossy track that keeps zeros
  exact** and **access timings** are included as secondary phases (5 and 6).
- No release or S3 upload expected: the summary JSON/CSV should be small enough to commit. If that changes, I'll ask
  first.

## Data (16–64 MB per array, as in the baseline)

| Name | Source | Why |
|---|---|---|
| `sim_precip3d` | vendored `cx/sim.py:precip3d` (64×256×512, ~80% zeros) | same array as the baseline |
| `era5_tp` | vendored `cx/real.py:era5_tp` (ARCO ERA5, 8 h global) | real data, GRIB-quantised values, tiny "drizzle" values |
| `mrms_rate` | MRMS PrecipRate, CONUS 1 km, `s3://noaa-mrms-pds` (public; reachable from here), ~8 frames, window ~1024×2048 | high resolution, very sparse; −3 = no coverage, a second background value treated as NaN |
| `goes_acha` | vendored `cx/real.py:goes_acha` | sparse in NaN rather than zero, checks that the formats handle a non-zero background |
| `imerg_hh` *(optional)* | IMERG half-hourly, only if Earthdata access works here | satellite precipitation |
| **sweep** | vendored `grf` thresholded at zero fractions 50, 80, 90, 95, 98, 99, 99.5, 99.9% × {clustered (GRF), i.i.d. scatter} × {full-mantissa log-normal, quantised to 0.1 mm} | separates the effects of density, clustering and value entropy: 32 arrays of ~16 MB |

Every dataset records its zero fraction, the order-0 entropy of the mask, the empirical conditional entropy of the mask
given causal neighbours (including the previous time step), and the order-0 entropy of the nonzero values. These are
reference floors for the positions and for the values.

## Representations

**A. Dense + compressor (baselines, vendored adapters from `cx/codecs.py`).** zstd (3, 19), shuffle+zstd,
bytedelta+zstd (Blosc2), DEFLATE, bzip2, LZMA, Brotli, pcodec, JPEG XL lossless, SZ3's Huffman+zstd
(`cx/novel.py:huffzstd_*`). To answer the "just Huffman" question directly, also:
- plain order-0 canonical Huffman on 32-bit values;
- an order-0 ANS/arithmetic coder (`constriction`).

Huffman cannot spend less than 1 bit per cell, so on float32 it caps at 32× however sparse the data. ANS and LZ do
not have that floor. This is likely the main reason "just Huffman" loses to a sparse table at high zero fractions,
and the sweep will show where the cap starts to bite.

**B. Chunk-level sparsity (existing).** Zarr v3 with small chunks (16²–256² × t), `write_empty_chunks=False`, with and
without sharding. Counts the bytes of non-empty chunks plus the shard index.

**C. Sparse tables and formats (existing).**
1. scipy.sparse COO / CSR on a 2-D view ((t·y) × x), `save_npz(compressed=True)`.
2. pydata `sparse` COO and GCXS, n-D.
3. Arrow/Parquet table (t, y, x, value), sorted row-major, in three variants:
   - defaults (dictionary + zstd);
   - DELTA_BINARY_PACKED coordinates and BYTE_STREAM_SPLIT values + zstd;
   - a single linear-index column.
4. TileDB sparse array:
   - coordinate filters DoubleDelta + zstd, value filters ByteShuffle + zstd;
   - row-major vs Hilbert cell order.
5. CF-conventions "compression by gathering" in netCDF4 (index list + values, zlib/zstd). This is the existing
   standard closest to the proposed table.
6. Mask + packed values:
   - mask coded as bit-packed + zstd, PNG, WebP lossless, JPEG XL lossless, or run lengths + zstd;
   - values in scan order with zstd, shuffle+zstd or pcodec.
7. LERC with its native valid-pixel mask (RLE).
8. OpenVDB FloatGrid with background 0 (sparse voxel tree, Blosc), if conda-forge's Python bindings work.
9. Binsparse (the proposed sparse spec for Zarr/HDF5), if a usable Python implementation exists. If none does, it
   gets its own minimal implementation in phase 8, after everything else is done.

**D. New formats, only if A–C leave a gap** (each is justified by a measured gap, e.g. mask bytes well above the
conditional-entropy floor). Candidates:
- **N1** a context-modelled mask: adaptive binary arithmetic coding with a causal 3-D neighbourhood context
  (JBIG-style, including the previous time step);
- **N2** nonzero values predicted from already-decoded wet neighbours, with integer residuals on the float bits
  (fpzip-style) coded with ANS or pcodec;
- **N3** an adaptive block hybrid: per tile, choose empty, sparse list or dense codec, whichever is smallest.

## Phases

1. **Setup.** Folder skeleton (README, PROMPT.md with this conversation, PLAN.md, publish.toml), pixi env, vendored
   code (`sim.py` subset, `real.py` subset, codec adapters, `huffzstd`, `bench.timed`/`Writer`) with provenance
   headers. Round-trip tests for every representation, including edge cases (all zeros, no zeros, a single nonzero at
   a corner, −0.0, NaN).
2. **Data.** `svc data` (generators + downloads to git-ignored `/data/`) and `svc entropy` (the floors above).
3. **Benchmark A–C.** `svc bench` runs single-threaded on a pinned core and writes resumable JSONL records. Each record
   holds: bytes, ratio, bits per cell, bits per nonzero, position bytes vs value bytes where the format separates them,
   encode/decode MB/s, and a bit-exact flag (a failure is reported, never dropped).
4. **Gap analysis → new formats.** Compare position bytes with the mask floors and value bytes with the value floors.
   Implement only the N-candidates that address a gap of more than ~10%, add them to the bench, and report a candidate
   as a negative result if it doesn't help.
5. **Lossy, zeros kept exact (secondary).**
   - Dense: SZ3 and scale–offset → pcodec at 10⁻³ and 10⁻⁴ × range (vendored adapters).
   - Sparse: the best sparse layout with values quantised to the same absolute bound and zeros exact.
   - Report size, maximum error, and false-wet / false-dry cell counts (SZ3 is expected to turn some zeros into
     tiny nonzero values).
6. **Access (secondary).** For the best format of each family, time:
   - decoding to a dense array;
   - wet-cell statistics without densifying (count, sum, count above a threshold);
   - bytes and requests for one time step and for a 256² box (Parquet row groups, TileDB subarray, Zarr chunks).
7. **Summaries and site.** `svc summarize` writes `results/*.csv` and `site/public/data/*.json`. Site pages:
   - **Results:** crossover chart of ratio vs zero fraction per family, clustered vs scattered; a bar chart of the
     position/value split; tables per real dataset;
   - **Formats:** how each layout stores positions, with small byte-layout diagrams, and the Huffman 1-bit floor;
   - **Datasets.**

   Then the README, a line in the root README, and TRANSCRIPT.md.
8. **Binsparse MVP (last, only if no usable Python implementation was found in phase 3).** Write a minimal
   implementation of the Binsparse spec:
   - the JSON descriptor plus binary arrays in Zarr v3 and HDF5;
   - the COO and CSR formats (and the n-D COO / CSF variants if the spec defines them by then);
   - the spec's value and index types, with zstd on each array.

   Add round-trip tests, checking against the spec's example files if there are any. Add the MVP to the benchmark
   as one more sparse format, and update the summaries, the site and the README.

## Critical files

- New: `sparse-vs-compression/{pixi.toml, mise.toml, pyproject.toml, publish.toml, README.md, PROMPT.md, PLAN.md}`,
  `src/svc/{cli,data,entropy,dense,sparse,novel,bench,summarize}.py` (plus `binsparse.py` if phase 8 runs), `tests/`,
  `site/`.
- Vendored from: `compression-exploration/src/cx/sim.py` (`grf`, `precip3d`), `real.py` (`era5_tp`, `goes_acha`),
  `codecs.py` (`_blosc2`, `_pcodec`, `_img`, `_ic_bytes`, `build_lossless` subset), `novel.py` (`huffzstd_*`),
  `bench.py` (`timed`, `Writer`).
- Edited: root `README.md` (one line, newest first).

## Verification

- `mise run test`: round-trip bit-exactness for every representation and edge case.
- Theory sanity checks: on the i.i.d. sweep the best mask coder lands within a few % of n·H(p). Pure Huffman never beats
  32×. Dense baselines on `sim_precip3d` / `era5_tp` reproduce the `compression-exploration` ratios to within ~2%.
- Every benchmark record is round-trip checked; the summary counts and lists any failure.
- Site: `uv run _helpers/build_site.py --only sparse-vs-compression` and `git status --short --ignored`. Final test:
  build from a clean clone of the commit, serve it, and open every page with Playwright (data loads, no console
  errors, no 404s).
