# compression-exploration

**Question.** How do the compressors used for scientific arrays actually work, and how do they compare on realistic and adversarial
numeric data? The compressors are DEFLATE/zlib, zstd and the LZ family, Blosc and shuffle, szip/libaec, pcodec, SZ3, ZFP, LERC, the
bit-rounding family (BitRound, BitGroom, Granular BitRound, DigitRound, xbitinfo), GRIB2 packing, JPEG/JPEG 2000/JPEG-LS/JPEG XL, and
everything else in numcodecs, Zarr and `ncks`.

**What was done.**
- **Explainer.** An interactive explainer page covering each algorithm family, with pipeline diagrams and 14 in-browser widgets. After a reader review, the text was rewritten so that each technical term is explained in plain language where it first appears, with a glossary at the end. The ANS section and widget were rebuilt around the slot table.
- **Benchmark.** 61 algorithms (35 lossless, 9 lossy stages, 17 integrated codecs) and their combinations on 30 arrays of 16–64 MB:
  - 11 realistic simulated arrays;
  - 11 real ones (ERA5, CMIP6, MUR SST, Copernicus DEM, GOES-19 ABI, Sentinel-2, GHCN-Daily);
  - 8 worst cases built to break specific algorithms;
  - plus 3 full-size arrays of 256–460 MiB with a reduced codec set.
- **What each run records.** Compressed size, single-threaded compression and decompression speed, and error (max |error| ÷ range, RMSE, PSNR,
  NaN preservation). Where several libraries implement the same algorithm, only the one expected to be fastest is benchmarked; the alternatives
  are listed on the Methods page.
- **The matrix.** Results are organized as a *lossy stage × lossless stage* matrix. This checkpoint fills only the cells that existing software can
  produce: integrated codecs (SZ3, ZFP, SPERR, EBCC, TTHRESH, LERC, fpzip, the JPEG family) and composable chains (rounding or scale–offset
  followed by any lossless codec).
- **New combinations.** This experiment re-implements five lossy stages (`src/cx/novel.py`, round-trip tests in `tests/`) and pairs each with every
  lossless codec, filling cells no existing software offers. The stages are:
  - SZ3's interpolation predictor + quantizer (ported to numba from SZ3 3.x);
  - a Lorenzo predictor;
  - LERC-style 8×8 block quantization;
  - a CDF 9/7 wavelet;
  - an 8×8 DCT.

  SZ3's own back end (Huffman + zstd) is also re-implemented as a standalone lossless codec. A re-implemented stage followed by its own
  codec's encoder (for example the SZ3 predictor + Huffman/zstd) only rebuilds that codec. It is reported as a control for the re-implementation,
  not as a new combination.

## Key results (existing software)

- **Lossless, general purpose.** Geometric-mean ratio over the 22 realistic and real arrays, at each codec's default level:

  | Codec | Ratio | Compress | Decompress |
  |---|---|---|---|
  | LZMA | 3.89 | 2 MB/s | 46 MB/s |
  | pcodec | 3.87 | 112 MB/s | 876 MB/s |
  | byte-shuffle + bytedelta + zstd (Blosc2) | 3.66 | | 990 MB/s |
  | shuffle + zstd | 3.06 | | |
  | zstd alone | 2.78 | | |
  | DEFLATE | 2.64 | 60 MB/s | 162 MB/s |

  pcodec matches LZMA's ratio at about 50× the compression speed and 20× the decompression speed. Shuffling bytes before zstd adds 10–30%.
- **Lossless, 2-D integer rasters.** On land cover, Sentinel-2, GOES radiances and the DEM, the image codecs win: JPEG XL lossless,
  JPEG-LS and JPEG 2000 reversible. JPEG XL lossless gives 183× on categorical land cover and 18.8× on the Sentinel-2 scene classification,
  vs 4–14× for pcodec.
- **Lossy, max error ≤ 10⁻³ × range.** No single winner across the 22 realistic and real datasets:
  - scale–offset integer packing followed by JPEG XL lossless (9) or pcodec (3) is best on 12. The step is 2ε for floats and the odd integer step
    2⌊ε⌋+1 for integers;
  - SZ3 is best on 5, and its Lorenzo/regression mode on 1 more;
  - lossless JPEG XL/J2K on integer rasters is best on 3, near-lossless JPEG-LS on 1.

  JPEG XL's lossless predictive mode on the integer grid does much of what SZ3's predictor does. On CMIP6 SST it reaches 23× vs SZ3's 18×.
  At 10⁻² SZ3 wins 15 of 22 (11 interpolation, 4 Lorenzo/regression). On the 12 float datasets:
  - against the best bit-rounding chain, SZ3 is a median 1.5× better at 10⁻³ and 3.9× better at 10⁻²;
  - against the best scale–offset chain, it is about even at 10⁻³ (1.07×) and 2.1× better at 10⁻².
- **Encoder after bit rounding.** After BitRound, GBR or DigitRound, pcodec is the best lossless stage on 11 of 12 float datasets, ahead of
  shuffle + zstd. It exploits the zeroed low bits directly.
- **Worst cases behave as designed:**
  - Full-mantissa noise is incompressible (≤ 1.19×).
  - Long-period repeats favour LZ: Brotli gives 61× and LZMA 60×, while pcodec gets 1.02×.
  - A permutation of distinct integers caps every codec near its entropy (1.4×).
  - Huge dynamic range breaks ALP, SPERR and JPEG XL.
- **Limits found:**
  - LERC's "lossless" mode (maxZError = 0) turns −0.0 into +0.0, so it is value-exact but not bit-exact.
  - The WebAssembly TTHRESH build fails on 2-D input and on tensors of about 2²³ values or more, so it has results only for two datasets.
  - ecCodes' GRIB2 complex packing loses the last bit once the value range reaches 2²³.
  - ALP is benchmarked through a pure-Python port, so its speeds are not representative.
  - SZ3 on unsigned integers can reconstruct a value just below 0 (or above the maximum). The adapter and the re-implemented stages now clip
    to the type's range instead of wrapping around. Before this fix the affected SZ3 results failed the tolerance check and were left out,
    for example Sentinel-2 at 10⁻².
  - SZ3 has no NaN support, so NaN is replaced by the mean and restored from a zstd-compressed bit mask whose size is counted. The re-implemented
    stages do the same. Before this was added, SZ3 was handed the NaNs as they were and looked 1.25–1.5× worse on the three datasets with NaN.
  - Integer data at a non-integer bound: quantizing with step 2ε and then rounding the result to an integer can add 0.5 to the error. The run then
    failed the tolerance check, and the benchmark fell back to the 10× tighter one. Scale–offset and LERC-style blocks now use the odd integer step
    2⌊ε⌋+1 in exact integer arithmetic. The re-implemented predictors use a working bound just under ⌊ε⌋ + ½, the same bin width as native SZ3.
    The fix raised integer results by a median 1.5× for scale–offset and 1.3× for LERC-style blocks; for the predictor ports the median is
    unchanged, but individual cells improved by up to 2.5× (8× in one case).
  - **Timing caveat.** The cells re-run after the two fixes above were timed later on a different CPU (Xeon @ 2.30 GHz vs 2.10 GHz), which runs
    unchanged codecs about 1.5× faster (1.2–2×). Compare their speeds with other cells with care; ratios and errors are unaffected.

## Key results (new combinations)

- **Controls are not new combinations.** A re-implemented lossy stage followed by its own codec's encoder rebuilds that codec. The main one is
  the SZ3 interpolation predictor followed by Huffman + zstd, which is SZ3's own pipeline. The site labels these pairs "re-implementation of …".
  The matrix shows the original codec, not the control, in its cell.
  - **The encoder is identical.** Given the same quantization codes, SZ3's Huffman + zstd and the re-implemented one produce the same size to within
    0.5%. This was checked by passing the port's codes through SZ3's no-prediction mode, which stores integers exactly.
  - **Native SZ3 matches or beats its rebuild.** At 10⁻³ the port reaches a median 0.94× native SZ3's ratio (30 datasets, including the large ones). Integers and NaN are now
    handled the same way in both: an integer bin width of 2⌊ε⌋+1, and NaN filled with the mean plus a compressed mask. The difference is all in the
    prediction step. SZ3 tunes itself on a sample of the data: linear or cubic interpolation, the dimension order, how much tighter the error bound is
    on coarse levels, and Lorenzo for 1-D data. It also uses an anchor grid. The port always uses cubic interpolation with default settings.
  - **The port is ahead by more than 5% only on the exactly linear coordinate grid.** There every prediction is exact, and the size is almost entirely
    fixed overhead (77,000× vs 17,000×). On the large ERA5 array it is 4% ahead at 10⁻³: its fixed settings happen to suit that array better than the
    setting SZ3 picked from its sample.
  - **An earlier version of this page reported the port beating SZ3 on MUR SST (112× vs 100×).** That came from NaN handling: SZ3 had been given the
    NaNs as they were. With the same mask, SZ3 gives 125×.
- **Swapping the encoder behind a fixed predictor rarely helps.** Same re-implemented SZ3 predictor and error bound, Huffman + zstd vs every other
  lossless codec:
  - the best other encoder gives a median 0.99× at 10⁻³ (31 datasets);
  - it wins by more than 5% only on artificially regular data: Brotli on the linear coordinate grid (2.3×) and on repeating 64-bit values (3.4×),
    and pcodec on regular timestamps (1.08×);
  - pcodec is the closest competitor on real data, usually within a few percent.
- **New combinations vs the best existing pipeline.** At 10⁻³, excluding controls, the best new combination beats the best existing pipeline on
  4 of 22 realistic and real datasets (median 0.91× of the existing best). Three of those wins are within 1%. The fourth is the linear coordinate
  grid, where every code is zero and Brotli shrinks the all-zero code array far further than SZ3's encoder (178,000× vs 17,000×).
- **Best encoder after each lossy stage (10⁻³, 22 realistic and real datasets):**
  - Huffman + zstd after the SZ3 predictor (11), then pcodec (7);
  - Huffman + zstd after the Lorenzo predictor (10), then pcodec (5) and JPEG 2000 reversible (4);
  - JPEG XL lossless after LERC-style block quantization (12);
  - pcodec or JPEG XL lossless after the wavelet (7 and 5);
  - Huffman + zstd or pcodec after the DCT (5 each).

  General-purpose LZ codecs are never best on prediction codes, except on artificially regular data.

## Key results (large datasets, ≥ 256 MB)

Three full-size arrays from the same buckets were run with the best codec of each family at default levels:
- ERA5 temperature on 37 levels: 293 MiB, float32, 4-D;
- MUR SST, an 8192 × 8192 window: 256 MiB, with land NaN;
- a full Sentinel-2 tile, two bands: 460 MiB, uint16.

The conclusions from the 16–64 MB subsets hold at scale:

| Dataset | Lossless best | 10⁻² | 10⁻³ | 10⁻⁴ |
|---|---|---|---|---|
| ERA5 T (4-D) | pcodec 3.1× (124 / 859 MB/s) | SPERR 315× (SZ3 169×) | SZ3 34× | JPEG-LS near 12× (SZ3 11×) |
| MUR SST | pcodec 7.8× | SZ3 555× | SZ3 121× | SZ3 30× |
| Sentinel-2 tile | JPEG XL lossless 2.3× (pcodec 1.9×) | scale–offset → JPEG XL 15× (SZ3 14×) | scale–offset → JPEG XL 4.9× (SZ3 3.7×) | scale–offset → JPEG XL 2.5× (SZ3 2.0×) |

- **Speed.** SZ3 compresses at about 170–220 MB/s and pcodec at about 125 MB/s on these arrays. SPERR (WebAssembly build) and JPEG XL run at 10–30 MB/s.
- **Subsets vs full arrays.** Lossless ratios match the subsets of the same sources within a few percent (Sentinel-2: 2.32× vs 2.37× for JPEG XL).
  With NaN masked, SZ3 wins on MUR at every tolerance, on both the subset and the 8192² window. An earlier version of this table had
  scale–offset → JPEG XL beating SZ3 on the subset at 10⁻²; that came from SZ3 being handed the land NaNs as they were.
- **The SZ3 control at scale.** The re-implemented SZ3 with its own encoder gives 36× vs native SZ3's 34× on ERA5 at 10⁻³ (a tuning case, see above),
  0.79× native on MUR and 1.0× on Sentinel-2. It is not counted as a winner in the table.

## Reproduce

```sh
cd compression-exploration
pixi install                 # Python 3.13 + codecs (conda-forge / PyPI)
pixi run test                # round-trip tests for every codec
pixi run simulate            # simulated arrays  -> data/ (git-ignored)
pixi run download            # real arrays from public buckets -> data/
pixi run bench               # all datasets, one pinned core per worker; resumable (results/raw/, git-ignored)
pixi run download --large    # the three >= 256 MB arrays -> data/large/
pixi run cx bench --large --quick --first-cpu 1 --datasets big_era5_t_f32 --only deflate zstd lz4 lzma shuffle+zstd \
  bitshuffle+zstd bytedelta+zstd aec pcodec fpzip zfp-rev lerc0 jpegls jxl-lossless huffzstd bitround gbr scaleoffset \
  sz3 zfp-acc sperr lerc sz3-pred lerc-block jpegls-near   # likewise big_mur_sst_f32, big_s2_u16
pixi run summarize           # results/*.csv(.gz), results/raw_records.jsonl.gz, site/public/data/*.json
mise run site                # builds site/ into _site/
```

`results/raw_records.jsonl.gz` holds every raw measurement, so `pixi run summarize` can regenerate the site data without re-running the benchmark.
Preview it as part of the whole Pages site with `uv run _helpers/build_site.py --only compression-exploration` from the repo root.

## Site

https://ashiklom.github.io/simon-code-research/compression-exploration/
