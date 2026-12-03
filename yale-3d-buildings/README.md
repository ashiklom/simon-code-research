# yale-3d-buildings

**Site: https://ashiklom.github.io/simon-code-research/yale-3d-buildings/**

Several ways of modelling the exteriors of Yale's main-campus buildings in 3D and showing them on the web,
compared along three axes: where the buildings come from (data sources and modelling methods), which web 3D
framework draws them, and which format stores them.

## What was done

- **Sources.** Downloaded every public building dataset found for a 2.3 × 3.1 km box around the New Haven campus
  (central campus, Science Hill, Divinity, medical campus): the Connecticut GIS Office's 2023 footprints,
  Yale's own `Yale_Buildings` layer, the City of New Haven's 3D roof segments, Microsoft's ML footprints,
  Overture, OpenStreetMap and FEMA/ORNL USA Structures, plus the state's 2023 airborne lidar (20 QL1 tiles) and
  DEM, and the state's own 2023 3D buildings (CT ECO block 3 geodatabase). Others were researched but not built (see the site's sources page).
- **Models.** Sixteen building models. On the state footprints and again on Yale's own footprints: extrusion to
  lidar height (LoD1), LoD1.2, 1.3 and 2.2 roofs reconstructed from the lidar with 3DBAG's `roofer`, and a raw
  lidar surface mesh. Plus the state's finished 3D buildings (roof planes and walls); New Haven's roof segments; and Microsoft, Overture, OSM and USA Structures
  footprints extruded by their own heights.
- **Attributes.** Every model keeps its source's original columns and is keyed to the state footprint's permanent
  `GlobalID` (`bldg_id`) and to Yale facility IDs. Extra Yale attributes go in `yale_attributes.csv` and are merged
  without rebuilding any geometry.
- **Frameworks.** One page each for CesiumJS, deck.gl + MapLibre, MapLibre alone, Three.js + 3DTilesRendererJS,
  ArcGIS Maps SDK for JavaScript and Giro3D, all sharing one UI (model toggle, click for attributes) over a
  thin per-framework adapter.
- **Formats.** Each model written as 3D Tiles 1.1, 3D Tiles 1.0, I3S, single GLB (plain, Draco, meshopt),
  GeoJSON, PMTiles, FlatGeobuf and GeoParquet, with CityJSONSeq from roofer and a COPC lidar subset.

## Key results

![Roof-height error of each model against the 2023 lidar](figures/model_error.png)

- **The state's 2023 footprints have no height attribute** (only ID, area, perimeter). The "extruded state
  footprints" model therefore takes its heights from the state's 2023 lidar, which the footprints were traced from.
- **The state footprints merge attached buildings**: 272 state polygons stand for 469 Yale facility polygons, and one
  polygon holds 27 facilities. Yale's layer, OSM and Overture split them into named buildings.
- **Heights in global datasets are poor here.** Microsoft's ML heights average 3.0 m too low (RMSE 4.2 m) and
  13 m too low for buildings over 20 m; Kline Tower (70 m) is 18.9 m. Overture is not independent: 97% of its
  heights here are Microsoft's. USA Structures is better (78% within 2 m) but has heights for under half its
  polygons. New Haven's roof segments agree best (RMSE 2.3 m).
- **The state footprints are wrong for some Yale buildings.** They were traced from lidar points classified as
  building, and a third of Kroon Hall's roof is classified as vegetation, so its outline and every model on it are
  fragments. The Yale-footprint models also use single-return unclassified/vegetation points inside Yale's
  footprints as roof (2.07 M points), which recovers Kroon, two parking garages, bridges and towers.
- **The state's own 3D buildings are as good as roofer LoD2.2 on the state footprints** (median roof error
  0.19 m vs 0.18 m across about 3,500 buildings) but carry no attributes or IDs, and share the state footprints'
  gaps: inside Yale's footprints their median error is 0.56 m (90th percentile 3.2 m) against 0.37 m (0.9 m)
  for roofer LoD2.2 on Yale's footprints.
- **Roof reconstruction pays off.** Median per-facility roof error against the lidar inside Yale's footprints, for
  the Yale-footprint models: LoD1 block 1.0 m, roofer LoD1.3 0.8 m, roofer LoD2.2 0.4 m, raw lidar mesh 0.2 m.
  The state-footprint LoD2.2 has a similar median (0.4 m) but many more bad cases (90th percentile 2.2 m vs
  0.9 m; area-weighted 2.9 m vs 0.6 m). Third-party extrusions are 2.5–5.5 m off while covering only 9–69% of
  Yale's roof area.
- **Formats.** 3D Tiles 1.0 and 1.1 are the same size; I3S from the open converter is 1.5–1.7× larger on disk
  (13% larger gzipped). Draco shrinks the LoD2.2 mesh from 31 MB to 2.2 MB and keeps building IDs; meshopt via
  `gltfpack` drops them. 3D Tiles was written with ~130 lines of Python; I3S needed a pinned third-party converter
  and five workarounds.
- **Frameworks.** Per-framework adapters are 56 (MapLibre) to 114 (Three.js) lines. JavaScript fetched before the
  first model appears ranges from 0.7 MB (Three.js) to 6.6 MB (CesiumJS). Time until the LoD2.2 model was loaded
  and the network quiet, in headless software-rendered Chromium: deck.gl 2.1 s, Three.js 2.6 s, Giro3D 2.9 s,
  CesiumJS 4.4 s, ArcGIS ≈20 s. CesiumJS is
  the only one that reads every 3D format with per-building attributes; deck.gl's `Tile3DLayer` picks tiles, not
  buildings; MapLibre cannot draw roof shapes; ArcGIS reads I3S but not attributed 3D Tiles; Giro3D alone shows
  the lidar point cloud next to the models.

Figures: [`figures/`](figures/). Numbers: [`results/`](results/) (`footprints.json`, `heights.json`,
`models.json`, `examples.json`, `format_sizes.json`, `format_extra.json`, `bench.json`, `bundles.json`).

## How to reproduce

```sh
mise install
mise run all      # download (≈7 GB) → footprints → lidar → roofer → models → export → analysis → test → site
```

Individual steps: `mise run download | footprints | lidar | roofer | models | export | analysis | test | site`.
`mise run bench` re-runs the framework benchmark against the built site, and `mise run dev` serves the site
locally. After editing `yale_attributes.csv`, only `mise run export` needs to be re-run.

Preview the published page: `uv run _helpers/build_site.py --only yale-3d-buildings` from the repository root,
then open `_site/yale-3d-buildings/index.html` through a local web server (the viewers fetch data, so
`file://` will not work).

## Requirements

Things that are not pinned by `mise.toml` / `pixi.lock` / the two `package-lock.json` files:

- **Docker** for `mise run roofer`. The image is pinned by digest in `src/y3d/roofer.py`
  (`3dgi/roofer`, v1.1.0-beta.2).
- **Playwright with Chromium**, installed globally, for `mise run bench` only.
- Network access to the data hosts listed in `results/sources.json`. Overpass was not reachable from the build
  machine, so OSM comes from the main OSM API in 16 small boxes.

## Site data

The viewers load about 600 MB of model data (`site/public/data/` when built locally), which is not in git. It is
published in two places:

- **S3 / CloudFront** for everything except I3S (331 MB, 515 files: 3D Tiles 1.1 and 1.0, GeoJSON, PMTiles,
  feature tables, `attributes.json`, `manifest.json`, the COPC lidar subset), under
  `s3://ycgs-use1-public/simon-code-research/yale-3d-buildings/site-data/<version>/`. The version is a date plus
  a content hash (currently `v20261203-149be9e8`) and is pinned in `site/.env.production` as `VITE_DATA_BASE`,
  which production builds read. GLB, B3DM, GeoJSON and JSON files are stored gzip-compressed with
  `Content-Encoding: gzip` (140 MB stored): CloudFront does not compress those types itself, and without it the
  viewers download about three times as much as they did from GitHub Pages, which gzips them. PMTiles and COPC
  are left as they are because they are read by byte range. Update with `mise run publish-site-data`, which uploads a new version and
  rewrites that file.
- **Assets repo** for the I3S copies (`i3s.tar.gz`, 51 MB; 265 MB and 2,268 files unpacked), under
  [`yale-3d-buildings/`](https://github.com/ashiklom/simon-code-research-assets/tree/99cc75d6fc48f81be29c8437d9ee85ddcb701842/yale-3d-buildings)
  of `ashiklom/simon-code-research-assets`, **pinned to commit `99cc75d6fc48f81be29c8437d9ee85ddcb701842`** in the
  `site-data` task of `mise.toml` together with the tarball's SHA-256. I3S clients ask for folder URLs
  (`.../layers/0`), which only work on a host that answers a folder with its `index.html`; GitHub Pages does,
  S3/CloudFront does not, so `mise run site` unpacks the tarball into `site/public/data/i3s/` and the I3S trees are
  deployed with the Pages site. A release could not be created from the build session. Update with
  `mise run pack`, replace the file in the assets repo, and update `SHA` and `SUM` in `mise.toml`.

Development (`mise run dev`) reads `./data` from `site/public/data/`. To build the site against local pipeline
output instead of the published data, run `VITE_DATA_BASE=./data mise run site`.

The 2023 aerial basemap is not stored anywhere: the viewers load it live from CT ECO's public tile service.

Raw downloads and lidar tiles are never published.

## Deviations from the plan, and limits

- The New Haven 3D service returns only 2D roof-segment outlines through its REST API, so its roofs are rebuilt
  from each segment's `ROOFFORM`, `BLDGHEIGHT` and `EAVEHEIGHT` attributes (flat, gable, hip) and are approximate.
- I3S is written uncompressed (the converter's Draco worker fails under Node 22), and the unpacked scene layer is
  rearranged so every resource is a folder with an `index.html`, which is what lets a static host serve it. The
  lidar surface mesh has no I3S copy. On GitHub Pages those folder URLs are answered with a redirect, which
  deck.gl's loader does not handle, so the deck.gl page fetches the `index.html` files directly.
- The lidar surface meshes cover only Yale buildings (272 state polygons, 1.3 M triangles; 441 Yale polygons,
  1.2 M triangles).
- The lidar processing (cleaning, rasters, per-footprint heights, roofer, surface mesh, roof-point repair,
  validation and limits) is written up on the site's
  [lidar methods page](https://ashiklom.github.io/simon-code-research/yale-3d-buildings/lidar.html).
- Added after review: the state's downloadable 3D buildings (`ct-3d`; first wrongly listed as available only
  as an I3S service) and the state's 2023 aerial imagery as a basemap choice in every viewer (CT ECO tile
  service, loaded live). The 3D buildings have no ID, so each is keyed to the state footprint it overlaps most;
  their wall faces are re-oriented because the delivery's winding is inconsistent.
- Added after review: LoD1.2/1.3/2.2 and lidar-mesh models on Yale's footprints, with the reclassified roof points
  described above. The risk of that reclassification is that a tree overhanging a roof is occasionally taken for roof.
- Only three models have a 3D Tiles 1.0 copy on the site (the bytes are otherwise identical to 1.1); the single GLB,
  FlatGeobuf and GeoParquet files are measured but not published.
- Buildings stand on flat ground at height 0; each building's true ground elevation is kept as an attribute. No
  terrain is drawn.
- CARTO's basemaps now require a key, so the pages use OpenStreetMap raster tiles and OpenFreeMap vector tiles.
- Benchmarks ran in headless Chromium with software rendering, so frame times are relative only.
- A few multipart state polygons are split into parts whose `bldg_id` is the `GlobalID` plus `_1`, `_2`, ….

- `yale-lod1` was added to the plan: Yale's own one-polygon-per-facility footprints with lidar heights.

## Files

- `src/y3d/`: pipeline (`download`, `footprints`, `lidar`, `roofer`, `models`, `mesh`, `gltf`, `export`,
  `formats_extra`, `analysis`, `figures_lidar`).
- `site/`: Vite multi-page site; `site/src/viewers/<framework>.js` are the adapters, `site/src/shared/` the common UI.
- `tools/`: Node tools for format conversion. `tests/`: pytest checks. `site/tests/`: browser benchmark.
- [PROMPT.md](PROMPT.md), [PLAN.md](PLAN.md), [TRANSCRIPT.md](TRANSCRIPT.md).
