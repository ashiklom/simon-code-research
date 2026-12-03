# Plan: `yale-3d-buildings` experiment

## Status after session restart (resume point)

The plan below was approved and is partly implemented; the session's worker restarted mid-run
(a browser smoke test was killed, exit 137) and came back in plan mode. All files, downloads
(6.8 GB in `data/`), the pixi env and `node_modules` survived; only background processes
(Vite dev server, Docker daemon) need restarting. Nothing below changes the approved design.

**Done and pushed** (branch `ccr-f67adbd7-r0f083`, 4 commits):
- Downloads for all sources + 20 lidar/DEM tiles; footprint normalisation; canonical CT building
  table with Yale/OSM/USA joins (3,668 buildings, 272 Yale; CT footprints often merge several
  Yale facilities, so the full facility list is kept per building).
- Lidar rasters + per-footprint height stats; models: `ct-lod1`, roofer `ct-lod12/13/22` (all
  3,668 reconstructed), `ct-dsm` (Yale buildings, 1.3 M triangles), `yale-lod1` (added: Yale's own
  footprints + lidar heights), `nh3d`, `ms`, `overture`, `osm`, `usa`.
- Exports: 3D Tiles 1.1 and 1.0, single GLB, GeoJSON, PMTiles, I3S (loaders.gl tile-converter
  4.5.5, unpacked to a static tree), feature tables, `attributes.json`, `yale_attributes.csv`
  drop-in. Shared viewer UI + working CesiumJS page (3D Tiles, b3dm, I3S, click attributes).

**Written but untested/uncommitted:** MapLibre, deck.gl, Three.js pages (`site/src/viewers/`),
`site/src/shared/geo.js`.

**Remaining:**
1. Restart Vite; test and fix MapLibre, deck.gl, Three.js pages (one browser at a time, to stay
   within memory). Commit.
2. ArcGIS (SceneLayer on our I3S + state's live I3S layer + GeoJSON extrusion) and Giro3D
   (`tileset_utm.json` + COPC lidar subset) pages.
3. Quantitative analysis (`src/y3d/analysis.py` → `results/` tables and figures).
4. Benchmark script (Playwright) + framework/format evaluation tables.
5. Report pages (`index`, `sources`, `frameworks`, `formats`), `mise` tasks, tests, README,
   `publish.toml`, root README line, TRANSCRIPT.md.
6. Publishing: site data is ~600 MB as built; trim to what the pages load (drop single-GLB and
   most b3dm copies from the site, keep their sizes in the results) and then ask about a
   release vs. the assets repo, listing files and sizes. Ask before pushing `main`.

Deviations so far, all to be documented in the README: CARTO basemaps now need a key (using
OSM raster + OpenFreeMap instead); the New Haven service returns only roof-segment outlines, so
its roofs are rebuilt from the ROOFFORM/height attributes; I3S is written uncompressed (the
converter's Draco worker fails under Node 22) and needs a directory-index layout for static
hosting; the lidar surface mesh is limited to Yale buildings and has no I3S copy.

## Context

New experiment comparing ways to model and display Yale campus building exteriors in 3D on the
web. Three comparisons in one experiment:

1. **Building sources / models**: CT GIS 2D footprints, Microsoft, other public sources, and
   models built from the latest CT airborne lidar, with quantitative differences.
2. **Web 3D frameworks**: one explorable page per framework plus an evaluation.
3. **Storage/delivery formats**: 3D Tiles vs I3S vs alternatives.

Attributes of the source 2D footprints must survive into every 3D model, keyed by a stable
building ID so Yale-specific attributes (campus map, CAD) can be joined later. Clicking a
building shows name + attributes; the UI toggles between model sources.

Decisions already made with the user: extent = main New Haven campus (central, Science Hill,
Divinity, medical; bbox ≈ lon −72.942…−72.914, lat 41.298…41.326); lidar models = LoD1 + LoD2
roofs + DSM mesh; frameworks = CesiumJS, deck.gl + MapLibre, Three.js, ArcGIS Maps SDK, plus
Giro3D (see below); API keys = key-free by default with optional bring-your-own-key.

**Giro3D: yes, it makes sense** and gets its own page. It is a Three.js-based geospatial
engine that works natively in a projected CRS (UTM 18N here, so no globe math), loads 3D Tiles
and COPC point clouds, and drapes OpenLayers sources. It is the natural way to show buildings
*together with the lidar points*. Weak spots to evaluate: no I3S, smaller community, picking and
metadata are more manual than in Cesium.

## Findings from data probing (all verified reachable from this session)

| Source | Access | Heights? | Role |
|---|---|---|---|
| **CT GIS Office "2023 Connecticut Buildings"** (lidar-derived, Dewberry, CC0) | ArcGIS FeatureServer `services3.arcgis.com/3FL1kr7L4LvwA2Kb/.../CT_Buildings/FeatureServer/0` (+ `2D_Building_Footprints` with town/county); ~2,690 in bbox | **No height fields** (only ID/area/length) | Canonical footprints. Heights must come from lidar |
| **CT 2023 QL1 lidar** (flown Mar–May 2023, ~30–48 pts/m², class 6 = building) | CT ECO `cteco.uconn.edu/download/LAZ/2023/tiles/<tile>.zip`, 12–16 tiles, ~2.5 GB; EPSG:6434 + NAVD88 ft. NOAA also hosts COPC copies (UTM 18N, metres) | n/a | Heights, roofs, DSM mesh, validation truth |
| CT official 3D buildings | I3S SceneServer `tiles.arcgis.com/.../CT_3D_Buildings/SceneServer` (TerraSolid, statewide) | mesh | Reference source, streamed live in I3S-capable viewers |
| **Microsoft Global ML Building Footprints** | quadkey 030233222 csv.gz (26 MB); 2,726 in bbox | 2,627 have `height` (median 6.5 m, max 31.5 m: model estimates) | Extruded source |
| Overture Maps 2026-11-18.0 | GeoParquet on S3 (bbox read with DuckDB) | height, num_floors, roof_shape, names, parts | Extruded source |
| OpenStreetMap | `api.openstreetmap.org` map calls (Overpass is blocked) | 14 heights, 84 levels, 387 names | Names; extruded where tagged |
| FEMA/ORNL USA Structures | ArcGIS FeatureServer; 2,911 in bbox | 1,245 with HEIGHT (NGA 2012) | Extruded source, occupancy class |
| City of New Haven 3D Buildings | ArcGIS FeatureServer multipatch; roof segments with BLDGHEIGHT, EAVEHEIGHT, ROOFFORM (2021) | yes, LoD2-like | Independent LoD2 baseline |
| **Yale_Buildings** (Yale ArcGIS Online, public) | FeatureServer, 488 polygons: BldgName, Abbrev, FacID, address, type | no | Names/IDs joined to CT footprints; `is_yale` flag |
| Research only (not built) | Global Building Atlas (CC-BY-NC, 1 GB), Open City Model 2019, Google Open Buildings 2.5D (no US coverage), Google Photorealistic 3D Tiles & Cesium OSM Buildings (keys), Esri OSM 3D scene layer | — | Written survey; Google/ion as BYO-key overlays |

Tooling: roof reconstruction with 3DBAG **roofer** (git clone works; Docker image
`3dgi/roofer` exists; Docker and Nix are present). mise/pixi/PDAL/GDAL are not installed and
come via mise + pixi.

## Layout

```
yale-3d-buildings/
  README.md PROMPT.md PLAN.md TRANSCRIPT.md publish.toml
  mise.toml            # pixi, node 22; tasks: download, footprints, lidar, models, tiles, analysis, bench, site, all
  pixi.toml pixi.lock  # python, pdal, gdal, geopandas, shapely, duckdb, pyarrow, rasterio, scipy,
                       # trimesh, pygltflib, mapbox-earcut, tippecanoe, matplotlib, playwright
  src/y3d/             # pipeline package (below)
  data/                # git-ignored downloads + intermediates
  results/             # committed small outputs: per-building tables, metrics JSON, figures
  site/                # Vite multi-page app (package.json + lock)
```

Conventions follow `l2-swath-geolocation` (pixi + numbered pipeline) and
`climate-product-compare` (Vite site, `base: './'`, `outDir: '../_site'`,
`build = "mise install && mise run site"`), with `rollupOptions.input` listing every page.

## Pipeline (`src/y3d/`)

1. **download**: fetch each source for the bbox to `data/raw/<source>/` (ArcGIS paged GeoJSON
   queries, MS csv.gz filter, Overture DuckDB bbox query, OSM tiled API calls, CT ECO LAZ + DEM
   tiles via the tile-index service). Records URL, date and license per source in
   `results/sources.json`.
2. **footprints**: normalise every source to EPSG:6347 (UTM 18N, metres) GeoParquet with
   original attributes kept verbatim under a `src_*` prefix.
   - **Canonical set** = CT 2023 footprints. Stable `bldg_id` derived from the state `GlobalID`.
   - Join Yale_Buildings (name, abbrev, FacID, address, type) by largest-overlap; also attach
     OSM/Overture names and town. `is_yale` flag.
   - **Attribute design for later Yale data**: geometry carries only `bldg_id` + a few core
     fields; everything else lives in `attributes.json` (keyed by `bldg_id`, with a `yale: {}`
     block) which viewers load and merge at click time. A `data/yale_attributes.csv` drop-in
     (FacID- or bldg_id-keyed) is merged by the pipeline when present, so adding attributes never
     requires rebuilding geometry. Core attributes are also embedded in each format's native
     metadata so the formats can be compared on that.
3. **lidar**: PDAL: reproject to UTM/metres, per-footprint stats from class 6 and first returns
   (ground = DEM percentile around footprint; roof p50/p90/max; eave estimate), plus 0.5 m DSM
   and nDSM rasters.
4. **models** (each written as per-building meshes with `bldg_id`, base at local ground):
   - `ct-lod1`: CT footprint extruded to lidar roof height (p70-style, 3DBAG convention) —
     this *is* the "extrude the state footprints" model, since the state layer has no heights.
   - `ct-lod2`: roofer LoD1.2 / 1.3 / 2.2 from CT footprints + lidar (CityJSONSeq → mesh).
     Fallback if roofer can't run: in-house plane-fitting roofs, clearly labelled.
   - `ct-dsm`: lidar surface mesh clipped per footprint, decimated, with walls.
   - `ms`, `overture`, `osm`, `usa-structures`: footprints extruded by their own height
     (levels×3 m fallback, flagged; missing heights shown as flat/grey).
   - `newhaven-3d`: city multipatch roof segments converted as-is.
   - Live/reference: CT official I3S scene layer; BYO-key Google Photorealistic and Cesium OSM.
5. **tiles/formats**: export every model to: 3D Tiles 1.1 (GLB + `EXT_mesh_features` /
   `EXT_structural_metadata`) and 1.0 (b3dm batch table); I3S (loaders.gl `tile-converter`);
   single GLB (plain / Draco / meshopt); GeoJSON with height attrs; PMTiles vector tiles
   (tippecanoe); FlatGeobuf; GeoParquet; CityJSON(Seq). COPC subset of the lidar for the
   Giro3D point-cloud overlay.
6. **analysis** → `results/` tables + figures:
   - Source vs source: building counts, matched/unmatched vs CT (IoU), footprint area and
     centroid offset, split/merge rates, Yale-only vs all.
   - Height: each source vs lidar reference (bias, MAE, RMSE, scatter, by height class), incl.
     named examples (Kline Tower, Harkness, Payne Whitney, Beinecke…).
   - Model fidelity: LoD1 vs LoD2 vs DSM mesh: volume, RMSE of model surface vs lidar points,
     triangle counts; roofer vs New Haven city LoD2 roof forms.
   - Formats: size raw/gzip, file/request count, triangles, build time, attribute fidelity,
     cost of an attribute-only update, client support matrix.

## Site (Vite multi-page, in `site/`)

- `index.html`: overview, key results, links.
- **Viewer pages**, one per framework, all sharing `src/shared/` (source toggle, attribute
  panel, perf HUD, key input stored in localStorage, same camera start) with a thin
  per-framework adapter so adapter LOC is a fair complexity metric:
  `cesium.html`, `deckgl.html` (deck.gl over MapLibre), `maplibre.html` (native fill-extrusion
  baseline, PMTiles/GeoJSON only), `three.html` (3DTilesRendererJS), `arcgis.html` (SceneView,
  I3S), `giro3d.html` (3D Tiles + COPC points). Each loads the format native to it, and where a
  framework reads several formats a format switch is offered.
- `sources.html` (data-source research + quantitative comparison), `frameworks.html`
  (evaluation table), `formats.html` (3D Tiles vs I3S vs others).
- Basemap: key-free OSM raster / OpenFreeMap vector. Buildings sit on flat ground at z = 0 with
  true ground elevation kept as an attribute (terrain is a stretch goal).

**Framework evaluation**: adapter LOC and dependencies, bundle size (raw/gzip), formats
supported, picking/metadata API, styling, terrain/point-cloud support, licence, docs; and a
Playwright benchmark (`mise run bench`): time to first render, bytes and requests, frame time
during a scripted orbit, JS heap, per model source. Headless Chromium here renders in software,
so frame times are reported as relative only, with an in-page HUD so the user can read real
numbers on their own GPU.

## Publishing and git

- Small outputs (results, figures) are committed. Site tile data: commit if each file is under
  ~4 MB and the total is modest; otherwise a release tagged `yale-3d-buildings` listed in
  `publish.toml` `[[assets]]` (a single tarball unpacked by the site task). **I will ask before
  creating/uploading, listing files and sizes**; assets repo only if releases are impossible.
  Raw lidar is never published.
- Record `PROMPT.md` (prompt + the four questions/answers verbatim), `PLAN.md` (this plan),
  `TRANSCRIPT.md` at the end; add the root `README.md` line.
- This session must develop on branch `ccr-f67adbd7-r0f083` (not `exp/yale-3d-buildings`), and
  I will ask before fast-forwarding and pushing `main`.
- README "Requirements": Docker (roofer image pinned by digest) as the one un-lockable piece.

## Order of work

1. Scaffold + download + canonical footprints/attributes.
2. Lidar stats → `ct-lod1` + extruded third-party sources → 3D Tiles → first viewer (Cesium)
   end to end with click + toggle.
3. Remaining models (roofer, DSM mesh, New Haven), remaining formats.
4. Remaining viewer pages; benchmark.
5. Analysis pages, README, publish steps.

## Verification

- `mise run all` reproduces from downloads; pipeline unit tests for ID stability and attribute
  round-trip (every `bldg_id` in every model/format maps back to its source attributes).
- Sanity checks: known building heights (e.g. Kline Tower, Harkness Tower) against lidar values.
- Playwright smoke test per viewer page: loads without console errors, toggles each source,
  clicks a known building and asserts the attribute panel shows its name; screenshots reviewed.
- `uv run _helpers/build_site.py --only yale-3d-buildings` (with `--skip-assets` until a
  release exists) and open `_site/yale-3d-buildings/index.html`.
