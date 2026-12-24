// CesiumJS line-up of pre-built 3D Tiles trees.
import * as Cesium from 'cesium';
import 'cesium/Build/Cesium/Widgets/widgets.css';
import { DATA, SPECIES, STAGES, TOOLS, VARIANTS, catalog, describe, el, esc, header, options, seg } from './shared/common.js';

header('compare');
const $ = (id) => document.getElementById(id), C3 = Cesium.Cartesian3, HOME = [-72.9273, 41.3083]; // New Haven Green
const rows = await catalog(), byId = new Map(rows.map((r) => [r.id, r]));

// ---------------------------------------------------------------- state, kept in the address bar
const h = new URLSearchParams(location.hash.slice(1));
const S = { by: h.get('by') ?? (h.get('ids') ? 'picked' : 'tool'), species: h.get('species') ?? 'QUPA', stage: h.get('stage') ?? 'mature', variant: h.get('variant') ?? 'base', tool: h.get('tool') ?? 'eztree', ids: (h.get('ids') ?? '').split(',').filter((i) => byId.has(i)).slice(0, 8), mat: h.get('mat') ?? 'native', season: h.get('season') ?? 'summer', dims: h.get('dims') !== '0', shadows: h.get('shadows') !== '0', person: true };
const has = (o, k) => Object.hasOwn(o, k);
if (!has(SPECIES, S.species)) S.species = 'QUPA'; if (!has(STAGES, S.stage)) S.stage = 'mature'; if (!has(VARIANTS, S.variant)) S.variant = 'base'; if (!has(TOOLS, S.tool)) S.tool = 'eztree';
if (!['tool', 'variant', 'size', 'picked'].includes(S.by) || (S.by === 'picked' && !S.ids.length)) S.by = 'tool'; if (S.mat !== 'shared') S.mat = 'native'; if (S.season !== 'winter') S.season = 'summer';
const save = () => { const p = new URLSearchParams({ by: S.by, mat: S.mat, season: S.season }); if (S.by === 'picked') p.set('ids', S.ids.join(',')); else { p.set('species', S.species); if (S.by !== 'size') p.set('stage', S.stage); if (S.by !== 'variant') p.set('variant', S.variant); if (S.by !== 'tool') p.set('tool', S.tool); } if (!S.dims) p.set('dims', 0); if (!S.shadows) p.set('shadows', 0); history.replaceState(null, '', '#' + p); };
function selection() {
  if (S.by === 'picked') return S.ids.map((i) => ({ r: byId.get(i), label: `${TOOLS[byId.get(i).tool].name}\n${describe(byId.get(i))}` }));
  const get = (tool, stage, variant) => byId.get(`${S.species}-${stage}-${tool}-${variant}`);
  if (S.by === 'variant') return Object.keys(VARIANTS).map((v) => ({ r: get(S.tool, 'mature', v), label: VARIANTS[v] }));
  if (S.by === 'size') return Object.keys(STAGES).map((s) => ({ r: get(S.tool, s, 'base'), label: STAGES[s] }));
  return Object.keys(TOOLS).map((t) => ({ r: get(t, S.stage, S.stage === 'mature' ? S.variant : 'base'), label: TOOLS[t].name }));
}

// ---------------------------------------------------------------- scene
Cesium.Ion.defaultAccessToken = undefined;
const W = new Cesium.CesiumWidget($('scene'), { baseLayer: false, terrainProvider: new Cesium.EllipsoidTerrainProvider(), shadows: S.shadows, contextOptions: { webgl: { alpha: false, preserveDrawingBuffer: /[?&]shot/.test(location.search) } } });
W.useBrowserRecommendedResolution = false; W.resolutionScale = Math.min(1, 2 / devicePixelRatio); // sharp on high-density screens, up to 2x
const scene = W.scene;
scene.globe.baseColor = Cesium.Color.fromCssColorString('#8f9b7c'); scene.globe.showGroundAtmosphere = false; scene.globe.depthTestAgainstTerrain = true; scene.globe.enableLighting = false;
scene.fog.enabled = false; scene.skyAtmosphere.show = false; scene.skyBox.show = false; scene.sun.show = false; scene.moon.show = false; scene.backgroundColor = Cesium.Color.fromCssColorString('#d9e4ec');
scene.highDynamicRange = false; scene.msaaSamples = 4;
W.clock.currentTime = Cesium.JulianDate.fromIso8601('2026-06-21T18:40:00Z'); W.clock.shouldAnimate = false; // early afternoon sun, from the south-west
scene.light = new Cesium.SunLight({ intensity: 3.2 });
const sky = () => new Cesium.ImageBasedLighting({ imageBasedLightingFactor: new Cesium.Cartesian2(1, 0), sphericalHarmonicCoefficients: [new C3(3, 3.1, 3.2), ...Array(8).fill(C3.ZERO)] }); // even skylight, no reflections
scene.screenSpaceCameraController.minimumZoomDistance = 1; scene.screenSpaceCameraController.enableCollisionDetection = true;
Object.assign(scene.shadowMap, { size: 4096, softShadows: true, darkness: 0.6, maximumDistance: 400 });
const frame = Cesium.Transforms.eastNorthUpToFixedFrame(C3.fromDegrees(...HOME)), at = (e, n, u) => Cesium.Matrix4.multiplyByPoint(frame, new C3(e, n, u), new C3());

let trees = [], extras = [], run = 0, focus = -1;
const styleFor = (r) => new Cesium.Cesium3DTileStyle({ show: S.season === 'winter' && r.species !== 'PIST' ? "${part} === 'wood'" : 'true' });

async function build() {
  const me = ++run, items = selection(); save();
  $('status').textContent = 'Loading trees…';
  const gap = 0.07, w = items.map(({ r }) => Math.max(r.target.cd, r.target.H * 0.22, 2)), total = w.reduce((a, b) => a + b * (1 + gap), 0) + 1.2;
  let x = -total / 2 + 1.2;
  const old = [trees, extras]; const next = [];
  const res = await Promise.allSettled(items.map(({ r }) => Cesium.Cesium3DTileset.fromUrl(`${DATA}/tiles/${r.id}/${S.mat}/tileset.json`, { maximumScreenSpaceError: 5, skipLevelOfDetail: false, environmentMapOptions: { enabled: false }, imageBasedLighting: sky(), shadows: Cesium.ShadowMode.ENABLED })));
  if (me !== run) return res.forEach((t) => t.value?.destroy());
  old.flat().forEach((o) => scene.primitives.remove(o.set ?? o)); trees = []; extras = [];
  const labels = new Cesium.LabelCollection({ scene }), lines = new Cesium.PolylineCollection();
  res.forEach((t, i) => {
    const { r, label } = items[i], cx = x + (w[i] * (1 + gap)) / 2; x += w[i] * (1 + gap);
    labels.add({ position: at(cx, -w[i] * 0.5 - 0.6, 0.15), text: label, font: '600 15px system-ui, sans-serif', fillColor: Cesium.Color.fromCssColorString('#1d231c'), showBackground: true, backgroundColor: Cesium.Color.fromCssColorString('#ffffffd9'), backgroundPadding: new Cesium.Cartesian2(7, 5), horizontalOrigin: Cesium.HorizontalOrigin.CENTER, verticalOrigin: Cesium.VerticalOrigin.TOP, disableDepthTestDistance: Infinity });
    if (S.dims) survey(lines, r.target, cx);
    if (t.status === 'rejected') { next.push(label); return; }
    const set = t.value, root = set.root.transform;
    set.modelMatrix = Cesium.Matrix4.multiply(Cesium.Matrix4.multiply(frame, Cesium.Matrix4.fromTranslation(new C3(cx, 0, 0)), new Cesium.Matrix4()), Cesium.Matrix4.inverseTransformation(root, new Cesium.Matrix4()), new Cesium.Matrix4());
    set.style = styleFor(r); scene.primitives.add(set); trees.push({ set, r, x: cx, w: w[i] });
  });
  extras.push(scene.primitives.add(labels), scene.primitives.add(lines)); person(-total / 2 + 0.6);
  scene._line = { total, H: Math.max(...items.map(({ r }) => r.target.H)) };
  $('status').textContent = next.length ? `Could not load: ${next.join(', ')}` : ''; $('status').classList.toggle('err', !!next.length);
  shadows(); frameAll(); $('info').innerHTML = '';
}

function survey(lines, t, cx) { // the surveyed dimensions, drawn as a wireframe
  const ink = () => Cesium.Material.fromType('Color', { color: Cesium.Color.fromCssColorString('#b3401f').withAlpha(0.6) }), R = t.cd / 2, add = (p, width = 1.5) => lines.add({ positions: p.map((q) => at(cx + q[0], q[1], q[2])), width, material: ink() });
  const ring = (r, z) => Array.from({ length: 49 }, (_, i) => [r * Math.cos((i * Math.PI) / 24), r * Math.sin((i * Math.PI) / 24), z]);
  add(ring(R, t.cb)); add(ring(R, t.H)); for (const [a, b] of [[1, 0], [-1, 0], [0, 1], [0, -1]]) add([[a * R, b * R, t.cb], [a * R, b * R, t.H]], 1);
  add(ring((t.dbh / 2) * 1.04, 1.37), 3); add([[-R, 0, 0], [-R, 0, t.cb]], 1); add([[-R - 0.2, 0, 0], [-R + 0.2, 0, 0]], 1);
}
function person(x) { // 1.8 m tall
  const c = Cesium.ColorGeometryInstanceAttribute.fromColor(Cesium.Color.fromCssColorString('#b3563a')), I = [], fmt = Cesium.PerInstanceColorAppearance.VERTEX_FORMAT;
  const put = (geometry, dx, z) => I.push(new Cesium.GeometryInstance({ geometry, modelMatrix: Cesium.Matrix4.multiply(frame, Cesium.Matrix4.fromTranslation(new C3(x + dx, -1, z)), new Cesium.Matrix4()), attributes: { color: c } }));
  const ball = (a, b, d) => new Cesium.EllipsoidGeometry({ radii: new C3(a, b, d), vertexFormat: fmt }), leg = (r, l) => new Cesium.CylinderGeometry({ length: l, topRadius: r, bottomRadius: r * 0.75, slices: 16, vertexFormat: fmt });
  put(ball(0.1, 0.11, 0.13), 0, 1.67); put(ball(0.21, 0.14, 0.36), 0, 1.17); put(leg(0.085, 0.9), -0.1, 0.45); put(leg(0.085, 0.9), 0.1, 0.45); put(leg(0.05, 0.66), -0.26, 1.1); put(leg(0.05, 0.66), 0.26, 1.1);
  extras.push(scene.primitives.add(new Cesium.Primitive({ geometryInstances: I, appearance: new Cesium.PerInstanceColorAppearance({ translucent: false }), asynchronous: false, shadows: Cesium.ShadowMode.ENABLED })));
}
function shadows() { scene.shadowMap.enabled = S.shadows; }

// ---------------------------------------------------------------- camera
function look(target, range, pitch, heading = 0) {
  scene.camera.lookAt(target, new Cesium.HeadingPitchRange(Cesium.Math.toRadians(heading), Cesium.Math.toRadians(pitch), range)); scene.camera.lookAtTransform(Cesium.Matrix4.IDENTITY);
  scene.shadowMap.maximumDistance = range * 2.2; scene.requestRender();
}
const fov = () => { const f = scene.camera.frustum, a = scene.canvas.clientWidth / scene.canvas.clientHeight, v = a > 1 ? 2 * Math.atan(Math.tan(f.fov / 2) / a) : f.fov; return { v, h: 2 * Math.atan(Math.tan(v / 2) * a) }; };
const fit = (w, h) => { const f = fov(); return Math.max(w / 2 / Math.tan(f.h / 2), h / 2 / Math.tan(f.v / 2)); };
function frameAll() { const { total, H } = scene._line, deep = Math.max(...trees.map((t) => t.w), 3) / 2; focus = -1; look(at(0, 0, H * 0.44), fit(total * 1.04, H * 1.3) + deep, -7); }
function frameOne(i) { focus = (i + trees.length) % trees.length; const t = trees[focus], { H } = t.r.target; look(at(t.x, 0, H * 0.48), fit(t.w * 1.15, H * 1.18) + t.w / 2, -5); info(t.r); }
$('all').onclick = frameAll; $('prev').onclick = () => frameOne(focus < 0 ? trees.length - 1 : focus - 1); $('next').onclick = () => frameOne(focus + 1);
$('under').onclick = () => { const t = trees[Math.max(0, focus)]; if (!t) return; const { H, cd } = t.r.target; scene.camera.setView({ destination: at(t.x - cd * 0.35, -cd * 0.75 - 1.5, 1.6), orientation: { heading: Cesium.Math.toRadians(28), pitch: Cesium.Math.toRadians(Math.min(50, 20 + H)), roll: 0 } }); scene.shadowMap.maximumDistance = 120; };

// ---------------------------------------------------------------- record of the clicked tree
new Cesium.ScreenSpaceEventHandler(scene.canvas).setInputAction((e) => {
  const p = scene.drillPick(e.position, 6).find((q) => byId.has(q?.getProperty?.('id'))), id = p?.getProperty('id'); if (id) { focus = trees.findIndex((t) => t.r.id === id); info(byId.get(id), p); }
}, Cesium.ScreenSpaceEventType.LEFT_CLICK);
function info(r) {
  const f = (v, d) => v.toFixed(d), t = r.target, m = S.mat === 'shared' ? r.shared : r.model;
  $('info').innerHTML = `<h2>${esc(TOOLS[r.tool].name)}: ${esc(describe(r))}</h2><div class="scroll"><table><tr><th></th><th class="n">Survey</th><th class="n">Model</th></tr>
  <tr><td>Height, m</td><td class="n">${f(t.H, 1)}</td><td class="n">${f(m.H, 1)}</td></tr><tr><td>DBH, cm</td><td class="n">${f(t.dbh * 100, 1)}</td><td class="n">${f(m.dbh * 100, 1)}</td></tr>
  <tr><td>Crown diameter, m</td><td class="n">${f(t.cd, 1)}</td><td class="n">${f(m.cd, 1)}</td></tr><tr><td>Crown base, m</td><td class="n">${f(t.cb, 1)}</td><td class="n">${f(m.cb, 1)}</td></tr></table></div>
  <p class="note">${SPECIES[r.species][1]}, simulated tree ${r.tree_id}. ${r.tris[S.mat][0].toLocaleString()} triangles, ${(r.bytes[S.mat].reduce((a, b) => a + b) / 1e6).toFixed(1)} MB with all three levels of detail.${r.variant === 'dbhonly' ? ' “Survey” here is what the equations give from species and DBH alone.' : ''}</p>`;
}

// ---------------------------------------------------------------- controls
const by = seg({ tool: 'By tool', variant: 'By variant', size: 'By size', ...(S.ids.length && { picked: 'My picks' }) }, S.by, (v) => { S.by = v; pickers(); build(); }, 'Line up'); $('by').append(by.el);
function pickers() {
  const f = { species: ['Species', SPECIES], stage: ['Size', STAGES], tool: ['Tool', TOOLS], variant: ['Variant', VARIANTS] };
  const show = { tool: ['species', 'stage', ...(S.stage === 'mature' ? ['variant'] : [])], variant: ['species', 'tool'], size: ['species', 'tool'], picked: [] }[S.by];
  $('pickers').replaceChildren(...show.map((k) => { const e = el(`<label class="field">${f[k][0]}<select id="p-${k}">${options(f[k][1], S[k])}</select></label>`); e.lastElementChild.onchange = (ev) => { S[k] = ev.target.value; if (k === 'stage') pickers(); build(); }; return e; }));
  if (S.by === 'picked') $('pickers').innerHTML = `<p class="note">${S.ids.length} ${S.ids.length === 1 ? 'tree' : 'trees'} picked in the <a href="./catalog.html">catalog</a>.</p>`;
}
pickers();
$('mat').append(seg({ native: 'Tool’s own materials', shared: 'Shared' }, S.mat, (v) => { S.mat = v; build(); }, 'Materials').el);
$('season').append(seg({ summer: 'Summer', winter: 'Winter' }, S.season, (v) => { S.season = v; save(); trees.forEach((t) => { t.set.style = styleFor(t.r); }); }, 'Season').el);
for (const [k, t] of [['dims', 'Surveyed dimensions'], ['shadows', 'Shadows']]) { const e = el(`<label><input type="checkbox" id="c-${k}"${S[k] ? ' checked' : ''}> ${t}</label>`); e.firstElementChild.onchange = (ev) => { S[k] = ev.target.checked; if (k === 'shadows') { save(); shadows(); } else { const c = scene.camera, keep = [c.positionWC.clone(), c.directionWC.clone(), c.upWC.clone()]; build().then(() => c.setView({ destination: keep[0], orientation: { direction: keep[1], up: keep[2] } })); } }; $('checks').append(e); }
window.__ready = () => trees.length > 0 && trees.every((t) => t.set.tilesLoaded); window.__scene = scene;
await build();
