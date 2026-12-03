import * as THREE from 'three'
import { OrbitControls } from 'three/addons/controls/OrbitControls.js'
import { TilesRenderer } from '3d-tiles-renderer'
import { GLTFExtensionsPlugin } from '3d-tiles-renderer/plugins'
import { startApp, DATA, getJSON } from '../shared/app.js'
import { makeLocal, tileX, tileY, tileLon, tileLat } from '../shared/geo.js'

let renderer, scene, camera, controls, ctx
const tilesets = new Map()
let hlMesh = null
const hlMat = new THREE.MeshBasicMaterial({ color: 0xffe100, polygonOffset: true, polygonOffsetFactor: -2, polygonOffsetUnits: -2 })

// Flat OSM raster basemap: one textured quad per z16 tile, placed in local metres
function basemap(manifest) {
  const { toLocal } = makeLocal(manifest.origin)
  const [w, s, e, n] = manifest.bbox, z = 16
  const loader = new THREE.TextureLoader()
  loader.setCrossOrigin('anonymous')
  const group = new THREE.Group()
  for (let x = Math.floor(tileX(w, z)) - 1; x <= Math.floor(tileX(e, z)) + 1; x++) {
    for (let y = Math.floor(tileY(n, z)) - 1; y <= Math.floor(tileY(s, z)) + 1; y++) {
      const c = [[x, y + 1], [x + 1, y + 1], [x + 1, y], [x, y]].map(([tx, ty]) => toLocal(tileLon(tx, z), tileLat(ty, z)))
      const g = new THREE.BufferGeometry()
      g.setAttribute('position', new THREE.Float32BufferAttribute(c.flatMap(([px, py]) => [px, py, -0.05]), 3))
      g.setAttribute('uv', new THREE.Float32BufferAttribute([0, 0, 1, 0, 1, 1, 0, 1], 2))
      g.setIndex([0, 1, 2, 0, 2, 3])
      const tex = loader.load(`https://tile.openstreetmap.org/${z}/${x}/${y}.png`)
      tex.colorSpace = THREE.SRGBColorSpace
      tex.anisotropy = 8
      group.add(new THREE.Mesh(g, new THREE.MeshBasicMaterial({ map: tex })))
    }
  }
  return group
}

function featureOf(hit) {
  // Which building is this triangle? 3D Tiles 1.1: EXT_mesh_features + EXT_structural_metadata;
  // 3D Tiles 1.0: _BATCHID attribute + the b3dm batch table.
  const { object, face } = hit
  const { meshFeatures, structuralMetadata } = object.userData
  const g = object.geometry
  if (meshFeatures && structuralMetadata) {
    const bary = new THREE.Vector3()
    const tri = new THREE.Triangle().setFromAttributeAndIndices(g.attributes.position, face.a, face.b, face.c)
    tri.a.applyMatrix4(object.matrixWorld); tri.b.applyMatrix4(object.matrixWorld); tri.c.applyMatrix4(object.matrixWorld)
    tri.getBarycoord(hit.point, bary)
    const ids = meshFeatures.getFeatures(hit.faceIndex, bary)
    const data = structuralMetadata.getPropertyTableData([0], ids)
    return { fid: data[0]?.fid, local: ids[0], attr: g.attributes._feature_id_0 }
  }
  const attr = g.attributes._batchid
  if (attr) {
    const id = attr.getX(face.a)
    let o = object
    while (o && !o.batchTable) o = o.parent
    return { fid: o?.batchTable.getDataFromId(id).fid, local: id, attr }
  }
  return null
}

function setHighlight(object, attr, local) {
  if (hlMesh) { hlMesh.removeFromParent(); hlMesh.geometry.dispose(); hlMesh = null }
  if (!object) return
  const g = object.geometry, idx = g.index.array, keep = []
  for (let i = 0; i < idx.length; i += 3) if (attr.getX(idx[i]) === local) keep.push(idx[i], idx[i + 1], idx[i + 2])
  const hg = new THREE.BufferGeometry()
  hg.setAttribute('position', g.attributes.position)
  hg.setIndex(keep)
  hlMesh = new THREE.Mesh(hg, hlMat)
  hlMesh.matrixAutoUpdate = false
  hlMesh.matrix.copy(object.matrixWorld)
  hlMesh.frustumCulled = false
  scene.add(hlMesh)
}

startApp({
  name: 'Three.js + 3DTilesRendererJS',
  formats: ['tiles3d', 'b3dm'],
  about: 'Plain Three.js scene in local metres (z up) with NASA-AMMOS 3DTilesRendererJS. Everything around the tiles is hand-built here: basemap quads, camera, lighting, picking and highlighting.',
  async init(c) {
    ctx = c
    renderer = new THREE.WebGLRenderer({ antialias: true })
    renderer.setPixelRatio(Math.min(devicePixelRatio, 2))
    c.container.appendChild(renderer.domElement)
    scene = new THREE.Scene()
    scene.background = new THREE.Color(0xe8eef3)
    camera = new THREE.PerspectiveCamera(45, 1, 2, 20000)
    camera.up.set(0, 0, 1)
    const { toLocal } = makeLocal(c.manifest.origin)
    const [tx, ty] = toLocal(c.START.lon, c.START.lat)
    const p = (-c.START.pitch * Math.PI) / 180, h = (c.START.heading * Math.PI) / 180
    camera.position.set(tx - Math.sin(h) * Math.cos(p) * c.START.range, ty - Math.cos(h) * Math.cos(p) * c.START.range, Math.sin(p) * c.START.range)
    controls = new OrbitControls(camera, renderer.domElement)
    controls.target.set(tx, ty, 0)
    controls.maxPolarAngle = Math.PI / 2 - 0.02
    controls.update()
    scene.add(new THREE.HemisphereLight(0xffffff, 0x8a8f96, 1.6))
    const sun = new THREE.DirectionalLight(0xffffff, 1.6)
    sun.position.set(-0.5, -0.7, 1)
    scene.add(sun, basemap(c.manifest))
    const resize = () => {
      const { clientWidth: w, clientHeight: hgt } = c.container
      renderer.setSize(w, hgt)
      camera.aspect = w / hgt
      camera.updateProjectionMatrix()
    }
    resize()
    new ResizeObserver(resize).observe(c.container)
    const ray = new THREE.Raycaster()
    let down = null
    renderer.domElement.addEventListener('pointerdown', (e) => { down = [e.clientX, e.clientY] })
    renderer.domElement.addEventListener('pointerup', (e) => {
      if (!down || Math.hypot(e.clientX - down[0], e.clientY - down[1]) > 4) return
      const r = renderer.domElement.getBoundingClientRect()
      ray.setFromCamera(new THREE.Vector2(((e.clientX - r.left) / r.width) * 2 - 1, -((e.clientY - r.top) / r.height) * 2 + 1), camera)
      let best = null
      for (const [key, t] of tilesets) {
        const hit = ray.intersectObject(t.group, true).find((x) => x.object !== hlMesh)
        if (hit && (!best || hit.distance < best.hit.distance)) best = { hit, model: key.split('|')[0] }
      }
      const f = best && featureOf(best.hit)
      if (!f || f.fid == null) { setHighlight(null); return c.pick(null) }
      setHighlight(best.hit.object, f.attr, f.local)
      c.pick(best.model, Number(f.fid))
    })
    renderer.setAnimationLoop(() => {
      controls.update()
      camera.updateMatrixWorld()
      for (const t of tilesets.values()) t.update()
      renderer.render(scene, camera)
      c.hud.lines['drawn tris'] = renderer.info.render.triangles.toLocaleString()
      c.hud.lines['draw calls'] = renderer.info.render.calls
    })
  },
  async setModel(m, on, format) {
    const key = `${m.id}|${format}`
    if (!on) {
      const t = tilesets.get(key)
      if (t) { setHighlight(null); scene.remove(t.group); t.dispose(); tilesets.delete(key) }
      return
    }
    const url = `${DATA}/${format}/${m.id}/tileset.json`
    const ts = await getJSON(url)
    const tiles = new TilesRenderer(url)
    tiles.registerPlugin(new GLTFExtensionsPlugin({ metadata: true }))
    tiles.setCamera(camera)
    tiles.setResolutionFromRenderer(camera, renderer)
    // The tileset is georeferenced in ECEF; undo its root transform so the scene is local metres
    tiles.group.matrix.fromArray(ts.root.transform).invert()
    tiles.group.matrixAutoUpdate = false
    tiles.group.updateMatrixWorld(true)
    const mat = new THREE.MeshLambertMaterial({ color: m.color })
    tiles.addEventListener('load-model', ({ scene: s }) => s.traverse((o) => { if (o.isMesh) o.material = mat }))
    scene.add(tiles.group)
    tilesets.set(key, tiles)
    await new Promise((res) => { tiles.addEventListener('tiles-load-end', res, { once: true }); setTimeout(res, 15000) })
  },
  highlight(model) { if (model == null) setHighlight(null) },
})
