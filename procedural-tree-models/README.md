# Procedural tree models from survey data

**Site:** https://ashiklom.github.io/simon-code-research/procedural-tree-models/

![One simulated red maple built by eight tools](site/public/figures/lineup.webp)

Can open-source tools turn a tree survey record (species, DBH, height, crown diameter) into a realistic 3D tree?
I researched 22 tree generators and ran eight of them on the same **simulated** New Haven, CT survey: six species,
each as a juvenile, mid-size and mature tree. The result is 336 trees as 3D Tiles, a CesiumJS catalog that compares
them, and three in-browser playgrounds.

| Page | What it has |
|---|---|
| [Tools](https://ashiklom.github.io/simon-code-research/procedural-tree-models/tools.html) | Tree generators with descriptions, licenses and links, plus lidar alternatives |
| [Catalog](https://ashiklom.github.io/simon-code-research/procedural-tree-models/catalog.html) | Pictures, measurements and exact parameters of all 336 trees |
| [Compare in 3D](https://ashiklom.github.io/simon-code-research/procedural-tree-models/compare.html) | Up to eight trees side by side, by tool, setting or size, in summer or winter |
| Play: [ez-tree](https://ashiklom.github.io/simon-code-research/procedural-tree-models/play-eztree.html), [SeedThree](https://ashiklom.github.io/simon-code-research/procedural-tree-models/play-seedthree.html), [tree.js](https://ashiklom.github.io/simon-code-research/procedural-tree-models/play-treejs.html) | Enter measurements, grow a tree in the browser, change its parameters, export a GLB |
| [Results](https://ashiklom.github.io/simon-code-research/procedural-tree-models/results.html) | Fit, speed, size and notes on realism |

## Key results

- **None of the eight tools takes survey measurements directly, but all can be made to match them.** A loop that grows
  a tree, measures the mesh and adjusts the request brought 282 of 336 trees within 2% of the recorded height, DBH and
  crown diameter. Stretching the mesh by at most 13% then made height and crown diameter exact. After that, DBH is
  within 2% for 329 trees and at most 5% off.
- **Crown base is the weakest match:** 305 trees are within 2% of tree height, and the worst is 15% off.
- **For the web, start with SeedThree or ez-tree.** Both are MIT-licensed JavaScript and typically grow a mature tree
  in under 0.1 s. SeedThree has better leaves, bark and maple presets, but is alpha software.
- **For species character, tree-gen (Blender) did best**, with the clearest pin oak and the only white pine with real
  whorls. These realism judgments are mine, from looking at the renders.
- **Leaves and bark matter as much as branching.** With shared materials, the tools look much more alike in summer.

## How it works

1. `ptm.survey` simulates 120 trees from USDA Forest Service growth equations plus random scatter and picks 18.
2. `ptm.fit` translates one habit description per species (`src/ptm/habits.json`) into each tool's parameters, then
   fits height, DBH at 1.37 m, crown diameter and crown base. Mature trees also get four variants: another seed, sparse,
   dense, and one built from DBH and species only.
3. `ptm.pack` writes 3D Tiles 1.1 with three levels of detail, once with the tool's own leaves and bark and once with a
   shared set. Wood and leaves have separate feature IDs, so winter just hides the leaves.
4. The site is built with Vite and reads the tiles from S3/CloudFront. The playgrounds use the same JavaScript
   generator and fitting code as the offline build (`js/generators.mjs`, `js/measure.mjs`).

## Reproduce

```sh
mise install
mise run all       # download the tools, grow and pack every tree, validate, test, build the site
mise run dev       # look at it locally
mise run test-site # use every page in headless Chromium
```

Tiles, textures and thumbnails (about 840 MB) are written to the git-ignored `data/`.

## Requirements and limits

- Linux x86-64. Blender runs as the `bpy` Python package, so no Blender install is needed. `mise run test-site` and the
  thumbnails need Playwright with Chromium, installed globally.
- The survey is invented. The equations describe forest trees, and I shortened and widened street and park trees by
  judgment. The planned source, the USFS Urban Tree Database, could not be reached from the build machine.
- L-Py has no tree library, so its trees reflect the growth rules I wrote. Helios has none of these species, so its
  nearest models were re-parameterized.
- SeedThree and tree.js use WebGPU where they can. The test machine has no GPU, so only their WebGL 2 fallback was tested.
- `vendor/tree-gen` is GPL-3.0 and is only run offline; the browser pages contain MIT code. Texture sources and licenses
  are listed on the site's [overview page](https://ashiklom.github.io/simon-code-research/procedural-tree-models/#credits).

[PROMPT.md](PROMPT.md) · [PLAN.md](PLAN.md) · [TRANSCRIPT.md](TRANSCRIPT.md) · [vendored code](vendor/README.md)
