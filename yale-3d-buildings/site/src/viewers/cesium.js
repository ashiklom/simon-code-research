import * as Cesium from 'cesium'
import 'cesium/Build/Cesium/Widgets/widgets.css'
import { startApp, DATA, keyField } from '../shared/app.js'

let viewer
const tilesets = new Map()
let hl = null

startApp({
  name: 'CesiumJS',
  formats: ['tiles3d', 'b3dm', 'i3s'],
  about: 'CesiumJS globe with the native 3D Tiles runtime (and its I3S data provider). No Cesium ion token: flat WGS84 ellipsoid and an open raster basemap.',
  async init(ctx) {
    Cesium.Ion.defaultAccessToken = undefined
    viewer = new Cesium.Viewer(ctx.container, {
      baseLayer: new Cesium.ImageryLayer(new Cesium.UrlTemplateImageryProvider({
        url: 'https://tile.openstreetmap.org/{z}/{x}/{y}.png', maximumLevel: 19,
        credit: '© OpenStreetMap contributors',
      })),
      baseLayerPicker: false, geocoder: false, homeButton: false, sceneModePicker: false, timeline: false,
      animation: false, navigationHelpButton: false, fullscreenButton: false, infoBox: false, selectionIndicator: false,
    })
    window.__viewer = viewer; window.__Cesium = Cesium
    viewer.scene.globe.depthTestAgainstTerrain = false
    viewer.clock.currentTime = Cesium.JulianDate.fromIso8601('2026-06-21T15:00:00Z') // late morning sun
    viewer.clock.shouldAnimate = false
    const { lon, lat, range, heading, pitch } = ctx.START
    viewer.camera.lookAt(Cesium.Cartesian3.fromDegrees(lon, lat, 0),
      new Cesium.HeadingPitchRange(Cesium.Math.toRadians(heading), Cesium.Math.toRadians(pitch), range))
    viewer.camera.lookAtTransform(Cesium.Matrix4.IDENTITY)
    const handler = new Cesium.ScreenSpaceEventHandler(viewer.scene.canvas)
    handler.setInputAction(async (e) => {
      const p = viewer.scene.pick(e.position)
      const model = p && (p.primitive?._y3d || p.tileset?._y3d || p.content?.tileset?._y3d)
      if (!p || !model) { setHighlight(null); return ctx.pick(null) }
      let fid
      const node = p.content?.tile?.i3sNode
      if (node) {
        // I3S: attributes live in separate per-node buffers, fetched on demand
        await node.loadFields()
        const pos = viewer.scene.pickPosition(e.position)
        fid = pos && node.getFieldsForPickedPosition(pos)?.fid
      } else if (typeof p.getProperty === 'function') fid = p.getProperty('fid')
      if (fid == null) { setHighlight(null); return ctx.pick(null) }
      setHighlight(p)
      ctx.pick(model, Number(fid))
    }, Cesium.ScreenSpaceEventType.LEFT_CLICK)
    // Optional keyed overlays
    let google
    keyField(ctx, 'google', 'Google Photorealistic 3D Tiles key (optional)', async (key, note) => {
      if (google) { viewer.scene.primitives.remove(google); google = null }
      if (!key) return note('')
      google = await Cesium.Cesium3DTileset.fromUrl(`https://tile.googleapis.com/v1/3dtiles/root.json?key=${encodeURIComponent(key)}`, { showCreditsOnScreen: true })
      viewer.scene.primitives.add(google)
      note('Google tiles loaded. They sit at true elevation; the building models here are on a flat ground at height 0, so expect a vertical offset.')
    })
    let osmb
    keyField(ctx, 'ion', 'Cesium ion token (optional: OSM Buildings)', async (key, note) => {
      if (osmb) { viewer.scene.primitives.remove(osmb); osmb = null }
      if (!key) return note('')
      Cesium.Ion.defaultAccessToken = key
      osmb = await Cesium.createOsmBuildingsAsync()
      viewer.scene.primitives.add(osmb)
      note('Cesium OSM Buildings loaded.')
    })
    viewer.scene.postRender.addEventListener(() => {
      let n = 0
      for (const t of tilesets.values()) n += t.statistics?.numberOfTrianglesSelected || 0
      if (n) ctx.hud.lines['drawn tris'] = n.toLocaleString()
    })
  },
  supports: (m, f) => f !== 'i3s' || !!m.i3s,
  async setModel(m, on, format) {
    const key = `${m.id}|${format}`
    if (!on) {
      const t = tilesets.get(key)
      if (t) { (t._y3dProvider ? viewer.scene.primitives.remove(t._y3dProvider) : viewer.scene.primitives.remove(t)); tilesets.delete(key) }
      return
    }
    const color = Cesium.Color.fromCssColorString(m.color)
    if (format === 'i3s') {
      const provider = await Cesium.I3SDataProvider.fromUrl(`${DATA}/i3s/${m.id}/SceneServer/layers/0`, { adjustMaterialAlphaMode: true })
      provider._y3d = m.id
      viewer.scene.primitives.add(provider)
      for (const layer of provider.layers) if (layer.tileset) { layer.tileset._y3d = m.id; layer.tileset.style = new Cesium.Cesium3DTileStyle({ color: `color('${m.color}')` }) }
      tilesets.set(key, Object.assign(provider.layers[0]?.tileset || {}, { _y3dProvider: provider }))
      return
    }
    const t = await Cesium.Cesium3DTileset.fromUrl(`${DATA}/${format}/${m.id}/tileset.json`)
    t._y3d = m.id
    t.style = new Cesium.Cesium3DTileStyle({ color: `color('${m.color}')` })
    viewer.scene.primitives.add(t)
    tilesets.set(key, t)
    await new Promise((res) => { const off = t.initialTilesLoaded.addEventListener(() => { off(); res() }); setTimeout(res, 15000) })
    void color
  },
  highlight(model) { if (model == null) setHighlight(null) },
})

function setHighlight(f) {
  if (hl && hl.f) { try { hl.f.color = hl.c } catch { /* tile unloaded */ } }
  hl = null
  if (f && 'color' in f) { hl = { f, c: Cesium.Color.clone(f.color) }; f.color = Cesium.Color.YELLOW }
}
