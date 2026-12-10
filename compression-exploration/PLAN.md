# compression-exploration: plan

## Context

You want a new experiment in `ashiklom/simon-code-research`, named `compression-exploration`, delivered in this order:

1. An explainer page covering how scientific and general-purpose compressors work: DEFLATE, zstd, pcodec, SZ3, and the other algorithms below. It has diagrams and interactive graphics. Publish it first.
2. A benchmark of every available algorithm on simulated data (realistic plus deliberate worst cases) and real climate and remote-sensing data. It measures compressed size, compression speed, decompression speed and error. It is organized as a matrix of **lossy stage (quantization/rounding) × lossless stage (encoder)**, filled first only with combinations that existing software supports. Then publish.
3. Fill the empty matrix cells with new lossy + lossless combinations (custom code), then publish.
4. At the end, add 2–3 larger (≥256 MB) datasets and republish.

Decisions you've made:
- Follow CLAUDE.md for git: work on `exp/compression-exploration`, and at each checkpoint rebase onto `origin/main`, fast-forward `main` and push it.
- Site stack: Vite + D3/vanilla JS.
- Real data only from public GCS and S3 buckets.
- Datasets of about 16–64 MB first; larger ones are added last.

pcodec (local checkout already at upstream `main` `7387c94`) and SZ3 (`/home/user/SZ3`, v3.4.1) are the reference sources for the explainer text.

## Repo conventions to follow (from `/home/user/simon-code-research/CLAUDE.md`)

- Folder `compression-exploration/` with `README.md`, `PROMPT.md`, `PLAN.md`, `TRANSCRIPT.md` and `publish.toml`, plus lockfiles.
- `PROMPT.md`: your two prompts verbatim (the "No commits, just exploring…" prompt and this one), plus my AskUserQuestion questions, their options and your answers, including your scale answer verbatim.
- `PLAN.md`: this plan, word for word, in its own commit.
- Commits are prefixed `compression-exploration: `. PROMPT and PLAN changes go in separate commits.
- Add one line to the root `README.md`, newest first.
- The site is built by `publish.toml` → `build = "mise install && mise run site"`, `output = "_site"`. Preview it with `uv run _helpers/build_site.py --only compression-exploration --skip-assets`. CI never re-runs the analysis.
- Results are committed as small JSON/CSV files (each under 4 MB). Downloaded and simulated data go in a git-ignored `data/`. If the results or thumbnails grow beyond what fits in git, I'll ask before creating a release or uploading to S3, listing files and sizes.
- Vendored/derived code notes: SZ3-style predictor reimplementation cites `/home/user/SZ3/include/SZ3/{decomposition,quantizer}`.

## Layout

```
compression-exploration/
  mise.toml            # pixi, node 22, uv; tasks: setup, simulate, download, bench, bench-novel, figures, sitedata, site, all
  pixi.toml/.lock      # conda-forge: python 3.13, nco (ncks), netcdf4/hdf5 + hdf5plugin, eccodes, libaec, sz3, zfp,
                       #   lerc, imagecodecs, numcodecs, zarr>=3, xbitinfo, fpzip, gdal/rasterio, numba, rust toolchain (maturin)
  pyproject.toml       # package `cx` (src/cx), installed into the pixi env; pcodec pinned to upstream git 7387c94 (pco_python)
  src/cx/
    datasets/sim.py    # simulated generators (seeded)
    datasets/real.py   # downloaders/subsetters (public buckets)
    codecs/registry.py # Pipeline = (lossy stage, lossless stage, params); adapters per library
    codecs/lossy/*.py  # bitround, gbr, bitgroom, digitround, quantize, fixedscaleoffset, xbitinfo, f16/bf16, ...
    codecs/lossless/*.py
    codecs/native/*.py # integrated codecs: sz3, zfp, sperr, lerc, jpeg, j2k, jxl, grib2 packings, ncks, fpzip, mgard
    codecs/novel/*.py  # phase-3 custom combinations
    bench.py           # runner: timing, error metrics, results/*.parquet + results/*.json
    cli.py
  native/              # small Rust crate (pco-binquant) + C++ SZ3 quant-bin shim, only if needed in phase 3
  scripts/             # one-off helpers
  results/             # committed summaries (CSV/JSON)
  site/                # Vite app (index.html + pages), widgets in site/src/widgets/*.js
```

## Algorithms (the matrix)

**Lossless stage (columns):** raw/bytes; zlib/DEFLATE (with and without shuffle; libdeflate/zopfli via imagecodecs); gzip; zstd (levels; with shuffle and bitshuffle); lz4/lz4hc; snappy; lzf; bzip2; lzma/xz; brotli; Blosc and Blosc2 (blosclz, lz4, lz4hc, zlib, zstd × noshuffle/shuffle/bitshuffle, Blosc2 bytedelta); bitshuffle+lz4/zstd; szip/libaec (CCSDS-121); pcodec (auto plus forced modes/deltas); Delta+X (numcodecs); fpzip lossless; ZFP reversible; LERC lossless (maxZError = 0); PNG/JPEG-LS/JPEG2000-reversible/JPEG-XL lossless/WebP lossless/QOI (only for integer types ≤ 16 bits, otherwise N/A); netCDF4 via `ncks` (`-L` deflate+shuffle, `--cmp` zstd, bzip2, blosc variants, szip); Zarr v3 built-in codecs (bytes+gzip/zstd/blosc/crc32c, sharding) and the numcodecs.zarr3 wrappers; GRIB2 packings via eccodes (simple, complex/second-order, CCSDS, JPEG2000, PNG). Additional candidates, which I'll check with a web search at the start and include where a Python, Rust or C binding exists: ALP, Gorilla/Chimp (time-series XOR), ndzip, HTJ2K (OpenJPH), AVIF lossless, Elf/BUFF, HDF5 scale-offset filter, netCDF `nc_def_var_quantize`. Anything left out goes in a "not tested" table with the reason.

**Lossy stage (rows):** none; BitRound (numcodecs/ncks `btr`); Granular BitRound (`gbr`); BitGroom (`btg`); DigitRound (`dgr`); BitShave/BitSet; numcodecs Quantize (decimal digits); FixedScaleOffset / CF `scale_factor`/`add_offset` int packing; xbitinfo information-based keepbits (99% / 99.9% info) + bitround; float16/bfloat16 cast; plain uniform absolute-error quantization; SZ3 predictive quantization (interpolation / Lorenzo / regression); ZFP transform + bit-plane truncation (accuracy / precision / rate); SPERR (wavelet + SPECK); MGARD (multigrid), where installable; LERC block quantization (maxZError); JPEG DCT quantization (8-bit and 12-bit); JPEG2000 irreversible wavelet; JPEG-XL lossy; GRIB2 simple packing (decimal and binary scale); TTHRESH, where buildable.

Each cell is marked one of:
- **native**: a single library does both stages (e.g. SZ3 = predictive quantization → Huffman → zstd).
- **existing**: composable today in numcodecs, Zarr, ncks or eccodes (e.g. BitRound → zstd, BitRound → pcodec).
- **N/A**: type mismatch, with the reason.
- **novel**: phase 3.

## Metrics and fairness

For every (dataset, pipeline, parameter) the runner records:
- compressed bytes and ratio, plus bits per value;
- compression and decompression throughput (MB/s of uncompressed data; median of 5 runs after a warm-up; single-threaded, with `nthreads = 1` for Blosc and ZFP; threaded Blosc reported separately);
- max absolute error, max relative-to-range error, RMSE, PSNR, a bitwise-identical flag, and NaN/fill preservation;
- for images, SSIM.

Lossless pipelines are asserted to be bit-exact; any mismatch is flagged in red, not hidden.

Lossy pipelines are swept over a parameter grid, which produces rate–distortion curves. Head-to-head tables compare at matched tolerances: max absolute error ≤ ε·range for ε ∈ {1e-2, 1e-3, 1e-4, 1e-5}, choosing for each pipeline the highest-ratio setting that meets the bound. Each lossy row also gets a bitround-to-equivalent-keepbits baseline.

Tool versions and CPU info go into `results/env.json`.

## Datasets (16–64 MB each)

**Simulated (`cx simulate`, seeded):**
- *Realistic:*
  - 2-D smooth temperature-like field (power-law spectrum + latitude gradient, float32).
  - 3-D atmosphere (lev×lat×lon, float32, with vertical structure).
  - 3-D time×lat×lon precipitation (zero-inflated lognormal, float32).
  - 1-D sensor time series (int16 counts with drift, noise and dropouts).
  - Poisson photon counts (uint16, 2-D).
  - Reflectance-like uint16 imagery with scale factor, nodata fill and clouds.
  - Categorical land cover (uint8).
  - float64 monotonic coordinates and regular int64 timestamps with gaps.
- *Worst cases (each with a written explanation of why):*
  - i.i.d. full-mantissa float64 noise: incompressible for every lossless codec.
  - High-frequency checkerboard/spike field: Lorenzo and interpolation predictors amplify noise (residual variance > data variance), which hurts SZ3 and ZFP.
  - Long-period exact repeats of random 64-bit values, with the period longer than pcodec's lookback window but inside the zstd/LZMA window: LZ wins, pcodec sees a near-uniform wide distribution.
  - Random permutation of distinct integers: no repeats, so LZ fails while pcodec binning does well.
  - Huge dynamic range (1e-30–1e30): absolute-error bounds and ZFP's block-floating point break down.
  - Sharp discontinuities/fronts: JPEG and ZFP ringing, wavelet artifacts.
  - Heavy NaN/fill (50%): codec NaN handling.
  - Byte-shuffle-adversarial data (values whose high bytes vary and low bytes are constant), showing when shuffle helps or hurts.

**Real (`cx download`, public buckets only, subsets cut to 16–64 MB):**
- ERA5 ARCO Zarr (GCS): 2 m temperature (3-D), total precipitation (zero-inflated), specific humidity on levels (4-D).
- CMIP6 daily precipitation (GCS).
- GOES-19 ABI L1b radiance (uint16 scaled; S3) and an L2 product with fill values.
- Sentinel-2 L2A band (uint16 COG; S3).
- Copernicus DEM 30 m (float32, sharp terrain; S3).
- MUR SST Zarr (float with land NaNs; S3), if public and reachable; otherwise ERA5 SST.
- GHCN-Daily station series (1-D int; S3).

**Final step:** 2–3 datasets of ≥256 MB (e.g. a full-disk GOES scene, an ERA5 multi-level month, a Sentinel-2 full tile), run with a reduced pipeline set (the best per family), then republish.

## Site (Vite + D3, `compression-exploration/site`)

Pages:
1. **Explainer** (checkpoint 1). One section per algorithm family, each with a static SVG pipeline diagram and an interactive widget:
   - entropy and Huffman: build a tree from typed text or a histogram;
   - LZ77 sliding-window match visualizer (DEFLATE, zstd, lz4), with zstd's FSE/tANS and repcodes explained;
   - ANS state-machine stepper;
   - byte shuffle / bitshuffle transposer on real float bytes;
   - IEEE-754 bit explorer with BitRound, BitGroom, GBR and DigitRound keepbits slider, plus xbitinfo information per bit;
   - pcodec: modes → deltas → bins+offsets (interactive histogram with bins, bits per value vs entropy);
   - SZ3: 1-D/2-D signal with interpolation/Lorenzo prediction, error-bound slider and quantization-code histogram;
   - ZFP 4×4 block transform and bit-plane truncation;
   - LERC block maxZError and bit stuffing;
   - JPEG 8×8 DCT quantization and JPEG2000 wavelet levels;
   - Rice/CCSDS (szip/AEC) coding;
   - GRIB2 packing;
   - an "algorithm cheat-sheet" comparison table vs DEFLATE.

   The widgets compute in JS on small generated data, so there is no data dependency.
2. **Matrix**: lossy × lossless grid colored by status (native/existing/novel/N/A) or by a chosen metric at a chosen tolerance and dataset. Clicking a cell shows details.
3. **Results**: per-dataset rate–distortion scatter (ratio vs PSNR or max error, log axes), speed vs ratio (compression and decompression), a sortable table, and a lossless leaderboard.
4. **Datasets**: description, thumbnail, statistics (entropy, autocorrelation, % NaN, distinct values) and worst-case rationale for each.
5. **Novel combinations** (checkpoint 3): what each new pipeline does, with code links and results vs its native counterparts.

Site data: `site/public/data/*.json`, produced by `cx sitedata` from `results/`. Expected to be well under 4 MB, so it is committed.

## Phase 3: novel combinations (custom code)

In priority order. Each is a `codecs/novel/*.py` Pipeline with round-trip tests:
- SZ3-style predictive quantization codes (numba reimplementation of the interpolation and Lorenzo predictors with error-bounded linear quantization) → pcodec / zstd / Blosc-bitshuffle+zstd / AEC / brotli / LZMA, instead of Huffman+zstd. Validated by matching SZ3's own error and code histograms on the same bound.
- pcodec lossy binning: run pcodec's bin optimizer and drop or quantize offset bits within each bin (error ≤ bin width / 2^k), then store bins only (tANS) or bins + LZ (zstd). Implemented as a small Rust crate against `pco` pinned to the same commit, exposed through PyO3/maturin or a CLI.
- LERC-style block quantization → pcodec / zstd.
- ZFP transform coefficients (fixed-accuracy quantized) → pcodec / zstd instead of embedded bit-plane coding.
- DCT (JPEG-style) and CDF 9/7 wavelet (pywavelets) quantized coefficients → pcodec / zstd / AEC, instead of Huffman and EBCOT, for float data at full precision (no 8-bit limit).
- Uniform absolute-error quantization → JPEG-LS / J2K-reversible / JPEG-XL lossless (via int16/uint16 when the code range fits).
- xbitinfo keepbits → ALP (if available) / LERC lossless.

## Checkpoints and commits

0. Branch `exp/compression-exploration`. Write `PROMPT.md` (commit), then `PLAN.md` (commit). Scaffold mise/pixi/uv and lock them.
1. Explainer site, README stub and root README line. Build locally with `build_site.py --only`. Push the branch, rebase onto `origin/main`, fast-forward `main`, push → **publish #1**.
2. Datasets, registry and bench over existing-software cells (run in the background), then matrix, results and datasets pages. Fill in README key results → **publish #2**.
3. Novel combinations and the novel page → **publish #3**.
4. Larger datasets → **publish #4**. Run `uv run _helpers/transcript.py -o compression-exploration/TRANSCRIPT.md`, skim it for sensitive content and commit. After the final publish, delete `exp/compression-exploration` locally and on `origin`.

No PR. Nothing is uploaded to releases, S3 or the assets repo without asking first.

## Verification

- `pixi run pytest -q`: a round-trip test for every pipeline on a small array. Lossless pipelines must be bit-exact; lossy ones must meet their declared bound where they claim one (SZ3, ZFP accuracy, LERC, uniform quantization and the novel ones).
- A sanity cross-check: the same codec through two front ends (e.g. zstd via numcodecs vs `ncks --cmp`, pcodec via numcodecs vs direct) gives consistent sizes.
- Timing stability: rerun a subset and confirm the medians are within about 10%. Any noisy entries are listed on the site.
- Site: `uv run _helpers/build_site.py --only compression-exploration --skip-assets`, then load `_site/compression-exploration/index.html` in Playwright/Chromium. Screenshot each page, check for no console errors, and exercise each widget's controls.
- After each publish, check that the GitHub Actions Pages run succeeds (`gh api repos/ashiklom/simon-code-research/actions/runs`).

## Risks and mitigations

- Some libraries won't install (MGARD, TTHRESH, SPERR, ALP, Chimp). I'll try conda-forge or PyPI, then a source build. Anything that still fails goes in the "not tested" table with the reason, not silently dropped.
- `ncks` filters need HDF5 plugin paths. I'll use conda-forge `nco` + `hdf5plugin`/`ccr` and verify each `--cmp` codec actually applied by checking with `ncdump -hs`.
- Runtime: slow codecs at max levels (bzip2, lzma, brotli-11, zopfli) are limited to two levels. The benchmark is resumable, caching per-cell results to parquet.
- If a data host is unreachable or slow, there are substitutes from the same bucket family. I won't probe other hosts without asking.

## Amendment (follow-up 1): one implementation per algorithm

The benchmark compares **algorithms, not implementations**. Where several libraries implement the same algorithm
(e.g. DEFLATE in zlib/ncks/numcodecs/libdeflate, zstd in numcodecs/imagecodecs/Blosc, ZFP in zfpy/imagecodecs/numcodecs-wasm,
BitRound in numcodecs/ncks/netCDF-C/xbitinfo), only the implementation expected to be fastest is benchmarked, and the
others are listed on the site as alternative implementations. ncks, netCDF-C and Zarr become "where you can use it" columns
in the matrix, not separate benchmark entries. The planned cross-front-end size check is dropped. Each selected
implementation is recorded in `results/implementations.csv`, with the reason.
