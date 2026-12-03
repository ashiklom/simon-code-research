# Prompts

## Prompt

New experiment Yale 3D buildings. The goal is to compare several different ways of modeling and displaying the exteriors of the Yale campus buildings in 3D on the web. Use 2D building footprints from the Connecticut state GIS office. If those footprints have building heights, build simple 3D models that just extrude those 2D buildings into three dimensions. Also get the 3D buildings associated with Yale's campus from the Microsoft buildings data set. Research other 2D and 3D building footprint sources that are publicly available as well. Also download the latest airborne lidar data from the ctgis office that can be used to build 3D models of the buildings. The 3D models should preserve the attributes of the original 2D buildings data set (I will fill in more attributes later from Yale; assume that at some point I will fill them in from Yale's own campus map, CAD drawings, and other sources). The interface should display building names and attributes when the buildings are clicked on. The main UI should give the option of toggling between different building model sources so I can see their differences. Also do some quantitative analysis on differences between the different sources and models.

Compare several different 3D web frameworks for displaying and interacting with the building models. Create a page for each so I can explore them myself. Also evaluate them in terms of complexity of implementation, performance, and other relevant metrics. 

Also, compare 3D tiles versus i3s versus any other relevance technologies you can think of for the underlying storage and management of the building models.

## Claude: questions (AskUserQuestion, asked in plan mode)

**1. Extent — Which parts of Yale should the experiment cover? (Affects lidar download size and building count.)**

- **Main New Haven campus (Recommended)**: Central campus, Science Hill, Divinity, and the medical campus: roughly one contiguous ~3 x 3 km box, a few hundred Yale buildings plus neighbors inside the box.
- **Central campus only**: Old Campus, Cross Campus, residential colleges, Hillhouse: ~1 x 1 km. Smallest and fastest; best for iterating.
- **Everything incl. athletics + West Campus**: Adds Yale Bowl/athletic fields and West Campus in Orange/West Haven. Disjoint areas, several times more lidar.

**2. Lidar detail — How far should the lidar-derived building models go beyond simple extrusion?**

- **LoD1 + LoD2 roofs + DSM mesh (Recommended)**: Three lidar models: flat-top blocks at lidar roof height, automatic roof-shape reconstruction (3DBAG's open-source 'roofer', LoD1.2/1.3/2.2), and a raw lidar surface mesh clipped per building. If roofer can't be made to work here, I'd fall back to a simpler in-house roof-plane method and say so.
- **LoD1 + DSM mesh only**: Flat-top blocks with lidar heights plus the raw surface mesh. No roof-shape reconstruction. Less risk, less insight on pitched/Gothic roofs.
- **LoD1 only**: Just footprints extruded to lidar-derived heights.

**3. Frameworks (multi-select) — Which web 3D frameworks should get their own explorable page? All would load the same building models with click-for-attributes and source toggling.**

- **CesiumJS**: Reference 3D Tiles globe engine; also reads I3S.
- **deck.gl + MapLibre**: deck.gl layers (GeoJSON extrusion, Tile3DLayer for 3D Tiles/I3S via loaders.gl) over a MapLibre basemap; plus MapLibre's native fill-extrusion as the lightest baseline.
- **Three.js**: Low-level engine with NASA's 3DTilesRendererJS and plain glTF; most control, most code.
- **ArcGIS Maps SDK for JS**: Esri's SceneView; the native I3S client. Proprietary but free to use without a key when no Esri basemap services are used.

**4. API keys — Some sources and viewers need API keys (Google Photorealistic 3D Tiles, Cesium ion OSM Buildings/terrain, Esri basemaps). How should I handle those?**

- **Key-free only (Recommended)**: Everything on the published site works with no accounts: open basemaps (OSM/OpenFreeMap raster or vector), our own tiles. Keyed sources are covered in the written research only.
- **Optional bring-your-own-key**: Key-free by default, but pages have a field where you paste a Google / Cesium ion key (stored only in your browser) to overlay Google Photorealistic 3D Tiles etc. as an extra reference source.

## Answer

1. Extent: Main New Haven campus (Recommended)
2. Lidar detail: LoD1 + LoD2 roofs + DSM mesh (Recommended)
3. Frameworks: CesiumJS, deck.gl + MapLibre, Three.js, ArcGIS Maps SDK for JS, and (typed) "Does giro 3D make sense for this use case?"
4. API keys: Optional bring-your-own-key

## Claude: plan

Claude answered the Giro3D question in the plan (yes; it gets its own page) and presented the
plan recorded in [PLAN.md](PLAN.md), which was approved.

## Claude: questions (AskUserQuestion, at the end of the work)

**1. Site data — The yale-3d-buildings experiment is finished on branch ccr-f67adbd7-r0f083, but the viewers need one data file that is too big for git: site-data.tar.gz, 136 MB (3D Tiles, I3S, GeoJSON, PMTiles, feature tables and a 22 MB lidar subset; 413 MB unpacked). How should I publish it?**

- **Release asset (Recommended)**: Create the release tagged yale-3d-buildings and upload site-data.tar.gz (136 MB). publish.toml already lists it. If this session turns out to be unable to create releases, I will stop and tell you rather than fall back.
- **Assets repo**: Push the unpacked files to ashiklom/simon-code-research-assets and pin the site to that commit. I3S would not work from there (it needs folder index pages), so the I3S format option would be dropped from the Cesium, deck.gl and ArcGIS pages.
- **Don't publish yet**: Leave the data unpublished. The Pages build for this experiment would fail until the asset exists, so I would also not merge to main.

**2. Merge — Once the site data is in place, may I rebase the yale-3d-buildings work onto origin/main, fast-forward main and push it (which triggers the Pages deploy)?**

- **Yes, push main**: Rebase onto origin/main, fast-forward main, push. The Pages build will download the release asset and publish the site.
- **No, leave on branch**: Keep everything on ccr-f67adbd7-r0f083 for you to review and merge yourself.

## Answer

1. Site data: Release asset (Recommended)
2. Merge: Yes, push main

## Claude: question (AskUserQuestion, after the release was refused)

**Site data — GitHub refused the release for yale-3d-buildings: "Creating, editing, or deleting releases is not permitted for this session type." Nothing was uploaded and main is untouched. How should the 136 MB site-data.tar.gz be published instead?**

- **Assets repo, as tarball (Recommended)**: Push site-data.tar.gz to ashiklom/simon-code-research-assets under yale-3d-buildings/, split into two parts of 68 MB (GitHub's limit is 100 MB per file). The site build downloads them from a pinned commit and unpacks them, so everything, including I3S, works exactly as tested. Then merge to main.
- **I'll create the release**: I leave everything on the branch with publish.toml expecting the release asset. You run `mise run all` (or get the tarball another way), create the release yourself and merge. I do not push main.
- **Leave unpublished**: Keep the work on branch ccr-f67adbd7-r0f083 only; decide later.

## Answer

Site data: Assets repo, as tarball (Recommended)

## Follow-up 1

State footprint for Kroon Hall looks wrong and therefore the 3D model is completely wrong. The Yale footprints looks correct for Kroon. I haven't checked other buildings. Add all the LoD models based on the Yale footprints as well.

## Claude: question (AskUserQuestion, after building the Yale-footprint models)

**Publish — The Yale-footprint LoD1.2/1.3/2.2 and lidar-mesh models are built and committed on the branch. To publish them, the site data in ashiklom/simon-code-research-assets must be replaced: site-data.tar.gz is now 162 MB in three parts (68 MB, 68 MB, 19 MB) instead of 136 MB in two. Per your rules I would rewrite my own earlier yale-3d-buildings commit there and force-push (with lease), then update the pin and push main. OK?**

- **Yes, replace and deploy (Recommended)**: Rewrite the yale-3d-buildings commit in the assets repo with the three new parts, force-push with lease, update the pinned commit and checksum, fast-forward and push main.
- **Add a new commit instead**: Same, but stack a new commit on the assets repo instead of rewriting (keeps the old 136 MB in its history).
- **Don't publish yet**: Leave everything on branch ccr-f67adbd7-r0f083; the live site keeps the old models.

## Answer

Publish: Yes, replace and deploy (Recommended)

## Follow-up 2

Add a page that describes the LiDAR data processing methods.

## Claude: question

The lidar methods page is built and pushed to the session branch. Publish it by pushing main (rebased onto origin/main, as the last two times)? No site-data or assets-repo change is needed.

- Yes, push main (Recommended): Rebase onto origin/main and push to main; Pages redeploys with the new lidar.html page.
- Not yet: Leave it on branch ccr-f67adbd7-r0f083 so you can review first.

## Answer

Yes, push main (Recommended)

## Follow-up 3

Did you consider the existing CT 3D buildings dataset? If you excluded them, explain why. If you haven't considered them, add them.

New Haven should be in block 3, here (but if there's a better / more cloud-friendly source somewhere, use that instead): https://cteco.uconn.edu/download/buildings/2023/CT_3D_Buildings_Block3_2023.zip

## Follow-up 4

While you're at it, consider if there are other relevant sources from here that might be worth including: https://maps.cteco.uconn.edu/data/flight2023/

## Claude: question

The new state 3D buildings model grows the yale-3d-buildings site data from 487 MB to 595 MB (2,783 files; the ct-3d model adds 108 MB: 37 MB 3D Tiles, 63 MB I3S, 8 MB GeoJSON/PMTiles/attributes). How should I publish it? CLAUDE.md now prefers S3 over the assets repo, but the I3S copies (265 MB, 2,268 files) rely on folder-index URLs that S3/CloudFront does not serve.

- S3 + I3S in assets repo (Recommended): Upload everything except I3S to s3://ycgs-use1-public/simon-code-research/yale-3d-buildings/site-data/<version>/ (331 MB, 515 files, INTELLIGENT_TIERING; about $0.01/month, under $0.01 in PUTs) and point the viewers at CloudFront. Replace the assets-repo tarball with an I3S-only one (about 265 MB before compression, force-pushed over my earlier commit). Then push main.
- Assets repo only, as now: Replace the 487 MB tarball in ashiklom/simon-code-research-assets with the full 595 MB data set (rewrite my earlier commit and force-push with lease, 4 parts of up to 68 MB), update the pin, then push main. No S3, no viewer code change.
- Don't publish yet: Leave everything on branch ccr-f67adbd7-r0f083. The live site stays as it is, without the new model, aerial basemap or updated pages.

## Answer

S3 + I3S in assets repo (Recommended)

## Follow-up 5

The layers are no longer loading (or at least, are loading _very_ slowly) on the deployed GH pages site. Investigate why and resolve

## Claude: question

The slow loading is fixed on branch ccr-f67adbd7-r0f083 but not yet live: my push to main was blocked by the permission system. Cause: CloudFront does not compress GLB/B3DM tiles or GeoJSON, which GitHub Pages used to gzip, so downloads roughly tripled. I uploaded a gzip-encoded copy of the site data to S3 (new version v20261203-149be9e8, 140 MB stored instead of 345 MB) and added a --gzip option to _helpers/publish_s3.py. May I push these 4 commits to main to deploy the fix?

- Yes, push main (Recommended): Push the 4 commits (PROMPT.md, the _helpers/publish_s3.py --gzip option, the new data pin and README, TRANSCRIPT.md) to main so Pages redeploys reading the compressed data.
- No, leave on the branch: Nothing is deployed; the live site keeps loading the uncompressed data until you merge the branch yourself.

## Answer

Yes, push main (Recommended)
