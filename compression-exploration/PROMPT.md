# compression-exploration: prompts

## Prompt 1 (earlier in the same session, before the experiment)

No commits, just exploring. Update the pcodec repo to the upstream main. Also find the sz3 compression repo and clone it. Summarize the concepts behind the compression algorithms of both libraries and how they differ from DEFLATE.

## Claude: question

(A stop hook asked Claude to push the fast-forwarded pcodec branch; Claude asked instead:)

Should I push the fast-forwarded branch `ccr-82143d58-5xxn24` to your fork on GitHub?

(No direct answer; the next prompt followed.)

## Prompt 2

Add my simon-code-research repo. New experiment: compression-exploration

Create a web page that provides detailed explanations of these compression algorithms, with diagrams and interactive graphics as visual aids as appropriate. Build and push this first before doing the experiments below.

Simulate a few datasets with different dimensionality, data types, and statistical properties (all numeric), compress each using each algorithm, and show the results in terms of compression efficiency (file size), compression speed, decompression speed, and data difference relative to the original (should be zero for lossless algorithms). Most of the simulated data should target realistic science data, but at least a few should be designed around worst-case performance for one or more compression algorithms; for the worst case data, explain the properties that make them worst case for the algorithm. Then, download some real scientific data, especially in climate or remote sensing, with different dimensionality and statistical properties, and do the same thing.

In addition to the algorithms mentioned here, also do LERC (Esri), all the algorithms supported by ncks, zstd, xbitinfo, JPEG/JPEG2000, everything in Python numcodecs, everything's supported by Zarr currently, and other relevant algorithms (use web search to look for some more).

It may make sense to separate lossy quantization/rounding from the lossless encoding, as a matrix. First, fill out the cells of the matrix that are supported by existing software; when done, publish the site at this step. Then, try to fill in the missing cells of the matrix by mixing lossy + lossless approaches in ways that haven't been implemented yet (e.g., pcodec quantization + lz) which may require some custom implementation; publish the site at this step.

## Claude: questions (AskUserQuestion)

1. **Branch** — Publishing to GitHub Pages only happens from `main`. Your repo's CLAUDE.md says to work on `exp/compression-exploration`, then fast-forward `main` and push it. The session's default rule is to push only to a session branch. Which should I follow for the three publish checkpoints (explainer page, existing-software matrix, novel combinations)?
   - Follow CLAUDE.md (Recommended): Push exp/compression-exploration as I go. At each checkpoint, rebase onto origin/main, fast-forward main and push it, so the site goes live.
   - Branch only: Push only exp/compression-exploration. You merge to main and publish yourself.
2. **Site stack** — How should the explainer and results site for compression-exploration be built?
   - Vite + D3/vanilla JS (Recommended): Same stack as climate-product-compare and air-quality-data-comparison. Custom interactive widgets (LZ77 match finder, Huffman/ANS, pcodec binning, SZ3 prediction+quantization, float bit-rounding, shuffle) and interactive result plots. Results are committed as small JSON/CSV.
   - Quarto + Observable JS: Like l2-swath-geolocation. Prose-heavy report with OJS cells for interactivity. Easier to write long text, but custom widgets are clunkier.
3. **Real data** — This environment can reach public Google Cloud Storage and AWS S3 buckets, but not Earthdata, Copernicus/ECMWF APIs, Zenodo or HuggingFace. Is it OK to limit real data to public cloud buckets? Candidates: ERA5 ARCO Zarr (GCS: temperature, precipitation, humidity, 4-D levels), CMIP6 (GCS), GOES-19 ABI (S3, uint16 radiances and L2 products with fill values), Sentinel-2 L2A COGs (S3, uint16), Copernicus DEM (S3, float32), MUR SST Zarr (S3), and GHCN-Daily station series (S3, 1-D).
   - Public buckets are fine (Recommended): Covers 1-D to 4-D data; float32, uint16 and int types; smooth, zero-inflated, NaN/fill-heavy and sharp-edged fields.
   - I'll open more hosts: Tell me which sources you want (e.g., NASA Earthdata products). I'll ask for network access or credentials when I get there.
4. **Scale** — How big should each test dataset be? This trades timing realism against total runtime: about 150 codec pipelines × several error levels × ~20 datasets.
   - ~16–64 MB each (Recommended): Large enough for stable throughput numbers and for LZ windows and pcodec chunks to matter. A full run takes several hours on this 4-core container, run in the background.
   - ~4–8 MB each: Faster to iterate (about an hour). Throughput numbers are noisier, and large-scale structure is underrepresented.
   - ~256 MB+ each: Closest to production chunks, but a full run takes many hours, and the slow codecs (lzma, brotli-11, MGARD, bzip2) dominate the runtime.

## Answer

1. Follow CLAUDE.md (Recommended)
2. Vite + D3/vanilla JS (Recommended)
3. Public buckets are fine (Recommended)
4. Do everything with 16-64 mb first and publish. At the end, add 2-3 larger datasets and update.

The plan (PLAN.md) was then approved without changes.

## Follow-up 1

(Sent while Claude was setting up the benchmark environment, after the explainer was published.)

Benchmark/evaluate only algorithms, not implementations. If there are multiple implementations of the same algorithm (e.g., ncks and numcodecs both implement deflate), pick the one you expect to be faster and only do that one.

## Follow-up 2

(Sent after checkpoint 4 was published. The first sentence answers Claude's question about pushing the 6 upstream commits to the user's pcodec fork, a side task from the first prompt.)

Push the upstream commits to GitHub, straight to main.

Then, revise the descriptions of the compression algorithms to be clearer and use less jargon if you can (keep formal/technical terms for precision, but define/explain them in plain language on first use). They are currently a bit terse and hard to understand. I already know how Huffman works and the visual was very clear, and the visual for LZ77 is also very helpful, so those need less attention, but I did not follow the ANS definition at all, which is an important one since it's in many other algorithms. (I  only read through DEFLATE so far but I suspect I'll have similar feedback on later algorithms).

## Follow-up 3

Compression site data was never committed, so matrix and results pages don't work.

## Follow-up 4

Add a note about this possible failure mode and how to avoid it to the repo's agent instructions (maybe suggest the rebuild from a clean clone of the commit as you did here as a final test pre-publication)

## Follow-up 5

Explain the difference between the new sz3-pred + huffzstd vs native sz3 here. Doesn't sz3 already use zstd + Huffman? Is this just an implementation difference?

## Follow-up 6

(Sent after Claude found that integer results were understated by a rounding bug and that the port's apparent wins came from NaN handling.)

yes, fix the integer rounding, rerun, and republish.

Also, is my understanding correct then that calling "sz3-pred + huffzstd" as a new combination that beats native sz3 misleading, and that in a fair comparison (correctly/equivalently accounting for integers, NaNs, etc.), native sz3 (which already does zstd + Huffman for encoding) is as good as or better than your implementation because it is more adaptive? If so, modify the results display and framing accordingly. If my understanding is wrong, explain more clearly here and somewhere in the website how native sz3 is different from "sz3-pred + huffzstd" and why the latter sometimes wins.
