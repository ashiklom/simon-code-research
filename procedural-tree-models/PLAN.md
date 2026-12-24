# Plan: `procedural-tree-models`

## Context

Tree surveys record species, DBH, height, crown diameter and similar fields. The goal is to turn those records into realistic 3D trees and to judge which open-source generator does it best. No tool found so far takes survey measurements directly, so the core work is one **survey record → generator parameters → 3D Tiles** pipeline applied equally to every tool.

Outputs, all in one site at `/procedural-tree-models/`:

1. **Tools page**: about 20 open-source tools, with short descriptions and links.
2. **Catalog + compare pages** (CesiumJS): pre-built 3D Tiles by species, size, tool and parameter variant.
3. **Playground**: live, in-browser generation with the JavaScript tools.

Your choices: broad tool set including scientific tools; native **and** shared leaves/bark; 6 species tuned more deeply; summer and winter.

## Tools to build with (8)

| Tool | Type | License | How it runs here | Main risk |
|---|---|---|---|---|
| ez-tree 1.1.0 | JS | MIT | npm, headless Chromium | Only ash/aspen/oak/pine presets |
| SeedThree (alpha) | JS, WebGPU with WebGL2 fallback | MIT | Pinned commit, vendored | No documented API for tree generation |
| Casmo tree.js 2.0 beta (or 1.1.0) | JS, WebGPU with WebGL2 fallback | MIT | npm, exact version | Beta; needs three r188 |
| Sapling Tree Gen 1.3.4 | Blender | GPL-3 | `bpy` 5.3.1, headless | Low |
| Modular Tree 5.6.0 | Blender, C++ core | GPL-3 (core MIT) | `bpy`, or its core directly | Node-based; headless use undocumented |
| friggog tree-gen | Blender | GPL-3 | Pinned commit in `bpy` | Last pushed 2024; may need a Blender 5 patch |
| L-Py + PlantGL (OpenAlea) | Python L-systems | CeCILL-C | `openalea3` conda channel | No species library: I write the grammars, so results partly reflect my modeling |
| PyHelios 0.1.45 | Python/C++ | MIT and LGPL-2.1+ | PyPI wheel | Library is mostly orchard trees; none of our 6 species, so nearest analogs get re-parameterized |

If a tool fails, I document why and swap in the next candidate (Evergrove, Infinigen, or `openalea.weberpenn`).

The tools page also covers those three plus Arbaro, Grove (Rust), Cosmo Tree Gen (Godot), Flora 3D Studio, proctree, Space Colonization add-on, improved-sapling, and The Grove 3D and Vegetation Studio (listed as *not* open source). Survey/lidar reconstruction tools (Syssifoss, SimpleTree, 3D Forest and similar) get a short "related" section. I check each license and activity date at the source before publishing.

## Simulated survey data

- **Species:** Norway maple, pin oak, honeylocust, red maple, northern red oak, eastern white pine.
- **Sizes:** juvenile, mid-size and mature: **18 specimens**, drawn from a simulated inventory of about 120 trees (fixed seed) saved as CSV and GeoJSON.
- **Fields:** ID, species (common, scientific, code), DBH, height, crown diameter, crown base height, condition, crown transparency, setting (street/park/forest), location near New Haven.
- **Allometry:** USFS Urban Tree Database (RDS-2016-0005), Northeast region where it covers the species, with residual scatter. I confirm coverage first and document any substitute.
- Species mix is informed by New Haven's street-tree inventory. The data is labeled simulated everywhere it appears.

## Fitting trees to the survey

- One small adapter per tool: `generate(spec, params, seed) → wood mesh + leaf mesh`, in metres.
- Per-species habit settings (pin oak's drooping lower limbs, honeylocust's open crown, white pine's whorls) are written once and translated into each tool's parameters.
- A bounded search adjusts each tool's parameters until **measured** height, DBH at 1.37 m, crown diameter and crown base match the record. Any small leftover is removed by scaling.
- Reported per model: error before and after scaling, scale factors, triangles, file size and generation time. Large scale factors are flagged, since they mean the tool could not reach that shape.

## Models and variants

- **Fitted baseline:** 8 tools × 18 specimens = 144.
- **Variants, on the 6 mature trees:** different seed; sparse branching; dense branching; "DBH and species only" (height and crown estimated, showing what the extra survey fields buy you). 8 × 6 × 4 = 192.
- **Total: 336 trees**, each with native and shared materials, and summer/winter views.
- **Shared materials:** one leaf/needle and bark set per species, from CC0 sources (ambientCG, Poly Haven, public-domain leaf photos) or drawn by me where none exist. Sources go in a credits table.

## 3D Tiles

- 3D Tiles 1.1, one tileset per tree and material set, with 3 levels of detail and compressed GLB.
- Textures are shared files rather than embedded, to keep size down.
- Wood and leaves carry separate feature IDs, so winter mode hides deciduous leaves without extra files; pine keeps its needles. If Cesium's styling can't do this cleanly, I split wood and leaves into two tilesets.
- Survey fields and fit results are stored as tile metadata, so clicking a tree shows its record.
- Budget: about 150k triangles at full detail, and **about 600 MB in total**.

## Site (Vite, multi-page)

- **`index`**: question, key findings, links.
- **`tools`**: the research page, filterable by language, license and whether it was built here.
- **`catalog`**: thumbnail grid of all models, filtered by species, size, tool and variant. Pick any for comparison.
- **`compare`**: one CesiumJS scene with up to 8 trees in a labeled line-up. Line up *by tool*, *by variant* or *by size*; toggle materials, season and shadows. Includes a 1.8 m person and a wireframe of the surveyed height, crown and DBH.
- **`play-eztree`, `play-seedthree`, `play-treejs`**: Three.js playgrounds. Enter survey measurements or load a specimen, then change the tool's own parameters; see measured vs. target size, export GLB, copy a shareable link. Separate pages because the tools need different three.js versions.
- **`results`**: fit accuracy, size, speed, and my notes on realism per species, marked as subjective judgment. Reference photos are linked.

CesiumJS suits this: it reads 3D Tiles with metadata natively and `yale-3d-buildings` already uses it. No Cesium ion key is needed.

## Files and reuse

```
procedural-tree-models/
  mise.toml  pixi.toml/lock  publish.toml  README.md  PROMPT.md  PLAN.md  TRANSCRIPT.md
  src/ptm/       survey, allometry, habits, fit, measure, tiles, thumbnails, adapters/
  js/            headless generation for the JS tools (Playwright)
  lpy/           species grammars
  vendor/        SeedThree, tree-gen (pinned commits + licenses)
  results/       survey.csv, fits.json, tools.json
  site/          Vite pages
  tests/
```

- Vendor from `yale-3d-buildings`, noting the source: Cesium static-copy setup in `site/vite.config.js`, the Cesium viewer in `site/src/viewers/cesium.js`, and GLB/tileset writing in `src/y3d/gltf.py`.
- Use `_helpers/build_site.py`, `_helpers/publish_s3.py` and `_helpers/transcript.py` as they are.
- GPL tools are only run offline, and vendored GPL code keeps its license in its own folder. The browser playgrounds ship only MIT code.

## Order of work

1. Scaffold; commit `PROMPT.md` and `PLAN.md`.
2. **One tree through all 8 tools** (mature pin oak) into Cesium. This settles headless running, winter toggling and texture sharing before scaling up.
3. Survey simulation, measurement and fitting.
4. Shared materials, then per-species tuning, checking renders against reference photos.
5. Full build, thumbnails and results.
6. Site pages and playgrounds.
7. Tests, README, homepage line, transcript.

## Verification

- **Unit tests:** measurement on known shapes; same seed gives the same survey; every fitted tree within 2% of target after scaling.
- **3D Tiles:** Khronos glTF validator and 3D Tiles validator pass on every tileset.
- **Visual:** I look at rendered images of all 144 baseline trees and a sample of variants, in summer and winter.
- **Browser:** Playwright opens every page, checks that data loads with no console errors or 404s, toggles season and materials, and generates and exports a tree in each playground. This machine has no GPU, so WebGPU itself may only be tested through the WebGL2 fallback; I will say so if that is the case.
- **Clean clone:** build with `build_site.py --only procedural-tree-models` and re-check, as `CLAUDE.md` requires.

## Publishing

- I work on `claude/beautiful-dijkstra-dztct4`, the branch this session is assigned, rather than `exp/<folder>`.
- Tiles go to S3/CloudFront. **I ask first**, listing files, sizes and monthly cost.
- **I also ask before pushing to `main`**, which publishes the site.

## Not included

Fall color, wind animation, a whole-street or forest scene, and trees reconstructed from lidar. A New Haven street scene built from the simulated inventory would be the natural follow-up.
