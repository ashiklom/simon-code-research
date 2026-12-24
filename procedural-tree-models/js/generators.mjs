// The three JavaScript generators, used by the offline worker (Node) and by the browser playgrounds.
// params(q, lib) maps a survey record (plus the requested size q.ask) to the tool's own parameters;
// build(p, q, lib) runs the tool and returns its own three.js object together with plain mesh arrays.
import { eztreeOptions, EZ_UNITS } from './params/eztree.js';
import { seedthreePreset, BASE as STBASE } from './params/seedthree.js';
import { treejsDefinition, BASE as TJBASE } from './params/treejs.js';

const f32 = (a) => Float32Array.from(a), u32 = (a) => Uint32Array.from(a);
const hex = (c) => '#' + c.toString(16).padStart(6, '0');

export const eztree = {
  // lib = { Tree }
  params: (q) => eztreeOptions(q),
  build(opts, q, { Tree }) {
  const t0 = performance.now(), t = new Tree();
  Object.assign(t.options.bark, opts.bark); Object.assign(t.options.branch, opts.branch); Object.assign(t.options.leaves, opts.leaves);
  t.options.seed = opts.seed; t.options.type = opts.type; t.options.trellis.enabled = false;
  t.generate();
  const ms = performance.now() - t0, s = q.ask.H / EZ_UNITS, { branches: b, leaves: l } = t;
  const { x, y } = opts.bark.textureScale, uv = f32(b.uvs);
  // The library mirrors the bark at every ring (v = 0, 1, 0, …). Let v count up along each branch instead, so that
  // simplified meshes that skip rings keep a valid texture mapping.
  const reach = new Uint32Array(uv.length / 2); for (let i = 0; i < b.indices.length; i += 3) { const t = [0, 1, 2].map((k) => b.indices[i + k]), hi = Math.max(...t), lo = Math.min(...t); if (hi > reach[lo]) reach[lo] = hi; }
  for (let i = 0, far = 0, ring = 0, was = 0; i < reach.length; i++) { const v = uv[i * 2 + 1]; if (far < i) ring = 0; else if (v !== was) ring++; was = v; far = Math.max(far, reach[i]); uv[i * 2] *= x; uv[i * 2 + 1] = ring / y; }
  const quads = opts.leaves.billboard === 'double' ? 2 : 1, vpl = quads * 4, n = l.verts.length / 3 / vpl;
  const lp = f32(l.verts); for (let i = 0; i < lp.length; i++) lp[i] *= s;
  const o = new Float32Array(n * 3), d = new Float32Array(n * 3), nn = new Float32Array(n * 3), sz = new Float32Array(n);
  for (let i = 0; i < n; i++) {
    const v = i * vpl * 3; let L = 0;
    for (let k = 0; k < 3; k++) { o[i * 3 + k] = (lp[v + 3 + k] + lp[v + 6 + k]) / 2; d[i * 3 + k] = lp[v + k] - lp[v + 3 + k]; L += d[i * 3 + k] ** 2; nn[i * 3 + k] = l.normals[v + k]; }
    L = Math.sqrt(L); sz[i] = L; for (let k = 0; k < 3; k++) d[i * 3 + k] /= L;
  }
  return { ms, object: t, objectScale: s, params: opts, vpl, ipl: quads * 6, mats: { bark: 'eztree/bark_' + opts.bark.type, leaf: 'eztree/leaf_' + opts.leaves.type, barkTint: hex(opts.bark.tint), leafTint: hex(opts.leaves.tint) },
    arrays: { wood_pos: [f32(b.verts).map((v) => v * s), 3], wood_nrm: [f32(b.normals), 3], wood_uv: [uv, 2], wood_idx: [u32(b.indices), 3],
      leaf_pos: [lp, 3], leaf_uv: [f32(l.uvs), 2], leaf_idx: [u32(l.indices), 3], card_o: [o, 3], card_d: [d, 3], card_n: [nn, 3], card_s: [sz, 1] } };
},
};

export const seedthree = {
  // lib = { SPECIES, buildTree, assets(speciesKey) }
  params: (q, { SPECIES }) => seedthreePreset(SPECIES, q),
  build(sp, q, { buildTree, assets: get }) {
  const assets = get(STBASE[q.species]);
  const t0 = performance.now(), { group } = buildTree(sp, q.seed, assets, { meshQuality: 0.8 }), ms = performance.now() - t0;
  const l0 = group.levels[0].object; let wood, inst;
  l0.updateMatrixWorld(true);
  l0.traverse((m) => { if (m.isInstancedMesh) { if (m.name === 'foliage') inst = m; } else if (m.geometry && !wood) wood = m; });
  const g = wood.geometry, L = inst.geometry, nv = L.attributes.position.count, ni = L.index.count, n = inst.count;
  const lp = new Float32Array(n * nv * 3), luv = new Float32Array(n * nv * 2), li = new Uint32Array(n * ni);
  const o = new Float32Array(n * 3), d = new Float32Array(n * 3), nn = new Float32Array(n * 3), sz = new Float32Array(n), e = inst.instanceMatrix.array;
  const P = L.attributes.position.array, UV = L.attributes.uv.array, I = L.index.array;
  let h0 = 0; for (let i = 0; i < nv; i++) h0 = Math.max(h0, P[i * 3 + 1]);
  for (let c = 0; c < n; c++) {
    const m = c * 16;
    for (let i = 0; i < nv; i++) {
      const x = P[i * 3], y = P[i * 3 + 1], z = P[i * 3 + 2];
      for (let k = 0; k < 3; k++) lp[(c * nv + i) * 3 + k] = e[m + k] * x + e[m + 4 + k] * y + e[m + 8 + k] * z + e[m + 12 + k];
      luv[(c * nv + i) * 2] = UV[i * 2]; luv[(c * nv + i) * 2 + 1] = UV[i * 2 + 1];
    }
    for (let i = 0; i < ni; i++) li[c * ni + i] = I[i] + c * nv;
    const s = Math.hypot(e[m + 4], e[m + 5], e[m + 6]), sn = Math.hypot(e[m + 8], e[m + 9], e[m + 10]); sz[c] = s * h0;
    for (let k = 0; k < 3; k++) { o[c * 3 + k] = e[m + 12 + k]; d[c * 3 + k] = e[m + 4 + k] / s; nn[c * 3 + k] = e[m + 8 + k] / sn; }
  }
  return { ms, object: group, objectScale: 1, params: { base: STBASE[q.species], params: sp.params, foliage: sp.foliage }, vpl: nv, ipl: ni,
    mats: { bark: 'seedthree/' + sp.bark.replace('_albedo.png', ''), leaf: 'seedthree/' + sp.leaf.replace('_albedo.png', ''), barkTint: '#ffffff', leafTint: hex(sp.foliage.tint ?? 0xffffff) },
    arrays: { wood_pos: [f32(g.attributes.position.array), 3], wood_nrm: [f32(g.attributes.normal.array), 3], wood_uv: [f32(g.attributes.uv.array), 2], wood_idx: [u32(g.index.array), 3],
      leaf_pos: [lp, 3], leaf_uv: [luv, 2], leaf_idx: [li, 3], card_o: [o, 3], card_d: [d, 3], card_n: [nn, 3], card_s: [sz, 1] } };
},
};

export const treejs = {
  // lib = { createPlant, species, style }
  params: (q, { species, style }) => treejsDefinition(style.apply(species[TJBASE[q.species]]), q),
  build(def, q, { createPlant }, options = {}) {
  const t0 = performance.now(), plant = createPlant(def, { seed: q.seed, ...options }), { data } = plant, ms = performance.now() - t0;
  const w = data.wood, l = data.leaves, fr = data.skeleton.leaves, n = fr.length;
  const o = [], d = [], nn = [], sz = [], xyz = (v) => Array.isArray(v) ? v : [v.x, v.y, v.z];
  for (const f of fr) { o.push(...xyz(f.position)); d.push(...xyz(f.direction)); nn.push(...xyz(f.normal)); sz.push(f.size); }
  const summer = def.season?.leafColor?.find((s) => s.t >= 0.2)?.value ?? '#4a7030';
  const m = def.materials, wuv = f32(w.uvs);
  for (let i = 0; i < wuv.length; i += 2) { wuv[i] *= 2; wuv[i + 1] *= 6; } // the library's own BARK_REPEAT
  return { ms, object: plant, objectScale: 1, params: { base: TJBASE[q.species], tree: def.tree, leaves: def.leaves }, vpl: l.positions.length / 3 / n, ipl: l.indices.length / n,
    mats: { bark: 'treejs/' + m.bark.map.replace('realistic/', '').replace('.png', ''), leaf: 'treejs/' + m.leaf.map.replace('realistic/', '').replace('.png', ''), barkTint: m.bark.color, leafTint: summer },
    arrays: { wood_pos: [f32(w.positions), 3], wood_nrm: [f32(w.normals), 3], wood_uv: [wuv, 2], wood_idx: [u32(w.indices), 3],
      leaf_pos: [f32(l.positions), 3], leaf_nrm: [f32(l.normals), 3], leaf_uv: [f32(l.uvs), 2], leaf_idx: [u32(l.indices), 3],
      card_o: [f32(o), 3], card_d: [f32(d), 3], card_n: [f32(nn), 3], card_s: [f32(sz), 1] } };
},
};
