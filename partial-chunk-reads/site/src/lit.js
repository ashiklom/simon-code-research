// Ideas from the literature: co-msb, co-wbp, co-zpyr, zlib restart points; aggregates, zone-map pyramid, planner,
// task-based ladders, index placement.  Everything reads lit.json.
import * as d3 from 'd3'
import { $, el, get, select, table, legend, lineChart, showTip, hideTip, fmtX, fmtPct, fmtMs, fmtG, fmtBytes, dsLabel, SERIES } from './lib.js'

const L = await get('lit.json')
const med = (xs) => d3.median(xs)

// ---- strip chart: one row per method, x on a log scale, a dot per chunk and a tick at the median ----------------
function strip(box, rows, { xLabel, fmt = fmtPct, domain }) {
  const W = Math.max(600, box.clientWidth || 960), rh = 34, ml = Math.min(430, W * 0.44), H = rows.length * rh + 46
  const all = rows.flatMap((r) => r.dots.map((d) => d.v)).filter((v) => v > 0)
  const x = d3.scaleLog(domain ?? [d3.min(all) * 0.8, Math.max(1, d3.max(all) * 1.1)], [ml, W - 24]).clamp(true).nice()
  const svg = d3.create('svg').attr('viewBox', `0 0 ${W} ${H}`).attr('width', '100%').attr('role', 'img').attr('aria-label', 'Dot chart of ' + xLabel + ' by method')
  svg.append('g').attr('transform', `translate(0,${H - 34})`).call(d3.axisBottom(x).ticks(6, fmt).tickSize(-(H - 42))).select('.domain').remove()
  svg.append('text').attr('x', (W + ml) / 2).attr('y', H - 4).attr('text-anchor', 'middle').text(xLabel)
  const g = svg.append('g').selectAll('g').data(rows).join('g').attr('transform', (r, i) => `translate(0,${8 + i * rh})`)
  g.append('text').attr('x', ml - 10).attr('y', 15).attr('text-anchor', 'end').text((r) => r.label)
  g.each(function (r) {
    const s = d3.select(this)
    s.selectAll('circle').data(r.dots).join('circle').attr('cx', (d) => x(Math.max(d.v, x.domain()[0]))).attr('cy', 11).attr('r', 4)
      .attr('fill', r.color ?? 'var(--c1)').attr('fill-opacity', 0.55).attr('stroke', 'var(--surface)').attr('stroke-width', 1.5)
      .on('pointermove', (ev, d) => showTip(ev, d.tip ?? [[xLabel, fmt(d.v)]], `${r.label}: ${d.name}`)).on('pointerleave', hideTip)
    const m = med(r.dots.map((d) => d.v))
    if (m != null) {
      s.append('rect').attr('x', x(Math.max(m, x.domain()[0])) - 1.5).attr('y', 0).attr('width', 3).attr('height', 22).attr('rx', 1.5).attr('fill', 'var(--ink)')
    }
  })
  box.replaceChildren(svg.node())
}

// =================================================================================================== 1. formats
{
  const F = L.formats, Z = L.zpyr_formats.filter((r) => r.size === 'small'), P = d3.groups(L.curves.filter((r) => r.ladder === 'resolution' && r.label.startsWith('1x')), (r) => r.dataset + r.kernel).map(([, g]) => g[0])
  const zl = L.zlib.filter((r) => r.size === 'small' && r.rows !== undefined)
  const by = d3.group(F, (r) => r.dataset)
  const rel = (fmt, ref) => [...by.values()].map((g) => g.find((r) => r.format === fmt).bytes / g.find((r) => r.format === ref).bytes)
  const rows = [
    { f: 'co-msb (64 bins)', ref: 'co-hist', v: rel('co-msb', 'co-hist') },
    { f: 'co-msb (256 bins)', ref: 'co-hist', v: rel('co-msb-256', 'co-hist') },
    { f: 'co-zpyr (64 × 64 tiles)', ref: 'co-block', v: Z.filter((r) => r.format === 'co-zpyr-64').map((r) => r.bytes / r.ref_bytes) },
    { f: 'co-zpyr (32 × 32 tiles)', ref: 'co-block', v: Z.filter((r) => r.format === 'co-zpyr-32').map((r) => r.bytes / r.ref_bytes) },
    { f: 'co-wbp, Haar', ref: 'co-wavelet, Haar (same quantisation)', v: P.filter((r) => r.kernel === 'haar').map((r) => r.bytes / r.co_wavelet_bytes) },
    { f: 'co-wbp, 5/3', ref: 'co-wavelet, 5/3 (same quantisation)', v: P.filter((r) => r.kernel === '53').map((r) => r.bytes / r.co_wavelet_bytes) },
    { f: 'zlib, restart every 64 rows', ref: 'plain zlib', v: zl.filter((r) => !r.shuffle && r.rows === 64).map((r) => r.bytes / r.plain_bytes) },
    { f: 'zlib, restart every 16 rows', ref: 'plain zlib', v: zl.filter((r) => !r.shuffle && r.rows === 16).map((r) => r.bytes / r.plain_bytes) },
  ]
  table($('#fmt-size'), [{ label: 'Format', get: (r) => r.f }, { label: 'Compared with', get: (r) => r.ref }, { label: 'Chunks', num: 1, get: (r) => r.v.length },
    { label: 'Size, median', num: 1, get: (r) => fmtX(med(r.v), 3) }, { label: 'Range', num: 1, get: (r) => `${fmtX(d3.min(r.v), 2)} – ${fmtX(d3.max(r.v), 2)}` }], rows)
  const ds = [...by.keys()]
  table($('#fmt-perds'), [{ label: 'Chunk', get: (d) => dsLabel(d) }, { label: 'Uncompressed', num: 1, get: (d) => fmtBytes(by.get(d)[0].raw) },
    ...['co-hist', 'co-msb', 'co-msb-256', 'co-block'].map((f) => ({ label: f === 'co-msb-256' ? 'co-msb 256 bins' : f, num: 1, get: (d) => fmtX(by.get(d)[0].raw / by.get(d).find((r) => r.format === f).bytes) })),
    { label: 'co-zpyr 64', num: 1, get: (d) => { const r = Z.find((x) => x.dataset === d && x.format === 'co-zpyr-64'); return r ? fmtX(r.raw / r.bytes) : '–' } }], ds)
}

// =================================================================================================== 2. aggregates
{
  const A = L.agg
  const qs = [...new Set(A.filter((r) => !r.query.startsWith('=')).map((r) => r.query))]
  const f = el('div', { class: 'filters' }); $('#agg-controls').append(f)
  const qS = select(f, 'Predicate (floats and 16-bit integers; class queries are in the table)', qs, draw)
  const M = [
    ['co-hist', 'table only (bounds + estimate)', 'co-hist: bin table only (bounds)'],
    ['co-msb', 'table only (bounds + estimate)', 'co-msb: bin table only (bounds)'],
    ['co-block', 'front index only (bounds)', 'co-block: front index only (bounds)'],
    ['co-msb', 'table + low bits of edge bins (exact)', 'co-msb: table + edge bins (exact count and sum)'],
    ['co-msb-256', 'table + low bits of edge bins (exact)', 'co-msb, 256 bins: table + edge bins (exact)'],
    ['co-block', 'front index + edge blocks', 'co-block: front index + edge blocks (exact count)'],
    ['co-msb', 'positions of matches (exact)', 'co-msb: positions of all matches (exact)'],
    ['co-hist', 'full read', 'any format: full read (co-hist shown)'],
  ]
  function draw() {
    const rows = A.filter((r) => r.query === qS.value)
    strip($('#agg-chart'), M.map(([fmt, m, label], i) => ({ label, color: i < 3 ? 'var(--c2)' : i < 7 ? 'var(--c1)' : 'var(--ink2)',
      dots: rows.filter((r) => r.format === fmt && r.method === m).map((r) => ({ v: r.bytes_read / r.raw, name: dsLabel(r.dataset), tip: [['bytes read ÷ uncompressed', fmtPct(r.bytes_read / r.raw)], ['rounds', r.rounds], ['modelled remote time', fmtMs(r.t_remote)]] })) })),
    { xLabel: 'bytes read ÷ uncompressed chunk', domain: [0.003, 1] })
    const b = (fmt, m) => rows.filter((r) => r.format === fmt && r.method === m)
    const w = (rs, k) => med(rs.map((r) => (r[k + '_hi'] - r[k + '_lo']) / Math.max(Math.abs(r[k === 'n' ? 'n_true' : 's_true']), k === 'n' ? 1 : 1e-30)))
    table($('#agg-table'), [{ label: 'Method', get: (r) => r[2] }, { label: 'Bytes read ÷ uncompressed', num: 1, get: (r) => fmtPct(med(b(r[0], r[1]).map((x) => x.bytes_read / x.raw))) },
      { label: 'Rounds', num: 1, get: (r) => fmtG(med(b(r[0], r[1]).map((x) => x.rounds))) },
      { label: 'Remote time', num: 1, get: (r) => fmtMs(med(b(r[0], r[1]).map((x) => x.t_remote))) },
      { label: 'Count bound width ÷ true count', num: 1, get: (r) => (r[1].includes('bounds') ? fmtG(w(b(r[0], r[1]), 'n')) : 'exact') },
      { label: 'Estimate error (count)', num: 1, get: (r) => (r[1].includes('bounds') && r[0] !== 'co-block' ? fmtPct(med(b(r[0], r[1]).map((x) => Math.abs(x.n_est - x.n_true) / Math.max(x.n_true, 1)))) : '–') }], M)
  }
  draw()
  const C = A.filter((r) => r.query.startsWith('='))
  table($('#agg-class'), [{ label: 'Chunk', get: (r) => dsLabel(r.dataset) }, { label: 'Query', get: (r) => r.query }, { label: 'Matches', num: 1, get: (r) => fmtPct(r.n_true / r.n_valid) },
    { label: 'co-msb: positions', num: 1, get: (r) => fmtPct(C.find((x) => x.dataset === r.dataset && x.query === r.query && x.format === 'co-msb' && x.method.startsWith('positions')).bytes_read / r.raw) },
    { label: 'co-block: front + edge blocks', num: 1, get: (r) => fmtPct(C.find((x) => x.dataset === r.dataset && x.query === r.query && x.format === 'co-block' && x.method === 'front index + edge blocks').bytes_read / r.raw) },
    { label: 'Full read (co-hist)', num: 1, get: (r) => fmtPct(r.chunk_bytes / r.raw) }],
  C.filter((r) => r.format === 'co-hist' && r.method === 'full read'))
}

// =================================================================================================== 3. zone-map pyramid
{
  const Z = L.zpyr
  const f = el('div', { class: 'filters' }); $('#zp-controls').append(f)
  const sS = select(f, 'Chunk size', [['large', 'large (4–32 MB)'], ['small', 'small (1–4 MB)']], draw)
  const qS = select(f, 'Predicate', [...new Set(Z.filter((r) => !r.query.startsWith('=')).map((r) => r.query))], draw)
  const M = [['co-block', 'flat index, min + width bounds', 'co-block: flat index, min + 2^width bound', 'var(--c3)'],
    ['co-zpyr-64', 'flat index, exact min/max', 'co-zpyr: flat index, exact block min/max', 'var(--c2)'],
    ['co-zpyr-128', 'pyramid: chunk, tile, block', 'co-zpyr: pyramid, 128 × 128 tiles', 'var(--c1)'],
    ['co-zpyr-64', 'pyramid: chunk, tile, block', 'co-zpyr: pyramid, 64 × 64 tiles', 'var(--c1)'],
    ['co-zpyr-32', 'pyramid: chunk, tile, block', 'co-zpyr: pyramid, 32 × 32 tiles', 'var(--c1)']]
  function draw() {
    const rows = Z.filter((r) => r.size === sS.value && r.query === qS.value)
    const pick = (m) => rows.filter((r) => r.format === m[0] && r.method === m[1])
    strip($('#zp-chart'), M.map((m) => ({ label: m[2], color: m[3], dots: pick(m).map((r) => ({ v: r.bytes_read / r.raw, name: dsLabel(r.dataset),
      tip: [['bytes read ÷ uncompressed', fmtPct(r.bytes_read / r.raw)], ['rounds', r.rounds], ['remote time', fmtMs(r.t_remote)], ['blocks read', r.blocks_read], ['blocks with a match', r.hit_blocks]] })) })),
    { xLabel: 'bytes read ÷ uncompressed chunk (exact count of matches)', domain: [0.0005, 1] })
    table($('#zp-table'), [{ label: 'Method', get: (m) => m[2] }, { label: 'Bytes read ÷ uncompressed', num: 1, get: (m) => fmtPct(med(pick(m).map((r) => r.bytes_read / r.raw))) },
      { label: 'Rounds', num: 1, get: (m) => fmtG(med(pick(m).map((r) => r.rounds))) }, { label: 'Requests', num: 1, get: (m) => fmtG(med(pick(m).map((r) => r.requests))) },
      { label: 'Remote time', num: 1, get: (m) => fmtMs(med(pick(m).map((r) => r.t_remote))) }, { label: 'In-region time', num: 1, get: (m) => fmtMs(med(pick(m).map((r) => r.t_in))) },
      { label: 'Blocks decoded ÷ blocks with a match', num: 1, get: (m) => fmtX(med(pick(m).filter((r) => r.hit_blocks > 0).map((r) => r.blocks_read / r.hit_blocks)), 1) }], M)
  }
  draw()
}

// =================================================================================================== 4. zlib windows
{
  const Z = L.zlib.filter((r) => r.rows !== undefined), B = L.zlib.filter((r) => r.format === 'co-block')
  const f = el('div', { class: 'filters' }); $('#zl-controls').append(f)
  const sS = select(f, 'Chunk size', [['small', 'small (1–4 MB)'], ['large', 'large (4–32 MB)']], draw)
  const wS = select(f, 'Window', [['128 x 128 window', '128 × 128 window'], ['64-row band', '64-row band (full width)']], draw)
  function draw() {
    const rows = Z.filter((r) => r.size === sS.value)
    const grp = d3.groups(rows, (r) => `${r.shuffle ? 'shuffle + ' : ''}zlib${r.rows ? `, restart every ${r.rows} rows` : ' (plain)'}`)
    const out = grp.map(([label, g]) => ({ label, size: med(g.map((r) => r.bytes / r.plain_bytes)), side: med(g.map((r) => r.side_bytes)), zran: g[0].rows ? med(g.filter((r) => r.zran_side_bytes).map((r) => r.zran_side_bytes / r.bytes)) : null,
      cold: med(g.map((r) => r[wS.value].cold.bytes_read / r.raw)), cached: med(g.map((r) => r[wS.value].cached.bytes_read / r.raw)), rc: med(g.map((r) => r[wS.value].cold.rounds)), tr: med(g.map((r) => r[wS.value].cold.t_remote)) }))
    const cb = B.filter((r) => r.size === sS.value && r.window === wS.value)
    out.push({ label: 'co-block (8 × 8 blocks, front index)', size: null, side: null, zran: null, cold: med(cb.map((r) => r.bytes_read / r.raw)), cached: null, rc: med(cb.map((r) => r.rounds)), tr: med(cb.map((r) => r.t_remote)) })
    table($('#zl-table'), [{ label: 'Format', get: (r) => r.label }, { label: 'Size vs plain zlib', num: 1, get: (r) => (r.size == null ? '–' : fmtX(r.size, 3)) },
      { label: 'Sidecar', num: 1, get: (r) => (r.side == null ? '–' : fmtBytes(r.side)) }, { label: 'zran-style sidecar ÷ chunk', num: 1, get: (r) => (r.zran == null ? '–' : fmtPct(r.zran)) },
      { label: 'Window: bytes read ÷ uncompressed', num: 1, get: (r) => fmtPct(r.cold) }, { label: 'Rounds (sidecar not cached)', num: 1, get: (r) => fmtG(r.rc) }, { label: 'Remote time', num: 1, get: (r) => fmtMs(r.tr) }], out)
  }
  draw()
}

// =================================================================================================== 5. planner
{
  const P = L.plan
  const f = el('div', { class: 'filters' }); $('#pl-controls').append(f)
  const kS = select(f, 'Target', [['rmse', 'RMS error'], ['max', 'maximum error']], draw)
  const wS = select(f, 'Wavelet', [['haar', 'Haar'], ['53', '5/3']], draw)
  function draw() {
    const rows = P.filter((r) => r.kind === kS.value && r.kernel === wS.value)
    const ds = [...new Set(rows.map((r) => r.dataset))]
    lineChart($('#pl-chart'), [
      ...ds.map((d, i) => ({ label: dsLabel(d), color: SERIES[i % 6], markersOnly: true, points: rows.filter((r) => r.dataset === d).map((r) => ({ x: r.target, y: r.actual, name: `target ${fmtG(r.target)}`,
        tip: [['target', fmtG(r.target)], ['predicted from the header', fmtG(r.pred)], ['actual', fmtG(r.actual)], ['bytes read ÷ uncompressed', fmtPct(r.read)]] })) })),
      { label: 'actual = target', color: 'var(--ink2)', dash: true, points: [...new Set(rows.map((r) => r.target))].sort(d3.ascending).map((t) => ({ x: t, y: t, tip: [] })) },
    ], { xLabel: `target ${kS.value === 'rmse' ? 'RMS' : 'maximum'} error ÷ range`, yLabel: 'achieved error ÷ range', xFmt: fmtG, yFloor: 1e-6 })
    legend($('#pl-legend'), [...ds.map((d, i) => ({ label: dsLabel(d), color: SERIES[i % 6], dot: true })), { label: 'achieved = target', color: 'var(--ink2)', dash: true }])
    const ts = [...new Set(rows.map((r) => r.target))].sort(d3.descending)
    table($('#pl-table'), [{ label: 'Target ÷ range', num: 1, get: (t) => fmtG(t) },
      { label: 'Met', num: 1, get: (t) => { const g = rows.filter((r) => r.target === t); return `${g.filter((r) => r.met).length} / ${g.length}` } },
      { label: 'Actual ÷ predicted (median)', num: 1, get: (t) => fmtG(med(rows.filter((r) => r.target === t).map((r) => r.actual / r.pred)), 3) },
      { label: 'Planner: bytes read', num: 1, get: (t) => fmtPct(med(rows.filter((r) => r.target === t).map((r) => r.read))) },
      { label: 'Best resolution-only cut (oracle)', num: 1, get: (t) => fmtPct(med(rows.filter((r) => r.target === t).map((r) => r.oracle_resolution ?? r.full))) },
      { label: 'Best precision-only cut (oracle)', num: 1, get: (t) => fmtPct(med(rows.filter((r) => r.target === t).map((r) => r.oracle_precision ?? r.full))) },
      { label: 'Full read', num: 1, get: (t) => fmtPct(med(rows.filter((r) => r.target === t).map((r) => r.full))) }], ts)
  }
  draw()
}

// =================================================================================================== 6. tasks
{
  const C = L.curves
  const TASK = { rmse: 'RMS error ÷ range (the values themselves)', hist: 'histogram (64 bins): total variation distance', grad: 'gradient magnitude: RMS error ÷ RMS gradient',
    contour: 'contour at the median: fraction of pixels on the wrong side', regional: '32 × 32 regional means: RMS error ÷ range', maxerr: 'maximum error ÷ range' }
  const LAD = [['resolution', 'resolution only (overview, upsampled by the wavelet)', 'var(--c1)'], ['precision (wavelet planes)', 'precision only (same planes dropped at every level)', 'var(--c2)'],
    ['mixed (greedy planner)', 'mixed (planner order)', 'var(--c3)'], ['precision (co-planes, 4-bit)', 'precision of the raw values (co-planes, 4-bit planes)', 'var(--c4)']]
  const f = el('div', { class: 'filters' }); $('#tk-controls').append(f)
  const dS = select(f, 'Chunk', [...new Set(C.map((r) => r.dataset))].map((d) => [d, dsLabel(d)]), draw)
  const tS = select(f, 'Task', Object.entries(TASK), draw, 'grad')
  const kS = select(f, 'Wavelet', [['haar', 'Haar'], ['53', '5/3']], draw)
  function draw() {
    const rows = C.filter((r) => r.dataset === dS.value && (r.kernel === kS.value || r.kernel === ''))
    const series = LAD.map(([k, label, color]) => ({ label, color, points: rows.filter((r) => r.ladder === k && r[tS.value] != null).sort((a, b) => a.read - b.read)
      .map((r) => ({ x: Math.max(r.read, 1e-5), y: r[tS.value], name: r.label, tip: [['bytes read ÷ uncompressed', fmtPct(r.read)], [TASK[tS.value], fmtG(r[tS.value])], ['RMS error ÷ range', fmtG(r.rmse)]] })) })).filter((s) => s.points.length)
    lineChart($('#tk-chart'), series, { xLabel: 'bytes read ÷ uncompressed chunk', yLabel: TASK[tS.value].split(':')[0], yFloor: 1e-7 })
    legend($('#tk-legend'), series.map((s) => ({ label: s.label, color: s.color })))
  }
  draw()
  // bytes needed per task at a fixed task error, by ladder: medians over chunks
  const need = (ds, lad, task, tol, kern) => {
    const g = C.filter((r) => r.dataset === ds && r.ladder === lad && (r.kernel === kern || r.kernel === '') && r[task] != null && r[task] <= tol)
    return g.length ? d3.min(g, (r) => r.read) : null
  }
  const TOL = { hist: 0.01, grad: 0.1, contour: 0.01, regional: 1e-3, rmse: 1e-3 }
  const dsl = [...new Set(C.map((r) => r.dataset))]
  table($('#tk-table'), [{ label: 'Task', get: (t) => TASK[t].split(':')[0] }, { label: 'Tolerance', num: 1, get: (t) => fmtG(TOL[t]) },
    ...LAD.map(([k, label]) => ({ label: label.split(' (')[0] + (k.includes('co-planes') ? ' (raw bits)' : k.includes('wavelet') ? ' (wavelet)' : ''), num: 1,
      get: (t) => { const v = dsl.map((d) => need(d, k, t, TOL[t], 'haar')); const ok = v.filter((x) => x != null); return `${fmtPct(med(ok))}${ok.length < v.length ? ` (${v.length - ok.length} never)` : ''}` } }))],
  Object.keys(TOL))
}

// =================================================================================================== 7. placement
{
  const P = L.placement
  const LAY = { front: 'front (co-*)', footer: 'footer, sections in the same order', 'footer-rev': 'footer, summaries next to it (Parquet-like)', sidecar: 'sidecar object', 'sidecar-cached': 'sidecar, already cached' }
  const f = el('div', { class: 'filters' }); $('#ip-controls').append(f)
  const sS = select(f, 'Chunk size', [['small', 'small (1–4 MB)'], ['large', 'large (4–32 MB)']], draw)
  const pS = select(f, 'Client', [['t_remote', 'remote (80 ms, 100 Mbit/s)'], ['t_in', 'in-region (20 ms, 800 Mbit/s)']], draw)
  function draw() {
    const rows = P.filter((r) => r.size === sS.value)
    const uc = d3.groups(rows, (r) => `${r.format}: ${r.usecase}`)
    table($('#ip-table'), [{ label: 'Format and read', get: (g) => g[0] },
      ...Object.entries(LAY).map(([k, label]) => ({ label: `${label}: rounds / time`, num: 1, get: (g) => `${fmtG(med(g[1].map((r) => r.layouts[k].rounds)))} / ${fmtMs(med(g[1].map((r) => r.layouts[k][pS.value])))}` }))], uc)
    strip($('#ip-chart'), Object.entries(LAY).filter(([k]) => k !== 'front').map(([k, label], i) => ({ label, color: SERIES[i], dots: rows.map((r) => ({ v: r.layouts[k][pS.value] / r.layouts.front[pS.value], name: `${dsLabel(r.dataset)}, ${r.format}: ${r.usecase}`,
      tip: [['time ÷ front layout', fmtX(r.layouts[k][pS.value] / r.layouts.front[pS.value])], ['rounds', `${r.layouts[k].rounds} (front ${r.layouts.front.rounds})`]] })) })),
    { xLabel: 'modelled time ÷ time with the table of contents at the front', fmt: (v) => fmtX(v, v < 1 ? 2 : 1), domain: [0.4, 4] })
  }
  draw()
}
