import { ROWS, SPECIES, STAGES, TOOLS, VARIANTS, catalog, describe, el, esc, header, json, seg, thumbStyle } from './shared/common.js';

header('catalog');
const $ = (id) => document.getElementById(id), rows = await catalog(), byId = new Map(rows.map((r) => [r.id, r]));
const h = new URLSearchParams(location.hash.slice(1)), F = { species: h.get('species') ?? '', size: h.get('size') ?? 'mature', variant: h.get('variant') ?? 'base', tool: h.get('tool') ?? '', view: h.get('view') ?? 'native' };
let picks = JSON.parse(sessionStorage.getItem('picks') ?? '[]').filter((i) => byId.has(i));
document.head.append(el(`<style>
.row { display: grid; gap: 8px; margin: 0 0 18px; } .row h2 { grid-column: 1 / -1; font-size: 16.5px; margin: 6px 0 0; position: sticky; left: 0; width: max-content; }
.cell { min-width: 0; font-size: 13.5px; } .cell > button { display: block; width: 100%; padding: 0; border: 0; background: none; } .cell > button:hover .thumb { outline: 2px solid var(--accent); } .cell label { display: flex; gap: 6px; align-items: center; margin-top: 3px; } .cell.on .thumb { outline: 3px solid var(--accent); }
#bar { position: sticky; bottom: 0; display: none; gap: 10px; align-items: center; flex-wrap: wrap; background: var(--panel); border: 1px solid var(--line); border-radius: 10px; padding: 10px 14px; box-shadow: 0 -2px 14px #0002; } #bar.on { display: flex; }
dialog { background: var(--panel); color: var(--ink); border: 1px solid var(--line); border-radius: 12px; width: min(900px, 94vw); max-height: 90vh; padding: 18px 20px; } dialog::backdrop { background: #0007; } .det { display: grid; grid-template-columns: repeat(auto-fit, minmax(270px, 1fr)); gap: 18px; } pre { font-size: 12.5px; overflow: auto; max-height: 260px; background: var(--plate); padding: 10px; border-radius: 6px; }
</style>`));

const sel = (k, label, opts) => { const e = el(`<label>${label}<select id="f-${k}">${Object.entries(opts).map(([v, t]) => `<option value="${v}"${v === F[k] ? ' selected' : ''}>${t}</option>`).join('')}</select></label>`); e.lastElementChild.onchange = (x) => { F[k] = x.target.value; draw(); }; return e; };
const names = (o) => Object.fromEntries(Object.entries(o).map(([k, v]) => [k, Array.isArray(v) ? v[0] : v.name ?? v]));
$('filters').append(sel('species', 'Species', { '': 'All species', ...names(SPECIES) }), sel('size', 'Size', { '': 'All sizes', ...STAGES }), sel('variant', 'Variant (mature trees)', { '': 'All variants', ...VARIANTS }), sel('tool', 'Tool', { '': 'All tools', JavaScript: 'JavaScript tools', Blender: 'Blender tools', Scientific: 'Scientific tools', ...names(TOOLS) }), (() => { const e = el('<div class="field">Show</div>'); e.append(seg({ native: 'Own materials', shared: 'Shared', winter: 'Winter' }, F.view, (v) => { F.view = v; draw(); }, 'Materials and season').el); return e; })());

function draw() {
  history.replaceState(null, '', '#' + new URLSearchParams(F));
  const tools = Object.keys(TOOLS).filter((t) => !F.tool || t === F.tool || TOOLS[t].kind === F.tool); let n = 0; const out = [];
  for (const s of Object.keys(SPECIES)) {
    if (F.species && s !== F.species) continue;
    for (const [st, v] of ROWS) {
      if ((F.size && st !== F.size) || (F.variant && v !== F.variant)) continue;
      const row = el(`<section class="row" style="grid-template-columns:repeat(${tools.length},minmax(130px,${tools.length < 4 ? '300px' : '1fr'}))"></section>`), first = byId.get(`${s}-${st}-${tools[0]}-${v}`), t = first.target;
      row.append(el(`<h2>${describe(first)} <span class="note" style="font-weight:400">DBH ${(t.dbh * 100).toFixed(0)} cm, ${t.H.toFixed(1)} m tall, crown ${t.cd.toFixed(1)} m</span></h2>`));
      for (const k of tools) {
        const r = byId.get(`${s}-${st}-${k}-${v}`), c = el(`<div class="cell"><button aria-label="Details: ${TOOLS[k].name}, ${esc(describe(r))}"><div class="thumb" style="${thumbStyle(r, F.view)}"></div></button><label><input type="checkbox" value="${r.id}"> ${TOOLS[k].name}</label></div>`); n++;
        c.firstElementChild.onclick = () => details(r); const b = c.querySelector('input'); b.onchange = () => { picks = b.checked ? [...picks, r.id] : picks.filter((i) => i !== r.id); bar(); }; row.append(c);
      }
      out.push(row);
    }
  }
  $('grid').replaceChildren(...out); $('count').textContent = n ? `${n} trees shown` : 'No trees match: variants exist only for mature trees. Set the variant to “Fitted baseline”.'; bar();
}
function bar() {
  sessionStorage.setItem('picks', JSON.stringify(picks)); const full = picks.length >= 8;
  for (const b of document.querySelectorAll('.cell input')) { b.checked = picks.includes(b.value); b.disabled = full && !b.checked; b.closest('.cell').classList.toggle('on', b.checked); }
  $('bar').className = picks.length ? 'on' : ''; if (!picks.length) return;
  $('bar').innerHTML = `<span>${picks.length} of 8 picked: ${picks.map((i) => `${TOOLS[byId.get(i).tool].name} ${esc(describe(byId.get(i)).toLowerCase())}`).join('; ')}</span><a class="btn main" href="./compare.html#${new URLSearchParams({ by: 'picked', ids: picks.join(','), mat: F.view === 'native' ? 'native' : 'shared', season: F.view === 'winter' ? 'winter' : 'summer' })}">Compare in 3D</a><button id="clear">Clear</button>`; $('clear').onclick = () => { picks = []; bar(); };
}
const params = {};
async function details(r) {
  const d = $('dlg'), t = r.target, f = (v, n) => v.toFixed(n), pc = (v) => `${v >= 0.0005 ? '+' : v <= -0.0005 ? '−' : ''}${Math.abs(v * 100).toFixed(1)}%`, row = (n, k, m, u) => `<tr><td>${n}</td><td class="n">${f(t[k] * m, 1)} ${u}</td><td class="n">${pc(r.fit_error[k])}</td><td class="n">${pc(r.error[k])}</td></tr>`;
  d.innerHTML = `<div style="display:flex;justify-content:space-between;gap:12px"><h2 style="margin:0 0 10px">${TOOLS[r.tool].name}: ${esc(describe(r))}</h2><button id="x" style="align-self:start">Close</button></div><div class="det"><div><div class="thumb" style="${thumbStyle(r, F.view)}"></div></div><div>
  <p class="note" style="margin-top:0">Simulated tree ${r.tree_id}, <i>${SPECIES[r.species][1]}</i></p><div class="scroll"><table><tr><th></th><th class="n">${r.variant === 'dbhonly' ? 'Estimated from DBH' : 'Survey'}</th><th class="n">Error as built</th><th class="n">After stretching</th></tr>${row('Height', 'H', 1, 'm')}${row('DBH', 'dbh', 100, 'cm')}${row('Crown diameter', 'cd', 1, 'm')}${row('Crown base*', 'cb', 1, 'm')}</table></div><p class="note">*Crown-base error is a share of tree height.</p>
  <p>Stretched ${f(r.scale.xz, 2)}× in width, ${f(r.scale.y, 2)}× in height. Built by the tool in ${r.gen_ms < 1000 ? Math.round(r.gen_ms) + ' ms' : f(r.gen_ms / 1000, 1) + ' s'} with ${(r.raw.wood_tris + r.raw.leaf_tris).toLocaleString()} triangles and ${r.raw.leaves.toLocaleString()} leaves or sprays.</p><p><a class="btn main" href="./compare.html#by=picked&ids=${r.id}">Open in 3D</a></p></div></div><h3>Parameters passed to ${TOOLS[r.tool].name}</h3><pre id="pp">Loading…</pre>`;
  $('x').onclick = () => d.close(); d.showModal();
  try { const p = (await (params[r.species] ??= json(`./results/params/${r.species}.json`)))[r.id]; $('pp').textContent = JSON.stringify(p, (k, v) => (Array.isArray(v) && v.every((x) => typeof x !== 'object' || x === null) ? '[' + v.join(', ') + ']' : v), 1).replace(/"/g, ''); } catch (e) { $('pp').textContent = `Could not load: ${e.message}`; }
}
draw();
