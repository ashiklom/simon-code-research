# sparse-vs-compression

**Site:** https://ashiklom.github.io/simon-code-research/sparse-vs-compression/

## Question

Precipitation is mostly exact zeros. Should it be stored as an explicit sparse table, i.e. (t, y, x, value) for the
nonzero cells with every other cell assumed zero? Or is it better to store the dense grid and let a compressor
(Huffman, zstd, …) remove the zeros?

## What was done

The experiment compared 46 whole-array layouts and 99 mask + values pairings, all lossless and checked bit for bit
(including −0.0 and NaN):

- **Dense + compressor:** zstd, DEFLATE, Brotli, bzip2, LZMA, Blosc2 shuffle / bitshuffle / bytedelta, pcodec,
  JPEG XL, LERC.
- **Order-0 coders:** Huffman on bytes, Huffman on values, Huffman + zstd, rANS.
- **Zarr v3 chunks** with empty-chunk skipping, with and without sharding.
- **18 existing sparse formats:** scipy COO/CSR, pydata/sparse COO/GCXS, Parquet (4 variants), TileDB (row-major and
  Hilbert order), netCDF-4 CF compression by gathering, Binsparse (reference Python package, Zarr and HDF5), LERC with
  its mask, OpenVDB.
- **Mask + values:** every pairing of 11 wet/dry mask coders with 9 value coders.
- **New layouts, written where the measurements showed a gap:**
  - N1: an adaptive arithmetic coder for the mask, with an 11-neighbour space-time context.
  - N2: values replaced by their rank in the table of distinct values, then predicted from neighbours.
  - N3: adaptive 64 × 64 tiles.
  - A dense-rank control for N2.

The data:

- **Five real arrays:** MRMS radar rain rate (97% zeros); ERA5 hourly precipitation, raw (33% exact zeros) and with
  values under 0.1 mm set to zero (83%); a simulated precipitation field (78%); and GOES cloud-top height (30% fill
  value).
- **A synthetic sweep** from 50% to 99.9% zeros. Wet cells are clustered or scattered, and values are full-precision
  or rounded.

Two secondary phases:

- Lossy compression that keeps zeros exact, against SZ3.
- Modelled read costs: whole array, wet-cell statistics, one time step, one 256 × 256 box.

## Key results

| | MRMS (97% zeros) | ERA5, < 0.1 mm → 0 (83%) | ERA5 raw (33%) | GOES (30% fill) |
|---|---:|---:|---:|---:|
| dense zstd 3 | 64× | 8.5× | 3.7× | 1.36× |
| best dense codec (bzip2) | 121× | 14.1× | 6.1× | 1.43× |
| Huffman on whole values | 26× | 11.3× | 4.9× | 1.37× |
| Zarr, empty chunks skipped (best) | 66× | 8.2× | 3.6× | 1.35× |
| best existing sparse format | 76× (scipy CSR) | 9.4× (Parquet) | 3.6× (scipy CSR) | 1.41× (CF gather) |
| mask + values, existing coders | 135× (JPEG XL mask + bzip2) | 15.8× | 6.2× | 1.60× |
| new: context-coded mask + rank-coded values | **143×** | **18.0×** | **6.8×** | **1.63×** |

- **A plain coordinate table loses to a good dense compressor** on every real array. It beats zstd, but not bzip2
  or pcodec.
- **Separating the mask from the values wins.** With existing codecs the gain is +12% over the best dense codec on
  MRMS and on ERA5 with drizzle removed, and +21% on the clustered sweep at 99% zeros. On MRMS the mask is only
  10–15% of the bytes, so most of the cost is in the values.
- **The new mask coder lands within 1% of the adaptive-context entropy floor.** On clustered masks the best existing
  coder, JPEG XL lossless, is 26–86% above it. Rank coding the values beats the best existing value coder by 2–10% on the real arrays.
- **"Just Huffman" caps at 8× on bytes and 32× on float32 values**, because every symbol costs at least one bit.
  rANS, or Huffman followed by zstd, has no such cap.
- **Zarr's empty-chunk skipping never beats a single compressed blob on size.** It is for partial reads.
- **When wet cells are scattered at random, sparsity buys nothing.** Dense pcodec or rANS is within 4% of the best
  sparse layout.
- **Lossy, zeros exact:** an exact mask plus mid-rise quantised values is 190× on MRMS at 10⁻³ × range, against
  116× for SZ3. SZ3 also creates 4.8 M false-wet cells.

## Deviations from the plan

- **IMERG** (optional) was dropped: NASA Earthdata was not reachable from the build machine.
- **ERA5 variant added.** Raw ERA5 has only 33% exact zeros, so a second ERA5 array with values under 0.1 mm set to
  zero was added. That preprocessing is lossy.
- **Binsparse MVP (phase 8) not needed.** The reference `binsparse` Python package (0.1.4) works and is benchmarked.
- **netCDF zstd caveat.** netCDF4-python 1.7.5 / netcdf-c 4.10.1 silently drop the shuffle filter when
  `compression='zstd'` is used. That layout is labelled accordingly.
- **N2 redesigned.** The first version of N2 (prediction on float keys) lost to pcodec. It was redesigned as rank
  coding with a pcodec fallback.
- **N3 is a negative result.** The adaptive tiles were 2–22% larger than the best dense codec.

## Reproduce

Requirements: [mise](https://mise.jdx.dev) and [pixi](https://pixi.sh). Datasets download from public buckets
(ARCO ERA5 on GCS; MRMS and GOES on AWS) into the git-ignored `data/`.

```sh
mise run test   # bit-exact round trips for every representation (pytest)
mise run all    # data, entropy floors, benchmark, lossy, access, summaries
mise run site   # build the static site into _site/ from the committed results
```

The results:

- `results/*.csv`: summary tables.
- `results/raw_records.jsonl.gz`: every benchmark record.
- `results/floors.json`: the entropy floors.

The site reads `site/public/data/*.json`.
