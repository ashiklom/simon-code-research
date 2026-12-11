# simon-code-research

A collection of independent code experiments, published to GitHub Pages at
https://ashiklom.github.io/simon-code-research/.

## Experiment layout

Each experiment lives in its own top-level folder. If I don't give a name, pick a short,
informative, lowercase-kebab-case name with no date (e.g. `raster-zonal-stats`). The name
is permanent once published: it is the Pages URL path and the release tag.

```
<folder>/
  README.md        # see "Experiment README" below
  PROMPT.md        # my prompts + Q&A, verbatim (see "Recording the conversation")
  PLAN.md          # latest accepted plan, only if plan mode was used
  TRANSCRIPT.md    # cleaned conversation transcript
  publish.toml     # site build + release-asset manifest (see "Publishing")
  <lockfiles>      # see "Dependencies"
```

- Experiments are standalone: never import code from another experiment. Copy (vendor) code
  from another experiment instead, and note where it came from.
- Shared publishing and execution tooling (CI scripts, transcript conversion, etc.) lives in
  `/_helpers/`. Experiments may call `_helpers/` for running or publishing, but their own
  analysis code must not depend on it.

### Experiment README

GitHub-flavored Markdown containing:
- What the question was and what was done (a few sentences)
- Key results: the headline numbers, figure, or conclusion
- How to reproduce: the exact command(s), e.g. `mise run all`
- Link to the experiment's page: `https://ashiklom.github.io/simon-code-research/<folder>/`

### Root README

`/README.md` is the source for the Pages homepage. Add one line per experiment, newest
first:

```
- [<folder>](<folder>/): one-sentence summary. ([site](https://ashiklom.github.io/simon-code-research/<folder>/))
```

## Recording the conversation

### PROMPT.md
- Copy my messages **verbatim**: the original prompt plus every later message, clarification,
  and answer.
- Also include your questions to me (including AskUserQuestion questions and their options)
  so my answers make sense.
- Separate entries with headings in order, e.g. `## Prompt`, `## Claude: question`,
  `## Answer`, `## Follow-up 2`.
- Record slash commands exactly as I typed them (e.g. `/simplify`); don't expand them.
- Include pasted text in fenced blocks. Save pasted images and files to `<folder>/prompt-assets/`
  and link or embed them.

### PLAN.md
- Write it when I approve a plan in plan mode, word for word as approved.
- If the plan changes later, overwrite it with the latest version. Earlier versions live in
  git history.

### TRANSCRIPT.md
- When the experiment is done, run `uv run _helpers/transcript.py -o <folder>/TRANSCRIPT.md`.
  It defaults to the current session; pass `-s <session-id>` (repeatable) when the work spanned
  several sessions.
- The helper keeps user/assistant text and one-line tool-call summaries, drops tool output,
  thinking, and system context, and redacts the home directory and email addresses. Skim the
  output for anything else sensitive before committing; use `--redact <string>` if needed.

## Dependencies

Each experiment pins its own dependencies with committed lockfiles. Default order:

1. **mise** (`mise.toml`): pins tool versions (Python, R, Node, uv, pixi, quarto, …) and
   defines the experiment's tasks (`mise run <task>`).
2. **uv** (`pyproject.toml` + `uv.lock`): Python packages.
3. **rig + renv** (`renv.lock`): R. rig selects the R version; renv pins packages.
4. **pixi** (`pixi.toml` + `pixi.lock`): when you need conda-forge packages (GDAL/geospatial
   stack, compiled libraries, mixed R+Python).
5. **Nix** (`flake.nix` + `flake.lock`): last resort, for system dependencies the others can't
   provide.

For JS/TS, use a Node pinned in mise plus a package-manager lockfile. If something can't
reasonably be pinned (e.g. CUDA drivers, credentials), list it in the README under
"Requirements".

## Data and large files

- Don't commit data that can be downloaded. Commit a download script or task that fetches it to
  a git-ignored path. Anchor that ignore rule (`/data/`, not `data/`) so it doesn't also hide
  generated site data (see "Publishing").
- Release assets are only for things the site needs: figures, small processed outputs. Upload
  raw results only when an interactive visualization reads them.
- Rule of thumb: files over ~4 MB don't go in git. Put them in the release if the site needs
  them; otherwise leave them unpublished. Exceptions are fine; mention them when you make one.
- Files the site needs that are too big or too many for a release go to S3 (see "S3 / CloudFront"
  below). The assets repo is a last resort (see "Assets repo" below).

## Publishing (GitHub Pages)

`.github/workflows/pages.yml` runs `_helpers/build_site.py` on every push to `main` and every
release publish/edit. CI **never re-runs experiments**: it only renders and publishes outputs
already committed or uploaded to releases.

- Preview one experiment locally: `uv run _helpers/build_site.py --only <folder>`, then open
  `_site/<folder>/index.html`. Add `--skip-assets` if the release doesn't exist yet.
- A failing experiment build fails the whole deploy, so the build must pass locally first.
- **A local preview can pass while the published site is broken.** The preview reads whatever is
  on disk, but CI only sees what is committed. Generated files that never made it into git still
  work locally, and they are missing on Pages. For example, in `compression-exploration` an
  unanchored `data/` rule in the experiment's `.gitignore` (meant for downloaded data) also
  matched `site/public/data/`. The matrix and results pages were published with no data, and every
  local build looked fine. To avoid this:
  - Anchor ignore rules to the folder you mean: `/data/` in `<folder>/.gitignore`, not `data/`,
    which matches a directory with that name at any depth.
  - Before publishing, check what git is hiding: `git status --short --ignored <folder>`. Every
    file the site reads must be tracked (or listed as a release asset).
  - **As the final test before publishing, build from a clean clone of the commit**, so the build
    sees exactly what CI will:

    ```sh
    D=<scratch dir>/clean && rm -rf "$D" && git clone -q --no-hardlinks . "$D" && cd "$D"
    git remote set-url origin https://github.com/ashiklom/simon-code-research.git  # build_site.py reads the repo from origin
    uv run _helpers/build_site.py --only <folder>   # add --skip-assets only if the release doesn't exist yet
    ```

    Then serve `"$D"/_site/<folder>/` (e.g. `python3 -m http.server`) and open every page in a
    browser (Playwright). Check that each page's data loads, with no console errors and no 404s.
    `git clone .` takes the current branch's committed `HEAD`, so commit first. Uncommitted
    changes are left out, which is the point.

### publish.toml (per-experiment manifest)

```toml
# Optional. Command that renders the site from committed outputs into `output`.
# Must be fast and must not re-run analysis. Omit it to render README.md as the page.
build = "mise run site"
output = "_site"            # copied to /<folder>/ on Pages (git-ignored)

# Shown in the page colophon
models = ["claude-opus-5-5"]
tools = ["quarto", "python"]

# Files downloaded from the GitHub release tagged <folder> before `build` runs
[[assets]]
name = "fig-results.png"    # asset name in the release
dest = "figures/fig-results.png"  # path relative to <folder>/
```

- Each experiment chooses its own site generator (Quarto, MkDocs, plain HTML, Vite, …).
  Install it through the experiment's own mise/pixi/uv config so CI can reproduce the build.
  CI only provides `mise`, `uv`, and `gh`. `build` runs from `<folder>/` with
  `SITE_BASE_URL` set to the experiment's Pages URL.
- Without `build`, `README.md` becomes the page: embedded images (`![](figures/x.png)`) are
  copied over, and links to other repo files point to GitHub.
- CI renders the homepage from `/README.md` and adds a colophon footer to every experiment page
  with: build timestamp, last-updated date (last commit touching `<folder>/`), short commit SHA
  linked to `<folder>/` on GitHub, models and tools from `publish.toml`, and links to
  `PROMPT.md`, `PLAN.md` (if present), and `TRANSCRIPT.md`.

### Releases

- Each experiment has exactly one release, tagged `<folder>`, which you update in place.
- Create it with `gh release create <folder>`. Upload with `gh release upload <folder> <files> --clobber`.
- **Ask me before creating a release or uploading to one.** List the files and their sizes.
- Every uploaded asset must appear in `publish.toml`'s `[[assets]]`, and every listed asset
  must exist in the release.

### S3 / CloudFront (large files)

Large site data and analysis stores go to S3. Releases remain the place for small figures and
outputs listed in `publish.toml`.

- **Buckets.**
  - `ycgs-use1-public`: public through CloudFront (`$YCGS_PUBLIC_BUCKET_URL`; CORS `*`, byte
    ranges) and requester-pays on direct S3 access.
  - `ycgs-aws-misc`: private, for raw downloads/caches that don't need to be public.
  - Neither bucket's configuration (lifecycle, policy, CORS) is ours to change: it is managed in
    `ycgs-lab/ycgs-aws-infra`.
- **Credentials.** AWS profiles in `~/.aws/config`: `ycgs-all-buckets-reader` (default),
  `ycgs-all-buckets-writer` (writes), `ycgs-cost-monitor` (Cost Explorer, a paid call: use
  sparingly). The `AWS_ACCESS_KEY_ID` env var is a proxy placeholder that resolves to the reader
  role, so writers must name the profile (e.g. icechunk `get_credentials` calling
  `aws configure export-credentials --profile ycgs-all-buckets-writer --format process`).
- **Layout.** Everything under `s3://ycgs-use1-public/simon-code-research/<folder>/`:
  - `site-data/<vYYYYMMDD-hash8>/`: immutable site data (`Cache-Control: immutable`). The site
    pins a version, e.g. `VITE_DATA_BASE=$YCGS_PUBLIC_BUCKET_URL/simon-code-research/<folder>/site-data/<v>`.
  - `stores/`: Icechunk repos. Document the snapshot ID the results came from in the README.
  - Private caches: `s3://ycgs-aws-misc/simon-code-research/<folder>/cache/`.
- **Upload** with `uv run _helpers/publish_s3.py site <folder> <local-dir>` (versioned upload,
  rewrites `site/.env.production`). `publish_s3.py summary [<folder>]` lists sizes and estimated
  monthly cost; `publish_s3.py prune <folder> --keep <v>` removes older site-data versions once
  `main` pins the new one.
- **Storage class.** Use `INTELLIGENT_TIERING` for everything (aws CLI `--storage-class`,
  icechunk `StorageSettings(storage_class=...)`).
- **Ask me before uploading**, as with releases: list the files/stores, sizes, and estimated
  monthly cost. Split large stores into cost tiers and let me pick.
- **Warn me before bulk per-object operations of ~100K objects or more** (e.g. an in-place
  storage-class rewrite or copy), since they cost about $0.50 per 100K requests.
- **Reading.** Direct S3 GETs from outside AWS cost ~$0.09/GB of egress; S3 -> CloudFront transfer
  is free and CloudFront's free tier covers 1 TB/month. But the CloudFront distribution has a WAF
  rate limit ("Request blocked" 403) that bursts of small requests (e.g. reading many Zarr chunks)
  trip. So: moderate reads (sites, single stores, a few thousand requests) can go through
  CloudFront (Icechunk opens read-only over `https://<cloudfront>/...`); bulk reads of whole stores
  (metrics over every site) read S3 directly and accept the egress. Writes always go to `s3://`.
- **Caching.** CloudFront caches only objects with a `Cache-Control` header (e.g. immutable site
  data, kept for a long time); objects without one (Icechunk's) are fetched from S3 on every
  request, so reads are always current. Never overwrite a cached key a published site reads:
  publish a new version instead (invalidations are not available to us).
- **Few, large objects.** Every PUT costs, and objects under 128 KB never leave Intelligent-Tiering's
  frequent tier. Shard Zarr/Icechunk arrays (e.g. many sites x a long time span per shard), batch
  writes to whole shards, and pack site data into one file per site rather than many small ones.

### Assets repo (last resort)

[`ashiklom/simon-code-research-assets`](https://github.com/ashiklom/simon-code-research-assets)
holds big files when the normal options fail. Example: a session that can't create releases, as
in `climate-product-compare`.
- **Use it only as a last resort.** Prefer committing small outputs, a release, or S3.
- **Layout.** Put each experiment's files under `<folder>/` in that repo, with a short
  `<folder>/README.md` saying what they are and what reads them.
- **Pinning.** Pin the experiment to an assets-repo commit, e.g. a site that fetches from
  `https://raw.githubusercontent.com/ashiklom/simon-code-research-assets/<sha>/<folder>/...`
  (it serves CORS headers and byte ranges). Document the pin in the experiment's README.
  Don't list these files in `publish.toml` `[[assets]]`, because those must come from the release.
- **Push there only at the very end of an experiment**, once the results are final. That keeps
  multiple versions of the same big binary files out of its history.
- **To update existing assets, rewrite and force-push** (`git push --force-with-lease`) instead of
  stacking new commits on top. Only rewrite your own experiment's commits, and update the pinned
  commit in the experiment afterwards.
- **Ask me before pushing to it**, as with releases. List the files and their sizes.

## Git workflow

- Work on a branch named `exp/<folder>` (or a short descriptive name for non-experiment
  changes). Push it to `origin` regularly as you go.
- Make one logical commit per change. Keep `PROMPT.md` and `PLAN.md` updates in their own
  commits, separate from code (e.g. `<folder>: update PLAN.md`). Prefix commit subjects with
  `<folder>: `.
- When done: `git fetch`, rebase the branch onto `origin/main`, fast-forward `main` to it, and
  push `main`. Then delete the branch locally and on `origin`.
