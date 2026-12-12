# partial-chunk-reads: plan

## Context

Conventional wisdom for chunked arrays (Zarr, HDF5, COG) says a compressed chunk is the smallest readable unit. But
codecs keep structure: entropy tables, histogram bins, block headers, low-pass coefficients, byte/bit planes,
hierarchy levels. This experiment asks whether reading **only part of a compressed chunk** and using that
"compression metadata" can deliver:

- **U1 Overviews**: coarser approximations, as COG/Zarr pyramids do.
- **U2 Summary statistics**: chunk and regional mean / SD without loading every value.
- **U3 Find / filter**: decide before a full read whether a value (or range) can occur in the chunk.
- **U4 Reduced precision**: decode only the high-order bits.

First with existing codecs as they are; then with my own implementations of the same algorithm classes whose byte
layout is rearranged to be "cloud optimized" (metadata consolidated at the front, fewer and larger range reads). Each
is compared with reading and decoding the full chunk on: fraction of chunk bytes read, number of range requests,
CPU time, peak memory, and error/bias vs the exact answer. Simulated and real data, with `compression-exploration`
as the baseline (its datasets, codec adapters, ratios and speeds).

Decisions you've made: follow CLAUDE.md for git (`exp/partial-chunk-reads`, fast-forward `main` at checkpoints);
latency = instrumented range-read log + latency model, spot-checked on real S3/CloudFront (I ask before uploading);
site = Vite + D3.

Folder name: `partial-chunk-reads`.

## What the baseline tells us (from `compression-exploration`)

- Best lossless general codecs: pcodec (3.9× geo-mean), byte-shuffle + bytedelta + zstd (3.7×), shuffle + zstd (3.1×);
  JPEG XL / JPEG-LS / J2K for integer rasters. Best lossy at 10⁻³·range: SZ3, scale-offset → JPEG XL/pcodec, JPEG-LS near.
- So the codecs people would actually use are **predictive or delta-based** (pcodec delta, SZ3, JPEG-LS/XL predictors).
  That is the central tension for this experiment: prediction moves the stored metadata from the *value* domain to the
  *residual* domain. Every "cloud-optimized" variant below is therefore also scored on **ratio lost vs the best codec
  of its class from the baseline**, so we see what the partial-read ability costs.
- Reusable code (vendored, with provenance notes; experiments must not import each other):
  `compression-exploration/src/cx/sim.py` (seeded generators), `real.py` (public-bucket loaders), `codecs.py`
  (adapters: Blosc2, pcodec, LERC, GRIB, ZFP, SZ3, J2K, JXL …), `novel.py` (numba SZ3 interpolation port `_sz_interp`,
  `lerc_block_encode`, `wavelet_encode`, `dct_encode`, canonical Huffman `huffzstd_*`), and the bench runner pattern
  (`bench.py`: pinned core, resumable JSONL records).

## Approach

### Phase 0: setup and format survey

- `pixi.toml` (conda-forge: same stack as the baseline, trimmed) + `mise.toml` (node 22, tasks) + package `pcr`
  (`src/pcr`). pixi and mise are not installed in this container; install them first.
- For every codec below, confirm the byte layout from the spec/source and write a small **layout parser** that
  returns labelled byte ranges (`header`, `table`, `block i`, `plane k`, `level l` …). The same ranges drive the
  partial readers and the byte-map diagrams on the site.
- Output: a table "what is stored, where, and is it addressable": *at front* / *chained* (must hop block to block) /
  *interleaved* (needs full entropy decode) / *at end*.

### Phase 1: existing codecs, as they are ("does it work at all?")

Encoders are stock libraries with stock or documented non-default settings; only the *reader* is custom. Each probe is
a yes/no first, then measured.

| # | Codec (class) | Metadata probed | Use cases |
|---|---|---|---|
| P1 | DEFLATE / zlib | first block's Huffman code lengths (literal set); prefix stream-decode | U3, U4 |
| P2 | zstd | block-size chain; literal Huffman weights per block; FSE tables; prefix decode; seekable-zstd frames + seek table | U3, U4 |
| P3 | shuffle + zstd/DEFLATE (numcodecs, HDF5), little- vs **big-endian** | prefix of the stream = first byte plane(s) | U4, U2 |
| P4 | Blosc / Blosc2 | header + `bstarts`; per-byte split streams inside a block; special-value chunks | U4, U2 |
| P5 | bitshuffle + LZ4/zstd | block headers, bit-plane order inside a block | U4 |
| P6 | pcodec | chunk metadata bins (weight, lower bound, offset bits) = a histogram; one pcodec chunk per array chunk vs default paging | U2, U3 |
| P7 | LERC2 | blob header (zMin, zMax, valid count); 8×8 block offsets and bit widths | U2, U3, U1 |
| P8 | GRIB2 simple / complex packing | reference value + bit width; group references, widths, lengths | U2, U3 |
| P9 | JPEG 2000 / HTJ2K (OpenJPEG via imagecodecs, glymur or GDAL) | resolution- and quality-progressive codestream, TLM/PLT indexes, truncated decode; GDAL's JP2 overviews over range requests | U1, U4 |
| P10 | Progressive JPEG (8/12-bit), JPEG XL progressive | DC scan / DC frame from a prefix | U1, U2 |
| P11 | ZFP | fixed-rate block addressing; DC coefficient per block | U1, U2 |
| P12 | SZ3 (interpolation) | zstd prefix → Huffman table → coarse-level codes | U1 |
| P13 | SPERR | truncated embedded bitstream; low-resolution decode | U1, U4 |
| P14 | Container level (no codec bytes at all) | compressed chunk length from the Zarr shard index / HDF5 chunk index | U2 triage |

For each probe the result is one of: **works** (measured), **works only with non-default settings** (which), **works
but needs N chained requests** (measured), or **dead end** (why).

What the specs and sources already say (checked while planning; each is re-confirmed empirically in Phase 0):

- **pcodec (P6).** Chunk metadata holds, per latent variable, bins of (weight, lower bound, offset bits). Weights are
  normalized to 2^`ans_size_log` (≤ 2¹⁴), not exact counts. Bins describe values only in Classic mode with no delta;
  otherwise they describe latents/residuals. The standalone format (what numcodecs' `PCodec` writes) has no byte
  lengths, so the next chunk's metadata can't be reached without decoding, and the default is one pco chunk per
  262,144 values. So the probe uses three settings: defaults; one pco chunk per array chunk (≤ 2²⁴ values); and that
  plus `delta = none`, mode Classic. The Python package doesn't expose bins, so I write a bit-level metadata parser.
  Inside a page, bin indices and offsets are interleaved per 256 values, so "bins only" decoding (U4) needs Phase 2.
- **Blosc (P4).** 16-byte header + `bstarts` gives block access in one extra request. Split blocks hold one stream per
  byte, each prefixed by its size (chained), **byte 0 first = least significant for little-endian data**. Blosc1 splits
  for every codec except zstd by default; Blosc2 exposes `splitmode`. Blosc2 flags all-zero / NaN / repeated-value
  chunks in the header.
- **zstd (P2).** 3-byte block headers carry the block size (blocks ≤ 128 KB), so tables are reachable by hopping:
  one small request per block. Treeless, raw and RLE blocks carry no table. The seekable format puts its seek table
  at the **end** of the file.
- **bitshuffle (P5).** 12-byte header, each block prefixed by its size (chained), default block 8192 bytes; planes
  appear least-significant first for little-endian data.
- **LERC2 (P7).** zMin, zMax, valid count, blob size and max error are in the fixed header; v≥4 adds per-depth min/max
  after the mask. Block minima and bit widths are interleaved with block data, and the whole-image Huffman modes (8-bit
  data, lossless float) have no block headers at all.
- **GRIB2 (P8).** Template 7.2 stores all group references, then all widths, then all lengths, then the data: an
  existing format with consolidated block metadata. With spatial differencing (7.3) the groups describe differences,
  not values.
- **JPEG 2000 (P9).** imagecodecs writes a single quality layer with no progression/PLT/TLM control, so I encode with
  glymur or GDAL's JP2OpenJPEG (PROGRESSION, PLT, TLM, RESOLUTIONS, QUALITY) and decode truncated or reduced-resolution
  streams with OpenJPEG ≥ 2.5 (non-strict). Whether GDAL fetches fewer bytes for an overview over HTTP is measured.
- **JPEG XL (P10).** The frame starts with a TOC of section sizes; the lossy mode always codes a 1:8 image first;
  lossless is progressive only with the Squeeze transform. imagecodecs can't decode partial files; `djxl
  --allow_partial_files` can, if conda-forge's `libjxl-tools` ships it.
- **ZFP (P11).** Fixed-rate mode gives fixed bits per block (block access works). The DC coefficient is the block
  mean, but its bits are spread across the block's bit planes and blocks are concatenated, so a DC-only read touches
  every block: expected dead end for U1/U2 as stored, measured to confirm. ZFP has no stored index or progressive mode.
- **SZ3 (P12).** Codes are produced anchors first, then coarse to fine, but the whole payload sits in a single zstd
  frame with the config stored after it. Expected dead end as stored; I try a prefix stream-decode with the config
  supplied out of band, and otherwise show the property with `co-levels`.
- **SPERR (P13).** Truncation and low-resolution decode exist in its C API/CLI, but it is not on conda-forge and the
  WebAssembly build doesn't expose them. Attempt a source build; if that fails, it goes in a "not tested" table.
- **Zarr.** zarr-python's partial-decode hook exists but is skipped whenever a bytes→bytes codec (any compressor) is in
  the pipeline, so all readers here use their own range-read code.

### Phase 2: cloud-optimized variants (same algorithm class, re-ordered bytes)

Each has a self-describing header that fits in one speculative first read (e.g. 16–64 KB, as COG readers do), holding
an index of section offsets. All are full codecs: round-trip tested, lossless or with a stated max error.

| Variant | Class it keeps | Layout change | Serves |
|---|---|---|---|
| `co-planes` | shuffle / bitshuffle + LZ | byte planes (and a bit-plane-group option) stored **most-significant first**, each an independent zstd frame, sizes in the header; missing low bits filled at mid-point on partial decode | U4, U2 |
| `co-hist` | pcodec-style binning / dictionary + entropy coder | header = bins with **exact counts** (exact distinct values for low-cardinality data); body = entropy-coded bin-index stream, then offset-bit stream | U2 (mean/SD/quantiles/min/max with rigorous bounds), U3, U4 |
| `co-block` | LERC / GRIB complex packing / frame-of-reference | all per-block minima and bit widths consolidated (and compressed) at the front; block byte offsets follow from the widths | U1 (8× min/mid overview), U2 bounds, U3 zone map with localization |
| `co-levels` | SZ3 interpolation predictor + Huffman | quantization codes grouped by interpolation level, coarsest first, each level its own stream, index in header | U1 (2ᵏ-decimated overview, identical to the full decode at those points), U2 by sub-sampling |
| `co-wavelet` | wavelet (J2K / SPERR) and block transforms (ZFP / DCT) | sub-bands coarse-first, independently coded, indexed; per-sub-band energy in the header. Haar/S-transform (lossless ints, LL = block means), CDF 5/3 and 9/7 | U1 (the overview *is* the pyramid, at no extra storage), U2 (mean exactly from LL; SD from energies via Parseval), U4 |

The entropy back end stays what the class uses (zstd, canonical Huffman from `novel.py`), so size differences come
from the layout, not from a weaker coder.

### Phase 3: comparison

Four strategies per use case, on the same chunks:

- **A. Full read**: fetch the whole chunk, decode, compute. The reference for error, bytes, requests, CPU, memory.
- **B. Explicit sidecar** *(my addition)*: what practice does today: a stored overview pyramid (2×…2ᵏ block means,
  same codec), statistics in metadata, a Parquet-style min/max zone map. Costs extra storage and write time, so its
  storage overhead is reported.
- **C. Partial read, existing codec** (Phase 1).
- **D. Partial read, cloud-optimized variant** (Phase 2).
- Plus a sampling baseline for U2 *(my addition)*: mean/SD from a strided or random subset of independently
  decodable blocks (Blosc blocks), which is the honest competitor for approximate statistics.

Metrics:
- bytes read ÷ chunk bytes (and ÷ uncompressed bytes); number of range requests, under a stated read policy
  (speculative first read of S KB, then exact ranges, adjacent ranges coalesced);
- modelled wall time = requests × round-trip + bytes ÷ throughput, for an in-region and a remote-client profile;
- CPU time (median of repeats, one pinned core) and peak memory (peak RSS of a forked child per measurement, since
  `tracemalloc` misses native allocations);
- error vs truth: U1 RMSE/max error vs the exact block-mean overview and vs decimation; U2 signed bias and absolute
  error of mean and SD, plus the width of any rigorous bound; U3 false-positive rate (false negatives must be zero)
  and fraction of full reads avoided over a query workload; U4 max/RMS error and bias per precision level;
- cost side: compression ratio and encode/decode speed of each variant vs the best baseline codec of its class.

A **regional aggregate** test (U2): a field tiled into many chunks (ERA5 global, a MUR SST region), regional mean/SD
assembled from per-chunk partial reads, to see whether per-chunk errors cancel or add up as bias.

**Real-store check**: upload a handful of encoded chunks (each variant, ≤ ~1 GB total) to
`s3://ycgs-aws-misc/simon-code-research/partial-chunk-reads/cache/` and/or the public bucket, replay the logged
request patterns against S3 directly and through CloudFront, and compare with the model. I list files, sizes and cost
and ask first.

### Data

- Chunks at two realistic sizes: ~1–4 MB and ~16–64 MB uncompressed.
- Simulated (from `sim.py`): smooth 2-D temperature, 3-D atmosphere, zero-inflated precipitation, categorical land
  cover (u8), reflectance (u16), photon noise, and worst cases: white noise, 50% NaN, sharp fronts.
- Real (from `real.py`, public GCS/S3 as before): ERA5 2 m temperature and precipitation, MUR SST (NaN land),
  Copernicus DEM, Sentinel-2 B04 (u16) and SCL (u8 classes), GOES radiances.
- Downloaded data goes to git-ignored `/data/`; committed outputs are small CSV/JSON only.

### Additions that are mine, not yours (flagged)

1. **Sidecar and sampling baselines** (strategy B and the block-sampling estimator). Without them a "win" over the full
   read doesn't show whether codec internals beat simply storing a pyramid or statistics.
2. **Rigorous bounds, not just estimates.** Bin ranges and block min/width give intervals that must contain the truth;
   I report bound width next to the point error.
3. **More statistics than mean/SD**: min, max, valid/NaN count, quantiles, histogram; and from wavelet sub-band
   energies, variance by spatial scale.
4. **Compressed size as a zero-read statistic** (P14): chunk byte length correlates with entropy/roughness and flags
   constant or all-fill chunks before any data request.
5. **Sub-chunk spatial access** (a window or point from a big chunk) via Blosc `bstarts`, fixed-rate ZFP, `co-block`.
   The most literal counter-example to the conventional wisdom; kept small, since your focus is metadata.
6. **Cost of the ability**: ratio and speed penalty of each variant vs the baseline's best codec.
7. **Zarr integration sketch** (stretch): one variant as a zarr-python v3 array→bytes codec implementing the
   partial-decode hook (the only place zarr-python allows it), exposing overviews as virtual lower-resolution arrays.

### Known dead ends and foot-guns to test and document (mine)

- **Prediction/delta hides value-domain information.** Tables and bins then describe residuals. Linear statistics
  (mean) survive linear transforms that keep a DC/low-pass term (wavelet, DCT, ZFP); order statistics (min, max,
  quantiles, existence) do not, and delta coding loses even the mean (it becomes position-weighted).
- **Little-endian + shuffle puts the least-significant bytes first**, so a prefix read returns the useless planes.
  Big-endian storage or an MSB-first layout is needed.
- **Entropy tables are not histograms**: Huffman lengths give frequencies only to a factor of two; ANS/FSE weights are
  normalized, not counts; DEFLATE and zstd have a table per block, with "repeat previous table", raw and RLE blocks
  that carry none; LZ matches mean a table only covers literals.
- **Chained layouts** (zstd blocks, LERC blocks, bitshuffle blocks, pcodec default paging): each hop is a request, so
  few bytes can still mean many round trips. Object stores charge per request and have ~10–50 ms first-byte latency;
  CloudFront's rate limit blocks bursts of small requests.
- **Truncation bias**: dropping low bits biases toward zero unless filled at the mid-point.
- **NaN / fill values** in means, bins and transforms (a NaN poisons a wavelet block).
- **Checksums and outer wrappers**: a crc32c or an outer zstd over the whole chunk can't be verified, or blocks access,
  on a partial read; a Zarr shard adds its own index request.
- **Small chunks**: below a few hundred KB one request for the whole chunk is as fast as any partial read.

### Inspiration / prior art to cite (mine; citations checked before they go on the site)

JPEG 2000 resolution/quality progression and JPIP; progressive JPEG; JPEG XL; Sentinel-2 JP2 overviews in GDAL;
progressive retrieval: pMGARD (Liang et al., SC'21), IPComp (Yang et al., HPDC'25), Magri & Lindstrom (TVCG 2024),
HP-MDR (SC'25), SPERR (IPDPS'23); compressed-domain analytics: PyBlaz (Agarwal et al.), HoSZp, SZOps, ZFP compressed
arrays; PairwiseHist (PVLDB 2024: approximate queries from histograms built on compressed data, the closest match to
"codec metadata as a synopsis"); Parquet statistics, page index, dictionary pages and bloom filters; zone maps / small
materialized aggregates; BtrBlocks and FastLanes; BGZF and seekable zstd; Zarr sharding, zarr-specs #59 and #220, and
the per-codec partial decoders in `zarrs`. A search found nothing that uses Huffman/FSE tables themselves to answer
queries, and no Zarr discussion of progressive or resolution-level codecs (weak evidence of a gap: one search).

## Layout

```
partial-chunk-reads/
  README.md  PROMPT.md  PLAN.md  TRANSCRIPT.md  publish.toml
  mise.toml  pixi.toml  pixi.lock  pyproject.toml  .gitignore   # /data/ anchored
  src/pcr/
    data.py            # vendored subset of cx sim.py / real.py (provenance noted), chunking
    store.py           # RangeStore: in-memory / HTTP / S3 back ends, request log, read policy, latency model
    layouts/*.py       # per-format layout parsers -> labelled byte ranges
    probes/*.py        # Phase 1 partial readers (deflate, zstd, shuffle, blosc, bitshuffle, pcodec, lerc, grib, j2k, jpeg, zfp, sz3, sperr)
    co/*.py            # Phase 2 codecs: planes, hist, block, levels, wavelet (numba), full + partial decoders
    usecases.py        # U1–U4 (+ ROI) definitions, truth, error metrics
    sidecar.py         # strategy B: pyramids, stats, zone maps; sampling estimator
    bench.py  summarize.py  cli.py
  tests/               # round-trip for every co-* codec; partial result == truncation of the full result; parser checks
  results/             # committed CSV/JSON summaries; raw JSONL git-ignored
  site/                # Vite + D3: report, byte-map diagrams, progressive-read slider, result explorer
```

## Order of work and checkpoints

1. Scaffold, `PROMPT.md`, `PLAN.md` (own commits), environment, data.
2. Phase 0 survey + Phase 1 probes → **checkpoint 1**: "does it work at all" table and first numbers; publish.
3. Phase 2 codecs with tests → Phase 3 benchmark → **checkpoint 2**: full comparison; publish.
4. Real S3/CloudFront check (after your approval of the upload), stretch items → **checkpoint 3**; final README, root
   README line, `TRANSCRIPT.md`, publish.

At each checkpoint: rebase `exp/partial-chunk-reads` onto `origin/main`, fast-forward and push `main`. Commits are
prefixed `partial-chunk-reads: `. `publish.toml` lists the model reported by the session at that time.

## Verification

- `pixi run test`: every `co-*` codec round-trips (bit-exact or within its error bound) on all datasets including NaN
  and worst cases; every partial decode equals the corresponding slice/truncation of the full decode; every layout
  parser's ranges tile the chunk exactly; every Phase 1 parser is checked against the stock library's full decode
  (e.g. pcodec bins contain every decoded value; zstd literal sets ⊇ actual bytes; LERC header min/max = decoded min/max).
- U3 filters: assert zero false negatives over the whole query workload.
- Request counts: replay each method's log against a local HTTP range server and confirm the server sees the same
  requests and bytes.
- Site: `uv run _helpers/build_site.py --only partial-chunk-reads`, then the clean-clone build from CLAUDE.md
  (`git status --short --ignored partial-chunk-reads` first), serve it and open every page with Playwright: data
  loads, no console errors, no 404s.
