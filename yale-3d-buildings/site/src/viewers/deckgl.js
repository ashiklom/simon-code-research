import { maplibregl, basemapStyle } from '../shared/maplibre.js'
import { MapboxOverlay } from '@deck.gl/mapbox'
import { GeoJsonLayer } from '@deck.gl/layers'
import { Tile3DLayer } from '@deck.gl/geo-layers'
import { Tiles3DLoader } from '@loaders.gl/3d-tiles'
import { I3SLoader } from '@loaders.gl/i3s'
import { startApp, DATA, getJSON, hexToRgb } from '../shared/app.js'
import { footprintIndex } from '../shared/geo.js'

let map, overlay, ctx
const active = new Map() // model id -> { m, format }
const lookups = new Map()
let hl = null // { model, fid, feature }

function lookup(id) {
  if (!lookups.has(id)) lookups.set(id, getJSON(`${DATA}/geojson/${id}.geojson`).then((g) => ({ find: footprintIndex(g), byFid: new Map(g.features.map((f) => [f.properties.fid, f])) })))
  return lookups.get(id)
}

function layers() {
  const out = []
  for (const { m, format } of active.values()) {
    const color = hexToRgb(m.color)
    if (format === 'geojson') {
      out.push(new GeoJsonLayer({
        id: `y3d-${m.id}`, data: `${DATA}/geojson/${m.id}.geojson`, extruded: true, filled: true, stroked: false,
        getElevation: (f) => f.properties.height_m, getFillColor: [...color, 255], pickable: true,
        material: { ambient: 0.45, diffuse: 0.6, shininess: 8 },
        onClick: (info) => { ctx.pick(m.id, info.object.properties.fid); return true },
      }))
    } else {
      out.push(new Tile3DLayer({
        id: `y3d-${m.id}-${format}`,
        data: format === 'i3s' ? `${DATA}/i3s/${m.id}/SceneServer/layers/0` : `${DATA}/${format}/${m.id}/tileset.json`,
        loader: format === 'i3s' ? I3SLoader : Tiles3DLoader, pickable: true,
        loadOptions: format === 'i3s' ? { fetch: i3sFetch } : {},
        _subLayerProps: { scenegraph: { getColor: [...color, 255], _lighting: 'pbr' }, mesh: { getColor: [...color, 255] } },
        onTilesetLoad: () => { ctx.hud.lines[`tileset ${m.id}`] = 'loaded'; ctx.drawHud() },
        // Tile3DLayer reports the picked *tile*, not the building inside it: resolve the
        // clicked position against the footprints instead.
        onClick: (info) => { pickByPosition(m.id, info); return true },
      }))
    }
  }
  if (hl?.feature) {
    out.push(new GeoJsonLayer({
      id: 'y3d-highlight', data: [hl.feature], extruded: true, filled: true, stroked: false, pickable: false,
      getElevation: (f) => f.properties.height_m + 0.3, getFillColor: [255, 225, 0, 200],
    }))
  }
  return out
}

async function pickByPosition(id, info) {
  const p3 = overlay.pickObject({ x: info.x, y: info.y, radius: 2, unproject3D: true })
  const c = p3?.coordinate || info.coordinate
  if (!c) return ctx.pick(null)
  const lk = await lookup(id)
  const fid = lk.find(c[0], c[1])
  if (fid == null) return ctx.pick(null)
  ctx.pick(id, fid)
}

// Static hosts answer the extension-less I3S paths (.../layers/0) with a redirect to the folder
// (.../layers/0/). loaders.gl decides what a response is from its final URL, so after a redirect
// it no longer recognises the layer. Fetch the folder's index.html and keep the original URL.
async function i3sFetch(url, options) {
  const u = String(url)
  const r = await fetch(u.replace(/\/?(\?.*)?$/, '/index.html'), options)
  const out = new Response(r.body, { status: r.status, statusText: r.statusText, headers: r.headers })
  Object.defineProperty(out, 'url', { value: u })
  return out
}

startApp({
  name: 'deck.gl + MapLibre',
  formats: ['tiles3d', 'b3dm', 'i3s', 'geojson'],
  about: 'deck.gl layers drawn over a MapLibre basemap: Tile3DLayer (loaders.gl) for 3D Tiles and I3S, or GeoJsonLayer extrusion. Tile3DLayer picks whole tiles, so clicks on tiled formats are resolved to a building by position.',
  supports: (m, f) => (f === 'geojson' ? m.extrudable : f === 'i3s' ? !!m.i3s : f === 'b3dm' ? !!m.b3dm : true),
  async init(c) {
    ctx = c
    const { lon, lat, heading, pitch } = c.START
    map = new maplibregl.Map({
      container: c.container, style: basemapStyle(c),
      center: [lon, lat + 0.0012], zoom: 15.4, pitch: 90 + pitch, bearing: heading, maxPitch: 80,
    })
    map.addControl(new maplibregl.NavigationControl({ visualizePitch: true }), 'bottom-right')
    overlay = new MapboxOverlay({ interleaved: false, layers: [], onClick: (info) => { if (!info.picked) ctx.pick(null) } })
    map.addControl(overlay)
    await new Promise((res) => map.once('load', res))
  },
  async setModel(m, on, format) {
    if (on) active.set(m.id, { m, format }); else active.delete(m.id)
    overlay.setProps({ layers: layers() })
    if (on) await new Promise((r) => setTimeout(r, 300))
  },
  async highlight(model, fid) {
    hl = null
    if (model != null && ctx.models[model].extrudable) {
      const lk = await lookup(model)
      hl = { model, fid, feature: lk.byFid.get(fid) }
    }
    overlay.setProps({ layers: layers() })
  },
})
