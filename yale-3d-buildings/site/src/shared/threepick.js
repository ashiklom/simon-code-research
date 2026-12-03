// Feature picking + highlighting on meshes produced by 3DTilesRendererJS (shared by the
// Three.js and Giro3D pages, which both use that loader).
import * as THREE from 'three'

// Which building does this ray hit belong to?
// 3D Tiles 1.1: EXT_mesh_features + EXT_structural_metadata; 1.0: _BATCHID + b3dm batch table.
export function featureOf(hit) {
  const { object, face } = hit
  if (!object?.geometry || !face) return null
  const { meshFeatures, structuralMetadata } = object.userData
  const g = object.geometry
  if (meshFeatures && structuralMetadata) {
    const tri = new THREE.Triangle().setFromAttributeAndIndices(g.attributes.position, face.a, face.b, face.c)
    tri.a.applyMatrix4(object.matrixWorld); tri.b.applyMatrix4(object.matrixWorld); tri.c.applyMatrix4(object.matrixWorld)
    const bary = tri.getBarycoord(hit.point, new THREE.Vector3())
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

const hlMat = new THREE.MeshBasicMaterial({ color: 0xffe100, polygonOffset: true, polygonOffsetFactor: -2, polygonOffsetUnits: -2 })
let hlMesh = null
export const isHighlight = (o) => o === hlMesh
// Draw the triangles of one feature again in yellow, as a separate mesh in `scene`
export function setHighlight(scene, object, attr, local) {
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
  hlMesh.matrixWorld.copy(object.matrixWorld)
  hlMesh.frustumCulled = false
  scene.add(hlMesh)
}
