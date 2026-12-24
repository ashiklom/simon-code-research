import { SPECIES, TOOLS, catalog, describe, el, header, json } from './shared/common.js';
header('results');
const $ = (id) => document.getElementById(id), rows = await catalog(), T = Object.keys(TOOLS), base = rows.filter((r) => r.variant === 'base');
document.head.append(el(`<style>
:root { --mark: #2f7d43; --grid: #e3e3da; } @media (prefers-color-scheme: dark) { :root { --mark: #5fae70; --grid: #363c32; } }
.strip { position: relative; background: var(--panel); border: 1px solid var(--line); border-radius: 10px; padding: 14px; } .strip svg { display: block; width: 100%; height: auto; overflow: visible; } .strip text { fill: var(--ink2); font-size: 13px; } .strip text.name { fill: var(--ink); font-size: 14px; } .strip circle { fill: var(--mark); stroke: var(--panel); stroke-width: 1.5; } .strip circle.on { stroke: var(--ink); } .strip .med { stroke: var(--ink); stroke-width: 2.5; stroke-linecap: round; } .strip .g { stroke: var(--grid); }
.tip { position: absolute; pointer-events: none; background: var(--panel); border: 1px solid var(--line); border-radius: 7px; padding: 5px 9px; font-size: 13px; box-shadow: 0 2px 10px #0003; max-width: 240px; display: none; } .tip b { display: block; font-size: 15px; }
</style>`));
const median = (v) => { const s = [...v].sort((a, b) => a - b), m = s.length >> 1; return s.length % 2 ? s[m] : (s[m - 1] + s[m]) / 2; };
const pct = (v, d = 1) => `${(v * 100).toFixed(d)}%`, ms = (v) => (v < 1000 ? `${Math.round(v)} ms` : `${(v / 1000).toFixed(1)} s`);

function strip(host, data, value, { ticks, fmt, scale, label }) {
  const W = 900, L = 140, R = 24, rh = 40, H = T.length * rh + 44, x = (v) => L + scale(v) * (W - L - R), NS = 'http://www.w3.org/2000/svg';
  const n = (t, a, s) => { const e = document.createElementNS(NS, t); for (const k in a) e.setAttribute(k, a[k]); if (s != null) e.textContent = s; svg.append(e); return e; };
  const svg = document.createElementNS(NS, 'svg'); svg.setAttribute('viewBox', `0 0 ${W} ${H}`); svg.setAttribute('role', 'img'); svg.setAttribute('aria-label', label); const box = el('<div class="strip"></div>'), tip = el('<div class="tip"></div>'); box.append(svg, tip); host.append(box);
  for (const t of ticks) { n('line', { class: 'g', x1: x(t), x2: x(t), y1: 6, y2: H - 30 }); n('text', { x: x(t), y: H - 10, 'text-anchor': 'middle' }, fmt(t)); }
  const pts = [];
  T.forEach((k, i) => {
    const y = i * rh + 28, d = data.filter((r) => r.tool === k); n('text', { class: 'name', x: 0, y: y + 5 }, TOOLS[k].name);
    d.forEach((r, j) => { const cx = x(value(r)), cy = y + (((j * 0.618034) % 1) - 0.5) * 20; pts.push({ r, cx, cy, c: n('circle', { cx, cy, r: 4.5 }) }); });
    const m = x(median(d.map(value))); n('line', { class: 'med', x1: m, x2: m, y1: y - 14, y2: y + 14 });
  });
  const off = () => { tip.style.display = 'none'; svg.querySelector('.on')?.classList.remove('on'); };
  svg.onpointermove = (e) => { // nearest point within reach
    const b = svg.getBoundingClientRect(), k = W / b.width, px = (e.clientX - b.left) * k, py = (e.clientY - b.top) * k, p = pts.reduce((a, q) => { const d = Math.hypot(q.cx - px, q.cy - py); return d < a.d ? { d, q } : a; }, { d: 24, q: null }).q; off(); if (!p) return;
    p.c.classList.add('on'); const s = document.createElement('b'); s.textContent = fmt(value(p.r), true); tip.replaceChildren(s, `${TOOLS[p.r.tool].name}: ${describe(p.r)}`); tip.style.display = 'block'; const o = box.getBoundingClientRect(); tip.style.left = `${Math.min(e.clientX - o.left + 14, o.width - 250)}px`; tip.style.top = `${e.clientY - o.top + 14}px`;
  }; svg.onpointerleave = off;
}
const table = (id, head, body, num = 1) => { $(id).innerHTML = `<table><tr>${head.map((h, i) => `<th${i >= num ? ' class="n"' : ''}>${h}</th>`).join('')}</tr>${body.map((r) => `<tr>${r.map((c, i) => `<td${i >= num ? ' class="n"' : ''}${i && i < 9 && num === 1 ? ' style="white-space:nowrap"' : ''}>${c}</td>`).join('')}</tr>`).join('')}</table>`; };

const worst = (r) => Math.max(...['H', 'dbh', 'cd'].map((k) => Math.abs(r.fit_error[k]))), near = rows.filter((r) => worst(r) < 0.02).length;
strip($('c-fit'), rows, worst, { ticks: [0, 0.05, 0.1, 0.15], fmt: (v, full) => pct(v, full ? 1 : 0), scale: (v) => v / 0.16, label: 'Strip plot of fitting error by tool; the table below has the summary values' });
$('fit-note').textContent = `The bar marks the median. ${near} of ${rows.length} trees were within 2% on all three.`;
table('t-fit', ['Tool', 'Median error before stretching', 'Trees within 2%', 'Mean rounds', 'Largest stretch', 'Largest DBH error left', 'Largest crown-base error left'], T.map((t) => { const r = rows.filter((x) => x.tool === t); return [TOOLS[t].name, pct(median(r.map(worst))), `${r.filter((x) => worst(x) < 0.02).length} of ${r.length}`, (r.reduce((a, x) => a + x.iterations, 0) / r.length).toFixed(1), pct(Math.max(...r.flatMap((x) => [Math.abs(x.scale.xz - 1), Math.abs(x.scale.y - 1)])), 0), pct(Math.max(...r.map((x) => Math.abs(x.error.dbh)))), pct(Math.max(...r.map((x) => Math.abs(x.error.cb))))]; }));

const lo = Math.log10(0.8), hi = Math.log10(6000);
strip($('c-ms'), base, (r) => r.gen_ms, { ticks: [1, 10, 100, 1000], fmt: (v, full) => (!full && v >= 1000 ? `${v / 1000} s` : ms(v)), scale: (v) => (Math.log10(Math.max(0.8, v)) - lo) / (hi - lo), label: 'Strip plot of generation time by tool on a log scale; the table below has the medians for mature trees' });

const mature = base.filter((r) => r.stage === 'mature'), mb = (r, m) => r.bytes[m].reduce((a, b) => a + b) / 1e6;
table('t-size', ['Tool', 'Time', 'Leaves or sprays', 'Triangles from the tool', 'Triangles in the finest tile', 'Tiles, own materials', 'Tiles, shared materials'], T.map((t) => { const r = mature.filter((x) => x.tool === t), M = (f) => median(r.map(f)); return [TOOLS[t].name, ms(M((x) => x.gen_ms)), Math.round(M((x) => x.raw.leaves)).toLocaleString(), Math.round(M((x) => x.raw.wood_tris + x.raw.leaf_tris)).toLocaleString(), Math.round(M((x) => x.tris.native[0])).toLocaleString(), `${M((x) => mb(x, 'native')).toFixed(1)} MB`, `${M((x) => mb(x, 'shared')).toFixed(1)} MB`]; }));

table('t-look', ['Tool', 'Works well', 'Falls short'], [
  ['ez-tree', 'Full, natural crowns with good bark and leaf pictures. Very little setup.', 'Branch starts are random, which leaves gaps, most visibly in the red oaks. No real whorls, so the pine is a cone of foliage. Only four leaf types.'],
  ['SeedThree', 'The most convincing leaves and bark, and real presets for Norway and red maple.', 'Side branches are thin, so winter crowns look weak. Its pine leaves look too dark and broad for white pine.'],
  ['Casmo tree.js', 'The best winter silhouettes for the maples, and a crown outline you can draw directly. Seasons and wind are built in.', 'Crowns are very regular, almost clipped. The mature pine is thin.'],
  ['Sapling Tree Gen', 'Good broadleaf clusters and irregular, believable maples.', 'The pin oak comes out round, because its lower limbs do not droop enough. Oak leaves are yellowish.'],
  ['tree-gen', 'The clearest species habits: the best pin oak and the only pine with proper whorls.', 'Leaves are plain polygons with no texture, and branching is rather straight.'],
  ['Modular Tree', 'One continuous mesh, so branches join smoothly instead of poking into each other. The quickest to grow.', 'Crowns tend to lean or bunch to one side. Used here without textures. A bare leader shows on young trees.'],
  ['L-Py', 'Strong limbs and good winter structure. Everything can be changed.', 'You write the tree yourself. Mine is open, with visible gaps between limbs.'],
  ['Helios', 'Quick, with textured leaves and bark. Built for light and physiology models.', 'Side branches are thinnest of all, so winter trees look like poles. Leaves sit in tight rows, and the maples are bright green.'],
].map((r) => [`<b>${r[0]}</b>`, ...r.slice(1)]), 9);

const id = new Map(rows.map((r) => [r.id, r])), sg = (a, b) => { const v = Math.round((b / a - 1) * 100); return `${v > 0 ? '+' : v < 0 ? '−' : ''}${Math.abs(v)}%`; };
table('t-dbh', ['Mature tree', 'DBH', 'Height, survey', 'Height, estimated', 'Difference', 'Crown, survey', 'Crown, estimated', 'Difference'], Object.keys(SPECIES).map((s) => { const a = id.get(`${s}-mature-eztree-base`).target, b = id.get(`${s}-mature-eztree-dbhonly`).target; return [SPECIES[s][0], `${(a.dbh * 100).toFixed(0)} cm`, `${a.H.toFixed(1)} m`, `${b.H.toFixed(1)} m`, sg(a.H, b.H), `${a.cd.toFixed(1)} m`, `${b.cd.toFixed(1)} m`, sg(a.cd, b.cd)]; }));
$('refs').innerHTML = Object.values(SPECIES).map(([c, l]) => `<li>${c}: <a href="https://commons.wikimedia.org/wiki/Category:${l.replace(' ', '_')}">Commons</a>, <a href="https://gobotany.nativeplanttrust.org/species/${l.toLowerCase().replace(' ', '/')}/">Go Botany</a></li>`).join('');
const v = await json('./results/validation.json'); $('val').textContent = `All ${v.tilesets} tilesets and their ${v.glbs.toLocaleString()} GLB files pass the 3D Tiles and Khronos glTF validators with ${v.errors} errors. The validators cannot look inside the mesh-compression and metadata extensions; CesiumJS reading them is the test for those.`;
