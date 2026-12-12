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
