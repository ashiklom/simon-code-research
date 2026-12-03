# l2-swath-geolocation: prompts

## Prompt

Experiment: l2-swath-geolocation.

Download a few representative L2 swath files from MODIS, VIIRS, and ECOSTRESS locally. Create a few subsetting targets: A single site (point); 100 site points; and a spatial polygon (all pixels that at least partially intersect the area, and the fraction of each pixel's area inside the polygon).

For each dataset and subsetting target, try the following subset methods: extract the point naively (e.g., xarray sel (method="nearest"); numpy.which; or similar); build a KD-Tree index and use to extract; build an S2 index and use to extract; same for Uber H3 index; try to estimate the pixel (or the pixel region) analytically based on information you can find about the orbit and observing geometry. Compare the performance of these methods (for index methods, measure building the index and using the index separately).

Come up with a way to capture the variability in pixel size with view geometry (i.e., pixels at swath edge are much bigger) based on trigonometry. Create a way to export pixels as vectors that approximately capture the true pixel size. Also, try to find some data on real point spread functions of these sensors (ATBD; literature; etc.). For a few representative areal averages, show the impact of naive pixel size assumptions (all pixels same size) vs. accounting for true pixel size vs. accounting for pixel size *and* incorporating point spread function. Note that MODIS, VIIRS, and ECOSTRESS have very different characteristics for these.

Also, compare several different methods for read performance --- direct read, something GDAL-powered, virtual Zarr (virtualizarr) via icechunk, and others. For these, compare performance locally; also, create mock readers that simulate performance degradations due to reading over network, with "profiles" for (1) direct S3 reads in region (higher latency; very good bandwidth); (2) direct S3 reads out-of-region (more latency); (3) HTTPS reads (e.g., similar performance characteristics to NASA Earthdata HTTPS URLs); (4) NASA GSFC NCCS Data portal (highly noisy/variable/unpredictable latency and bandwidth because of scaling issues).

## Claude: questions (AskUserQuestion)

1. **Products** — Which L2 product family should anchor the comparison? (All three sensors need a separate geolocation file for full-res lat/lon; MODIS C6.1 is HDF4, which complicates the virtual-Zarr path — that becomes a finding.)
   - LST everywhere (Recommended): MOD11_L2 + MOD03 (1 km), VNP21 + VNP03MOD (750 m), ECO_L2_LSTE + ECO_L1B_GEO (70 m). Same geophysical variable across sensors, so areal averages are comparable.
   - Geolocation + L1B radiance: MOD021KM/MOD03, VNP02MOD/VNP03MOD, ECO_L1B_RAD/ECO_L1B_GEO. Closer to what PSFs are characterized for, but not 'L2'.
   - Mixed L2 products: Whatever L2 is most representative per sensor (e.g., MOD04 aerosol, VIIRS cloud props, ECOSTRESS LST). Less comparable.
2. **Targets** — How should I choose the subsetting targets (1 point, 100 points, 1 polygon)? ECOSTRESS swaths are only ~400 km wide, so all targets must fall inside a scene where all three sensors overlap on the same day.
   - I pick a CONUS region (Recommended): I choose a same-day MODIS/VIIRS/ECOSTRESS overlap over a heterogeneous US landscape: a flux-tower site as the point, 100 random points in the common footprint, and a ~30–50 km watershed/county polygon. Plus granules where the site sits near nadir and near swath edge.
   - Real site network: 100 real sites (e.g., AmeriFlux/NEON). They span far more than one ECOSTRESS scene, so ECOSTRESS would need many granules.
   - I'll give you sites: You provide the point, the 100 sites, and the polygon.
3. **Site** — How should the experiment's Pages site be built?
   - Quarto report (Recommended): Quarto installed via mise, multi-section report rendered from committed results/figures (frozen, no analysis re-run in CI).
   - README only: No build step; README.md with embedded figures and tables becomes the page. Simplest, but a long README.
   - Static HTML from a Python script: A small script turns committed results into HTML pages.
4. **Branch** — CLAUDE.md says to work on `exp/l2-swath-geolocation` and finally fast-forward `main`, but this session was told to push only to `claude/wonderful-feynman-f097an`. Which should I do?
   - Session branch only (Recommended): Commit and push to claude/wonderful-feynman-f097an; you merge to main yourself.
   - Follow CLAUDE.md: Use exp/l2-swath-geolocation, then rebase onto origin/main, fast-forward main and push main, and delete the branch.

## Answer

1. LST everywhere (Recommended)
2. I pick a CONUS region (Recommended)
3. Quarto report (Recommended)
4. Follow CLAUDE.md

## Plan feedback (comments on the first plan draft)

On selected text:
> (note sel(method="nearest") doesn't work on curvilinear coords —
> document)

Also look into xoak ---https://xoak.readthedocs.io/en/latest/. Evaluate performance and usability.

On selected text:
> 3×3 neighbourhood

Neighborhood can be larger. Pick the largest neighborhood that you can reliably estimate. Consider testing on a few different scenes from very different locations/orbits and different points in time (MODIS orbit drifts year to year; especially, last few years relative to 5-10 years ago) to see how consistent this really is.

On selected text:
> empirical spacing between neighbouring pixel centers

Is Voronoi tesselation relevant here? If so, consider it too.

On selected text:
> Quarto project

For each part above, also include a dedicated "methods" page that describes the method in detail, along with interactive visuals / data simulators with UI widgets that help explain the relevant concepts, as appropriate.

## Plan approved

(Revised plan approved; see PLAN.md.)

## Follow-up 2

(Sent while Claude was reporting that MODIS HDF4 has no working virtual-Zarr path: "The HDF4 route is a dead end for now: the parser crashes on both products, and the one sidecar that parses hits the same string fill-value bug, so remote MODIS reads will fall back to download-then-read. I'm checking the locator benchmark next.")

> When done everything else, try to resolve this. Vendor virtualizarr or whatever else you need as a shallow submodule clone; then, inspect the source and try to modify it to make it work. First, do the solution bluntly (breaking changes OK; ignore irrelevant code paths); then, once you've solved it, figure out the smallest possible patch that resolves the problems without breaking or degrading other Virtualizarr functionality. If multiple options are feasible, describe them all and present to me (with your recommendation fix and why).

## Follow-up 3

> Kerchunk is in maintenance mode. Consider implementing HDF4 directly in Virtualizarr instead.

## Follow-up 4

> The "analytic method in detail" description on the website is a bit hard to follow. For example, ECEF, and many of the constants (e.g., t_off), are not defined. Expand this section to make it easier to read, and add some simple figures/diagrams that clarify what the mathematical terms are.

## Follow-up: S3 and new credentials (2026-11-17, shared across experiments)

This prompt covered several experiments at once (air-quality-data-comparison,
climate-product-compare, aws-emulator-tofu, l2-swath-geolocation); the same record is in each
one's PROMPT.md.

This Claude environment has some new capabilities that should allow me to update/improve some existing experiments:

1. You have additional API keys / credentials for NEON, OPENAQ, and Ameriflux in the enviroment variables. A few data portals (e.g., Copernicus ADS) have been additionally approved in terms of data usage agreements / terms for some relevant datasets.
2. You have the ability to write to S3 buckets associated with my organization by using the `read-write-cost` AWS profile (via authenticated API to Cognito). You can also read from S3 buckets with the `read-cost` profile. Both profiles let you inspect costs using the cost explorer, but since that's a paid API call, use that judiciously.
3. The `ycgs-use1-public` bucket is a publicly accessible bucket through the cloudfront URL in the corresponding environment variable.


A few experiments were previously limited by missing API keys. Resolve those issues.

Also, given that you can now write to and read from S3, use that to replace the existing assets in the assets repo. Also, materialize some larger stores used for the work in that S3 store. Analyze the data volumes involved in storing different products, then split them into cost tiers and ask me which tiers to store and which to not store to keep costs down. In a few places, also consider adding additional datasets that were previously limited by data volume (e.g., PRISM 800m). Suggest a few such enhancements.

I expect this primarily affects the air quality and climate comparisons. But look at the other experiments too and suggest improvements/enhancements if you find any.

## Claude: questions (AskUserQuestion, follow-up round 1)

1. **S3 tiers** (multi-select). Which S3 storage tiers should I materialize? Prices are S3 us-east-1 per month: Standard, or Intelligent-Tiering (IT) for idle data. Reading a whole store back out of AWS costs about $0.09/GB each time.
   - *Tier 0+1 (Recommended).* Site data that replaces the assets repo (1→~5 GB). Rebuilt site-extract Icechunk stores for AQ and climate (~35 GB), raw obs caches in the private bucket, and l2-swath granules. ~50–60 GB, about $1.3/mo.
   - *Tier 2a: PRISM 800m CONUS.* Analysis-ready CONUS store for 2018-09→2025-08 with ppt/tmin/tmax/tmean. About 200 GB: $4.6/mo Standard or $1–2.5/mo IT. A full-record version is in Tier 3.
   - *Tier 2b: CAMS + gridMET/PRISM4k.* CAMS EAC4 global surface store 2018–2025 (~40 GB), plus full-record optimized CONUS gridMET and PRISM 4 km stores (120–185 GB). $3.7–5/mo Standard or $1–3/mo IT.
   - *Tier 3: TB-scale.* PRISM 800m full record 1981→now (1.3–2.5 TB), NLDAS-2 forcing and MERRA-2 used variables (~1–1.3 TB), and GEOS-CF v1 global surface (0.5–1 TB). $45–115/mo Standard or $10–30/mo IT.
2. **Rebuild.** The original Icechunk stores were local and no longer exist. The AQ store was about 15 GB and the climate store 13 GB. How should I rebuild them in S3?
   - *Full re-run into S3 (Recommended).* Re-extract every product for all sites, including the new OpenAQ, NEON and AmeriFlux sites, straight into S3. Field products cost the same regardless of site count, and the data refreshes through Nov 2026. Takes roughly 2–3 days of background compute.
   - *New sites/products only.* Extract only what is new: OpenAQ, NEON and AmeriFlux sites, plus CAMS and PRISM 800m. Existing results stay as committed, but S3 then holds only partial stores and the old sites are not refreshed.
3. **Assets repo.** After site data moves to S3, what should happen to ashiklom/simon-code-research-assets?
   - *Leave + deprecate note (Recommended).* Add a README pointing to S3 and leave the files. The old pinned commits keep working, and nothing is deleted.
   - *Delete files in new commit.* Remove both experiments' folders in a new commit. History, and therefore old pins, still works, but the repo does not shrink.
   - *Rewrite history to drop.* Force-push with the files removed, so the repo shrinks. Old pins break.
4. **Other exps** (multi-select). Which enhancements to the other experiments should I include?
   - *l2-swath: real S3 benchmarks.* Upload the granules and virtual Icechunk stores to S3 and re-run the read benchmarks against real S3 and CloudFront, next to the simulated moto/throttle profiles. Also publish the virtual stores.
   - *aws-emulator: real-AWS checks.* Use the live org Cognito pool to spot-check the 'unverified against AWS' identity → role → S3 findings, for example off-group role refusal and reader PutObject denial. Read-only calls only.
   - *Neither.* Limit this work to air quality, climate, and the shared S3 tooling.

## Answer (follow-up round 1)

1. S3 tiers: "Use intelligent tiering for all of these.", Tier 0+1 (Recommended), Tier 2a: PRISM 800m CONUS, Tier 2b: CAMS + gridMET/PRISM4k
2. Rebuild: Full re-run into S3 (Recommended)
3. Assets repo: Leave + deprecate note (Recommended)
4. Other exps: l2-swath: real S3 benchmarks, aws-emulator: real-AWS checks

## Plan feedback (comments on the first plan draft)

On selected text:
> PRISM 800 m CONUS analysis-ready store, common window 2018-09→2025-08, ppt/tmin/tmax/tmean (all 7 variables: ~350 GB)

This is the full gridded product? Don't store this here, but do store the site extractions from this.

On selected text:
> CAMS EAC4 global surface 2018→2025 (~40 GB)

Estimate how big the complete available product record would be (in optimized — icechunk + compressed) form. Then, ask me whether to store it.

On selected text:
> PRISM 4 km

Do not store this. Do store CAMS and gridMET.

On selected text:
> Fallback if Icechunk can't set it: an in-place aws s3 cp --recursive --storage-class INTELLIGENT_TIERING after each store is final. That costs about $0.005 per 1,000 objects.

Stop and warn me if you have to execute this (or similar commands) for around/more than 100K objects ($0.50).

On selected text:
> The assets repo is marked deprecated.

Leave the assets repo documented as a last resort (there may be edge cases where I want to use it).

On selected text:
> PRISM 800 m

Delay downloading this for the site extractions till late in the plan. I may be able to point you at a better cloud-optimized copy in the interim.

## Claude: questions (AskUserQuestion, follow-up round 2)

1. **CAMS EAC4.** CAMS EAC4's complete record is 2003-01 to 2025-12: 0.75° global, 3-hourly, 67k steps × 116k cells, about 7.8e9 values per variable. Optimized with quantization, pcodec and Icechunk at an assumed 0.7–1.5 B/value, that comes to 4 used vars (pm25, pm10, o3, no2) = 22–47 GB; 12 AQ surface vars (+so2, co, 6 aerosol species) = 66–140 GB; all ~100 surface + lowest-level vars = 0.55–1.2 TB. Under Intelligent-Tiering that is about $0.004/GB/mo once idle, $0.023 in the first month. Which, if any, should I store?
   - *4 used vars, full record.* 22–47 GB. About $0.1–0.2/mo idle, $0.5–1.1/mo while hot. Fetching it means ~550 ADS requests, ~130 GB downloaded, mostly waiting in the ADS queue.
   - *12 AQ surface vars, full.* 66–140 GB. About $0.3–0.6/mo idle, $1.5–3.2/mo while hot. Adds SO2, CO and speciated aerosol for component comparisons against IMPROVE/CSN.
   - *Site extracts only.* Store no gridded CAMS, only the site extractions (well under 1 GB) in the AQ site store.
   - *All ~100 vars, full.* 0.55–1.2 TB. About $2–5/mo idle, $13–28/mo while hot. Not recommended.
2. **CAMS fcst.** The CAMS global forecast (0.4°, hourly 00Z leads 1–24, 2015-01 → now, ~4.2e10 values per variable) is also newly accessible. Should I store a gridded copy of it as well?
   - *Site extracts only (Recommended).* Extract the forecast at the sites only. A full 4-variable gridded copy would be ~120–250 GB, about $0.5–1/mo idle, and ~4,300 daily ADS requests.
   - *Store 4 vars gridded.* ~120–250 GB gridded copy of pm25, pm10, o3 and no2.

## Answer (follow-up round 2)

1. CAMS EAC4: 12 AQ surface vars, full
2. CAMS fcst: Site extracts only (Recommended)

(The revised plan was then approved in plan mode; see PLAN.md.)

## Follow-up: small S3 objects (2026-11-18)

Cost analysis shows that you are currently pushing thousands of small parquet files to S3. That inflates costs (thousands of PUT requests) and prevents many small objects from benefitting from intelligent tiering. Explain why you did that, propose some alternatives (including sending a smaller number of larger-chunked parquet files, or using a different format), and then ask me how to proceed.

## Claude: questions (AskUserQuestion, small S3 objects)

1. **Stores.** The Icechunk site-extract stores cause most of the small objects: about 272k so far. AQ MERRA-2 alone has 117k objects at ~10 % extracted, because chunks are 1 site × 1 year and every write adds new versions. How should I restructure them?
   - *Sharded + repack (Recommended).* Switch arrays to one shard per variable per ~256 sites per year, with per-site inner chunks. Repack the existing stores into single-snapshot repos and delete the old ones (~280k GETs ≈ $0.11; deletes free), then resume extraction. About 100× fewer objects, mostly IT-eligible.
   - *Build locally, upload once.* Keep extracting into local repos (~25 GB disk free) and upload a packed copy (sharded, single snapshot) at the end. Fewest PUTs, but a container restart before upload loses the local work.
   - *Keep layout, compact only.* Garbage-collect superseded versions periodically; per-site small chunks stay. Cheapest code change; object count stays high (~hundreds of thousands).
2. **Site data.** The website data is ~8k Parquet/JSON files today and would grow to ~26k with AQ hourly for all years. Which layout should it use?
   - *One file per site (Recommended).* Merge each site's daily, monthly, all-years hourly and metrics into one Parquet file, plus a few shared JSON files: about 2.5k AQ and 0.3k climate objects. No infra change; each click downloads ~1–3 MB.
   - *Few big files + range reads.* One Parquet per scale with a row group per site and a byte-range index: ~10–20 objects total. Needs you to make CloudFront return CORS on 206 responses (ycgs-aws-infra), since it currently drops it intermittently.
   - *Keep per-site files.* Leave as is (~$0.13 in PUTs per AQ publish; small objects billed at Standard, ~$0.01–0.03/month).
3. **Queue.** The work queue is still extracting PRISM into the old layout, adding small chunks while it runs. Should I pause it while I make these changes?
   - *Pause now (Recommended).* Stop the queue (resumable) and the CAMS loop stays running (its store is already sharded and IT-friendly). Resume after the layout change.
   - *Keep running.* Let PRISM and the climate products finish in the old layout and repack them afterwards.

## Answer (small S3 objects)

1. Stores: Sharded + repack (Recommended)
2. Site data: One file per site (Recommended)
3. Queue: Pause now (Recommended)

## Follow-up: repack reads (2026-11-18)

```
> reading the old stores out of S3 for the repack is about 12–18 GB of egress,
```

Can't you do this through the cloudfront URL I provided?

## Claude: question (AskUserQuestion, bulk reads)

CloudFront has a WAF rate limit ("Request blocked" 403) that a burst of small chunk requests from this container trips. The metrics steps read every site-extract store in full (~15 GB per experiment), which through CloudFront would be tens of thousands of requests. How should bulk store reads work?
- *Throttled CloudFront.* I read whole shards (~1 MB each, one request per shard) at a conservative rate under the WAF limit, caching them locally for the metrics run. Free under the CloudFront free tier; ~1–2 h per experiment and some extra code.
- *Direct S3 reads.* Simplest and fastest. S3 egress to this container is ~$0.09/GB: roughly $1.5 per experiment per full metrics run (~$3 total now), plus any reruns.
- *You relax the WAF rule.* You exempt or raise the rate limit for this traffic in ycgs-aws-infra; then I read through CloudFront at full speed. Until then I hold the read-heavy steps.

## Answer (bulk reads)

Direct S3 reads

(Two later plans, for resuming after container restarts on 2026-11-18 and 2026-11-19, were approved in plan mode without further messages; see PLAN.md.)

## Claude: questions (2026-11-19, in chat)

1. **Upload the l2-swath virtual stores?** These are the small reference stores that let anyone open the benchmark granules without downloading them. I'd upload only the CloudFront one: 920 KB in 138 objects, which costs effectively nothing (well under $0.01 to upload, about $0.00 a month). The S3 one needs AWS credentials to read, so it's less useful to share. OK to upload the CloudFront one to `s3://ycgs-use1-public/simon-code-research/l2-swath-geolocation/stores/`?
2. **PRISM 800 m:** is a cloud-optimized copy available now? If not, the fallback streams the daily 800 m files (roughly 450 GB, about 12 h). It would only sample the sites over the common window and store nothing gridded. It would run after the air-quality extractions, so not for a few days. Should I use the fallback, a copy you point me to, or skip it?

## Answer

```
<!-- reply 2 -->
> l2-swath virtual store: may I upload the CloudFront one (920 KB, 138 objects) to S3?

Yes.

<!-- reply -->
> PRISM 800 m: should I use a cloud-optimized copy you point me to, run the roughly 450 GB streaming fallback, or skip it?

Skip for now.
```

## Follow-up (2026-11-19)

status?

## Follow-up (2026-11-20)

status?

## Follow-up (2026-11-24)

Status?

## Claude: question (AskUserQuestion, keep alive)

The long jobs (air-quality extractions, CAMS global store) seem to run only while this session has a background task: both outages began within a minute of my 2-hour watcher expiring (Nov 19 23:05, Nov 20 15:41), and the container was then reclaimed until your next message. About 4 days were lost this time. What remains is ~2–3 days of AQ extraction and ~179 CAMS blocks (several days, ADS-bound). How should I keep them going?
- *Re-arm watcher (Recommended).* Each time the 2-hour watcher ends I check the logs, restart anything dead, and arm a new one, until the queue and CAMS store finish. Costs one short turn every 2 h (~12 a day) but keeps the container alive.
- *Only when I check in.* I stop re-arming. Jobs make progress only while you are interacting; I restart them whenever you ask for a status.
- *Trim the remaining work.* Re-arm the watcher, but first cut scope to finish sooner (e.g. stop the CAMS global store at the current record and drop some AQ products). I'd propose specifics.

## Answer (keep alive)

Re-arm watcher (Recommended)

## Follow-up (2026-12-02)

keep going, check on the jobs and re-arm the watcher

## Claude: question (2026-12-03, in chat)

Do you want me to do the wrap-up now? The store's final size and snapshot would then go in a short follow-up commit after it finishes. Otherwise I'll leave everything as is until the store completes.

## Answer

do the wrap-up now

## Claude: questions (AskUserQuestion, wrap-up, 2026-12-03)

**Assets note.** Assets repo: may I push one commit (f5399ee) to main of ashiklom/simon-code-research-assets? It adds a 6-line 'Superseded (2026-11)' note to air-quality-data-comparison/README.md and climate-product-compare/README.md (+16 lines, ~1 KB, no data files) saying both sites now read from S3 and the old files stay unchanged at d9d0f12 / 2a480a7.
- *Push it (Recommended).* Push the README-only commit to the assets repo's main.
- *Don't push.* Leave the assets repo untouched; the note stays only in this session.

**main.** Merging to main: the permission check blocked my fast-forward push to main. Branch claude/sharp-cannon-82c4l5 is 94 commits ahead of main and a clean fast-forward (rebased on the latest main; all four experiment builds pass). The two old site-data versions on S3 can only be pruned once main pins the new ones. How should main be updated?
- *Retry the push (I approve).* I retry `git push origin HEAD:main`; if the check blocks it again, you'll need to allow it or merge yourself. Then I prune the old site-data versions.
- *I'll merge it myself.* You fast-forward main from the branch. Pruning the old site-data versions waits until you tell me main is updated.

**CAMS store.** Global CAMS EAC4 store: 176 of 271 blocks are done (2009-05 → 2025-12, 52.5 GB); 2003-01 → 2009-05 is missing. At the current ADS queue (~3.5 h per request, 2 requests per 3 blocks) the rest takes ~9 days. Earlier outages showed the container is reclaimed once this session has no background task, so the job only progresses while I keep re-arming the 2-hour watcher (~110 short turns). What should I do?
- *Stop at current record (Recommended).* Stop the job now and document the store as 2009-05 → 2025-12 (176 blocks, 52.5 GB). The README notes how to resume the missing years later with `aqc cams-store`.
- *Re-arm until done.* Keep re-arming the watcher every 2 h for ~9 days until all 271 blocks are written, then update the README.
- *Only when I check in.* Leave the job as is; it progresses only while you're interacting, and I restart it whenever you ask for status.

(The coverage stated in this question was wrong: the store actually holds 2003-01 → 2009-11 and 2017-12 → 2025-12, with 2009-11 → 2017-12 missing. The README records the actual coverage.)

## Answers

Assets note: Push it (Recommended)

main: Retry the push (I approve)

CAMS store: Stop at current record (Recommended)
