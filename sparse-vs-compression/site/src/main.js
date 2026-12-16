// Results page: crossover over the sparsity sweep, real datasets, where the bytes go, "just Huffman", lossy, access.
import * as d3 from 'd3'
import { $, el, get, fmtBytes, fmtX, fmtMs, showTip, hideTip, select, table, legend } from './lib.js'
import { FAM_COLOR, FAM_ORDER, dsName } from './labels.js'

const ZF = [0.5, 0.8, 0.9, 0.95, 0.98, 0.99, 0.995, 0.999]
const nines = (z) => -Math.log10(1 - z)
// Shorten a label to fit a fixed left margin (the full text stays in the tooltip).
const trunc = (t, n = 58) => (t.length > n ? t.slice(0, n - 1) + '…' : t)
const zfFmt = (z) => (100 * z).toPrecision(z >= 0.99 ? 3 : 2).replace(/\.0+$/, '') + '%'

// x: zero fraction on a "nines" scale; y: log ratio. series: [{label, color, dash, points:[{z, y, tip, name}]}]
function sweepChart(box, series, { yLabel = 'compression ratio (raw ÷ stored)', refs = [], height = 400 } = {}) {
  const W = Math.max(600, box.clientWidth || 960), H = height, mg = { l: 64, r: 200, t: 14, b: 46 }
  const pts = series.flatMap((s) => s.points.map((p) => ({ ...p, s })))
  const x = d3.scaleLinear([nines(0.5), nines(0.999)], [mg.l, W - mg.r])
  const ys = pts.map((p) => p.y).concat(refs.map((r) => r.y))
  const y = d3.scaleLog([d3.min(ys) * 0.85, d3.max(ys) * 1.15], [H - mg.b, mg.t]).nice()
  const svg = d3.create('svg').attr('viewBox', `0 0 ${W} ${H}`).attr('width', '100%').attr('role', 'img').attr('aria-label', `${yLabel} against the share of zero cells`)
  svg.append('g').attr('transform', `translate(0,${H - mg.b})`).call(d3.axisBottom(x).tickValues(ZF.map(nines)).tickFormat((v, i) => zfFmt(ZF[i])).tickSize(-(H - mg.b - mg.t)))
  svg.append('g').attr('transform', `translate(${mg.l},0)`).call(d3.axisLeft(y).ticks(6, (d) => d + '×').tickSize(-(W - mg.l - mg.r)))
  svg.selectAll('.domain').remove()
  svg.selectAll('.tick text').filter(function () { return !this.textContent }).each(function () { d3.select(this.parentNode).select('line').attr('stroke-opacity', 0.4) })
  svg.append('text').attr('x', (W - mg.r + mg.l) / 2).attr('y', H - 8).attr('text-anchor', 'middle').text('share of cells that are zero')
  svg.append('text').attr('transform', `translate(14,${(H - mg.b) / 2}) rotate(-90)`).attr('text-anchor', 'middle').text(yLabel)
  for (const r of refs) {
    svg.append('line').attr('x1', mg.l).attr('x2', W - mg.r).attr('y1', y(r.y)).attr('y2', y(r.y)).attr('stroke', 'var(--ink2)').attr('stroke-dasharray', '6 4')
    svg.append('text').attr('x', mg.l + 4).attr('y', y(r.y) - 5).attr('class', 'halo').text(r.label)
  }
  const line = d3.line().x((p) => x(nines(p.z))).y((p) => y(p.y))
  const ends = []
  for (const s of series) {
    if (!s.points.length) continue
    svg.append('path').attr('d', line(s.points)).attr('fill', 'none').attr('stroke', s.color).attr('stroke-width', 2).attr('stroke-linejoin', 'round').attr('stroke-dasharray', s.dash ? '6 4' : null)
    svg.append('g').selectAll('circle').data(s.points).join('circle').attr('cx', (p) => x(nines(p.z))).attr('cy', (p) => y(p.y)).attr('r', 4).attr('fill', s.color).attr('stroke', 'var(--surface)').attr('stroke-width', 1.5)
    const last = s.points[s.points.length - 1]
    ends.push({ y: y(last.y), label: s.short ?? s.label, color: s.color })
  }
  // direct end labels, nudged apart
  ends.sort((a, b) => a.y - b.y)
  for (let i = 1; i < ends.length; i++) if (ends[i].y - ends[i - 1].y < 14) ends[i].y = ends[i - 1].y + 14
  for (const e of ends) {
    svg.append('circle').attr('cx', W - mg.r + 10).attr('cy', e.y - 4).attr('r', 4).attr('fill', e.color)
    svg.append('text').attr('x', W - mg.r + 18).attr('y', e.y).style('fill', 'var(--ink)').text(trunc(e.label, 28))
  }
  svg.selectAll('text.halo').raise()
  const del = d3.Delaunay.from(pts, (p) => x(nines(p.z)), (p) => y(p.y))
  const ring = svg.append('circle').attr('r', 8).attr('fill', 'none').attr('stroke', 'var(--ink)').attr('stroke-width', 1.5).style('display', 'none')
  svg.on('pointermove', (ev) => {
    const [px, py] = d3.pointer(ev), p = pts[del.find(px, py)]
    if (!p || Math.hypot(x(nines(p.z)) - px, y(p.y) - py) > 40) { ring.style('display', 'none'); return hideTip() }
    ring.style('display', null).attr('cx', x(nines(p.z))).attr('cy', y(p.y))
    showTip(ev, [['ratio', fmtX(p.y, 1)], ['zeros', zfFmt(p.z)], ...(p.tip ?? [])], p.s.label)
  }).on('pointerleave', () => { ring.style('display', 'none'); hideTip() })
  box.replaceChildren(svg.node())
}

// Horizontal bars (log x), one row per item, coloured by family.
function barList(box, rows, { xLabel = 'compression ratio', fmt = (v) => fmtX(v, 1), refs = [] } = {}) {
  const W = Math.max(600, box.clientWidth || 960), rh = 20, ml = Math.min(430, W * 0.45), H = rows.length * rh + 40
  const vals = rows.map((r) => r.value).concat(refs.map((r) => r.value))
  const x = d3.scaleLog([Math.min(1, d3.min(vals)) * 0.9, d3.max(vals) * 1.25], [ml, W - 70])
  const svg = d3.create('svg').attr('viewBox', `0 0 ${W} ${H}`).attr('width', '100%').attr('role', 'img').attr('aria-label', 'Bar chart: ' + xLabel)
  svg.append('g').attr('transform', `translate(0,${H - 28})`).call(d3.axisBottom(x).ticks(6, (d) => d + '×').tickSize(-(H - 34))).select('.domain').remove()
  const g = svg.append('g').selectAll('g').data(rows).join('g').attr('transform', (r, i) => `translate(0,${4 + i * rh})`)
  g.append('text').attr('x', ml - 8).attr('y', 13).attr('text-anchor', 'end').text((r) => trunc(r.label)).style('fill', 'var(--ink)')
  g.append('path').attr('fill', (r) => r.color).attr('d', (r) => {
    const x0 = x(x.domain()[0]), x1 = x(r.value), h = 14, rr = Math.min(4, x1 - x0)
    return `M${x0},2h${x1 - x0 - rr}a${rr},${rr} 0 0 1 ${rr},${rr}v${h - 2 * rr}a${rr},${rr} 0 0 1 ${-rr},${rr}h${-(x1 - x0 - rr)}z`
  })
  g.append('text').attr('x', (r) => x(r.value) + 6).attr('y', 13).text((r) => fmt(r.value))
  g.append('rect').attr('x', 0).attr('y', 0).attr('width', W).attr('height', rh).attr('fill', 'transparent')
    .on('pointermove', (ev, r) => showTip(ev, r.tip ?? [], r.label)).on('pointerleave', hideTip)
  for (const r of refs) {
    svg.append('line').attr('x1', x(r.value)).attr('x2', x(r.value)).attr('y1', 0).attr('y2', H - 28).attr('stroke', 'var(--ink2)').attr('stroke-dasharray', '6 4')
    svg.append('text').attr('x', x(r.value) + 4).attr('y', H - 4).text(r.label)
  }
  box.replaceChildren(svg.node())
}

// Stacked horizontal bars of positions | values bytes, with a floor marker for positions.
function splitBars(box, rows, floor) {
  const W = Math.max(600, box.clientWidth || 960), rh = 24, ml = Math.min(430, W * 0.45), top = 18, H = rows.length * rh + 40 + top
  const x = d3.scaleLinear([0, d3.max(rows, (r) => r.pos + r.val) * 1.08], [ml, W - 20])
  const svg = d3.create('svg').attr('viewBox', `0 0 ${W} ${H}`).attr('width', '100%').attr('role', 'img').attr('aria-label', 'Bytes for positions and for values')
  svg.append('g').attr('transform', `translate(0,${H - 28})`).call(d3.axisBottom(x).ticks(6).tickFormat(fmtBytes).tickSize(-(H - 34))).select('.domain').remove()
  const g = svg.append('g').selectAll('g').data(rows).join('g').attr('transform', (r, i) => `translate(0,${top + 4 + i * rh})`)
  g.append('text').attr('x', ml - 8).attr('y', 15).attr('text-anchor', 'end').text((r) => trunc(r.label)).style('fill', 'var(--ink)')
  g.append('rect').attr('x', x(0)).attr('y', 3).attr('height', 16).attr('rx', 3).attr('width', (r) => Math.max(1, x(r.pos) - x(0) - 1)).attr('fill', 'var(--c2)')
  g.append('rect').attr('x', (r) => x(r.pos) + 1).attr('y', 3).attr('height', 16).attr('rx', 3).attr('width', (r) => Math.max(1, x(r.pos + r.val) - x(r.pos) - 1)).attr('fill', 'var(--c1)')
  g.append('rect').attr('x', 0).attr('y', 0).attr('width', W).attr('height', rh).attr('fill', 'transparent')
    .on('pointermove', (ev, r) => showTip(ev, [['positions', fmtBytes(r.pos)], ['values', fmtBytes(r.val)], ['total', fmtBytes(r.pos + r.val)]], r.label)).on('pointerleave', hideTip)
  if (floor) {
    svg.append('line').attr('x1', x(floor)).attr('x2', x(floor)).attr('y1', top - 4).attr('y2', H - 28).attr('stroke', 'var(--ink)').attr('stroke-dasharray', '3 3')
    svg.append('text').attr('x', x(floor) + 4).attr('y', 12).text('positions floor (adaptive context coding)')
  }
  box.replaceChildren(svg.node())
}

async function main() {
  const [meta, recs, best, names, comps, lossy, access] = await Promise.all([
    get('datasets.json'), get('records.json'), get('best.json'), get('reps.json'), get('components.json'), get('lossy.json').catch(() => []), get('access.json').catch(() => []),
  ])
  const M = Object.fromEntries(meta.map((d) => [d.dataset, d]))
  const repName = (k) => names.reps[k]?.name ?? (k.startsWith('mv:') ? mvName(k) : k)
  const mvName = (k) => { const [p, v] = k.slice(3).split('|'); return `mask: ${names.positions[p]?.name ?? p} + values: ${names.values[v]?.name ?? v}` }
  const famName = (f) => names.families[f] ?? f
  const B = d3.group(best, (b) => b.dataset)

  // ---------------------------------------------------------------- 1. crossover
  {
    const box = $('#sweep'), ctl = $('#sweep-ctl')
    const lay = select(ctl, 'Where the nonzero cells are', [['clustered', 'clustered (rain areas)'], ['scatter', 'scattered at random']], draw)
    const val = select(ctl, 'Values', [['full', 'full float32 mantissa'], ['q01', 'rounded to 0.1 mm/h']], draw)
    function draw() {
      const series = FAM_ORDER.filter((f) => f !== 'novel-dense').map((f) => ({
        label: famName(f), short: { dense: 'dense + codec', entropy: 'order-0 coder', chunked: 'Zarr chunks', sparsefmt: 'sparse formats', maskval: 'mask + values', novel: 'new layouts' }[f],
        color: FAM_COLOR[f],
        points: ZF.map((z) => {
          const ds = `sweep_${lay.value}_${val.value}_${z}`
          const b = (B.get(ds) ?? []).find((r) => r.family === f)
          return b && { z, y: b.ratio, tip: [['best', repName(b.key)]] }
        }).filter(Boolean),
      }))
      sweepChart(box, series)
      legend($('#sweep-legend'), series.map((s) => ({ label: s.label, color: s.color, dot: true })))
      const rows = ZF.map((z) => {
        const ds = `sweep_${lay.value}_${val.value}_${z}`
        const r = { z }
        for (const b of B.get(ds) ?? []) r[b.family] = b
        return r
      })
      table($('#sweep-table'), [{ label: 'zeros', get: (r) => zfFmt(r.z) },
        ...FAM_ORDER.map((f) => ({ label: famName(f), num: true, get: (r) => (r[f] ? fmtX(r[f].ratio, 1) : '–') }))], rows)
    }
    draw()
  }

  // ---------------------------------------------------------------- 2. huffman ladder
  {
    const box = $('#huff'), ctl = $('#huff-ctl')
    const lay = select(ctl, 'Where the nonzero cells are', [['clustered', 'clustered (rain areas)'], ['scatter', 'scattered at random']], draw)
    const val = select(ctl, 'Values', [['full', 'full float32 mantissa'], ['q01', 'rounded to 0.1 mm/h']], draw, 'q01')
    const keys = [['huff-bytes', 'Huffman on bytes', 'var(--c5)'], ['shuffle+huff', 'byte shuffle + Huffman', 'var(--c4)'], ['huff-values', 'Huffman on whole values', 'var(--c2)'],
      ['ans-values', 'rANS on whole values', 'var(--c3)'], ['huff-values+zstd', 'Huffman on values + zstd', 'var(--c6)']]
    const R = d3.index(recs, (r) => r.dataset, (r) => r.key)
    function draw() {
      const series = keys.map(([k, label, color]) => ({
        label, short: label, color,
        points: ZF.map((z) => { const r = R.get(`sweep_${lay.value}_${val.value}_${z}`)?.get(k); return r?.ratio && { z, y: r.ratio } }).filter(Boolean),
      }))
      series.push({ label: 'best dense + codec', short: 'best dense + codec', color: 'var(--c1)', dash: true,
        points: ZF.map((z) => { const b = (B.get(`sweep_${lay.value}_${val.value}_${z}`) ?? []).find((r) => r.family === 'dense'); return b && { z, y: b.ratio, tip: [['codec', repName(b.key)]] } }).filter(Boolean) })
      sweepChart(box, series, { refs: [{ y: 32, label: '32×: 1 bit per float32 cell, the Huffman-on-values ceiling' }, { y: 8, label: '8×: 1 bit per byte' }] })
      legend($('#huff-legend'), series.map((s) => ({ label: s.label, color: s.color, dash: s.dash })))
    }
    draw()
  }

  // ---------------------------------------------------------------- 3. real datasets
  const real = meta.filter((d) => d.kind !== 'sweep').map((d) => d.dataset)
  {
    const rows = real.map((ds) => { const r = { ds }; for (const b of B.get(ds) ?? []) r[b.family] = b; return r })
    table($('#real-best'), [{ label: 'dataset', get: (r) => dsName(r.ds) },
      ...FAM_ORDER.map((f) => ({ label: famName(f), num: true, get: (r) => (r[f] ? fmtX(r[f].ratio, 1) : '–') }))], rows)
    const ctl = $('#real-ctl')
    const ds = select(ctl, 'Dataset', real.map((d) => [d, dsName(d)]), draw, 'mrms_rate')
    const showAll = select(ctl, 'Show', [['best', 'best 30'], ['all', 'all']], draw)
    function draw() {
      const raw = M[ds.value].raw_bytes
      let rs = recs.filter((r) => r.dataset === ds.value && r.bytes)
      const mv = (B.get(ds.value) ?? []).filter((b) => b.family === 'maskval' || (b.family === 'novel' && b.key.startsWith('mv:')))
      rs = rs.concat(mv.map((b) => ({ ...b, bytes: b.bytes })))
      rs.sort((a, b) => a.bytes - b.bytes)
      if (showAll.value === 'best') rs = rs.slice(0, 30)
      barList($('#real-bars'), rs.map((r) => ({
        label: repName(r.key), value: raw / r.bytes, color: FAM_COLOR[r.family] ?? 'var(--ink2)',
        tip: [['family', famName(r.family)], ['size', fmtBytes(r.bytes)], ['ratio', fmtX(raw / r.bytes, 2)], ['encode', r.enc_mbps ? r.enc_mbps.toFixed(0) + ' MB/s' : '–'],
          ['decode', r.dec_mbps ? r.dec_mbps.toFixed(0) + ' MB/s' : '–'], ...(r.bitexact === false ? [['bit-exact', 'NO']] : [])],
      })))
      legend($('#real-legend'), FAM_ORDER.map((f) => ({ label: famName(f), color: FAM_COLOR[f], dot: true })))
      // bytes split
      const fl = M[ds.value]
      const comp = comps.filter((c) => c.dataset === ds.value)
      const bestVal = d3.least(comp.filter((c) => c.part === 'values' && c.bytes), (c) => c.bytes)
      const sp = comp.filter((c) => c.part === 'positions' && c.bytes && c.key !== 'bitmap').sort((a, b) => a.bytes - b.bytes).map((c) => ({
        label: `mask: ${names.positions[c.key]?.name ?? c.key}`, pos: c.bytes, val: bestVal.bytes }))
      const fromRecs = recs.filter((r) => r.dataset === ds.value && r.pos_bytes != null && r.val_bytes != null).map((r) => ({ label: repName(r.key), pos: r.pos_bytes, val: r.val_bytes }))
      splitBars($('#split'), fromRecs.concat(sp).sort((a, b) => a.pos + a.val - b.pos - b.val), fl.mask_kt_spacetime_bytes ?? fl.mask_kt_space_bytes)
      legend($('#split-legend'), [{ label: 'positions (mask or coordinates)', color: 'var(--c2)', dot: true }, { label: 'values', color: 'var(--c1)', dot: true }, { label: 'positions floor', color: 'var(--ink)', dash: true }])
      $('#split-note').textContent = `Mask + values rows use the best values coder for this dataset (${names.values[bestVal.key]?.name ?? bestVal.key}, ${fmtBytes(bestVal.bytes)}). ` +
        `Positions floors: i.i.d. ${fmtBytes(fl.mask_h0_bytes)}, context in space ${fmtBytes(fl.mask_ctx_space_bytes)}, in space and time ${fmtBytes(fl.mask_ctx_spacetime_bytes ?? NaN)}.`
    }
    draw()
  }

  // ---------------------------------------------------------------- 4. lossy
  if (lossy.length) {
    const ctl = $('#lossy-ctl')
    const lds = [...new Set(lossy.map((r) => r.dataset))]
    const ds = select(ctl, 'Dataset', lds.map((d) => [d, dsName(d)]), draw, 'mrms_rate')
    const tol = select(ctl, 'Error bound', [['0.001', '10⁻³ × range'], ['0.0001', '10⁻⁴ × range']], draw)
    const LN = { sz3: 'SZ3 (dense)', 'sz3-half+zero': 'SZ3 at eb/2, small values set to 0 (dense)', 'scaleoffset+pcodec': 'scale–offset + pcodec (dense)', 'ctx+midrise': 'exact mask + mid-rise values (sparse, new)' }
    function draw() {
      const rows = lossy.filter((r) => r.dataset === ds.value && String(r.tol) === tol.value)
      const n = (x) => (x == null ? '–' : x.toLocaleString('en-US'))
      table($('#lossy-table'), [{ label: 'method', get: (r) => LN[r.key] ?? r.key }, { label: 'ratio', num: true, get: (r) => fmtX(r.ratio, 1) },
        { label: 'max error ÷ bound', num: true, get: (r) => r.maxerr_over_eb.toFixed(3) },
        { label: 'zero cells made wet', num: true, get: (r) => n(r.false_wet) }, { label: 'wet cells made zero', num: true, get: (r) => n(r.false_dry) },
        { label: 'negative cells', num: true, get: (r) => n(r.neg_cells) }, { label: 'wet cells (true)', num: true, get: (r) => n(r.wet_cells) },
        { label: 'total error', num: true, get: (r) => (r.sum_rel_err == null ? '–' : (100 * r.sum_rel_err).toFixed(2) + '%') }], rows)
    }
    draw()
  }

  // ---------------------------------------------------------------- 5. access
  if (access.length) {
    const ctl = $('#access-ctl')
    const ads = [...new Set(access.map((r) => r.dataset))]
    const ds = select(ctl, 'Dataset', ads.map((d) => [d, dsName(d)]), draw, 'mrms_rate')
    const net = select(ctl, 'Client', [['remote', 'remote (80 ms, 12.5 MB/s)'], ['region', 'in-region (20 ms, 100 MB/s)']], draw)
    const AN = { 'parquet-tuned-64k': 'Parquet, delta + byte-stream-split, 64k-row groups' }
    function draw() {
      const rows = d3.groups(access.filter((r) => r.dataset === ds.value), (r) => r.key).map(([k, v]) => ({ k, J: Object.fromEntries(v.map((r) => [r.job, r])) }))
      const cell = (j) => (r) => { const x = r.J[j]; return x ? `${fmtMs(x['t_' + net.value])} · ${fmtBytes(x.bytes)} · ${x.requests} req · CPU ${fmtMs(x.cpu_s)}` : '–' }
      table($('#access-table'), [{ label: 'format', get: (r) => AN[r.k] ?? repName(r.k) }, { label: 'size', num: true, get: (r) => fmtBytes(r.J.full.size) },
        { label: 'whole array', get: cell('full') }, { label: 'count, sum, count > p90', get: cell('stats') }, { label: 'one time step', get: cell('step') },
        { label: '256 × 256 box, all steps', get: cell('box') }], rows)
    }
    draw()
  }
}

main().catch((e) => { document.body.prepend(el('pre', { text: 'Failed to load data: ' + e.message })); console.error(e) })
