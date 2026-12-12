// Annotated bibliography: entries grouped by relevance tier, filterable by theme and access level.
import { get, $, el, select } from './lib.js'

const B = await get('bibliography.json')
const TIERS = B.tiers, THEMES = B.themes, ACCESS = B.access
const tiles = $('#bib-tiles'), f = $('#bib-filters'), root = $('#bib')
const count = (fn) => B.entries.filter(fn).length
tiles.replaceChildren(...[
  [B.entries.length, 'sources'],
  ...Object.entries(ACCESS).map(([k, a]) => [count((e) => e.access === k), a.label]),
].map(([v, l]) => el('div', { class: 'tile' }, el('div', { class: 'v', text: String(v) }), el('div', { class: 'l', text: l }))))

const th = select(f, 'Theme', [['', 'all themes'], ...Object.entries(THEMES).map(([k, t]) => [k, t])], draw)
const ac = select(f, 'Access', [['', 'any'], ...Object.entries(ACCESS).map(([k, a]) => [k, a.label])], draw)
const q = el('input', { type: 'search', placeholder: 'author, title, word…' })
q.addEventListener('input', draw)
f.append(el('label', {}, 'Search', q))

const badge = (k) => el('span', { class: 'badge b-' + k, title: ACCESS[k].desc, text: ACCESS[k].label })
function entry(e) {
  const cite = el('div', { class: 'cite' })
  cite.append(el('span', { text: `${e.authors} (${e.year}). ` }), el('a', { href: e.url, text: e.title }), el('span', { text: `. ${e.venue}.` }))
  return el('li', { class: 'bib', id: 'b-' + e.key },
    el('div', { class: 'meta' }, badge(e.access), el('span', { class: 'theme', text: THEMES[e.theme] })), cite,
    el('p', {}, el('b', { text: 'What it does. ' }), e.summary),
    el('p', {}, el('b', { text: 'Relevance here. ' }), e.relevance),
    ...(e.caveat ? [el('p', { class: 'note', text: 'Caveat: ' + e.caveat })] : []))
}
function draw() {
  const s = q.value.trim().toLowerCase()
  const keep = B.entries.filter((e) => (!th.value || e.theme === th.value) && (!ac.value || e.access === ac.value) &&
    (!s || [e.authors, e.title, e.venue, e.summary, e.relevance, e.year].join(' ').toLowerCase().includes(s)))
  root.replaceChildren()
  for (const [t, info] of Object.entries(TIERS)) {
    const xs = keep.filter((e) => String(e.tier) === t).sort((a, b) => (a.order ?? 99) - (b.order ?? 99) || (Number(b.year) || 0) - (Number(a.year) || 0))
    if (!xs.length) continue
    root.append(el('h2', { id: 'tier-' + t, text: `${info.label} (${xs.length})` }), el('p', { class: 'note', text: info.desc }), el('ol', { class: 'biblist' }, ...xs.map(entry)))
  }
  if (!root.children.length) root.append(el('p', { class: 'note', text: 'No entries match.' }))
}
draw()
