# compression-exploration

**Question.** How do the compressors used for scientific arrays actually work, and how do they compare on realistic and adversarial
numeric data? The compressors are DEFLATE/zlib, zstd and the LZ family, Blosc and shuffle, szip/libaec, pcodec, SZ3, ZFP, LERC, the
bit-rounding family (BitRound, BitGroom, Granular BitRound, DigitRound, xbitinfo), GRIB2 packing, JPEG/JPEG 2000/JPEG-LS/JPEG XL, and
everything else in numcodecs, Zarr and `ncks`.

**What was done (so far).** An interactive explainer page covering each algorithm family, with pipeline diagrams and 14 in-browser widgets:
Huffman and entropy, an ANS stepper, an LZ77 parser, shuffle/bitshuffle with real DEFLATE sizes, float32 bit rounding, xbitinfo bitwise
information, Rice/CCSDS coding, Gorilla vs ALP, pcodec binning, SZ3 prediction + quantization, ZFP's block transform and bit planes, LERC
block quantization, the JPEG DCT, and wavelet subbands. Every widget computes on small generated data.

**Coming next** (see [PLAN.md](PLAN.md)): a benchmark of every available codec on simulated (realistic and worst-case) and real climate
and remote-sensing arrays, measuring size, compression and decompression speed, and error. It is organized as a *lossy stage × lossless
stage* matrix, first with combinations that existing software supports, then with new combinations.

## Reproduce

```sh
cd compression-exploration
mise install          # node 22
mise run site         # builds site/ into _site/
```

Preview it as part of the whole Pages site with `uv run _helpers/build_site.py --only compression-exploration` from the repo root.

## Site

https://ashiklom.github.io/simon-code-research/compression-exploration/
