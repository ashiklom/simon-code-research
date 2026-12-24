// Shared by the three playgrounds: survey form, fitting, parameter panel, scene, export, shareable link.
import { DATA, SPECIES, STAGES, TOOLS, el, esc, header, json, options } from '../shared/common.js';
import habits from '../../../src/ptm/habits.json';
import * as GEN from '../../../js/generators.mjs';
import { fit, measure } from '../../../js/measure.mjs';

const get = (o, p) => p.split('.').reduce((a, k) => a?.[k], o);
const put = (o, p, v) => { const k = p.split('.'), l = k.pop(), t = k.reduce((a, x) => a?.[x], o); if (t && l in t) t[l] = v; };

/**
 * tool: key; THREE, OrbitControls, GLTFExporter: the page's own three.js; renderer(): renderer; lib(ctx): what the generator needs;
 * controls: [folder, [[path, label, min, max, step] | [path, label, {options}] | [path, label, 'color']]]; live: sliders that need no regeneration;
 * winter(object, on); frame(object, seconds, live); prepare(object); about: html
 */
export async function play({ tool, THREE, OrbitControls, GLTFExporter, renderer, lib, controls, live = [], winter, frame = () => {}, prepare = (o) => o, sky = 2.3, about }) {
  header(`play-${tool}`); document.body.classList.add('app');
  const gen = GEN[tool], name = TOOLS[tool].name;
  document.body.append(el(`<div class="stage"><aside class="side"><h1>${name} playground</h1><p class="note">${about}</p>
    <h2>Survey record</h2><label class="field">Load a simulated tree<select id="spec"><option value="">Custom</option></select></label>
    <div style="display:grid;grid-template-columns:1fr 1fr;gap:8px;margin-top:8px"><label class="field">Species<select id="species">${options(SPECIES)}</select></label><label class="field">Size class<select id="stage">${options(STAGES)}</select></label>
      <label class="field">DBH, cm<input type="number" id="dbh" min="2" max="200" step="0.5"></label><label class="field">Height, m<input type="number" id="H" min="2" max="45" step="0.1"></label>
      <label class="field">Crown diameter, m<input type="number" id="cd" min="0.8" max="35" step="0.1"></label><label class="field">Crown base, m<input type="number" id="cb" min="0" max="25" step="0.1"></label>
      <label class="field">Seed<input type="number" id="seed" min="1" max="99999" step="1"></label><button id="reseed" style="align-self:end">New seed</button></div>
    <div id="meas" aria-live="polite"></div>
    <div class="row"><label><input type="checkbox" id="exact" checked> Stretch to match exactly</label></div>
    <h2>Show</h2><div class="row"><label><input type="checkbox" id="dims" checked> Surveyed dimensions</label>${winter ? '<label><input type="checkbox" id="winter"> No leaves</label>' : ''}</div><div id="live"></div>
    <div class="row"><button id="glb" class="main">Export GLB</button><button id="share">Copy link</button></div>
    <h2>${name} parameters</h2><p class="note" id="edits"></p><div id="params"></div></aside>
    <section class="view" aria-label="3D scene"><div class="scene" id="scene"></div><div class="status" role="status" id="status">Loading…</div></section></div>`));
  const $ = (id) => document.getElementById(id), status = (t, bad) => { $('status').textContent = t; $('status').classList.toggle('err', !!bad); };

  // ---------------------------------------------------------------- state
  const specs = await json('./results/specimens.json'), hash = new URLSearchParams(location.hash.slice(1));
  const S = { species: 'QUPA', stage: 'mid', seed: 1, dbh: 30, H: 14, cd: 8, cb: 2.5, edits: {}, live: Object.fromEntries(live.map(([k, , , , , v]) => [k, v])) };
  const load = (r) => Object.assign(S, { species: r.species_code, stage: r.size_class, dbh: r.dbh_cm, H: r.height_m, cd: r.crown_diameter_m, cb: r.crown_base_height_m });
  $('spec').append(...specs.map((r) => new Option(`${r.common_name}, ${STAGES[r.size_class].toLowerCase()} (${r.tree_id})`, r.specimen)));
  load(specs.find((r) => r.specimen === 'QUPA-mid')); $('spec').value = 'QUPA-mid';
  const LIMITS = Object.fromEntries(['dbh', 'H', 'cd', 'cb', 'seed'].map((k) => [k, [+$(k).min, +$(k).max]])), num = (k, v) => { const [a, b] = LIMITS[k]; return Number.isFinite(+v) ? Math.min(b, Math.max(a, +v)) : S[k]; };
  if (hash.has('species')) { // a shared link: accept only known keys and finite values
    if (Object.hasOwn(SPECIES, hash.get('species'))) S.species = hash.get('species'); if (Object.hasOwn(STAGES, hash.get('stage'))) S.stage = hash.get('stage');
    for (const k of Object.keys(LIMITS)) if (hash.has(k)) S[k] = num(k, hash.get(k));
    try { const known = new Map(controls.flatMap(([, c]) => c).map((c) => [c[0], c])); for (const [k, v] of Object.entries(JSON.parse(hash.get('edits') ?? '{}'))) { const c = known.get(k); if (c && (typeof c[2] === 'number' ? Number.isFinite(v) && v >= c[2] && v <= c[3] : c[2] === 'color' ? /^#[0-9a-f]{6}$/i.test(v) : Object.values(c[2]).includes(v))) S.edits[k] = v; } } catch { /* ignore a damaged link */ }
    $('spec').value = specs.find((r) => r.species_code === S.species && r.size_class === S.stage && r.dbh_cm === S.dbh && r.height_m === S.H)?.specimen ?? '';
  }
  let linked = null; if (Object.keys(S.edits).length) try { const a = JSON.parse(hash.get('ask')); if (['H', 'dbh', 'cd', 'cb'].every((k) => Number.isFinite(a?.[k]) && a[k] >= 0 && a[k] < 100)) linked = { H: a.H, dbh: a.dbh, cd: a.cd, cb: a.cb }; } catch { /* refit instead */ }
  const link = () => { const p = new URLSearchParams({ species: S.species, stage: S.stage, dbh: S.dbh, H: S.H, cd: S.cd, cb: S.cb, seed: S.seed }); if (Object.keys(S.edits).length) { p.set('edits', JSON.stringify(S.edits)); if (ask) p.set('ask', JSON.stringify(ask)); } /* edits sit on top of this fit */ history.replaceState(null, '', '#' + p); };
  const form = () => { for (const k of ['species', 'stage', 'dbh', 'H', 'cd', 'cb', 'seed']) $(k).value = S[k]; };

  // ---------------------------------------------------------------- scene
  const R = await renderer(), scene = new THREE.Scene(), cam = new THREE.PerspectiveCamera(32, 1, 0.1, 600); scene.background = new THREE.Color('#d9e4ec');
  R.shadowMap.enabled = true; R.shadowMap.type = THREE.PCFShadowMap; R.toneMapping = THREE.ACESFilmicToneMapping; R.toneMappingExposure = 1.05; $('scene').append(R.domElement); R.setPixelRatio(Math.min(2, devicePixelRatio));
  const orbit = new OrbitControls(cam, R.domElement); orbit.enableDamping = true; orbit.maxPolarAngle = 1.62; orbit.minDistance = 0.8; orbit.maxDistance = 220;
  const ground = new THREE.Mesh(new THREE.CircleGeometry(400, 64), new THREE.MeshStandardMaterial({ color: sky > 3 ? '#66705a' : '#8d9a78', roughness: 1 })); ground.rotation.x = -Math.PI / 2; ground.receiveShadow = true; scene.add(ground); scene.fog = new THREE.Fog('#d9e4ec', 120, 390);
  scene.add(new THREE.HemisphereLight('#d6e6ff', '#9a9a78', sky)); const sun = new THREE.DirectionalLight('#fff1d8', 3); sun.castShadow = true; sun.shadow.mapSize.set(2048, 2048); sun.shadow.bias = -0.0006; sun.shadow.normalBias = 0.04; scene.add(sun, sun.target);
  const person = new THREE.Group(), skin = new THREE.MeshStandardMaterial({ color: '#c2553a', roughness: 0.9 }), limb = (g, x, y) => { const q = new THREE.Mesh(g, skin); q.position.set(x, y, 0); q.castShadow = true; person.add(q); }; // 1.8 m tall
  limb(new THREE.SphereGeometry(0.115, 16, 12), 0, 1.685); limb(new THREE.CapsuleGeometry(0.17, 0.36, 4, 12), 0, 1.17); for (const s of [-1, 1]) { limb(new THREE.CapsuleGeometry(0.085, 0.68, 4, 8), s * 0.1, 0.44); limb(new THREE.CapsuleGeometry(0.055, 0.5, 4, 8), s * 0.25, 1.1); } scene.add(person);
  const wire = new THREE.Group(); scene.add(wire);
  function survey() {
    wire.traverse((o) => o.geometry?.dispose()); wire.clear(); const r = S.cd / 2, P = [], ring = (q, y) => { for (let i = 0; i < 48; i++) for (const j of [i, i + 1]) P.push(q * Math.cos((j * Math.PI) / 24), y, q * Math.sin((j * Math.PI) / 24)); };
    ring(r, S.cb); ring(r, S.H); ring(S.dbh / 200 * 1.05, 1.37); for (const [a, b] of [[1, 0], [-1, 0], [0, 1], [0, -1]]) P.push(a * r, S.cb, b * r, a * r, S.H, b * r); P.push(-r, 0, 0, -r, S.cb, 0);
    const g = new THREE.BufferGeometry(); g.setAttribute('position', new THREE.Float32BufferAttribute(P, 3)); wire.add(new THREE.LineSegments(g, new THREE.LineBasicMaterial({ color: '#b3401f' }))); wire.visible = $('dims').checked;
    const D = Math.max(S.H, S.cd) * 1.5; sun.position.set(-0.55 * D, 0.95 * D, 0.7 * D); sun.target.position.set(0, S.H / 2, 0); Object.assign(sun.shadow.camera, { left: -D * 0.55, right: D * 0.55, top: D * 0.55, bottom: -D * 0.55, near: 0.1, far: D * 3 }); sun.shadow.camera.updateProjectionMatrix(); person.position.set(S.cd * 0.32 + 0.5, 0, S.cd * 0.22 + 0.4);
  }
  function view() { const w = Math.max(S.cd * 1.15 / cam.aspect, S.H * 1.12), d = w / 2 / Math.tan((cam.fov * Math.PI) / 360) + S.cd * 0.3; cam.position.set(Math.sin(0.35) * d, S.H * 0.42, Math.cos(0.35) * d); orbit.target.set(0, S.H * 0.48, 0); orbit.update(); }
  const size = () => { const { clientWidth: w, clientHeight: h } = $('scene'); if (!w || !h) return; R.setSize(w, h); cam.aspect = w / h; cam.updateProjectionMatrix(); }; new ResizeObserver(size).observe($('scene')); size();

  // ---------------------------------------------------------------- generate
  const L = await lib({ status }); let shown = null, now = null, ask = null, busy = 0;
  const request = (a) => ({ species: S.species, stage: S.stage, habit: habits[S.species], seed: S.seed, mods: {}, ask: a });
  const params = (a) => { const p = gen.params(request(a), L); for (const [k, v] of Object.entries(S.edits)) put(p, k, typeof v === 'string' && v[0] === '#' && typeof get(p, k) === 'number' ? parseInt(v.slice(1), 16) : v); return p; };
  const drop = (b) => { b?.object?.traverse?.((o) => { o.geometry?.dispose(); }); b?.object?.dispose?.(); };
  const raw = (a) => { const p = params(a), b = gen.build(p, request(a), L, { season: S.live.season, growth: S.live.growth }); b.p = p; b.m = measure(b.arrays); return b; };
  function show(b) {
    if (shown) { scene.remove(shown.holder); drop(shown); }
    const t = { H: S.H, dbh: S.dbh / 100, cd: S.cd, cb: S.cb }, k = $('exact').checked ? [t.cd / b.m.cd, t.H / b.m.H] : [1, 1], holder = new THREE.Group(), obj = prepare(b.object);
    obj.scale.multiplyScalar(b.objectScale); holder.add(obj); holder.scale.set(k[0], k[1], k[0]); holder.traverse((o) => { if (o.isMesh) o.castShadow = o.receiveShadow = true; });
    scene.add(holder); shown = { ...b, holder, obj }; now = { ...b.m, H: b.m.H * k[1], cd: b.m.cd * k[0], dbh: b.m.dbh * k[0], cb: b.m.cb * k[1] }; winter?.(obj, $('winter').checked);
    const f = (v, d) => v.toFixed(d), pct = (x) => { const r = Math.round(x * 100); return (r > 0 ? '+' : r < 0 ? '−' : '') + Math.abs(r) + '%'; }, row = (n, a, b, d) => `<tr><td>${n}</td><td class="n">${f(a, d)}</td><td class="n">${f(b, d)}</td><td class="n${Math.abs(b / a - 1) > 0.05 ? ' err' : ''}">${pct(b / a - 1)}</td></tr>`;
    $('meas').innerHTML = `<table style="margin-top:10px"><tr><th></th><th class="n">Survey</th><th class="n">Model</th><th class="n">Diff.</th></tr>${row('Height, m', t.H, now.H, 1)}${row('DBH, cm', t.dbh * 100, now.dbh * 100, 1)}${row('Crown diameter, m', t.cd, now.cd, 1)}${row('Crown base, m', Math.max(t.cb, 0.01), now.cb, 1)}</table>${$('exact').checked ? `<p class="note">Stretched ${f(k[0], 2)}× in width and ${f(k[1], 2)}× in height.</p>` : ''}`;
    const tris = (b.arrays.wood_idx[0].length + b.arrays.leaf_idx[0].length) / 3; status(`${b.arrays.card_s[0].length.toLocaleString()} leaves, ${Math.round(tris).toLocaleString()} triangles, generated in ${Math.round(b.ms)} ms`);
    panel(b.p); link(); window.__shown = { m: now, tris };
  }
  const pause = () => new Promise((r) => { setTimeout(r, 0); });
  async function refit(reframe) { // find the parameters that reproduce the survey record
    const me = ++busy, t = { H: S.H, dbh: S.dbh / 100, cd: S.cd, cb: S.cb }; let n = 0; survey(); if (reframe) view(); window.__shown = null;
    try {
      const best = await fit(t, (a) => { const b = raw(a); drop(b); return b.m; }, { onStep: async () => { status(`Fitting to the survey, step ${++n}…`); await pause(); if (me !== busy) throw 'stop'; } });
      ask = best.ask; show(raw(ask));
    } catch (e) { if (e !== 'stop') { console.error(e); status(`Could not build this tree: ${e.message}`, true); } }
  }
  function regrow() { busy++; try { show(raw(ask)); } catch (e) { console.error(e); status(`${name} rejected these parameters: ${e.message}`, true); } }
  let timer; const soon = (f, ms = 250) => { clearTimeout(timer); timer = setTimeout(f, ms); };

  // ---------------------------------------------------------------- parameter panel
  const open = new Set([controls[0][0]]);
  function panel(p) {
    if ($('params').contains(document.activeElement) && document.activeElement.type === 'range') return edited(); // do not rebuild under the pointer
    $('params').replaceChildren(...controls.map(([title, list]) => {
      const d = el(`<details style="border-top:1px solid var(--line);padding:6px 0"${open.has(title) ? ' open' : ''}><summary style="cursor:pointer;font-weight:600">${title}</summary></details>`); d.ontoggle = () => { d.open ? open.add(title) : open.delete(title); };
      for (const [path, label, a, b, step] of list) {
        let v = get(p, path); if (v === undefined || v === null) continue; let e, i;
        const set = (x) => { S.edits[path] = x; soon(regrow, 120); };
        if (a === 'color') { if (typeof v === 'number') v = '#' + v.toString(16).padStart(6, '0'); e = el(`<label class="field" style="margin:6px 0">${label}<input type="color" value="${esc(v)}"></label>`); e.lastElementChild.oninput = (x) => set(x.target.value); }
        else if (typeof a === 'object') { e = el(`<label class="field" style="margin:6px 0">${label}<select></select></label>`); i = e.lastElementChild; for (const [t, x] of Object.entries(a)) i.append(new Option(t, JSON.stringify(x), false, x === v)); i.onchange = () => set(JSON.parse(i.value)); }
        else { const s = (x) => +(+x).toPrecision(4); e = el(`<label class="field" style="margin:6px 0"><span style="display:flex;justify-content:space-between">${label}<output>${s(v)}</output></span><input type="range" min="${Math.min(a, v)}" max="${Math.max(b, v)}" step="${step}" style="width:100%"></label>`); i = e.lastElementChild; i.value = v; i.oninput = () => { e.querySelector('output').textContent = s(i.value); set(+i.value); }; }
        d.append(e);
      }
      return d;
    }).filter((d) => d.childElementCount > 1)); edited();
  }
  function edited() {
    const n = Object.keys(S.edits).length; $('edits').innerHTML = n ? `${n} changed by hand. <button id="again">Refit around them</button> <button id="reset">Reset</button>` : 'Set from the survey record. Change any of them and the tree regrows.';
    if (n) { $('again').onclick = () => refit(); $('reset').onclick = () => { S.edits = {}; refit(); }; }
  }

  // ---------------------------------------------------------------- form
  $('spec').onchange = (e) => { const r = specs.find((x) => x.specimen === e.target.value); if (r) { load(r); S.edits = {}; form(); refit(true); } };
  for (const k of ['species', 'stage']) $(k).onchange = (e) => { S[k] = e.target.value; S.edits = {}; $('spec').value = ''; refit(); };
  for (const k of ['dbh', 'H', 'cd', 'cb']) $(k).onchange = (e) => { S[k] = num(k, e.target.value); S.cb = Math.min(S.cb, S.H * 0.7); form(); $('spec').value = ''; refit(k === 'H' || k === 'cd'); };
  $('seed').onchange = (e) => { S.seed = Math.round(num('seed', e.target.value)); form(); refit(); }; $('reseed').onclick = () => { S.seed = 1 + Math.floor(Math.random() * 9999); form(); refit(); };
  $('exact').onchange = regrow; $('dims').onchange = (e) => { wire.visible = e.target.checked; }; if (winter) $('winter').onchange = (e) => winter(shown.obj, e.target.checked);
  for (const [k, label, a, b, step, , fmt = (v) => v] of live) { const e = el(`<label class="field" style="margin:6px 0"><span style="display:flex;justify-content:space-between">${label}<output>${fmt(S.live[k])}</output></span><input type="range" min="${a}" max="${b}" step="${step}" value="${S.live[k]}" id="live-${k}"></label>`); e.lastElementChild.oninput = (x) => { S.live[k] = +x.target.value; e.querySelector('output').textContent = fmt(S.live[k]); }; $('live').append(e); }
  $('share').onclick = async () => { link(); try { await navigator.clipboard.writeText(location.href); status('Link copied'); } catch { status('The link is in the address bar'); } };

  // ---------------------------------------------------------------- export: plain meshes and textures, in metres
  async function exportGlb() {
    const a = shown.arrays, m = shown.mats, k = shown.holder.scale, tl = new THREE.TextureLoader(), root = new THREE.Group(); root.name = `${name} ${SPECIES[S.species][0]}`;
    const map = async (n) => { if (n === 'plain/solid') return null; const t = await tl.loadAsync(`${DATA}/tex/${n}.webp`); t.wrapS = t.wrapT = THREE.RepeatWrapping; t.colorSpace = THREE.SRGBColorSpace; return t; };
    for (const [part, tex, tint] of [['wood', m.bark, m.barkTint], ['leaf', m.leaf, m.leafTint]]) {
      const g = new THREE.BufferGeometry(); g.setAttribute('position', new THREE.BufferAttribute(Float32Array.from(a[part + '_pos'][0]), 3)); g.setAttribute('uv', new THREE.BufferAttribute(a[part + '_uv'][0], 2)); g.setIndex(new THREE.BufferAttribute(a[part + '_idx'][0], 1)); g.scale(k.x, k.y, k.z); g.computeVertexNormals();
      const mat = new THREE.MeshStandardMaterial({ color: tint, roughness: 0.9, map: await map(tex), side: part === 'leaf' ? THREE.DoubleSide : THREE.FrontSide, alphaTest: part === 'leaf' ? 0.4 : 0 }), mesh = new THREE.Mesh(g, mat); mesh.name = part; root.add(mesh);
    }
    root.userData = { simulated: 'survey values entered or simulated, not a measured tree', species: SPECIES[S.species][1], dbh_cm: S.dbh, height_m: S.H, crown_diameter_m: S.cd, seed: S.seed, tool: name };
    return new GLTFExporter().parseAsync(root, { binary: true, maxTextureSize: 1024 });
  }
  $('glb').onclick = async () => { if (!shown) return; status('Exporting…'); try { const b = await exportGlb(), u = URL.createObjectURL(new Blob([b], { type: 'model/gltf-binary' })), d = document.createElement('a'); d.href = u; d.download = `${tool}-${S.species}-${S.seed}.glb`; d.click(); setTimeout(() => URL.revokeObjectURL(u), 5000); status(`Exported ${(b.byteLength / 1e6).toFixed(1)} MB`); } catch (e) { console.error(e); status(`Export failed: ${e.message}`, true); } };

  form(); survey(); view(); const t0 = performance.now();
  R.setAnimationLoop(() => { orbit.update(); if (shown) frame(shown.obj, (performance.now() - t0) / 1000, S.live); R.render(scene, cam); });
  if (linked) { ask = linked; regrow(); } else await refit(true);
}
