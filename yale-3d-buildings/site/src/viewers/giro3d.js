import * as THREE from 'three'
import { MapControls } from 'three/addons/controls/MapControls.js'
import Instance from '@giro3d/giro3d/core/Instance.js'
import CoordinateSystem from '@giro3d/giro3d/core/geographic/CoordinateSystem.js'
import Extent from '@giro3d/giro3d/core/geographic/Extent.js'
import ColorLayer from '@giro3d/giro3d/core/layer/ColorLayer.js'
import G3Map from '@giro3d/giro3d/entities/Map.js'
import Tiles3D from '@giro3d/giro3d/entities/Tiles3D.js'
import PointCloud from '@giro3d/giro3d/entities/PointCloud.js'
import COPCSource from '@giro3d/giro3d/sources/COPCSource.js'
import TiledImageSource from '@giro3d/giro3d/sources/TiledImageSource.js'
import OSM from 'ol/source/OSM.js'
import XYZ from 'ol/source/XYZ.js'
import proj4 from 'proj4'
import { startApp, DATA } from '../shared/app.js'
import { featureOf, setHighlight, isHighlight } from '../shared/threepick.js'

let instance, ctx
const entities = new Map()
const UTM = '+proj=utm +zone=18 +ellps=GRS80 +towgs84=0,0,0,0,0,0,0 +units=m +no_defs +type=crs'

startApp({
  name: 'Giro3D',
  formats: ['tiles3d', 'b3dm'],
  about: 'Giro3D (Three.js-based) working directly in the projected CRS of the data, NAD83(2011) / UTM 18N: the same tiles as the other pages with a UTM root transform, an OpenStreetMap layer reprojected onto a flat map, and optionally the 2023 lidar points (COPC) the models were built from.',
  supports: (m, f) => f === 'tiles3d' || !!m.b3dm,
  async init(c) {
    ctx = c
    const crs = CoordinateSystem.register('EPSG:6347', UTM)
    instance = new Instance({ target: c.container, crs, backgroundColor: 0xe8eef3 })
    const [e0, n0] = c.manifest.utm_origin
    const extent = new Extent(crs, e0 - 2600, e0 + 2600, n0 - 3000, n0 + 3000)
    const map = new G3Map({ extent, backgroundColor: '#e8eef3' })
    await instance.add(map)
    map.addLayer(new ColorLayer({ name: 'osm', extent, source: new TiledImageSource({ source: c.aerial ? new XYZ({ url: c.basemap.template, maxZoom: c.basemap.maxZoom, crossOrigin: 'anonymous', attributions: c.basemap.credit }) : new OSM() }) }))
    const [e0c, n0c] = c.manifest.utm_origin
    const hemi = new THREE.HemisphereLight(0xffffff, 0x8a8f96, 1.6)
    hemi.position.set(0, 0, 1) // sky is +z here
    const sun = new THREE.DirectionalLight(0xffffff, 1.6)
    sun.position.set(e0c - 5000, n0c - 7000, 10000)
    sun.target.position.set(e0c, n0c, 0)
    for (const o of [hemi, sun, sun.target]) { instance.add(o); o.updateMatrixWorld(true) }
    // camera: same start view as the other pages, expressed in UTM metres
    const [tx, ty] = proj4('EPSG:4326', UTM, [c.START.lon, c.START.lat])
    const p = (-c.START.pitch * Math.PI) / 180
    const cam = instance.view.camera
    cam.position.set(tx, ty - Math.cos(p) * c.START.range, Math.sin(p) * c.START.range)
    const controls = new MapControls(cam, instance.domElement)
    controls.target.set(tx, ty, 0)
    controls.maxPolarAngle = Math.PI / 2.1
    controls.update()
    instance.view.setControls(controls)
    let down = null
    instance.domElement.addEventListener('pointerdown', (e) => { down = [e.clientX, e.clientY] })
    instance.domElement.addEventListener('pointerup', (e) => {
      if (!down || Math.hypot(e.clientX - down[0], e.clientY - down[1]) > 4) return
      const hits = instance.pickObjectsAt(e, { where: [...entities.values()], radius: 0 }).filter((h) => !isHighlight(h.object))
      const hit = hits[0]
      const f = hit && featureOf(hit)
      if (!f || f.fid == null) { setHighlight(instance.scene, null); instance.notifyChange(); return c.pick(null) }
      setHighlight(instance.scene, hit.object, f.attr, f.local)
      instance.notifyChange()
      const model = [...entities].find(([, en]) => en === hit.entity)?.[0].split('|')[0]
      c.pick(model, Number(f.fid))
    })
    // lidar overlay
    c.extra.insertAdjacentHTML('beforeend', `<h2>Lidar points</h2><label class="row"><input type="checkbox" id="pc"> 2023 lidar, central campus (COPC, 3 M points)</label><div class="note">Ground and building classes, thinned to 1 in 8. Points are at true elevation; buildings stand on a flat ground, so the cloud is drawn 11 m lower to roughly meet them.</div>`)
    let pc
    document.getElementById('pc').addEventListener('change', async (e) => {
      if (e.target.checked) {
        pc = new PointCloud({ source: new COPCSource({ url: new URL(`${DATA}/lidar/campus.copc.laz`, location.href).href }) })
        await instance.add(pc)
        pc.object3d.position.z = -11
        pc.object3d.updateMatrixWorld(true)
        try { pc.setActiveAttribute('Z') } catch { /* keep default colouring */ }
      } else if (pc) { instance.remove(pc); pc = null }
      instance.notifyChange()
    })
    instance.addEventListener('after-render', () => {
      c.hud.lines['drawn tris'] = instance.renderer.info.render.triangles.toLocaleString()
      c.hud.lines['draw calls'] = instance.renderer.info.render.calls
    })
  },
  async setModel(m, on, format) {
    const key = `${m.id}|${format}`
    if (!on) {
      const en = entities.get(key)
      if (en) { setHighlight(instance.scene, null); instance.remove(en); entities.delete(key) }
      instance.notifyChange()
      return
    }
    // tileset_utm.json: identical tiles, root transform into UTM 18N instead of ECEF
    const en = new Tiles3D({ url: `${DATA}/${format}/${m.id}/${format === 'tiles3d' ? 'tileset_utm.json' : 'tileset_utm.json'}` })
    const mat = new THREE.MeshLambertMaterial({ color: m.color })
    en.tiles.addEventListener('load-model', ({ scene }) => { scene.traverse((o) => { if (o.isMesh) o.material = mat }); instance.notifyChange() })
    entities.set(key, en)
    await instance.add(en)
    await new Promise((res) => { en.tiles.addEventListener('tiles-load-end', res, { once: true }); setTimeout(res, 15000) })
    instance.notifyChange()
  },
  highlight(model) { if (model == null) { setHighlight(instance.scene, null); instance.notifyChange() } },
})
