# partial-chunk-reads: prompts

## Prompt

New experiment:

Conventional wisdom for chunked multidimensional arrays says that you can't do partial reads of compressed chunks: the compressed chunk is the smallest unit of data that you can work with.

But, compression algorithms still have structure. If they decorrelate, they store the correlations somewhere. If they use summary statistics to center or normalize data, they store those stats. If they use fourier analysis, principal components, etc., they presumably retain those values in a structured way. The experiment is to see whether there are certain analyses or approximations that can take advantage of "compression metadata" that only reads parts of compressed chunks. Can compression metadata fill a role similar to overviews in COG/Zarr pyramids -- coarser approximations for lower zoom levels? Can it be used to reasonably approximate large scale summary statistics (e.g., calculating a global/regional mean / SD) without actually loading every value? What about finding values and/or filtering (e.g., before reading a full chunk, read only the Huffman table to see if a particular value could possibly appear in there)? In bit shuffled compressed data, can you read and decode only the lower precision bits? Can we do this with any of the existing encoding formats, and if not, is it possible if we retain the algorithm's approach but tweak the precise storage format/encoding in such a way that the information is easier to access?

Study the results of the compression experiment as a baseline. Then, try this with some existing compression codecs as they are. If you see opportunities for improvement, try to improve on it with your own implementations of the same classes of algorithms but encodings tweaked to be more "cloud optimized" (keep the relevant metadata consolidated near the front of the chunk, so we can read it with fewer larger partial reads). First, see if this works at all, for any use cases. Then, compare the performance against doing the same use cases when reading and decoding the full chunk. Relevant metrics include the fraction of chunk size you have to read, total number of read requests you have to issue (latency penalty), CPU time and memory usage of generating the output, error/bias of the result relative to the correct answer. As with the compression experiment, do this on both simulated and real data.

If there's additional stuff I haven't thought of, known dead ends/foot guns, or additional inspiration, add it to your plan (but flag it as such to keep your ideas separate from mine).

## Claude: questions (AskUserQuestion)

1. **Branch**: This session is set to push only to `claude/hopeful-johnson-axiyng`, but the repo's CLAUDE.md says to work on `exp/<folder>`, then fast-forward `main` and push it (which is what publishes the site). Which should I follow for this experiment?
   - Follow CLAUDE.md (Recommended): Work on exp/partial-chunk-reads and push it as I go. At each checkpoint, rebase onto origin/main, fast-forward main and push it so the site goes live. Same as you chose for compression-exploration.
   - Session branch only: Push only claude/hopeful-johnson-axiyng. You merge to main and publish yourself.
2. **Network**: How should the latency cost of partial reads (number of range requests vs bytes read) be measured?
   - Model + small S3 check (Recommended): Every method runs against an instrumented byte-range store that logs each request (offset, length). Wall time comes from a latency model (per-request round trip + bytes / throughput). I calibrate and spot-check the model with real range requests on a few chunks uploaded to S3 (direct and via CloudFront), about 1 GB or less; I'll list files, sizes and cost and ask before uploading.
   - Model only: Logged requests plus a latency model with parameters taken from the l2-swath-geolocation measurements. Nothing is uploaded. Timings are not validated against a real object store.
   - Real S3 for everything: Upload every encoded chunk variant and time every method on real S3 and CloudFront. Most realistic, but several GB of uploads, slower runs, noisier numbers, and bursts of small requests can trip the CloudFront rate limit.
3. **Site stack**: How should the results site for this experiment be built?
   - Vite + D3 (Recommended): Same stack as compression-exploration. A report page plus interactive pieces: byte-map diagrams of each format showing which ranges a partial read touches, a progressive-read slider (bytes read vs image/error), and filterable result charts.
   - Quarto report: Like l2-swath-geolocation. Prose-heavy report with static figures and a few Observable cells. Faster to write, less interactive.
   - README only: No custom site. README.md with static figures and tables becomes the page.

## Answer

1. Follow CLAUDE.md (Recommended)
2. Model + small S3 check (Recommended)
3. Vite + D3 (Recommended)

The plan (PLAN.md) was then approved without changes.

## Follow-up 1

A related but separate idea to explore here too: Rather than chunking arrays in space/time and/or pyramid-ing by spatial resolution, what if we did this by precision. E.g., store the low precision exponent and mantissa bits as the "overview", then the higher precision bits separately, and combine the two together for full precision when needed. Or, decompose the data into principal components/EOFs (or more sophisticated computer science methods) in the encoding, and then allow partial decoding by reconstructing from only the first Z principal components (user specified). Probably more prior art here. Just use your judgement for how to do this (including your extensions) -- I don't need to review the plan. Keep this somewhat separated (e.g., different pages; different headings in descriptions) from the compression-focused work above.
In addition to the above, can you also use overviews (or similar) to improve the compression efficiency of the final data? As in, if you have to compute the overviews anyway (e.g. for COG), can the higher resolution views just be deltas on top of the coarser overview values, and if so, does storing data that way give you higher compression efficiency (smaller files), possibly at the cost of slower reads (because now you always have to read the overviews)? Do experiments on this too.

## Claude: question

Real S3/CloudFront check: upload 50 encoded chunks (603 MB) to `s3://ycgs-use1-public/simon-code-research/partial-chunk-reads/netcheck/` in INTELLIGENT_TIERING (about $0.015 per month), then replay the logged request patterns once through CloudFront and once direct from S3 (about 0.8 GB and 2,000 requests per pass; about $0.07 of S3 egress). The largest method issues 526 requests, so CloudFront's rate limit may block some methods.

> Want me to upload these 50 files to the public bucket and run one replay pass through CloudFront and one direct from S3?

## Follow-up 2

`/model claude-opus-5-5`

No, don't do the S3 tests. Any method that conceivably could get rate limited (or which has to issue many requests) defeats the point.

Add a methods page explaining the new compression formats you created. Keep the language accessible. Add appendix pages with even more detailed and basic explanations of the trickier concepts like Haar measures, wavelets, etc. Suggest some appendix pages and ask me about creating them -- some concepts can be assumed knowledge.

## Claude: questions (AskUserQuestion)

1. **Transforms**: Which appendix pages on transforms should I write for the partial-chunk-reads site? Each would explain the concept from scratch with small worked examples, and link from the methods and results pages. (multiple choice)
   - Haar / S-transform (Recommended): Averages and differences step by step on a 4×4 grid; why the low-pass band is an exact block mean; integer lifting and rounding so it stays lossless.
   - Wavelets in general: Sub-bands (LL/LH/HL/HH), the 5/3 wavelet of JPEG 2000, why its overview is a corner-sited smoothed sample, and how sub-band energies give the variance.
   - Pyramids: redundant vs not: Laplacian pyramid vs critically sampled pyramid: why deltas on upsampled overviews store 1.33× the numbers and wavelets don't (backs the 'overviews as predictors' page).
   - EOFs / PCA and the DCT: What a principal component is, how the SVD finds it, explained variance, and a fixed basis (DCT) as the alternative (backs the rank-layers section).
2. **Coding**: Which appendix pages on how numbers are coded should I write? (multiple choice)
   - Prediction + error bounds (Recommended): How SZ3-style interpolation predicts each point from coarser ones, and why quantising the error with step 2·e guarantees a max error of e.
   - Float bits and shuffling: IEEE 754 sign/exponent/mantissa, the sortable-integer trick, byte planes, endianness, and why one byte of a float is useless. Could be assumed knowledge.
   - Entropy coding: Huffman and ANS/FSE in brief, and why a codec's table is not a histogram (normalised weights, per-block tables, residual domain). Could be assumed knowledge.
   - Bit packing and zone maps: Frame-of-reference coding (min + width per block, as in LERC/GRIB) and how databases use min/max to skip data.
3. **Reading**: Which appendix pages on reading and statistics should I write? (multiple choice)
   - Range requests + latency: HTTP range requests, time to first byte vs throughput, rounds, coalescing, and the latency model used for every speed-up number.
   - Stats from summaries: How mean/SD and guaranteed bounds follow from bins, block minima and sums; why bin mid-points bias skewed data; sampling blocks as the alternative.
   - None of these: Treat range requests and summary statistics as assumed knowledge.

## Answer

1. Haar / S-transform (Recommended), Wavelets in general, Pyramids: redundant vs not, and (typed) "I know PCA, but DCT is new to me"
2. Prediction + error bounds (Recommended)
3. (skipped)

## Follow-up 3

Add another page: Annotated Bibliography. Do a literature review, based on sources you can access, of the state of the art in this space. If I was to write a paper on these methods, and especially the new compression formats, these would be important papers to cite (or at least consider) in the introduction and discussion. Each paper gets a short 1-2 sentence summary and a short 1-2 sentence statement of relevance to the current work (e.g., similar method but different in X or stops short of partial reads; defines the theory underlying our method). Indicate which papers you had full content access to vs just abstracts vs just titles, and group by relevance (most relevant papers that you're sure are relevant at the top; papers you think might be relevant, or which are less directly relevant further down).

## Follow-up 4

Based on the lit review and revised prior art, suggest some additional algorithms to try or analyses to add to this experiment. Suggest options, I'll pick, then you add them to the analysis.

## Claude: questions (AskUserQuestion)

1. **Algorithms**: Which new algorithms (format variants inspired by the lit review) should I add to the partial-chunk-reads experiment? (multiple choice)
   - co-msb (ALACRITY/PSMA): Bin values by their leading byte(s) instead of quantiles. The header holds unique high-byte values, counts and sums, and an inverted index to positions, so filters can say where matches are. Compared with co-hist and co-planes.
   - Wavelet x bit planes (idx2): co-wavelet with each subband split into MSB-first bit planes, so a reader picks any resolution and precision cut. Gives a rate-distortion curve showing which cut is cheapest for each target error.
   - Min/max pyramid (idx2/SMA): Add a small hierarchy of block min/max (8x8, 32x32, whole chunk) to the co-block header. Value filters get no false negatives at several scales; measures how much localisation it buys per header byte.
   - Sub-chunk index on stock zlib: The Penard et al. approach as a baseline: a sidecar index of DEFLATE restart points (full flush) in a stock zlib chunk, for reading a window. Shows what stock codecs can do for regions of interest without a new format.
2. **Analyses**: Which new analyses should I add? (multiple choice)
   - Error-target planner (PMGARD): Given a target max or RMS error, use only header metadata (band energies, plane errors, bin widths) to choose which sections to read. Score whether the predicted error holds and how many bytes it saves compared with fixed choices.
   - Aggregates with predicates: Queries like mean(T) where T > 300 K, or count in a range, answered from co-hist bins and co-block headers. Moerkotte's qualifying/ambivalent/disqualifying split, with exact bounds and the fraction of data that must still be read.
   - Task-based precision vs resolution: From Hoang et al. 2019: for several tasks (histogram, gradient magnitude, contour at a threshold, regional mean), which costs fewer bytes at equal task error, a coarser overview or fewer bit planes?
   - Index placement: front vs footer: Model requests and latency when the table of contents sits at the front (co-*), at the end (Parquet, seekable zstd), or in a separate sidecar file (chunkindex), across chunk sizes and both latency profiles.

## Answer

1. co-msb (ALACRITY/PSMA), Wavelet x bit planes (idx2), Min/max pyramid (idx2/SMA), Sub-chunk index on stock zlib
2. Error-target planner (PMGARD), Aggregates with predicates, Task-based precision vs resolution, Index placement: front vs footer

## Follow-up 5

Check the formatting of the site. Most of the pages now look like plain HTML to me with no styling, so I think something broke.
