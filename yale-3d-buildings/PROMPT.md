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
