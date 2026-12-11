// Sortable table and tooltip helpers for the results pages.
import { h } from './ui.js'

/**
 * columns: [{key, label, fmt?, num?, bar?: max value or true, title?}]
 * opts: {sort, desc, rowClass?(r), limit?}
 */
export function sortableTable(parent, columns, rows, opts = {}) {
  let sortKey = opts.sort ?? columns[0].key
  let desc = opts.desc ?? true
  const wrap = h('div', { class: opts.scroll === false ? 'table-wrap' : 'scroll' })
  parent.append(wrap)
  const val = (r, c) => (c.value ? c.value(r) : r[c.key])
  function render() {
    const c = columns.find((c) => c.key === sortKey)
    const sorted = [...rows].sort((a, b) => {
      const x = val(a, c), y = val(b, c)
      if (x == null && y == null) return 0
      if (x == null) return 1
      if (y == null) return -1
      const s = typeof x === 'string' ? x.localeCompare(y) : x - y
      return desc ? -s : s
    })
    const maxes = {}
    for (const c of columns) if (c.bar) maxes[c.key] = Math.max(...rows.map((r) => (c.barValue ? c.barValue(r) : val(r, c)) ?? 0).filter(isFinite))
    const table = h('table', { class: 'dtable' },
      h('thead', {}, h('tr', {}, columns.map((c) => h('th', {
        class: c.num ? 'num' : '', title: c.title || 'sort',
        onclick: () => { if (sortKey === c.key) desc = !desc; else { sortKey = c.key; desc = !!c.num } render() },
      }, c.label + (c.key === sortKey ? (desc ? ' ▾' : ' ▴') : ''))))),
      h('tbody', {}, sorted.slice(0, opts.limit ?? 5000).map((r) => h('tr', { class: opts.rowClass?.(r) || '' }, columns.map((c) => {
        const v = val(r, c)
        const txt = c.fmt ? c.fmt(v, r) : v ?? '–'
        if (c.bar) {
          const bv = c.barValue ? c.barValue(r) : v
          const w = bv > 0 && maxes[c.key] > 0 ? (c.log ? Math.log1p(bv) / Math.log1p(maxes[c.key]) : bv / maxes[c.key]) : 0
          return h('td', { class: 'num bar' }, h('span', { style: { width: `${(100 * w).toFixed(1)}%` } }), h('b', {}, txt))
        }
        return h('td', { class: c.num ? 'num' : '', title: c.titleFn?.(r) }, txt)
      })))),
    )
    wrap.innerHTML = ''
    wrap.append(table)
  }
  render()
  return { update(newRows) { rows = newRows; render() } }
}

let tipEl = null
const hideTip = () => { if (tipEl) tipEl.style.display = 'none' }
export function tip(html, ev) {
  if (!tipEl) {
    tipEl = h('div', { class: 'tip' })
    document.body.append(tipEl)
    // On touch screens a tap fires mousemove but no mouseleave follows (and a tap that re-renders the
    // table removes the cell), so the tip would stay forever. Hide it when a new touch starts (the
    // tapped element's own mousemove then shows its tip again) and on any scroll.
    addEventListener('pointerdown', (e) => { if (e.pointerType !== 'mouse') hideTip() }, true)
    addEventListener('scroll', hideTip, { capture: true, passive: true })
  }
  if (html == null) { hideTip(); return }
  tipEl.innerHTML = html
  tipEl.style.display = 'block'
  const pad = 14
  const r = tipEl.getBoundingClientRect()
  let x = ev.clientX + pad, y = ev.clientY + pad
  if (x + r.width > innerWidth - 4) x = ev.clientX - r.width - pad
  if (y + r.height > innerHeight - 4) y = ev.clientY - r.height - pad
  // keep it on screen (narrow viewports: neither side of the pointer may have room)
  x = Math.max(4, Math.min(x, innerWidth - r.width - 4))
  y = Math.max(4, y)
  tipEl.style.left = x + 'px'
  tipEl.style.top = y + 'px'
}

export const esc = (s) => String(s ?? '').replace(/[&<>"]/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' })[c])

/** Sequential colour step 0..7 for value v on a log scale between lo and hi. */
export function seqStep(v, lo, hi) {
  if (v == null || !(v > 0)) return null
  const t = hi > lo ? (Math.log(v) - Math.log(lo)) / (Math.log(hi) - Math.log(lo)) : 1
  return Math.max(0, Math.min(7, Math.round(t * 7)))
}
export function seqStyle(step) {
  if (step == null) return {}
  const dark = matchMedia('(prefers-color-scheme: dark)').matches
  const color = dark ? (step <= 4 ? '#e6edf3' : '#0d1117') : (step >= 4 ? '#ffffff' : '#1f2328')
  return { background: `var(--seq-${step})`, color }
}
