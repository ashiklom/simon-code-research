import * as maplibregl from 'maplibre-gl'
import 'maplibre-gl/dist/maplibre-gl.css'
import { Protocol } from 'pmtiles'
import { startApp, DATA } from '../shared/app.js'

let map, ctx
let hl = null

startApp({
  name: 'MapLibre GL JS',
  formats: ['geojson', 'pmtiles'],
  about: 'MapLibre’s built-in fill-extrusion layer: 2.5D only, so each building is its footprint pushed up to one height. Roof shapes (LoD2, lidar mesh) cannot be drawn this way; those models are greyed out.',
  supports: (m) => m.extrudable,
  async init(c) {
    ctx = c
    maplibregl.addProtocol('pmtiles', new Protocol().tile)
    const { lon, lat, heading, pitch } = c.START
    map = new maplibregl.Map({
      container: c.container, style: 'https://tiles.openfreemap.org/styles/positron',
      center: [lon, lat + 0.0035], zoom: 15.4, pitch: 90 + pitch, bearing: heading, maxPitch: 80,
    })
    map.addControl(new maplibregl.NavigationControl({ visualizePitch: true }), 'bottom-right')
    await new Promise((res) => map.once('load', res))
    map.on('click', (e) => {
      const layers = map.getStyle().layers.filter((l) => l.id.startsWith('y3d-')).map((l) => l.id)
      const f = map.queryRenderedFeatures(e.point, { layers })[0]
      if (f) c.pick(f.layer.id.slice(4), f.properties.fid)
      else c.pick(null)
    })
  },
  async setModel(m, on, format) {
    const id = `y3d-${m.id}`
    if (map.getLayer(id)) map.removeLayer(id)
    if (map.getSource(id)) map.removeSource(id)
    if (!on) return
    if (format === 'pmtiles') {
      const url = new URL(`${DATA}/pmtiles/${m.id}.pmtiles`, location.href).href
      map.addSource(id, { type: 'vector', url: `pmtiles://${url}`, promoteId: 'fid' })
    } else {
      map.addSource(id, { type: 'geojson', data: `${DATA}/geojson/${m.id}.geojson`, promoteId: 'fid' })
    }
    map.addLayer({
      id, type: 'fill-extrusion', source: id, ...(format === 'pmtiles' ? { 'source-layer': 'buildings' } : {}),
      paint: {
        'fill-extrusion-color': ['case', ['boolean', ['feature-state', 'hl'], false], '#ffe100', m.color],
        'fill-extrusion-height': ['get', 'height_m'], 'fill-extrusion-base': 0, 'fill-extrusion-opacity': 0.95,
      },
    })
    await new Promise((res) => { const check = () => (map.isSourceLoaded(id) ? res() : map.once('sourcedata', check)); check(); setTimeout(res, 15000) })
  },
  highlight(model, fid) {
    if (hl) map.setFeatureState(hl, { hl: false })
    hl = null
    if (model == null) return
    const fmt = ctx.state.format
    hl = { source: `y3d-${model}`, id: fid, ...(fmt === 'pmtiles' ? { sourceLayer: 'buildings' } : {}) }
    map.setFeatureState(hl, { hl: true })
  },
})
