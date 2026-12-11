// Shared helpers for the written pages: navigation and tables rendered from ../results/*.json
import './shared/style.css'
import { PAGES } from './shared/pages.js'

const DOCS = [['index', 'Overview'], ['sources', 'Sources & models'], ['lidar', 'Lidar methods'], ['frameworks', 'Frameworks'], ['formats', 'Formats']]
const here = location.pathname.split('/').pop().replace('.html', '') || 'index'
document.querySelector('.doc').insertAdjacentHTML('afterbegin', `<div class="nav topnav">
  ${DOCS.map(([p, t]) => `<a href="./${p}.html" class="${p === here ? 'on' : ''}">${t}</a>`).join('')}
  <span style="flex:1"></span>
  ${PAGES.map(([p, t]) => `<a href="./${p}.html">${t} ▸</a>`).join('')}</div>`)
// Hand-written tables get the same horizontally scrolling wrapper as the ones built by table(),
// so wide tables scroll on phones instead of widening the page
for (const t of document.querySelectorAll('.doc table')) {
  if (t.closest('.tablewrap')) continue
  const w = document.createElement('div')
  w.className = 'tablewrap auto'
  t.before(w)
  w.append(t)
}

export { DATA } from './shared/pages.js'
export const load = (name) => fetch(`./results/${name}.json`).then((r) => r.json())
export const mb = (b) => (b == null ? '–' : b >= 1e6 ? (b / 1e6).toFixed(1) : (b / 1e6).toFixed(2))
export const n = (v, d = 0) => (v == null || Number.isNaN(v) ? '–' : Number(v).toLocaleString('en-US', { minimumFractionDigits: d, maximumFractionDigits: d }))
export const pct = (v) => (v == null ? '–' : `${Math.round(v * 100)}%`)
const esc = (s) => String(s).replace(/[&<>]/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;' }[c]))

// cols: [header, row => value, 'num'?]; cells are escaped unless the value is {html}
export function table(id, cols, rows) {
  const cell = (v) => (v && v.html !== undefined ? v.html : esc(v ?? '–'))
  document.getElementById(id).innerHTML = `<div class="tablewrap"><table><thead><tr>${cols.map(([h, , c]) => `<th class="${c || ''}">${h}</th>`).join('')}</tr></thead>
    <tbody>${rows.map((r) => `<tr>${cols.map(([, f, c]) => `<td class="${c || ''}">${cell(f(r))}</td>`).join('')}</tr>`).join('')}</tbody></table></div>`
}
