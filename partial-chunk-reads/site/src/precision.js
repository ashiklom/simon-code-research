import * as d3 from 'd3'
import { $, el, get, select, table, legend, lineChart, fmtX, fmtPct, fmtG, fmtBytes, fmtMs, dsLabel, SERIES } from './lib.js'

const [PR, EOF_] = await Promise.all([get('precision.json'), get('eof.json')])

// ------------------------------------------------------------------ precision layers
{
  const NAMES = { 'ieee-bytes': 'float bytes, MSB first (zstd per byte)', 'ieee-16/8/8': 'float bits split 16 / 8 / 8', 'ieee-8/4/4/4/4/8': 'float bits split 8 / 4 / 4 / 4 / 4 / 8',
    'resid-quant': 'value-domain refinement (quantise + pcodec)', 'resid-sz3': 'value-domain refinement (SZ3 on the remaining error)' }
  const keys = Object.keys(NAMES)
  const f = el('div', { class: 'filters' }); $('#p-controls').append(f)
  const dsS = select(f, 'Chunk', PR.map((d) => [d.dataset, dsLabel(d.dataset)]), draw)
  legend($('#p-legend'), [...keys.map((k, i) => ({ label: NAMES[k], color: SERIES[i] })), { label: 'single shot: SZ3', color: 'var(--ink2)', dot: 1 }, { label: 'single shot: quantise + pcodec / lossless codecs', color: 'var(--axis)', dot: 1 }])
  function draw() {
    const d = PR.find((x) => x.dataset === dsS.value), raw = d.raw_bytes
    const tipOf = (s) => [['of the raw size (cumulative)', fmtPct(s.bytes / raw)], ['cumulative bytes', fmtBytes(s.bytes)], ['max error ÷ range', s.maxerr === 0 ? 'exact' : fmtG(s.maxerr)], ['RMSE ÷ range', s.rmse === 0 ? 'exact' : fmtG(s.rmse)]]
    const series = keys.map((k, i) => ({ label: NAMES[k], color: SERIES[i], points: d.methods[k].steps.filter((s) => s.bytes > 0).map((s) => ({ x: s.bytes / raw, y: s.maxerr, name: s.label, tip: tipOf(s) })) }))
    const refs = (pred, color, label) => ({ label, color, markersOnly: true, points: d.references.filter(pred).map((s) => ({ x: s.bytes / raw, y: s.maxerr, name: s.codec, tip: tipOf(s) })) })
    series.push(refs((r) => r.codec === 'SZ3', 'var(--ink2)', 'single shot'), refs((r) => r.codec !== 'SZ3', 'var(--axis)', 'single shot'))
    lineChart($('#p-chart'), series, { xLabel: 'bytes read ÷ raw size (cumulative over layers)', yLabel: 'max error ÷ data range', yFloor: 1e-9 })
  }
  draw(); window.addEventListener('resize', draw)

  // progressive tax: cumulative bytes to reach each target vs the best single shot at that target
  const targets = [1e-2, 1e-3, 1e-4, 1e-5, 1e-6, 0]
  const bestRef = (d, t) => d3.min(d.references.filter((r) => r.target === t), (r) => r.bytes)
  const need = (d, k, t) => { const s = d.methods[k].steps.find((s) => (t === 0 ? s.maxerr === 0 : (s.target ? s.target <= t * 1.001 : s.maxerr <= t * 1.001))); return s ? s.bytes : null }
  table($('#p-tax'), [{ label: 'Layering', get: (k) => NAMES[k] },
    ...targets.map((t) => ({ label: t ? `to reach ${t.toExponential(0)} × range` : 'to reach exact bits', num: 1, get: (k) => { const v = PR.map((d) => { const n = need(d, k, t); return n ? n / bestRef(d, t) : null }).filter((v) => v != null); return v.length === PR.length ? fmtX(d3.median(v)) : v.length ? fmtX(d3.median(v)) + ` (${v.length}/${PR.length})` : '–' } }))], keys)
  table($('#p-sizes'), [{ label: 'Chunk', get: (d) => dsLabel(d.dataset) }, { label: 'Raw', num: 1, get: (d) => fmtBytes(d.raw_bytes) },
    ...[1e-2, 1e-3, 1e-4].map((t) => ({ label: `SZ3 at ${t.toExponential(0)}`, num: 1, get: (d) => fmtPct(d.references.find((r) => r.codec === 'SZ3' && r.target === t).bytes / d.raw_bytes) })),
    { label: 'pcodec lossless', num: 1, get: (d) => fmtPct(d.references.find((r) => r.codec.startsWith('pcodec')).bytes / d.raw_bytes) },
    ...keys.map((k) => ({ label: `${k}: all layers`, num: 1, get: (d) => fmtPct(d.methods[k].steps.at(-1).bytes / d.raw_bytes) }))], PR)
}

// ------------------------------------------------------------------ rank (EOF)
{
  const f = el('div', { class: 'filters' }); $('#e-controls').append(f)
  const dsS = select(f, 'Stack (240 time steps × 256 × 512)', EOF_.map((d) => [d.dataset, dsLabel(d.dataset.replace('_stack', ''))]), draw)
  legend($('#e-legend'), [{ label: 'time mean + first z EOFs', color: SERIES[0] }, { label: 'time mean + z strongest DCT-in-time coefficients', color: SERIES[1] }, { label: 'SZ3 on the 3-D stack at a coarser error bound', color: SERIES[2], dash: 1 }])
  function draw() {
    const d = EOF_.find((x) => x.dataset === dsS.value), raw = d.raw_bytes
    const mk = (m, color, label) => ({ label, color, points: d.methods[m].steps.map((s) => ({ x: s.bytes / raw, y: s.rmse, name: `z = ${s.z}`,
      tip: [['of the raw size', fmtPct(s.bytes / raw)], ['RMSE ÷ range', fmtG(s.rmse)], ['max error ÷ range', fmtG(s.maxerr)], ['variance explained', fmtPct(s.var_explained)], ['area-mean series RMSE ÷ range', fmtG(s.series_rmse)]] })) })
    const ref = { label: 'SZ3 3-D', color: SERIES[2], dash: true, points: d.references.filter((r) => r.rmse != null).sort((a, b) => a.bytes - b.bytes).map((r) => ({ x: r.bytes / raw, y: r.rmse, name: `max error ${r.target} × range`,
      tip: [['of the raw size', fmtPct(r.bytes / raw)], ['RMSE ÷ range', fmtG(r.rmse)], ['max error ÷ range', fmtG(r.maxerr)], ['area-mean series RMSE ÷ range', fmtG(r.series_rmse)]] })) }
    lineChart($('#e-chart'), [mk('eof', SERIES[0], 'EOF'), mk('dct-time', SERIES[1], 'DCT in time'), ref], { xLabel: 'bytes read ÷ raw size', yLabel: 'RMSE ÷ data range', yFloor: 1e-7 })
    const sz3 = d.references.find((r) => r.label === 'SZ3, 3-D stack'), per = d.references.find((r) => r.label.startsWith('SZ3, one'))
    const bestRef = Math.min(sz3.bytes, per.bytes)
    table($('#e-table'), [{ label: 'Modes read (z)', num: 1, get: (s) => s.z }, { label: 'Bytes ÷ raw', num: 1, get: (s) => fmtPct(s.bytes / raw) }, { label: 'Variance explained', num: 1, get: (s) => fmtPct(s.var_explained) },
      { label: 'RMSE ÷ range', num: 1, get: (s) => fmtG(s.rmse) }, { label: 'Max error ÷ range', num: 1, get: (s) => fmtG(s.maxerr) }, { label: 'Area-mean series RMSE ÷ range', num: 1, get: (s) => fmtG(s.series_rmse) },
      { label: 'Modes + residual to 10⁻³: bytes ÷ raw', num: 1, get: (s) => fmtPct(s.total_bytes / raw) }, { label: 'vs best SZ3 without modes', num: 1, get: (s) => fmtX(s.total_bytes / bestRef) }], d.methods.eof.steps)
  }
  draw(); window.addEventListener('resize', draw)
  const row = (d) => { const sz3 = d.references.find((r) => r.label === 'SZ3, 3-D stack'), per = d.references.find((r) => r.label.startsWith('SZ3, one')); const best = d3.least(d.methods.eof.steps, (s) => s.total_bytes), bd = d3.least(d.methods['dct-time'].steps, (s) => s.total_bytes)
    return { d, sz3, per, best, bd } }
  table($('#e-summary'), [{ label: 'Stack', get: (r) => dsLabel(r.d.dataset.replace('_stack', '')) }, { label: 'SZ3 3-D', num: 1, get: (r) => fmtPct(r.sz3.bytes / r.d.raw_bytes) }, { label: 'SZ3 per time step', num: 1, get: (r) => fmtPct(r.per.bytes / r.d.raw_bytes) },
    { label: 'Mean removed + SZ3 3-D', num: 1, get: (r) => fmtPct(r.d.anomaly_bytes / r.d.raw_bytes) },
    { label: 'Best EOF + residual', num: 1, get: (r) => `${fmtPct(r.best.total_bytes / r.d.raw_bytes)} (z = ${r.best.z})` }, { label: 'Best DCT + residual', num: 1, get: (r) => `${fmtPct(r.bd.total_bytes / r.d.raw_bytes)} (z = ${r.bd.z})` },
    { label: 'Variance in 8 EOFs', num: 1, get: (r) => fmtPct(r.d.methods.eof.steps.find((s) => s.z === 8).var_explained) }, { label: 'RMSE ÷ range, 8 EOFs', num: 1, get: (r) => fmtG(r.d.methods.eof.steps.find((s) => s.z === 8).rmse) },
    { label: 'Bytes for 8 EOFs ÷ raw', num: 1, get: (r) => fmtPct(r.d.methods.eof.steps.find((s) => s.z === 8).bytes / r.d.raw_bytes) }, { label: 'SVD CPU', num: 1, get: (r) => fmtMs(r.d.methods.eof.modes_s) }], EOF_.map(row))
}
