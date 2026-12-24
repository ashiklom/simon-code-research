// Packs one composed tree into a 3D Tiles 1.1 tileset with three levels of detail.
// Reads JSON lines {mesh, out, id, lon, lat, geometricError, props, tileset}, writes <out>/{0,1,2}.glb + tileset.json.
//
// Each GLB: quantized + meshopt-compressed geometry, external WebP textures shared by all trees, one feature id
// for wood (0) and one for leaves (1), so a viewer can hide the leaves for winter with a style.
import { mkdirSync, readFileSync, writeFileSync } from 'node:fs';
import { createInterface } from 'node:readline';
import { MeshoptEncoder as E, MeshoptSimplifier as S } from 'meshoptimizer';
await E.ready; await S.ready;

// triangles per level, one side of the leaves
const LOD = [{ wood: 50000, leaf: 75000, err: 0.0004 }, { wood: 14000, leaf: 12000, err: 0.004 }, { wood: 3000, leaf: 5000, err: 0.02 }];

export function readTmsh(path) {
  const b = readFileSync(path), n = b.readUInt32LE(0), m = JSON.parse(b.subarray(4, 4 + n));
  for (const a of m.arrays) {
    const C = { f4: Float32Array, u4: Uint32Array, u1: Uint8Array }[a.dtype], len = a.shape[0] * a.shape[1];
    m[a.name] = new C(b.buffer.slice(b.byteOffset + 4 + n + a.offset, b.byteOffset + 4 + n + a.offset + len * C.BYTES_PER_ELEMENT));
  }
  return m;
}

function subset(part, idx) { // keep only the vertices idx uses, in cache-friendly order
  const ix = new Uint32Array(idx), [remap, n] = E.reorderMesh(ix, true, false);
  const pick = (a, w) => { const o = new a.constructor(n * w); for (let i = 0; i < remap.length; i++) if (remap[i] !== 0xffffffff) for (let k = 0; k < w; k++) o[remap[i] * w + k] = a[i * w + k]; return o; };
  return { n, idx: ix, pos: pick(part.pos, 3), nrm: pick(part.nrm, 3), uv: pick(part.uv, 2), shade: pick(part.shade, 1) };
}

function woodLod(w, { wood: cap, err }) {
  let idx = w.idx; const nt = idx.length / 3;
  if (nt > cap * 2) { // thinnest twigs go first, the simplifier does the rest
    const order = Float32Array.from(w.thick).sort(), th = order[nt - cap * 2];
    const keep = []; for (let t = 0; t < nt; t++) if (w.thick[t] >= th) keep.push(idx[t * 3], idx[t * 3 + 1], idx[t * 3 + 2]);
    idx = new Uint32Array(keep);
  }
  if (idx.length / 3 > cap) {
    const target = cap * 3, attr = new Float32Array(w.pos.length); attr.set(w.nrm);
    let r = S.simplifyWithAttributes(idx, w.pos, 3, attr, 3, [0.2, 0.2, 0.2], null, target, err, ['Prune'])[0];
    if (r.length > target * 1.3) r = S.simplify(r, w.pos, 3, target, err * 6, ['Prune'])[0];
    idx = r;
  }
  return subset(w, idx);
}

const area = (p, t) => { let s = 0; for (let i = 0; i < t.length; i += 3) { const [a, b, c] = [t[i] * 3, t[i + 1] * 3, t[i + 2] * 3], u = [0, 1, 2].map((k) => p[b + k] - p[a + k]), v = [0, 1, 2].map((k) => p[c + k] - p[a + k]); s += Math.hypot(u[1] * v[2] - u[2] * v[1], u[2] * v[0] - u[0] * v[2], u[0] * v[1] - u[1] * v[0]); } return s; };
function leafLod(l, { leaf: cap }) {
  const { vpl } = l; let grow = 1, { tpl } = l, tmpl = l.idx.subarray(0, tpl * 3); const n = l.pos.length / 3 / vpl;
  if (n * tpl > cap && tpl > 4) { // every leaf of a tool has the same outline: simplify one, apply to all
    const want = Math.max(cap > 20000 ? 6 : 3, Math.floor(cap / n));
    const t = S.simplify(new Uint32Array(tmpl), l.pos.slice(0, vpl * 3), 3, want * 3, cap > 20000 ? 0.2 : 1)[0];
    if (t.length) { grow = Math.min(1.8, Math.sqrt(area(l.pos, tmpl) / area(l.pos, t))); tmpl = t; tpl = t.length / 3; } // enlarged to keep its area
  }
  const m = Math.min(n, Math.max(60, Math.floor(cap / tpl))), f = m / n, k = grow * Math.min(2.6, Math.sqrt(1 / f));
  let pos = l.pos;
  const perm = Uint32Array.from({ length: n }, (_, i) => i); // seeded shuffle: coarser levels are subsets of finer ones
  if (m < n) { let s = 12345; for (let i = n - 1; i > 0; i--) { s = (Math.imul(s, 1103515245) + 12345) >>> 0; const j = Math.floor((s / 4294967296) * (i + 1)); [perm[i], perm[j]] = [perm[j], perm[i]]; } }
  if (k !== 1) pos = new Float32Array(l.pos);
  const idx = new Uint32Array(m * tpl * 6); let o = 0;
  for (let i = 0; i < m; i++) {
    const b = perm[i] * vpl;
    if (k !== 1) { const c = [0, 0, 0]; for (let v = 0; v < vpl; v++) for (let a = 0; a < 3; a++) c[a] += pos[(b + v) * 3 + a] / vpl; for (let v = 0; v < vpl; v++) for (let a = 0; a < 3; a++) pos[(b + v) * 3 + a] = c[a] + (pos[(b + v) * 3 + a] - c[a]) * k; }
    // both faces are written, so that viewers do not flip the crown normals on the back of a leaf
    for (let t = 0; t < tpl; t++) { const [x, y, z] = [b + tmpl[t * 3], b + tmpl[t * 3 + 1], b + tmpl[t * 3 + 2]]; idx.set([x, y, z, x, z, y], o); o += 6; }
  }
  return { ...subset({ ...l, pos }, idx), leaves: m };
}

const lin = (h) => [1, 3, 5].map((i) => { const c = parseInt(h.slice(i, i + 2), 16) / 255; return +(c <= 0.04045 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4).toFixed(5); });

function glb(parts, m, props) {
  const min = [1e9, 1e9, 1e9], max = [-1e9, -1e9, -1e9];
  for (const p of parts) for (let i = 0; i < p.pos.length; i++) { const v = p.pos[i], a = i % 3; if (v < min[a]) min[a] = v; if (v > max[a]) max[a] = v; }
  const ext = Math.max(...max.map((v, a) => v - min[a]));
  const g = { asset: { version: '2.0', generator: 'procedural-tree-models' }, scene: 0, scenes: [{ nodes: [0] }], nodes: [{ mesh: 0, translation: min, scale: [ext, ext, ext], name: m.id }], meshes: [{ primitives: [] }], materials: [], accessors: [], bufferViews: [], buffers: [] };
  const used = new Set(['EXT_meshopt_compression', 'KHR_mesh_quantization', 'EXT_mesh_features', 'EXT_structural_metadata']);
  const bin = []; let off = 0, raw = 0;
  const push = (u8) => { const at = off, pad = (4 - (u8.length % 4)) % 4; bin.push(Buffer.from(u8.buffer, u8.byteOffset, u8.byteLength), Buffer.alloc(pad)); off += u8.length + pad; return at; };
  const view = (data, count, stride, mode, filter) => {
    const src = new Uint8Array(data.buffer, data.byteOffset, data.byteLength), enc = E.encodeGltfBuffer(src, count, stride, mode, 0);
    const v = { buffer: 1, byteOffset: raw, byteLength: count * stride, extensions: { EXT_meshopt_compression: { buffer: 0, byteOffset: push(enc), byteLength: enc.length, byteStride: stride, count, mode, ...(filter && { filter }) } } };
    if (mode === 'ATTRIBUTES') { v.byteStride = stride; v.target = 34962; } else v.target = 34963;
    raw += count * stride; raw += (4 - (raw % 4)) % 4; g.bufferViews.push(v); return g.bufferViews.length - 1;
  };
  const acc = (o) => g.accessors.push(o) - 1;
  const texs = new Map(), tex = (name) => {
    if (!texs.has(name)) { used.add('EXT_texture_webp'); g.images ??= []; g.textures ??= []; g.samplers ??= [{ magFilter: 9729, minFilter: 9987, wrapS: 10497, wrapT: 10497 }];
      g.images.push({ uri: `../../../tex/${name}.webp`, mimeType: 'image/webp' }); g.textures.push({ sampler: 0, extensions: { EXT_texture_webp: { source: g.images.length - 1 } } }); texs.set(name, g.textures.length - 1); }
    return { index: texs.get(name) };
  };
  parts.forEach((p, fid) => {
    const { n } = p, q = new Uint16Array(n * 4), nr = new Int8Array(n * 4), col = new Uint8Array(n * 4), id = new Uint8Array(n * 4), lo = [65535, 65535, 65535], hi = [0, 0, 0], st = fid ? 8 : 2; // steps: leaves ~4 mm, wood ~1 mm on a 30 m tree
    for (let i = 0; i < n; i++) {
      for (let a = 0; a < 3; a++) { const v = Math.min(65535, Math.round((((p.pos[i * 3 + a] - min[a]) / ext) * 65535) / st) * st); q[i * 4 + a] = v; if (v < lo[a]) lo[a] = v; if (v > hi[a]) hi[a] = v; nr[i * 4 + a] = Math.round((p.nrm[i * 3 + a] * 127) / 8) * 8; }
      col.fill(Math.round(Math.min(1, Math.max(0, p.shade[i])) * 51) * 5, i * 4, i * 4 + 3); col[i * 4 + 3] = 255; id[i * 4] = fid;
    }
    const at = {
      POSITION: acc({ bufferView: view(q, n, 8, 'ATTRIBUTES'), componentType: 5123, normalized: true, count: n, type: 'VEC3', min: lo, max: hi }),
      NORMAL: acc({ bufferView: view(nr, n, 4, 'ATTRIBUTES'), componentType: 5120, normalized: true, count: n, type: 'VEC3' }),
      COLOR_0: acc({ bufferView: view(col, n, 4, 'ATTRIBUTES'), componentType: 5121, normalized: true, count: n, type: 'VEC4' }),
      _FEATURE_ID_0: acc({ bufferView: view(id, n, 4, 'ATTRIBUTES'), componentType: 5121, count: n, type: 'SCALAR' }),
    };
    if (p.tex) {
      if (fid) { const u = new Uint16Array(n * 2); for (let i = 0; i < u.length; i++) u[i] = Math.round(Math.min(1, Math.max(0, p.uv[i])) * 4095) * 16; at.TEXCOORD_0 = acc({ bufferView: view(u, n, 4, 'ATTRIBUTES'), componentType: 5123, normalized: true, count: n, type: 'VEC2' }); }
      else at.TEXCOORD_0 = acc({ bufferView: view(E.encodeFilterExp(p.uv, n, 8, 10), n, 8, 'ATTRIBUTES', 'EXPONENTIAL'), componentType: 5126, count: n, type: 'VEC2' });
    }
    const wide = n > 65535, ix = wide ? p.idx : Uint16Array.from(p.idx);
    const indices = acc({ bufferView: view(ix, p.idx.length, wide ? 4 : 2, 'TRIANGLES'), componentType: wide ? 5125 : 5123, count: p.idx.length, type: 'SCALAR' });
    const mat = { name: fid ? 'leaves' : 'wood', pbrMetallicRoughness: { baseColorFactor: [...lin(p.tint), 1], metallicFactor: 0, roughnessFactor: fid ? 0.85 : 0.95 } };
    if (p.tex) mat.pbrMetallicRoughness.baseColorTexture = tex(p.tex);
    if (p.normalTex) mat.normalTexture = tex(p.normalTex);
    if (fid && p.tex) Object.assign(mat, { alphaMode: 'MASK', alphaCutoff: p.cutoff });
    g.materials.push(mat);
    g.meshes[0].primitives.push({ attributes: at, indices, material: fid, mode: 4, extensions: { EXT_mesh_features: { featureIds: [{ featureCount: 2, attribute: 0, propertyTable: 0 }] } } });
  });
  // survey record and fit, once per part, so that picking either part returns them
  const row = { part: ['wood', 'leaves'], ...Object.fromEntries(Object.entries(props).map(([k, v]) => [k, [v, v]])) }, sp = {}, tp = {};
  const plain = (u8) => { g.bufferViews.push({ buffer: 0, byteOffset: push(u8), byteLength: u8.length }); return g.bufferViews.length - 1; };
  for (const [k, vals] of Object.entries(row)) {
    if (typeof vals[0] === 'string') { const e = vals.map((v) => Buffer.from(v)); tp[k] = { values: plain(new Uint8Array(Buffer.concat(e))), stringOffsets: plain(new Uint8Array(Uint32Array.from([0, e[0].length, e[0].length + e[1].length]).buffer)) }; sp[k] = { type: 'STRING', required: true }; }
    else { tp[k] = { values: plain(new Uint8Array(Float32Array.from(vals).buffer)) }; sp[k] = { type: 'SCALAR', componentType: 'FLOAT32', required: true }; }
  }
  g.extensions = { EXT_structural_metadata: { schema: { id: 'procedural_tree_models', classes: { tree_part: { properties: sp } } }, propertyTables: [{ class: 'tree_part', count: 2, properties: tp }] } };
  g.extensionsUsed = [...used]; g.extensionsRequired = [...used].filter((x) => !['EXT_mesh_features', 'EXT_structural_metadata'].includes(x));
  g.buffers = [{ byteLength: off }, { byteLength: raw, extensions: { EXT_meshopt_compression: { fallback: true } } }];
  let js = Buffer.from(JSON.stringify(g)); js = Buffer.concat([js, Buffer.alloc((4 - (js.length % 4)) % 4, 32)]);
  const h = Buffer.alloc(20); h.write('glTF', 0); h.writeUInt32LE(2, 4); h.writeUInt32LE(28 + js.length + off, 8); h.writeUInt32LE(js.length, 12); h.write('JSON', 16);
  const h2 = Buffer.alloc(8); h2.writeUInt32LE(off, 0); h2.write('BIN\0', 4);
  return { buf: Buffer.concat([h, js, h2, ...bin]), min, max };
}

function enuToEcef(lonDeg, latDeg) { // WGS84, height 0
  const a = 6378137, e2 = 0.0066943799901413165, l = (lonDeg * Math.PI) / 180, p = (latDeg * Math.PI) / 180, [sl, cl, sp, cp] = [Math.sin(l), Math.cos(l), Math.sin(p), Math.cos(p)], N = a / Math.sqrt(1 - e2 * sp * sp);
  return [-sl, cl, 0, 0, -sp * cl, -sp * sl, cp, 0, cp * cl, cp * sl, sp, 0, N * cp * cl, N * cp * sl, N * (1 - e2) * sp, 1];
}

/** Share of the wood surface whose texture mapping has collapsed to a line; viewers cannot light normal maps there. */
function flatUv(w) {
  let bad = 0, all = 0; const ar = new Float32Array(9), one = [0, 1, 2];
  for (let i = 0; i < w.idx.length; i += 3) {
    const [a, b, c] = [w.idx[i], w.idx[i + 1], w.idx[i + 2]]; [a, b, c].forEach((v, k) => { for (let d = 0; d < 3; d++) ar[k * 3 + d] = w.pos[v * 3 + d]; });
    const s = area(ar, one), u = w.uv, det = (u[b * 2] - u[a * 2]) * (u[c * 2 + 1] - u[a * 2 + 1]) - (u[c * 2] - u[a * 2]) * (u[b * 2 + 1] - u[a * 2 + 1]);
    all += s; if (Math.abs(det) < 1e-6) bad += s;
  }
  return +(bad / all).toFixed(4);
}

function pack(q) {
  const m = readTmsh(q.mesh), W = { ...m.wood, pos: m.wood_pos, nrm: m.wood_nrm, uv: m.wood_uv, idx: m.wood_idx, shade: m.wood_shade, thick: m.wood_thick }, L = { ...m.leaf, pos: m.leaf_pos, nrm: m.leaf_nrm, uv: m.leaf_uv, idx: m.leaf_idx, shade: m.leaf_shade };
  mkdirSync(q.out, { recursive: true });
  const stats = []; let box;
  LOD.forEach((lod, i) => {
    const w = woodLod(W, lod), l = leafLod(L, lod);
    const r = glb([{ ...w, tex: W.tex, normalTex: W.normalTex, tint: W.tint }, { ...l, tex: L.tex, tint: L.tint, cutoff: L.cutoff }], m, q.props);
    writeFileSync(`${q.out}/${i}.glb`, r.buf);
    if (!box) box = { min: r.min, max: r.max }; else for (let a = 0; a < 3; a++) { box.min[a] = Math.min(box.min[a], r.min[a]); box.max[a] = Math.max(box.max[a], r.max[a]); }
    stats.push({ wood: w.idx.length / 3, leaf: l.idx.length / 6, leaves: l.leaves, bytes: r.buf.length, ...(W.normalTex && { flat_uv: flatUv(w) }) });
  });
  // tiles are z-up: (x, y, z)_tile = (x, -z, y)_gltf
  const lo = [box.min[0], -box.max[2], box.min[1]], hi = [box.max[0], -box.min[2], box.max[1]], half = lo.map((v, a) => (hi[a] - v) / 2 + 0.01), c = lo.map((v, a) => (hi[a] + v) / 2);
  const bv = { box: [...c, half[0], 0, 0, 0, half[1], 0, 0, 0, half[2]].map((v) => +v.toFixed(4)) }, H = hi[2];
  const tile = (i, ge, child) => ({ boundingVolume: bv, geometricError: +ge.toFixed(4), refine: 'REPLACE', content: { uri: `${i}.glb` }, ...(child && { children: [child] }) });
  const root = tile(2, H * 0.07, tile(1, H * 0.03, tile(0, 0)));
  const cls = Object.fromEntries(Object.entries(q.props).map(([k, v]) => [k, typeof v === 'string' ? { type: 'STRING' } : { type: 'SCALAR', componentType: 'FLOAT32' }]));
  writeFileSync(`${q.out}/tileset.json`, JSON.stringify({ asset: { version: '1.1', generator: 'procedural-tree-models' }, schema: { id: 'procedural_tree_models', classes: { tree: { properties: cls } } }, metadata: { class: 'tree', properties: q.props }, geometricError: +(H * 0.5).toFixed(3), root: { transform: enuToEcef(q.lon, q.lat), ...root } }));
  return stats;
}

for await (const line of createInterface({ input: process.stdin })) {
  if (!line.trim()) continue;
  try { process.stdout.write(JSON.stringify({ ok: true, lod: pack(JSON.parse(line)) }) + '\n'); } catch (e) { process.stdout.write(JSON.stringify({ ok: false, error: e.stack }) + '\n'); }
}
