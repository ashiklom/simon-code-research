import '@arcgis/core/assets/esri/themes/light/main.css'
import ArcMap from '@arcgis/core/Map.js'
import Basemap from '@arcgis/core/Basemap.js'
import SceneView from '@arcgis/core/views/SceneView.js'
import SceneLayer from '@arcgis/core/layers/SceneLayer.js'
import GeoJSONLayer from '@arcgis/core/layers/GeoJSONLayer.js'
import WebTileLayer from '@arcgis/core/layers/WebTileLayer.js'
import * as reactiveUtils from '@arcgis/core/core/reactiveUtils.js'
import { startApp, DATA } from '../shared/app.js'

const CT_3D = 'https://tiles.arcgis.com/tiles/3FL1kr7L4LvwA2Kb/arcgis/rest/services/CT_3D_Buildings/SceneServer'
let view, map, ctx
const layers = new Map()
let hl = null

const abs = (p) => new URL(p, location.href).href

startApp({
  name: 'ArcGIS Maps SDK for JavaScript',
  formats: ['i3s', 'geojson'],
  about: 'Esri SceneView, the reference I3S client. Scene layers are read from the static I3S copies on this site; no Esri account, key or basemap service is used (OpenStreetMap raster tiles, no terrain). It does not read 3D Tiles building tilesets with attributes.',
  supports: (m, f) => (f === 'i3s' ? !!m.i3s : m.extrudable),
  async init(c) {
    ctx = c
    const osm = new WebTileLayer({ urlTemplate: c.basemap.template.replace('{z}', '{level}').replace('{x}', '{col}').replace('{y}', '{row}'), copyright: c.basemap.credit })
    map = new ArcMap({ basemap: new Basemap({ baseLayers: [osm] }), ground: { layers: [] } })
    const { lon, lat, range, heading, pitch } = c.START
    const p = (-pitch * Math.PI) / 180
    view = new SceneView({
      container: c.container, map, viewingMode: 'global', qualityProfile: 'medium',
      camera: { position: { longitude: lon, latitude: lat - (range * Math.cos(p)) / 111000, z: range * Math.sin(p) }, heading, tilt: 90 + pitch },
      environment: { atmosphereEnabled: false, starsEnabled: false, lighting: { type: 'virtual' } },
      popupEnabled: false, highlightOptions: { color: '#ffe100', fillOpacity: 0.9, haloOpacity: 1 },
    })
    view.ui.remove('attribution')
    await view.when()
    view.on('click', async (e) => {
      const hit = await view.hitTest(e, { include: [...layers.values()] })
      const r = hit.results.find((x) => x.graphic?.layer?._y3d)
      if (hl) { hl.remove(); hl = null }
      if (!r) return c.pick(null)
      const g = r.graphic
      let fid = g.attributes?.fid
      if (fid == null && g.layer.type === 'scene') {
        // scene layer attributes are loaded lazily per node: ask the layer view for this object
        const lv = await view.whenLayerView(g.layer)
        const q = lv.createQuery()
        q.objectIds = [g.attributes[g.layer.objectIdField]]
        q.outFields = ['fid']
        fid = (await lv.queryFeatures(q)).features[0]?.attributes.fid
      }
      const lv = await view.whenLayerView(g.layer)
      hl = lv.highlight(g)
      c.pick(g.layer._y3d, Number(fid))
    })
    // Reference: the State of Connecticut's own statewide 3D buildings scene layer, streamed live
    c.extra.insertAdjacentHTML('beforeend', `<h2>Reference layer</h2><label class="row"><input type="checkbox" id="ct3d"> CT GIS Office 3D buildings (live I3S)</label><div class="note">Statewide TerraSolid model served by the state. It is stored at true elevation, while the models here stand on a flat ground at height 0, so it is lowered by a fixed 11 m (roughly the ground elevation of central campus) and will not line up on hills.</div>`)
    let ct
    document.getElementById('ct3d').addEventListener('change', (e) => {
      if (e.target.checked) {
        ct = new SceneLayer({ url: CT_3D, popupEnabled: false, opacity: 0.85, elevationInfo: { mode: 'absolute-height', offset: -11 } })
        map.add(ct)
      } else if (ct) { map.remove(ct); ct = null }
    })
  },
  async setModel(m, on, format) {
    const key = `${m.id}|${format}`
    if (!on) {
      const l = layers.get(key)
      if (l) { map.remove(l); layers.delete(key) }
      return
    }
    let layer
    if (format === 'i3s') {
      layer = new SceneLayer({
        url: abs(`${DATA}/i3s/${m.id}/SceneServer/layers/0`), popupEnabled: false, outFields: ['fid'],
        renderer: { type: 'simple', symbol: { type: 'mesh-3d', symbolLayers: [{ type: 'fill', material: { color: m.color, colorMixMode: 'replace' } }] } },
      })
    } else {
      layer = new GeoJSONLayer({
        url: abs(`${DATA}/geojson/${m.id}.geojson`), popupEnabled: false, outFields: ['fid', 'height_m'],
        elevationInfo: { mode: 'on-the-ground' },
        renderer: {
          type: 'simple',
          symbol: { type: 'polygon-3d', symbolLayers: [{ type: 'extrude', size: 1, material: { color: m.color } }] },
          visualVariables: [{ type: 'size', field: 'height_m', valueUnit: 'meters' }],
        },
      })
    }
    layer._y3d = m.id
    layers.set(key, layer)
    map.add(layer)
    const lv = await view.whenLayerView(layer)
    await Promise.race([reactiveUtils.whenOnce(() => !lv.updating), new Promise((res) => setTimeout(res, 15000))])
  },
  highlight(model) { if (model == null && hl) { hl.remove(); hl = null } },
})
