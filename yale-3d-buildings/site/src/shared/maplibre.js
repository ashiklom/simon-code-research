// MapLibre GL JS v6 ships as ES modules with a separate worker file; tell it where the
// bundler put that worker.
import * as maplibregl from 'maplibre-gl'
import 'maplibre-gl/dist/maplibre-gl.css'
import workerUrl from 'maplibre-gl/dist/maplibre-gl-worker.mjs?worker&url'

maplibregl.setWorkerUrl(workerUrl)
export { maplibregl }
export const BASEMAP_STYLE = 'https://tiles.openfreemap.org/styles/positron'
// Vector streets by default; a raster-only style for the aerial photo
export const basemapStyle = (c) => (c.aerial ? {
  version: 8,
  sources: { aerial: { type: 'raster', tiles: [c.basemap.template], tileSize: 256, maxzoom: c.basemap.maxZoom, attribution: c.basemap.credit } },
  layers: [{ id: 'aerial', type: 'raster', source: 'aerial' }],
} : BASEMAP_STYLE)
