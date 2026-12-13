# partial-chunk-reads

Site: https://ashiklom.github.io/simon-code-research/partial-chunk-reads/

Conventional wisdom for chunked arrays (Zarr, HDF5, COG) says a compressed chunk is the smallest readable unit. This
experiment tests whether reading only **part** of a compressed chunk, and using what the codec stores about the data
(entropy tables, bins, block headers, low-pass bands, byte planes), can give overviews, summary statistics, value
filters and reduced-precision data. It first tries stock codecs as they are, then five formats written here that keep
the same algorithm classes but put the useful bytes at the front (`co-*`). Each partial read is compared with reading
and decoding the full chunk on bytes fetched, range requests, modelled transfer time, CPU, memory and error, for 15
simulated and real 2-D fields at two chunk sizes.

Two follow-up questions are kept separate, with their own pages: pyramids by **precision** and by **rank**
(principal components), and whether **overviews can act as predictors** so that the full resolution is stored as
deltas on top of them.

The [methods page](https://ashiklom.github.io/simon-code-research/partial-chunk-reads/methods.html) explains the
five new formats in plain language, with worked examples and their real byte layouts. Appendix pages explain the
[Haar transform](https://ashiklom.github.io/simon-code-research/partial-chunk-reads/appendix-haar.html),
[wavelets](https://ashiklom.github.io/simon-code-research/partial-chunk-reads/appendix-wavelets.html),
[pyramids with and without redundancy](https://ashiklom.github.io/simon-code-research/partial-chunk-reads/appendix-pyramids.html),
[prediction and error bounds](https://ashiklom.github.io/simon-code-research/partial-chunk-reads/appendix-prediction.html) and the
[discrete cosine transform](https://ashiklom.github.io/simon-code-research/partial-chunk-reads/appendix-dct.html) from scratch.

The [annotated bibliography](https://ashiklom.github.io/simon-code-research/partial-chunk-reads/bibliography.html)
lists 95 papers, specifications and design discussions in four relevance tiers, each marked by how much was read
(full text, abstract, or title only). Every ingredient of the five formats has prior art (IPComp and STZ for
co-levels, idx2 and PMGARD for co-wavelet and co-planes, small materialized aggregates and Data Blocks for co-block,
PairwiseHist and ALACRITY for co-hist). None of the sources found measures partial reads inside a compressed chunk
in terms of object-storage requests and latency.

[Ideas from the literature](https://ashiklom.github.io/simon-code-research/partial-chunk-reads/lit.html) adds four
formats and four analyses suggested by the review (`pixi run pcr lit`). Leading-bit bins with an inverted index
(co-msb, after ALACRITY) answer an exact count and sum over a value range from 1-5% of a chunk, at ~18% more size than
co-hist. Exact block maxima plus a tile level (co-zpyr) cut an exact count of rare values in large chunks from 4% to
0.6% of the chunk read. Restart points in stock zlib cost ~0.1% and give row-band windows from 1-5% of a chunk. A
planner over a header error table (co-wbp, after progressive MGARD) always met its maximum-error target and met RMS
targets within ~20%, reading less than pure resolution or pure precision cuts. Overviews win for regional means and
histograms, bit planes for gradients and values (as Hoang et al. 2019 found), and the table of contents can sit at
the front or the end as long as the summaries sit next to it.

Things marked *(mine)* were not in the original question: baselines, extensions, foot-guns and prior art added by
Claude.

## Key results

### 1. Partial reads of compressed chunks

Medians over the large chunks (4–51 MB raw); speed-up is against a full read of the best stock codec for that chunk,
for a remote client (80 ms, 12.5 MB/s) and an in-region one (20 ms, 100 MB/s). Errors are relative to the data range.

| Job | Method | Bytes read | Requests | Speed-up remote / in-region | Error |
|---|---|---|---|---|---|
| 8× overview | stored pcodec pyramid level *(mine, baseline)* | 2.0% | 1 | 12.7× / 8.6× | 3e-7 |
| | stock JPEG 2000, one tile-part per resolution (integers) | 2.1% | 2 | 13.9× / 26× | 0.046 |
| | `co-wavelet` Haar | 1.9% | 2 | 15.3× / 36× | 2e-4 |
| 32× overview | JPEG 2000 / `co-wavelet` Haar | 0.16% | 2 | 21× / 51–54× | as above |
| Mean, SD | pcodec bins (Classic mode, no delta) | 0.1% | 1 | | mean 1.3e-3 |
| | `co-hist` bins + per-bin sums | 0.15% | 1 | 15.9× / 9.7× | exact |
| | `co-wavelet` Haar coarsest band | 0.12% | 1 | 35× / 91× | mean 6e-6 |
| Top 16 of 32 bits | big-endian shuffle + zstd prefix / `co-planes` | 17–23% | 3 / 2 | 1.75× / 1.85× (remote) | 1e-3 |
| 256² window | Blosc blocks / `co-block` | 12.5% / 3.4% | 2 / 34 | 3.9× / 4.4× (remote) | exact |

- **Overviews work when the codec is already a pyramid.** Stock JPEG 2000 does it with non-default encoder settings
  (RLCP order, tile-parts per resolution, TLM markers). A Haar pyramid costs 8% more storage than the best stock
  lossless codec; a stored COG-style pyramid costs 33–46% more.
- **Statistics work only when the metadata describes values, not residuals.** The best-compressing codecs (pcodec
  with delta, SZ3, GRIB spatial differencing) store tables of residuals. pcodec made readable is 42% larger.
- **Find/filter** from block minima, bins and headers had no false negatives over 240 filter × dataset combinations
  and rejected 46–100% of absent-value queries. pcodec's default bins reject 3–6%.
- **Entropy tables are the wrong tool.** zstd literal tables are a sound value filter for 8-bit data but need one
  request per 128 KB block (124–127 requests, ~10 s modelled, against 0.1–0.2 s for a full read). DEFLATE's first
  table missed values in two of four chunks.
- **Reduced precision is the weakest case**: two of four float bytes are 17–23% of the file; three bytes are slower
  than a full read. Little-endian shuffle puts the least significant bytes first.
- **Size matters**: the same 8× overview read is 1.3–1.5× faster than a full read on 1–4 MB chunks and 6–15× on
  16–51 MB chunks. Lossy files at 1e-3 × range are so small that partial reads gain only 1.6–1.8× over a full SZ3 read.
- Dead ends as stored: SZ3 (nothing decodes from a prefix), ZFP (block mean is not a byte range; window reads do
  work), bitshuffle (hundreds of hops, wanted planes last), default JPEG XL (a prefix gives the top rows only).

### 2. Pyramids by precision and by rank

- **Bit splits** of float32: the top 8 bits are useless; the top 16 bits are 6% of the raw size (median) for a maximum
  error of 3e-3 × range; 24 bits are 27% for 1e-5. All layers together are 6% larger than the best lossless codec
  (16/8/8 split, median).
- **Value-domain residual layers** *(mine)* (SZ3 on the remaining error, 1e-2 … 1e-6 × range, after Magri & Lindstrom)
  are 2–4× smaller than bit splits at the same error and cost 4–18% over single-shot SZ3 at each bound. Restoring
  the exact bits afterwards is expensive: +16% median, and 3× on ERA5 precipitation.
- **EOFs** on a 240-step ERA5 temperature stack: 8 modes are 0.53% of raw and explain 86% of the variance (RMSE 1.8%
  of range). SZ3 at a looser error bound does better per byte (RMSE 1.1% at 0.75%) and has an error bound; EOFs do not.
  Rank wins only on low-rank data (simulated standing waves: half the bytes of SZ3 for the same RMSE) and fails on
  precipitation and advection.
- As compression (modes + residual to 1e-3): 8–11% smaller than SZ3 on temperature and waves, 10–20% larger on
  advection and precipitation. A fixed DCT-in-time basis *(mine)* is within a few percent of EOFs.

### 3. Overviews as predictors

File size relative to storing the full resolution only, same entropy coder (median over chunks, by data mode and coder):

| Layout | Size vs full resolution only |
|---|---|
| full resolution + independent overviews (COG) | 1.33–1.49× |
| overview + deltas on the upsampled overview (Laplacian pyramid) | 1.0–1.54× |
| Haar / S-transform *(mine)* | 0.82–1.14× |
| reversible 5/3 wavelet *(mine)* | 0.85–1.13× |
| decimated overview + cubic-interpolation deltas *(mine)* | 0.84–1.12× |

- Yes, deltas on overviews remove the overview overhead, if the representation is non-redundant: about 30% smaller
  than data + independent overviews, with overviews readable from 1.3–4% of the file.
- Against the data alone it is roughly a wash (with pcodec: 5–6% smaller for integers and quantised floats, 12–13%
  larger for lossless floats), because a good flat codec already predicts from neighbours. Smooth fields gain
  (DEM quantised: 17–24%); categorical, NaN-masked and sparse fields lose.
- The cost is CPU on full-resolution reads (2–13× in this numpy implementation). JPEG XL lossless without
  progression was still the smallest on every integer chunk.

## Deviations from the plan

- All chunks are 2-D (the 3-D atmosphere case was dropped); the rank experiment uses 3-D stacks.
- The CDF 9/7 wavelet was not implemented (Haar and reversible 5/3 only).
- `co-block` gained an optional block-means section and `co-hist` optional per-bin sums; without them the estimates
  are much worse (see the site's foot-guns).
- SPERR was not tested (not on conda-forge; its WebAssembly build does not expose truncation).
- The Zarr codec is a sketch (`co-levels` with the partial-decode hook), not a packaged codec.
- The real S3/CloudFront check was dropped: any method that could trip a rate limit or needs many requests defeats
  the point, so the latency model only has to rank methods, not time them precisely. `pcr netcheck local` confirms
  that a local HTTP range server sees exactly the logged requests (136 method logs over 50 objects).

## Reproduce

Requirements: [pixi](https://pixi.sh) and [mise](https://mise.jdx.dev); network access to public GCS/S3 buckets for
the real datasets (downloaded to the git-ignored `data/`).

```sh
mise run all     # data, benchmark (hours on 3 cores), extra probes, stacks, pyramid, precision, EOF, literature additions (~1 h), summaries
mise run test    # round-trip, partial-decode and parser tests
mise run site    # build the site into _site/ from committed outputs
```

Individual steps: `pixi run pcr {data,bench,extra,stacks,pyramid,precision,eof,lit,summarize,netcheck}` (`pcr lit --only plan` re-runs one section). Summaries are in
`results/` (CSV/JSON); raw per-method records (`results/raw/`) are git-ignored.

Code layout: `src/pcr/probes/` (partial readers for stock formats), `src/pcr/co/` (the five front-indexed formats),
`src/pcr/store.py` (range-request log and latency model), `src/pcr/{pyramid,precision,eof}.py` (follow-up
experiments). Data generators and loaders are vendored from `compression-exploration/src/cx/{sim,real}.py`.
