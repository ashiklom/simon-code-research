// Shared helpers, vendored from partial-chunk-reads/site/src/lib.js (dsLabel changed for this experiment).
import * as d3 from 'd3'
import './style.css'

export const base = import.meta.env.BASE_URL + 'data/'
export const get = (f) => fetch(base + f).then((r) => { if (!r.ok) throw new Error(f + ' ' + r.status); return r.json() })
export const $ = (s) => document.querySelector(s)
export const el = (tag, attrs = {}, ...kids) => {
  const e = document.createElement(tag)
  for (const [k, v] of Object.entries(attrs)) { if (k === 'class') e.className = v; else if (k === 'text') e.textContent = v; else e.setAttribute(k, v) }
  for (const k of kids) e.append(k)
  return e
}
export const fmtBytes = (n) => (n >= 1e6 ? (n / 1e6).toFixed(n >= 1e7 ? 0 : 1) + ' MB' : n >= 1e3 ? (n / 1e3).toFixed(n >= 1e4 ? 0 : 1) + ' KB' : Math.round(n) + ' B')
export const fmtPct = (x) => (x == null ? '–' : x >= 0.1 ? (100 * x).toFixed(0) + '%' : x >= 0.01 ? (100 * x).toFixed(1) + '%' : x === 0 ? '0%' : (100 * x).toPrecision(2) + '%')
export const fmtG = (x, n = 2) => (x == null || Number.isNaN(x) ? '–' : x === 0 ? '0' : Math.abs(x) >= 0.01 && Math.abs(x) < 10000 ? String(+x.toPrecision(n)) : x.toExponential(1))
export const fmtMs = (s) => (s == null ? '–' : s >= 1 ? s.toFixed(2) + ' s' : (1000 * s).toFixed(0) + ' ms')
export const fmtX = (x, d = 2) => (x == null ? '–' : x.toFixed(d) + '×')
export const dsLabel = (d) => d.replace(/^real_/, 'real: ').replace(/^sim_/, 'sim: ').replace(/^wc_/, 'worst case: ').replaceAll('_', ' ')
export const SERIES = ['var(--c1)', 'var(--c2)', 'var(--c3)', 'var(--c4)', 'var(--c5)', 'var(--c6)']

const tip = $('#tip')
export function showTip(ev, rows, title) {
  tip.replaceChildren()
  if (title) tip.append(el('div', {}, el('b', { text: title })))
  for (const [k, v] of rows) { const d = el('div'); d.append(el('b', { text: v }), el('span', { class: 's', text: '  ' + k })); tip.append(d) }
  tip.style.display = 'block'
  const w = tip.offsetWidth, h = tip.offsetHeight
  tip.style.left = Math.min(window.innerWidth - w - 8, ev.clientX + 14) + 'px'
  tip.style.top = Math.max(8, Math.min(window.innerHeight - h - 8, ev.clientY + 14)) + 'px'
}
export const hideTip = () => { tip.style.display = 'none' }

export function select(parent, label, options, onchange, value) {
  const s = el('select')
  for (const o of options) { const [v, t] = Array.isArray(o) ? o : [o, o]; s.append(el('option', { value: v, text: t })) }
  if (value != null) s.value = value
  s.addEventListener('change', onchange)
  parent.append(el('label', {}, label, s))
  return s
}
export function table(parent, cols, rows) {
  const t = el('table'), hr = el('tr')
  for (const c of cols) hr.append(el('th', { class: c.num ? 'num' : '', text: c.label }))
  t.append(el('thead', {}, hr))
  const tb = el('tbody')
  for (const r of rows) {
    const tr = el('tr')
    for (const c of cols) { const v = c.get(r); const td = el('td', { class: c.num ? 'num' : '' }); if (v instanceof Node) td.append(v); else td.textContent = v ?? '–'; tr.append(td) }
    tb.append(tr)
  }
  t.append(tb)
  parent.replaceChildren(t)
}
export function legend(parent, items) {
  parent.replaceChildren(...items.map(({ label, color, dash, dot }) => {
    const s = el('span')
    const k = el('span', { style: dot ? `display:inline-block;width:10px;height:10px;border-radius:50%;background:${color};margin-right:6px` : `display:inline-block;width:18px;height:0;border-top:2px ${dash ? 'dashed' : 'solid'} ${color};margin-right:6px;vertical-align:middle` })
    s.append(k, label)
    return s
  }))
}

// Log-log line chart. series: [{label, color, dash, points:[{x, y, tip:[[k,v]], name}], markersOnly}]
export function lineChart(box, series, { xLabel, yLabel, xFmt = fmtPct, yFmt = fmtG, yFloor = 1e-8, height = 380 }) {
  const W = Math.max(600, box.clientWidth || 960), H = height, mg = { l: 64, r: 20, t: 12, b: 44 }
  const pts = series.flatMap((s) => s.points.map((p) => ({ ...p, yy: Math.max(p.y, yFloor), s })))
  const x = d3.scaleLog(d3.extent(pts, (p) => p.x), [mg.l, W - mg.r]).nice()
  const y = d3.scaleLog([Math.max(yFloor, d3.min(pts, (p) => p.yy)), d3.max(pts, (p) => p.yy)], [H - mg.b, mg.t]).nice()
  const svg = d3.create('svg').attr('viewBox', `0 0 ${W} ${H}`).attr('width', '100%').attr('role', 'img').attr('aria-label', `${yLabel} against ${xLabel}`)
  svg.append('g').attr('transform', `translate(0,${H - mg.b})`).call(d3.axisBottom(x).ticks(6, xFmt).tickSize(-(H - mg.b - mg.t)))
  svg.append('g').attr('transform', `translate(${mg.l},0)`).call(d3.axisLeft(y).ticks(6).tickFormat((d) => (d <= yFloor ? 'exact' : y.base ? y.tickFormat(5, yFmt)(d) : yFmt(d))).tickSize(-(W - mg.l - mg.r)))
  svg.selectAll('.domain').remove()
  svg.selectAll('.tick text').filter(function () { return !this.textContent }).each(function () { d3.select(this.parentNode).select('line').attr('stroke-opacity', 0.4) })
  svg.append('text').attr('x', (W + mg.l) / 2).attr('y', H - 8).attr('text-anchor', 'middle').text(xLabel)
  svg.append('text').attr('transform', `translate(14,${(H - mg.b) / 2}) rotate(-90)`).attr('text-anchor', 'middle').text(yLabel)
  const line = d3.line().x((p) => x(p.x)).y((p) => y(Math.max(p.y, yFloor)))
  for (const s of series) {
    if (!s.markersOnly) svg.append('path').attr('d', line(s.points)).attr('fill', 'none').attr('stroke', s.color).attr('stroke-width', 2).attr('stroke-linejoin', 'round').attr('stroke-dasharray', s.dash ? '6 4' : null)
    svg.append('g').selectAll('circle').data(s.points).join('circle').attr('cx', (p) => x(p.x)).attr('cy', (p) => y(Math.max(p.y, yFloor))).attr('r', 4).attr('fill', s.color).attr('stroke', 'var(--surface)').attr('stroke-width', 1.5)
  }
  const del = d3.Delaunay.from(pts, (p) => x(p.x), (p) => y(p.yy))
  const ring = svg.append('circle').attr('r', 8).attr('fill', 'none').attr('stroke', 'var(--ink)').attr('stroke-width', 1.5).style('display', 'none')
  svg.on('pointermove', (ev) => {
    const [px, py] = d3.pointer(ev), p = pts[del.find(px, py)]
    if (!p || Math.hypot(x(p.x) - px, y(p.yy) - py) > 50) { ring.style('display', 'none'); return hideTip() }
    ring.style('display', null).attr('cx', x(p.x)).attr('cy', y(p.yy))
    showTip(ev, p.tip, `${p.s.label}${p.name ? ': ' + p.name : ''}`)
  }).on('pointerleave', () => { ring.style('display', 'none'); hideTip() })
  box.replaceChildren(svg.node())
}

// Horizontal bars of a ratio around a reference of 1, with one dot per underlying item.
export function ratioBars(box, rows, { refLabel, color = 'var(--c1)', fmt = (v) => fmtX(v), domain }) {
  const W = Math.max(600, box.clientWidth || 960), rh = 30, ml = Math.min(420, W * 0.42), H = rows.length * rh + 44
  const all = rows.flatMap((r) => [r.value, ...(r.dots ?? []).map((d) => d.v)])
  const x = d3.scaleLog(domain ?? [Math.min(0.5, d3.min(all) * 0.9), Math.max(2, d3.max(all) * 1.1)], [ml, W - 70]).clamp(true)
  const svg = d3.create('svg').attr('viewBox', `0 0 ${W} ${H}`).attr('width', '100%').attr('role', 'img').attr('aria-label', 'Bar chart of ratios; the dashed line marks ' + refLabel)
  svg.append('g').attr('transform', `translate(0,${H - 30})`).call(d3.axisBottom(x).ticks(6, (d) => d + '×').tickSize(-(H - 38))).select('.domain').remove()
  const g = svg.append('g').selectAll('g').data(rows).join('g').attr('transform', (r, i) => `translate(0,${8 + i * rh})`)
  g.append('text').attr('x', ml - 8).attr('y', 15).attr('text-anchor', 'end').text((r) => r.label)
  g.append('path').attr('fill', color).attr('d', (r) => {
    const x0 = x(1), x1 = x(r.value), h = 16, rr = Math.min(4, Math.abs(x1 - x0))
    return x1 >= x0 ? `M${x0},3h${x1 - x0 - rr}a${rr},${rr} 0 0 1 ${rr},${rr}v${h - 2 * rr}a${rr},${rr} 0 0 1 ${-rr},${rr}h${-(x1 - x0 - rr)}z` : `M${x0},3h${x1 - x0 + rr}a${rr},${rr} 0 0 0 ${-rr},${rr}v${h - 2 * rr}a${rr},${rr} 0 0 0 ${rr},${rr}h${-(x1 - x0 + rr)}z`
  })
  g.each(function (r) {
    d3.select(this).selectAll('circle').data(r.dots ?? []).join('circle').attr('cx', (d) => x(d.v)).attr('cy', 11).attr('r', 3).attr('fill', 'var(--ink)').attr('fill-opacity', 0.45).attr('stroke', 'var(--surface)').attr('stroke-width', 1)
      .on('pointermove', (ev, d) => showTip(ev, [[r.label, fmt(d.v)]], d.name)).on('pointerleave', hideTip)
  })
  g.append('text').attr('x', W - 64).attr('y', 15).text((r) => fmt(r.value)).style('fill', 'var(--ink)')
  svg.append('line').attr('x1', x(1)).attr('x2', x(1)).attr('y1', 0).attr('y2', H - 30).attr('stroke', 'var(--ink2)').attr('stroke-width', 1.5).attr('stroke-dasharray', '6 4')
  svg.append('text').attr('x', x(1) + 4).attr('y', H - 4).text('1× = ' + refLabel)
  box.replaceChildren(svg.node())
}
