# Prompts

## Prompt

New experiment: 3D tree models. Given some data on tree species, DBH, height, crown diameter, and similar data commonly collected by forest or urban tree surveys, I want to be able to procedurally generate realistic looking tree 3D models. Research open source tools for this and provide brief descriptions and links for each -- that's one page. Simulate some tree data for common tree species one might encounter in and around New Haven, CT, including mature and juvenile trees. Build 3D models for the different trees as 3D tiles. Build a web page (CesiumJS, or another open source 3D visualization tool if you have a good reason) that is a catalog of the different tree models that lets me compare how they look as rendered by different tools, and with different parameters passed to the models (pre-build several versions offline). If any of the modeling tools are JS with client-side generation, build another website that lets me play with them.

## Claude: questions (AskUserQuestion, asked in plan mode)

**1. Generators — Which generators should I pre-build the catalog models with? The research page will cover about 20 tools either way. The three JavaScript ones also get the live playground.**

- **3 JS + 3 Blender (Recommended)**: JavaScript: ez-tree (most established), SeedThree (alpha, but has named species such as white oak, red maple, London plane), Casmo tree.js (29 tree species, beta). Blender, run headless: Sapling Tree Gen, Modular Tree, friggog's tree-gen. If one can't be made to run, I'll document why and swap in another.
- **JS only**: ez-tree, SeedThree and Casmo tree.js. Fastest and everything in the catalog can also be generated live, but misses the more botanical Weber-Penn style tools.
- **Broad: add scientific tools**: The six above plus research plant models such as L-Py/OpenAlea and Helios. More complete, but these have few New England species, need more custom work, and will probably look plainer.

**2. Leaves/bark — How should leaves and bark be handled when comparing tools? Most tools ship only a few generic leaf and bark textures (ez-tree has ash, aspen, oak and pine leaves), so a honeylocust or a ginkgo would otherwise get the wrong leaf.**

- **Both: native + shared (Recommended)**: Each model has a toggle: the tool's own materials, or one shared set of species-specific leaf and bark textures applied to every tool. Shows what you get out of the box and also isolates differences in branching shape. More site data.
- **Shared species textures**: Every tool uses the same species-specific leaves and bark. Best species realism; hides what each tool looks like by default.
- **Native only**: Only what each tool ships with. Simplest, but many species will have the wrong leaves.

**3. Species — Which tree survey mix should I simulate? Each species gets a juvenile, a mid-size and a mature tree, with DBH, height, crown diameter, crown base height and condition drawn from published allometry.**

- **~12, street + forest (Recommended)**: Street: Norway maple, pin oak, honeylocust, London plane, zelkova, ginkgo, American elm. Forest: red maple, northern red oak, American beech, eastern white pine, eastern hemlock. Covers vase, spreading, pyramidal and conifer shapes.
- **~20, wider coverage**: Adds sugar maple, white oak, black birch, tulip poplar, sweetgum, littleleaf linden, Callery pear and flowering cherry. Roughly 65% more models to build, tune and host.
- **~6, deeper tuning**: Norway maple, pin oak, honeylocust, red maple, northern red oak, white pine. More time per species matching real form.

**4. Seasons — Which seasons should the models show?**

- **Summer + winter (Recommended)**: Leaf-on and leaf-off for deciduous trees. Leaf-off is nearly free (hide the leaves) and is the best way to compare branching structure between tools.
- **Summer only**: Leaf-on models only.
- **Summer, fall, winter**: Also adds species-specific fall color (red maple red, ginkgo yellow). Can be done by recoloring leaves in the viewer, so it adds little data.

## Answer

1. Generators: Broad: add scientific tools
2. Leaves/bark: Both: native + shared (Recommended)
3. Species: ~6, deeper tuning
4. Seasons: Summer + winter (Recommended)

## Claude: plan

Claude presented the plan recorded in [PLAN.md](PLAN.md). Plan mode was then switched off and work started on it.

## Claude: question

Claude reported that the experiment was built and tested on its branch, and asked:

1. **Can I upload the site data to S3?** It would go in `ycgs-use1-public` under `simon-code-research/procedural-tree-models/`, 2,822 files and 0.87 GB in total, for about $0.02 a month (3D tiles about 840 MB, textures about 20 MB, thumbnails about 10 MB). Some textures come from the tools themselves, including GPL ones from Sapling Tree Gen. They are credited on the overview page.
2. **Can I then push to `main`?** That publishes the site. I'd upload first and re-test against the uploaded data.

## Answer

yes, upload to S3, re-test, then push to main
