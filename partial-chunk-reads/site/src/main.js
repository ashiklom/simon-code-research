import * as d3 from 'd3'
import './style.css'

const base = import.meta.env.BASE_URL + 'data/'
const get = (f) => fetch(base + f).then((r) => { if (!r.ok) throw new Error(f + ' ' + r.status); return r.json() })
const [R, MAPS, EXTRA, PROG, SURVEY] = await Promise.all(['results.json', 'bytemaps.json', 'extra.json', 'prog.json', 'survey.json'].map(get))

// ---------------------------------------------------------------- helpers
const $ = (s) => document.querySelector(s)
const el = (tag, attrs = {}, ...kids) => {
  const e = document.createElement(tag)
  for (const [k, v] of Object.entries(attrs)) { if (k === 'class') e.className = v; else if (k === 'text') e.textContent = v; else e.setAttribute(k, v) }
  for (const k of kids) e.append(k)
  return e
}
const fmtBytes = (n) => (n >= 1e6 ? (n / 1e6).toFixed(n >= 1e7 ? 0 : 1) + ' MB' : n >= 1e3 ? (n / 1e3).toFixed(n >= 1e4 ? 0 : 1) + ' KB' : n + ' B')
const fmtPct = (x) => (x == null ? '–' : x >= 0.1 ? (100 * x).toFixed(0) + '%' : x >= 0.01 ? (100 * x).toFixed(1) + '%' : x === 0 ? '0%' : (100 * x).toPrecision(2) + '%')
const fmtG = (x, n = 2) => (x == null || Number.isNaN(x) ? '–' : x === 0 ? '0' : Math.abs(x) >= 0.01 && Math.abs(x) < 10000 ? String(+x.toPrecision(n)) : x.toExponential(1))
const fmtMs = (s) => (s == null ? '–' : s >= 1 ? s.toFixed(2) + ' s' : (1000 * s).toFixed(0) + ' ms')
const fmtX = (x) => (x == null ? '–' : (x >= 10 ? x.toFixed(0) : x.toFixed(1)) + '×')
const STRAT = { A: 'A · full read', B: 'B · explicit sidecar', C: 'C · partial read, stock format', D: 'D · partial read, cloud-optimized layout' }
const sColor = (s) => `var(--s${s})`
const DS_LABEL = Object.fromEntries(R.datasets.map((d) => [d.dataset, d.dataset.replace(/^real_/, 'real: ').replace(/^sim_/, 'sim: ').replace(/^wc_/, 'worst case: ').replaceAll('_', ' ')]))

const tip = $('#tip')
function showTip(ev, rows, title) {
  tip.replaceChildren()
  if (title) tip.append(el('div', {}, el('b', { text: title })))
  for (const [k, v] of rows) { const d = el('div'); d.append(el('b', { text: v }), el('span', { class: 's', text: '  ' + k })); tip.append(d) }
  tip.style.display = 'block'
  const w = tip.offsetWidth, h = tip.offsetHeight
  tip.style.left = Math.min(window.innerWidth - w - 8, ev.clientX + 14) + 'px'
  tip.style.top = Math.max(8, Math.min(window.innerHeight - h - 8, ev.clientY + 14)) + 'px'
}
const hideTip = () => { tip.style.display = 'none' }

function select(parent, label, options, onchange, value) {
  const s = el('select')
  for (const o of options) { const [v, t] = Array.isArray(o) ? o : [o, o]; s.append(el('option', { value: v, text: t })) }
  if (value != null) s.value = value
  s.addEventListener('change', onchange)
  parent.append(el('label', {}, label, s))
  return s
}
function setOptions(s, options, keep = true) {
  const old = s.value
  s.replaceChildren(...options.map((o) => { const [v, t] = Array.isArray(o) ? o : [o, o]; return el('option', { value: v, text: t }) }))
  if (keep && options.some((o) => (Array.isArray(o) ? o[0] : o) === old)) s.value = old
}
function table(parent, cols, rows) {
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
const stratCell = (s) => { const sp = el('span'); sp.append(el('span', { class: 'sw', style: `background:${sColor(s)}` }), s); return sp }
const mineTag = (label, mine) => { const sp = el('span', { text: label + ' ' }); if (mine) sp.append(el('span', { class: 'mine', text: 'mine' })); return sp }

// ---------------------------------------------------------------- 1. verdict table
{
  const ST = { yes: ['✓', 'works', 'yes'], set: ['⚙', 'needs settings', 'set'], chain: ['⛓', 'chained', 'chain'], no: ['✗', 'no', 'no'], na: ['', 'n/a', 'na'] }
  const cell = (v) => {
    if (!v) return el('span', { class: 'st na', text: '–' })
    const [code, ...rest] = v.split('|'), [icon, word, cls] = ST[code] ?? ST.na
    const sp = el('span', { class: 'st ' + cls }); sp.append(el('i', { text: icon }), word)
    const wrap = el('div', {}, sp); if (rest.length) wrap.append(el('div', { class: 'note', text: rest.join('|') }))
    return wrap
  }
  table($('#verdicts'), [
    { label: 'Format', get: (r) => mineTag(r.format, r.mine) },
    { label: 'What is stored, and where', get: (r) => r.stored },
    { label: 'U1 overview', get: (r) => cell(r.U1) }, { label: 'U2 statistics', get: (r) => cell(r.U2) },
    { label: 'U3 find / filter', get: (r) => cell(r.U3) }, { label: 'U4 precision', get: (r) => cell(r.U4) },
  ], SURVEY.formats)
  table($('#nottested'), [{ label: 'Not tested', get: (r) => r.name }, { label: 'Why', get: (r) => r.why }], SURVEY.not_tested)
}

// ---------------------------------------------------------------- 2. byte maps
{
  const root = $('#bytemap'), f = el('div', { class: 'filters' }), tiles = el('div', { class: 'tiles' }), svgBox = el('div'), legend = el('div', { class: 'legend' })
  root.append(f, tiles, el('div', { class: 'card' }, legend, svgBox))
  const dsS = select(f, 'Chunk', [...new Set(MAPS.map((m) => m.dataset))].map((d) => [d, DS_LABEL[d] ?? d]), () => { fillCodec(); draw() })
  const coS = select(f, 'Format', [], () => { fillUse(); draw() })
  const useS = select(f, 'Read', [], draw)
  const zoomS = select(f, 'Show', [['1', 'whole object'], ['0.1', 'first 10%'], ['0.01', 'first 1%']], draw)
  const KIND = { header: 'header / index', meta: 'codec metadata (tables, bins, block minima)', coarse: 'coarse or most-significant data', data: 'remaining data' }
  for (const [k, t] of Object.entries(KIND)) { const s = el('span'); s.append(el('span', { class: 'sq', style: `background:var(--k-${k})` }), t); legend.append(s) }
  { const s = el('span'); s.append(el('span', { class: 'sq', style: 'background:var(--read)' }), 'bytes read (row = round of concurrent requests)'); legend.append(s) }
  const cur = () => MAPS.find((m) => m.dataset === dsS.value && m.codec === coS.value)
  function fillCodec() { setOptions(coS, MAPS.filter((m) => m.dataset === dsS.value).map((m) => [m.codec, m.label + (m.mine ? '  (mine)' : '')])); fillUse() }
  function fillUse() { setOptions(useS, cur().uses.map((u, i) => [String(i), u.label]), false) }
  function draw() {
    const m = cur(), u = m.uses[+useS.value], zoom = +zoomS.value
    const W = Math.max(600, svgBox.clientWidth || 960), mx = 8, top = 6, barH = 34
    const rounds = u.reads ? [...new Set(u.reads.map((r) => r[2]))] : []
    const H = top + barH + 10 + Math.max(1, rounds.length) * 16 + 30
    const x = d3.scaleLinear([0, m.size * zoom], [mx, W - mx]).clamp(true)
    const svg = d3.create('svg').attr('viewBox', `0 0 ${W} ${H}`).attr('width', '100%').attr('role', 'img').attr('aria-label', `Byte layout of ${m.label} and the ranges read`)
    svg.append('g').selectAll('rect').data(m.segments.filter((s) => s[1] < m.size * zoom)).join('rect')
      .attr('x', (s) => x(s[1]) + 0.5).attr('y', top).attr('height', barH).attr('width', (s) => Math.max(1, x(s[1] + s[2]) - x(s[1]) - 1)).attr('fill', (s) => `var(--k-${s[3]})`)
      .on('pointermove', (ev, s) => showTip(ev, [['offset', fmtBytes(s[1])], ['length', fmtBytes(s[2]) + ' (' + fmtPct(s[2] / m.size) + ')']], s[0])).on('pointerleave', hideTip)
    if (u.reads) {
      svg.append('g').selectAll('rect').data(u.reads.filter((r) => r[0] < m.size * zoom)).join('rect')
        .attr('x', (r) => x(r[0])).attr('y', (r) => top + barH + 10 + rounds.indexOf(r[2]) * 16).attr('height', 10).attr('rx', 2)
        .attr('width', (r) => Math.max(2, x(r[0] + r[1]) - x(r[0]))).attr('fill', 'var(--read)')
        .on('pointermove', (ev, r) => showTip(ev, [['offset', fmtBytes(r[0])], ['length', fmtBytes(r[1])]], `request in round ${rounds.indexOf(r[2]) + 1}`)).on('pointerleave', hideTip)
    }
    svg.append('g').attr('transform', `translate(0,${H - 24})`).call(d3.axisBottom(x).ticks(8).tickFormat((d) => fmtBytes(Math.round(d)))).call((g) => g.select('.domain').attr('stroke', 'var(--axis)'))
    svgBox.replaceChildren(svg.node())
    const p = R.profiles.remote, full = p.rtt + m.size / p.bps
    const T = (v, l) => el('div', { class: 'tile' }, el('div', { class: 'v', text: v }), el('div', { class: 'l', text: l }))
    tiles.replaceChildren(...(u.error ? [T('failed', u.error)] : [
      T(fmtPct(u.bytes / m.size), `of the object read (${fmtBytes(u.bytes)} of ${fmtBytes(m.size)})`), T(String(u.requests), 'range requests'), T(String(u.rounds), 'sequential rounds'),
      T(fmtMs(u.t_remote), `modelled transfer, remote client (whole object: ${fmtMs(full)})`), T((m.raw / m.size).toFixed(2) + '×', 'compression ratio of this format')]))
  }
  fillCodec(); draw(); window.addEventListener('resize', draw)
}

// ---------------------------------------------------------------- 3. progressive slider
{
  const root = $('#progressive'), f = el('div', { class: 'filters' }), box = el('div', { class: 'prog' }), tiles = el('div', { class: 'tiles' })
  const slider = el('input', { type: 'range', min: 0, max: 1, step: 1, value: 0, 'aria-label': 'read step' })
  root.append(f, el('div', { class: 'card' }, slider, tiles, box))
  const dsS = select(f, 'Chunk', [...new Set(PROG.map((m) => m.dataset))].map((d) => [d, DS_LABEL[d] ?? d]), () => { fill(); draw() })
  const coS = select(f, 'Format', [], () => { slider.value = 0; draw() })
  const cur = () => PROG.find((m) => m.dataset === dsS.value && m.codec === coS.value)
  const fill = () => { setOptions(coS, PROG.filter((m) => m.dataset === dsS.value && m.steps.length).map((m) => [m.codec, `${m.label}${m.mine ? '  (mine)' : ''}: ${m.kind}`])); slider.value = 0 }
  function draw() {
    const m = cur(); slider.max = m.steps.length - 1
    const s = m.steps[Math.min(+slider.value, m.steps.length - 1)]
    const fig = (src, cap) => el('figure', {}, el('img', { src: base + 'prog/' + src, alt: cap }), el('figcaption', { text: cap }))
    box.replaceChildren(fig(s.img, `${s.label}: decoded from ${fmtPct(s.frac)} of the object (256×256 crop of the chunk)`), fig(`${m.dataset}.truth.png`, 'original, full read'))
    const T = (v, l) => el('div', { class: 'tile' }, el('div', { class: 'v', text: v }), el('div', { class: 'l', text: l }))
    tiles.replaceChildren(T(s.label, m.kind), T(fmtPct(s.frac), `of ${fmtBytes(m.size)} read`), T(String(s.requests), 'range requests'), T(fmtG(s.rmse), 'RMSE ÷ data range (vs block mean at that scale)'))
  }
  slider.addEventListener('input', draw); fill(); draw()
}

// ---------------------------------------------------------------- 4. explorer: bytes read vs error, and time
{
  const root = $('#explorer'), f = el('div', { class: 'filters' }), legend = el('div', { class: 'legend' }), c1 = el('div'), c2 = el('div'), tb = el('div', { class: 'scroll' })
  root.append(f, el('div', { class: 'card' }, el('h3', { text: 'Bytes read vs error', style: 'margin-top:0' }), legend, c1),
    el('div', { class: 'card' }, el('h3', { text: 'Time to answer, relative to a full read of the best stock codec', style: 'margin-top:0' }), c2),
    el('details', { open: '' }, el('summary', { text: 'Table view (medians over chunks)' }), el('div', { class: 'card' }, tb)))
  for (const s of 'ABCD') { const sp = el('span'); sp.append(el('span', { class: 'sw', style: `background:${sColor(s)}` }), STRAT[s]); legend.append(sp) }
  const UC = [['overview|2', 'U1 overview, 2× coarser'], ['overview|8', 'U1 overview, 8× coarser'], ['overview|32', 'U1 overview, 32× coarser'], ['stats|mean', 'U2 chunk mean'], ['stats|sd', 'U2 chunk standard deviation'],
    ['precision|', 'U4 reduced precision'], ['window|', 'Window (256×256 of the chunk)']]
  const ucS = select(f, 'Use case', UC, draw)
  const szS = select(f, 'Chunk size', [['large', 'large (≈ 4–50 MB raw)'], ['small', 'small (≈ 1–4 MB raw)']], draw)
  const dsS = select(f, 'Chunks', [['*', 'all'], ...Object.entries(DS_LABEL)], draw)
  const prS = select(f, 'Client', [['remote', 'remote (80 ms, 100 Mbit/s)'], ['in', 'same region (20 ms, 800 Mbit/s)']], draw)
  const errOf = (m, uc, sub) => (uc === 'overview' || uc === 'precision' ? m.rmse : uc === 'window' ? m.maxerr : sub === 'mean' ? (m.mean_err == null ? null : Math.abs(m.mean_err)) : m.sd_relerr == null ? null : Math.abs(m.sd_relerr))
  const errLabel = (uc, sub) => (uc === 'stats' ? (sub === 'mean' ? '|error of the mean| ÷ data range' : '|relative error of the SD|') : uc === 'window' ? 'max error ÷ data range' : 'RMSE ÷ data range')
  function draw() {
    const [uc, sub] = ucS.value.split('|'), prof = prS.value
    let rows = R.methods.filter((m) => m.usecase === uc && m.size === szS.value && (dsS.value === '*' || m.dataset === dsS.value))
    if (uc === 'overview') rows = rows.filter((m) => m.param === sub)
    const FLOOR = 1e-9
    const pts = rows.map((m) => ({ m, x: Math.max(m.frac ?? 0, 1e-4), e: errOf(m, uc, sub) })).filter((p) => p.e != null && !p.m.unavailable).map((p) => ({ ...p, y: Math.max(p.e, FLOOR) }))
    // scatter
    const W = Math.max(600, c1.clientWidth || 960), H = 380, mg = { l: 62, r: 16, t: 10, b: 42 }
    const x = d3.scaleLog([1e-4, 1.3], [mg.l, W - mg.r]), ymax = Math.max(1e-2, d3.max(pts, (p) => p.y) ?? 1) * 2
    const y = d3.scaleLog([FLOOR, ymax], [H - mg.b - 12, mg.t])
    const svg = d3.create('svg').attr('viewBox', `0 0 ${W} ${H}`).attr('width', '100%').attr('role', 'img').attr('aria-label', 'Scatter plot of fraction of chunk bytes read against error')
    svg.append('g').attr('transform', `translate(0,${H - mg.b})`).call(d3.axisBottom(x).tickValues([1e-4, 1e-3, 1e-2, 0.1, 1]).tickFormat((d) => (d <= 1e-4 ? '≤0.01%' : fmtPct(d))).tickSize(-(H - mg.b - mg.t)))
    svg.append('g').attr('transform', `translate(${mg.l},0)`).call(d3.axisLeft(y).tickValues([1e-9, 1e-7, 1e-5, 1e-3, 1e-1].filter((v) => v <= ymax)).tickFormat((d) => (d <= FLOOR ? 'exact' : d3.format('.0e')(d))).tickSize(-(W - mg.l - mg.r)))
    svg.selectAll('.domain').remove()
    svg.append('text').attr('x', (W + mg.l) / 2).attr('y', H - 6).attr('text-anchor', 'middle').text('fraction of the stored bytes read (chunk + any sidecar level)')
    svg.append('text').attr('transform', `translate(14,${(H - mg.b) / 2}) rotate(-90)`).attr('text-anchor', 'middle').text(errLabel(uc, sub))
    const g = svg.append('g')
    g.selectAll('circle').data(pts).join('circle').attr('cx', (p) => x(p.x)).attr('cy', (p) => y(p.y)).attr('r', 4.5).attr('fill', (p) => sColor(p.m.strategy)).attr('stroke', 'var(--surface)').attr('stroke-width', 1.5).attr('fill-opacity', 0.85)
    const delaunay = d3.Delaunay.from(pts, (p) => x(p.x), (p) => y(p.y))
    const ring = svg.append('circle').attr('r', 8).attr('fill', 'none').attr('stroke', 'var(--ink)').attr('stroke-width', 1.5).style('display', 'none')
    svg.on('pointermove', (ev) => {
      const [px, py] = d3.pointer(ev); const i = delaunay.find(px, py); const p = pts[i]
      if (!p || Math.hypot(x(p.x) - px, y(p.y) - py) > 40) { ring.style('display', 'none'); return hideTip() }
      ring.style('display', null).attr('cx', x(p.x)).attr('cy', y(p.y))
      const m = p.m
      showTip(ev, [['strategy', STRAT[m.strategy]], ['chunk', DS_LABEL[m.dataset]], ['bytes read', fmtPct(m.frac) + ' (' + fmtBytes(m.bytes_read) + ')'], ['requests / rounds', `${m.requests} / ${m.rounds}`],
        [errLabel(uc, sub), p.e === 0 ? 'exact' : fmtG(p.e)], ['CPU', fmtMs(m.cpu_s)], ['faster than own full read', fmtX(m['speedup_own_' + prof])], ['faster than best stock full read', fmtX(m['speedup_best_' + prof])]],
      `${m.codec}${m.param && uc !== 'overview' ? ' · ' + m.param : ''}: ${m.method}`)
    }).on('pointerleave', () => { ring.style('display', 'none'); hideTip() })
    c1.replaceChildren(svg.node())

    // medians per method
    const groups = d3.groups(rows.filter((m) => !m.unavailable), (m) => [m.strategy, m.codec, m.method, uc === 'overview' ? '' : m.param].join('|')).map(([, g]) => {
      const m0 = g[0], md = (k, abs) => { const v = g.map((r) => r[k]).filter((v) => typeof v === 'number').map((v) => (abs ? Math.abs(v) : v)); return v.length ? d3.median(v) : null }
      const errs = g.map((r) => errOf(r, uc, sub)).filter((v) => v != null)
      return { m0, n: g.length, frac: md('frac'), req: md('requests'), rounds: md('rounds'), cpu: md('cpu_s'), mem: md('mem_mb'), own: md('speedup_own_' + prof), best: md('speedup_best_' + prof), size: md('size_vs_best'),
        err: errs.length ? d3.median(errs) : null, worst: errs.length ? d3.max(errs) : null }
    }).filter((g) => g.err != null || g.m0.strategy === 'B')
    groups.sort((a, b) => d3.ascending(a.m0.strategy, b.m0.strategy) || d3.descending(a.best ?? 0, b.best ?? 0))
    // bar chart of speedup vs best stock full read
    const bars = groups.filter((g) => g.best != null && g.m0.strategy !== 'A')
    const rh = 22, H2 = bars.length * rh + 46, ml = Math.min(430, W * 0.45)
    const xs = d3.scaleLog([0.1, Math.max(30, d3.max(bars, (b) => b.best) ?? 1) * 1.3], [ml, W - 60]).clamp(true)
    const s2 = d3.create('svg').attr('viewBox', `0 0 ${W} ${H2}`).attr('width', '100%').attr('role', 'img').attr('aria-label', 'Bar chart: speed-up over a full read of the best stock codec')
    s2.append('g').attr('transform', `translate(0,${H2 - 30})`).call(d3.axisBottom(xs).tickValues([0.1, 0.3, 1, 3, 10, 30, 100].filter((v) => v <= xs.domain()[1])).tickFormat((d) => d + '×').tickSize(-(H2 - 40))).select('.domain').remove()
    const row = s2.append('g').selectAll('g').data(bars).join('g').attr('transform', (b, i) => `translate(0,${8 + i * rh})`)
    row.append('text').attr('x', ml - 8).attr('y', 12).attr('text-anchor', 'end').text((b) => { const t = `${b.m0.codec}${b.m0.param && uc !== 'overview' ? ' · ' + b.m0.param : ''}: ${b.m0.method}`; return t.length > 62 ? t.slice(0, 60) + '…' : t })
    row.append('path').attr('fill', (b) => sColor(b.m0.strategy)).attr('d', (b) => {
      const x0 = xs(1), x1 = xs(Math.max(b.best, 0.1)), h = 14, r = Math.min(4, Math.abs(x1 - x0))
      return x1 >= x0 ? `M${x0},1h${x1 - x0 - r}a${r},${r} 0 0 1 ${r},${r}v${h - 2 * r}a${r},${r} 0 0 1 ${-r},${r}h${-(x1 - x0 - r)}z` : `M${x0},1h${x1 - x0 + r}a${r},${r} 0 0 0 ${-r},${r}v${h - 2 * r}a${r},${r} 0 0 0 ${r},${r}h${-(x1 - x0 + r)}z`
    })
    row.append('text').attr('x', (b) => (b.best >= 1 ? xs(b.best) + 6 : xs(1) + 6)).attr('y', 12).text((b) => fmtX(b.best)).style('fill', 'var(--ink)')
    row.append('rect').attr('x', 0).attr('width', W).attr('height', rh).attr('fill', 'transparent')
      .on('pointermove', (ev, b) => showTip(ev, [['faster than best stock full read', fmtX(b.best)], ['faster than its own full read', fmtX(b.own)], ['bytes read', fmtPct(b.frac)], ['requests / rounds', `${b.req} / ${b.rounds}`],
        ['stored size vs best stock codec', fmtX(b.size)], ['chunks', String(b.n)]], `${b.m0.codec}: ${b.m0.method}`)).on('pointerleave', hideTip)
    s2.append('line').attr('x1', xs(1)).attr('x2', xs(1)).attr('y1', 0).attr('y2', H2 - 30).attr('stroke', 'var(--ink2)').attr('stroke-width', 1.5).attr('stroke-dasharray', '6 4')
    s2.append('text').attr('x', xs(1) + 4).attr('y', H2 - 4).text('1× = full read of the best stock codec')
    c2.replaceChildren(s2.node())
    table(tb, [
      { label: '', get: (g) => stratCell(g.m0.strategy) }, { label: 'Format', get: (g) => mineTag(g.m0.codec, g.m0.mine) }, { label: 'Method', get: (g) => g.m0.method + (g.m0.param && uc !== 'overview' ? ` (${g.m0.param})` : '') },
      { label: 'Chunks', num: 1, get: (g) => g.n }, { label: 'Bytes read', num: 1, get: (g) => fmtPct(g.frac) }, { label: 'Requests', num: 1, get: (g) => g.req }, { label: 'Rounds', num: 1, get: (g) => g.rounds },
      { label: 'Error (median)', num: 1, get: (g) => (g.err === 0 ? 'exact' : fmtG(g.err)) }, { label: 'Error (worst)', num: 1, get: (g) => (g.worst === 0 ? 'exact' : fmtG(g.worst)) },
      { label: 'CPU', num: 1, get: (g) => fmtMs(g.cpu) }, { label: 'Peak mem', num: 1, get: (g) => (g.mem == null ? '–' : g.mem.toFixed(0) + ' MB') },
      { label: 'vs own full', num: 1, get: (g) => fmtX(g.own) }, { label: 'vs best stock full', num: 1, get: (g) => fmtX(g.best) }, { label: 'Size vs best stock', num: 1, get: (g) => fmtX(g.size) },
    ], groups)
  }
  draw(); window.addEventListener('resize', draw)
}

// ---------------------------------------------------------------- 5. filters and regional aggregates
{
  const agg = d3.groups(R.filters, (r) => [r.strategy, r.codec, r.method, r.query].join('|')).map(([, g]) => ({
    r: g[0], n: g.length, absent: d3.sum(g, (r) => r.absent), pruned: d3.sum(g, (r) => r.pruned), fneg: d3.sum(g, (r) => r.false_neg), req: d3.mean(g, (r) => r.requests_per_tile), frac: d3.median(g, (r) => r.bytes_frac),
    unavail: d3.sum(g, (r) => r.unavailable) }))
  agg.sort((a, b) => d3.ascending(a.r.query, b.r.query) || d3.descending(a.pruned / (a.absent || 1), b.pruned / (b.absent || 1)))
  table($('#filters'), [
    { label: '', get: (g) => stratCell(g.r.strategy) }, { label: 'Format', get: (g) => g.r.codec }, { label: 'Metadata used', get: (g) => g.r.method }, { label: 'Query', get: (g) => g.r.query },
    { label: 'Datasets', num: 1, get: (g) => g.n }, { label: 'Chunk×query pairs without a match', num: 1, get: (g) => g.absent }, { label: 'Full reads avoided', num: 1, get: (g) => (g.absent ? fmtPct(g.pruned / g.absent) : '–') },
    { label: 'False negatives', num: 1, get: (g) => g.fneg }, { label: 'Requests / chunk', num: 1, get: (g) => g.req.toFixed(1) }, { label: 'Bytes read', num: 1, get: (g) => fmtPct(g.frac) },
  ], agg)
  const reg = d3.groups(R.regional.filter((r) => !r.unavailable), (r) => [r.codec, r.method, r.param].join('|')).map(([, g]) => ({
    r: g[0], n: g.length, me: d3.median(g, (r) => Math.abs(r.regional_mean_err)), mw: d3.max(g, (r) => Math.abs(r.regional_mean_err)), tr: d3.median(g, (r) => r.tile_mean_rmse),
    sd: d3.median(g.filter((r) => r.regional_sd_relerr != null), (r) => Math.abs(r.regional_sd_relerr)), req: d3.mean(g, (r) => r.requests_per_tile), frac: d3.median(g, (r) => r.bytes_frac) }))
  reg.sort((a, b) => d3.ascending(a.me, b.me))
  table($('#regional'), [
    { label: '', get: (g) => stratCell(g.r.strategy) }, { label: 'Format', get: (g) => g.r.codec }, { label: 'Metadata used', get: (g) => g.r.method + (g.r.param ? ` (${g.r.param})` : '') }, { label: 'Datasets', num: 1, get: (g) => g.n },
    { label: 'Regional mean error ÷ range (median)', num: 1, get: (g) => fmtG(g.me) }, { label: '(worst)', num: 1, get: (g) => fmtG(g.mw) }, { label: 'Per-chunk mean RMSE ÷ range', num: 1, get: (g) => fmtG(g.tr) },
    { label: 'Regional SD rel. error', num: 1, get: (g) => fmtG(g.sd) }, { label: 'Requests / chunk', num: 1, get: (g) => g.req.toFixed(1) }, { label: 'Bytes read', num: 1, get: (g) => fmtPct(g.frac) },
  ], reg)
  const sc = d3.groups(R.sizecorr, (r) => r.codec).map(([codec, g]) => ({ codec, n: g.length, sd: d3.median(g, (r) => r.spearman_sd), ro: d3.median(g, (r) => r.spearman_roughness), lo: d3.min(g, (r) => r.spearman_roughness), hi: d3.max(g, (r) => r.spearman_roughness) }))
  table($('#sizecorr'), [{ label: 'Format', get: (g) => g.codec }, { label: 'Datasets', num: 1, get: (g) => g.n }, { label: 'Rank correlation: chunk bytes vs chunk SD (median)', num: 1, get: (g) => fmtG(g.sd) },
    { label: 'vs mean |gradient| (median)', num: 1, get: (g) => fmtG(g.ro) }, { label: '(min … max)', num: 1, get: (g) => `${fmtG(g.lo)} … ${fmtG(g.hi)}` }], sc)
}

// ---------------------------------------------------------------- 6. cost: ratio of each format vs the best stock codec
{
  const rows = d3.groups(R.encodings.filter((e) => e.ok && e.size === 'large'), (e) => e.codec).map(([codec, g]) => {
    const rel = g.map((e) => { const cand = R.encodings.filter((o) => o.ok && o.dataset === e.dataset && o.size === e.size && !o.mine && !!o.lossy === !!e.lossy); const b = d3.min(cand, (o) => o.bytes); return b ? e.bytes / b : null }).filter((v) => v != null)
    return { e: g[0], n: g.length, ratio: d3.median(g, (e) => e.ratio), rel: d3.median(rel), enc: d3.median(g, (e) => e.raw_mb_s_enc ?? null), dec: d3.median(g, (e) => e.dec_s), encs: d3.median(g, (e) => e.enc_s) }
  })
  rows.sort((a, b) => d3.ascending(!!a.e.lossy, !!b.e.lossy) || d3.ascending(a.rel, b.rel))
  table($('#cost'), [
    { label: 'Format', get: (r) => mineTag(r.e.label ?? r.e.codec, r.e.mine) }, { label: 'Class', get: (r) => r.e.cls }, { label: 'Lossy?', get: (r) => (r.e.lossy ? '≤ 10⁻³ · range' : 'lossless') }, { label: 'Chunks', num: 1, get: (r) => r.n },
    { label: 'Ratio (median)', num: 1, get: (r) => fmtX(r.ratio) }, { label: 'Size vs best stock codec', num: 1, get: (r) => fmtX(r.rel) }, { label: 'Encode CPU', num: 1, get: (r) => fmtMs(r.encs) }, { label: 'Full decode CPU', num: 1, get: (r) => fmtMs(r.dec) },
  ], rows)
}

// ---------------------------------------------------------------- 7. extra probes
{
  const E = Object.entries(EXTRA), pick = (p) => E.filter(([k]) => k.startsWith(p + '/')).map(([k, v]) => ({ name: k.split('/')[1], ...v }))
  table($('#x-seekable'), [{ label: 'Chunk', get: (r) => r.name }, { label: 'Bytes kept per value', num: 1, get: (r) => r.k }, { label: 'Object read', num: 1, get: (r) => fmtPct(r.frac) }, { label: 'Requests', num: 1, get: (r) => r.requests },
    { label: 'RMSE ÷ range', num: 1, get: (r) => fmtG(r.err_rmse) }, { label: 'Bias ÷ range', num: 1, get: (r) => fmtG(r.err_bias) }, { label: 'Size vs plain shuffle+zstd', num: 1, get: (r) => fmtX(r.rel) }],
  pick('seekable_zstd').flatMap((r) => (r.levels ?? []).map((l) => ({ name: r.name, k: l.bytes_kept, rel: r.bytes / r.bytes_plain_shuffle_zstd, ...l }))))
  table($('#x-jxl'), [{ label: 'Chunk', get: (r) => r.name }, { label: 'Encoding', get: (r) => r.mode }, { label: 'Ratio', num: 1, get: (r) => fmtX(r.ratio) },
    ...[0.05, 0.15, 0.25, 0.5, 0.75].map((f) => ({ label: `RMSE at ${f * 100}% prefix`, num: 1, get: (r) => { const p = r.points.find((p) => p.frac === f); return !p || !p.decoded ? 'no image' : p.rows_ok < 0.99 ? `top ${fmtPct(p.rows_ok)} of rows only` : fmtG(p.rmse) } }))],
  pick('jxl_prefix').flatMap((r) => ['default', 'progressive'].filter((m) => r[m]).map((m) => ({ name: r.name, mode: m === 'default' ? 'lossless, default' : 'lossless, progressive (-p)', ...r[m] }))))
  table($('#x-sz3'), [{ label: 'Chunk', get: (r) => r.name }, { label: 'Object', num: 1, get: (r) => fmtBytes(r.bytes) }, { label: 'zstd blocks', num: 1, get: (r) => r.zstd_blocks },
    ...[0.1, 0.25, 0.5, 0.75, 0.9].map((f) => ({ label: `decoded from ${f * 100}% prefix`, num: 1, get: (r) => fmtPct(r.prefix.find((p) => p.frac === f).decoded_bytes / r.zstd_content_size) }))], pick('sz3_prefix').filter((r) => r.prefix))
  table($('#x-bitshuffle'), [{ label: 'Chunk', get: (r) => r.name }, { label: 'Blocks (8 KB each)', num: 1, get: (r) => r.n_blocks }, { label: 'Hops to index all blocks', num: 1, get: (r) => r.hops_to_reach_last_block }, { label: 'Order inside a block', get: (r) => r.plane_order }],
    pick('bitshuffle').filter((r) => r.n_blocks))
  table($('#x-zfp'), [{ label: 'Chunk', get: (r) => r.name }, { label: 'Object', num: 1, get: (r) => fmtBytes(r.bytes) }, { label: 'Object read for a 256×256 window', num: 1, get: (r) => fmtPct(r.frac) }, { label: 'Requests', num: 1, get: (r) => r.requests },
    { label: 'Equal to full decode', get: (r) => String(r.window_equals_full_decode) }, { label: 'Max error of rate-8 ZFP ÷ range', num: 1, get: (r) => fmtG(r.full_maxerr) }], pick('zfp_window').filter((r) => r.frac))
  table($('#x-literals'), [{ label: 'Chunk', get: (r) => r.name }, { label: 'Distinct values', num: 1, get: (r) => r.n_values },
    { label: 'zstd: requests', num: 1, get: (r) => r.zstd.requests }, { label: 'zstd: bytes read', num: 1, get: (r) => fmtPct(r.zstd.frac) }, { label: 'zstd: missed / extra values', num: 1, get: (r) => `${r.zstd.missed} / ${r.zstd.extra}` },
    { label: 'zstd: modelled time (full read)', num: 1, get: (r) => `${fmtMs(r.zstd.t_remote)} (${fmtMs(r.zstd.t_remote_full)})` },
    { label: 'DEFLATE first block: missed / extra', num: 1, get: (r) => (r.deflate_first_block.reported == null ? 'no dynamic table' : `${r.deflate_first_block.missed} / ${r.deflate_first_block.extra}`) }], pick('literal_tables').filter((r) => r.zstd))
  table($('#x-zarr'), [{ label: 'Selection', get: (r) => r.selection }, { label: 'Store requests', num: 1, get: (r) => r.requests }, { label: 'Bytes fetched', num: 1, get: (r) => fmtBytes(r.bytes) }, { label: 'Share of a full read', num: 1, get: (r) => fmtPct(r.frac) }], EXTRA.zarr_codec?.reads ?? [])
  table($('#x-blosc2'), [{ label: 'Chunk contents', get: (r) => r.input }, { label: 'Compressed bytes', num: 1, get: (r) => r.cbytes }, { label: 'Special-value flag in header', get: (r) => r.special_name }], EXTRA.blosc2_special ?? [])
}
