import './style.css';

export const DATA = (import.meta.env.VITE_DATA_BASE || './data').replace(/\/$/, '');
export const TOOLS = {
  eztree: { name: 'ez-tree', kind: 'JavaScript' }, seedthree: { name: 'SeedThree', kind: 'JavaScript' }, treejs: { name: 'Casmo tree.js', kind: 'JavaScript' },
  sapling: { name: 'Sapling Tree Gen', kind: 'Blender' }, treegen: { name: 'tree-gen', kind: 'Blender' }, mtree: { name: 'Modular Tree', kind: 'Blender' },
  lpy: { name: 'L-Py', kind: 'Scientific' }, helios: { name: 'Helios', kind: 'Scientific' },
};
export const SPECIES = { ACPL: ['Norway maple', 'Acer platanoides'], QUPA: ['Pin oak', 'Quercus palustris'], GLTR: ['Honeylocust', 'Gleditsia triacanthos'], ACRU: ['Red maple', 'Acer rubrum'], QURU: ['Northern red oak', 'Quercus rubra'], PIST: ['Eastern white pine', 'Pinus strobus'] };
export const STAGES = { juvenile: 'Juvenile', mid: 'Mid-size', mature: 'Mature' };
export const VARIANTS = { base: 'Fitted baseline', seed: 'Different seed', sparse: 'Sparse branching', dense: 'Dense branching', dbhonly: 'DBH and species only' };
export const ROWS = [['juvenile', 'base'], ['mid', 'base'], ['mature', 'base'], ['mature', 'seed'], ['mature', 'sparse'], ['mature', 'dense'], ['mature', 'dbhonly']];

const PAGES = [['index', 'Overview'], ['tools', 'Tools'], ['catalog', 'Catalog'], ['compare', 'Compare in 3D'], ['play-eztree', 'Play: ez-tree'], ['play-seedthree', 'Play: SeedThree'], ['play-treejs', 'Play: tree.js'], ['results', 'Results']];
export function header(current) {
  const h = document.createElement('header'); h.className = 'top';
  h.innerHTML = `<b><a href="./index.html">Procedural tree models</a></b><nav aria-label="Pages">${PAGES.map(([p, t]) => `<a href="./${p}.html"${p === current ? ' aria-current="page"' : ''}>${t}</a>`).join('')}</nav>`;
  document.body.prepend(h);
}
export const el = (html) => { const t = document.createElement('template'); t.innerHTML = html.trim(); return t.content.firstElementChild; };
export const esc = (s) => String(s).replace(/[&<>"]/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' })[c]);
export const json = async (u) => { const r = await fetch(u); if (!r.ok) throw new Error(`${u}: ${r.status}`); return r.json(); };
export const catalog = () => json('./results/catalog.json');
export const options = (o, sel) => Object.entries(o).map(([k, v]) => `<option value="${k}"${k === sel ? ' selected' : ''}>${Array.isArray(v) ? v[0] : v.name ?? v}</option>`).join('');
export const thumbStyle = (r, view) => { // the sheets hold 8 tools across and 7 rows down
  const c = Object.keys(TOOLS).indexOf(r.tool), y = ROWS.findIndex(([s, v]) => s === r.stage && v === r.variant);
  return `background-image:url(${DATA}/thumbs/${r.species}-${view}.webp);background-position:${(c / 7) * 100}% ${(y / 6) * 100}%`;
};
export const describe = (r) => `${SPECIES[r.species][0]}, ${STAGES[r.stage].toLowerCase()}${r.variant === 'base' ? '' : `, ${VARIANTS[r.variant].toLowerCase()}`}`;
/** Segmented control; returns {el, set}. */
export function seg(opts, value, onChange, label) {
  const e = el(`<span class="seg" role="group" aria-label="${label}"></span>`), bs = Object.entries(opts).map(([k, t]) => { const b = el(`<button type="button">${t}</button>`); b.onclick = () => { set(k); onChange(k); }; e.append(b); return [k, b]; });
  const set = (v) => bs.forEach(([k, b]) => b.setAttribute('aria-pressed', k === v)); set(value); return { el: e, set };
}
