// Datasets page: one row per array, with the zero fraction and the reference floors.
import { $, el, get, fmtBytes, table } from './lib.js'
import { dsName } from './labels.js'

async function main() {
  const meta = await get('datasets.json')
  const pct = (x) => (x == null ? '–' : (100 * x).toFixed(x > 0.99 ? 2 : 1) + '%')
  const real = meta.filter((d) => d.kind !== 'sweep')
  table($('#ds-real'), [
    { label: 'dataset', get: (d) => el('span', {}, el('b', { text: dsName(d.dataset) }), el('br'), el('span', { class: 'note', text: d.description })) },
    { label: 'shape, type', get: (d) => `${d.shape} ${d.dtype}` }, { label: 'size', num: true, get: (d) => fmtBytes(d.raw_bytes) },
    { label: 'background', num: true, get: (d) => String(d.background) }, { label: 'background cells', num: true, get: (d) => pct(d.zf) },
    { label: 'distinct values', num: true, get: (d) => (d.vals_distinct ?? 0).toLocaleString('en-US') },
    { label: 'positions floor', num: true, get: (d) => fmtBytes(d.mask_kt_spacetime_bytes ?? d.mask_kt_space_bytes) },
    { label: 'source', get: (d) => el('span', { class: 'note', text: d.source }) },
  ], real)
  const sw = meta.filter((d) => d.kind === 'sweep').sort((a, b) => (a.sweep_layout + a.sweep_values).localeCompare(b.sweep_layout + b.sweep_values) || a.sweep_zf - b.sweep_zf)
  table($('#ds-sweep'), [
    { label: 'layout', get: (d) => d.sweep_layout }, { label: 'values', get: (d) => (d.sweep_values === 'q01' ? '0.1 mm/h steps' : 'full mantissa') },
    { label: 'zeros', num: true, get: (d) => pct(d.zf) }, { label: 'nonzero cells', num: true, get: (d) => d.mask_value_cells.toLocaleString('en-US') },
    { label: 'distinct values', num: true, get: (d) => d.vals_distinct.toLocaleString('en-US') },
    { label: 'positions: i.i.d. floor', num: true, get: (d) => fmtBytes(d.mask_h0_bytes) },
    { label: 'positions: context floor', num: true, get: (d) => fmtBytes(d.mask_kt_spacetime_bytes) },
    { label: 'values, raw', num: true, get: (d) => fmtBytes(d.vals_raw_bytes) },
  ], sw)
}

main().catch((e) => { document.body.prepend(el('pre', { text: 'Failed to load data: ' + e.message })); console.error(e) })
