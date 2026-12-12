import * as d3 from 'd3'
import { $, el, get, select, table, ratioBars, fmtX, fmtPct, fmtMs, fmtG, dsLabel } from './lib.js'

const P = (await get('pyramid.json')).filter((r) => !r.error)
const LAYOUT = {
  flat: 'full resolution only (no overviews)', cog: 'full resolution + independent overviews (COG)', 'lap-nn': 'overview + deltas, nearest-neighbour predictor (4 per 2×2)',
  'lap-lin': 'overview + deltas, bilinear predictor (4 per 2×2)', haar: 'overview + deltas, non-redundant (Haar / S-transform)', w53: 'reversible 5/3 wavelet', interp: 'decimated overview + cubic-interpolation deltas',
}
const BE = { pco: 'pcodec', zstd: 'shuffle + zstd-9 (+ horizontal differencing)', huff: 'Huffman / zstd integer coder' }
const MODES = [...new Set(P.map((r) => r.mode))]
const f = el('div', { class: 'filters' })
$('#controls').append(f)
const beS = select(f, 'Entropy coder (same for every layout)', Object.entries(BE), draw)
const moS = select(f, 'Data', MODES.map((m) => [m, m === 'lossless' ? 'integer rasters, lossless' : m === 'lossy 1e-3' ? 'float fields quantised to 10⁻³ × range' : 'float fields, lossless (bit patterns)']), draw)
const refS = select(f, 'Compare with', [['flat', 'full resolution only'], ['cog', 'COG (full resolution + overviews)']], draw)

function draw() {
  const rows = P.filter((r) => r.backend === beS.value && r.mode === moS.value)
  const by = d3.group(rows, (r) => r.dataset)
  const ref = refS.value
  const rel = (r, k = 'bytes') => r[k] / by.get(r.dataset).find((x) => x.layout === ref)[k]
  const layouts = Object.keys(LAYOUT).filter((l) => l !== ref)
  ratioBars($('#size'), layouts.map((l) => {
    const rs = rows.filter((r) => r.layout === l)
    return { label: LAYOUT[l], value: d3.median(rs, (r) => rel(r)), dots: rs.map((r) => ({ v: rel(r), name: dsLabel(r.dataset) })) }
  }), { refLabel: ref === 'flat' ? 'full resolution only, same coder' : 'COG layout, same coder', domain: ref === 'flat' ? [0.6, 2] : [0.4, 1.3] })

  const flat = (r) => by.get(r.dataset).find((x) => x.layout === 'flat')
  table($('#cost'), [
    { label: 'Layout', get: (g) => LAYOUT[g.l] }, { label: 'Chunks', num: 1, get: (g) => g.n },
    { label: 'Size vs full-res only', num: 1, get: (g) => fmtX(g.size) }, { label: 'Size vs COG', num: 1, get: (g) => fmtX(g.cog) },
    { label: 'Encode CPU vs full-res only', num: 1, get: (g) => fmtX(g.enc, 1) }, { label: 'Full-res decode CPU vs full-res only', num: 1, get: (g) => fmtX(g.dec, 1) },
    { label: 'Bytes for the 2× overview', num: 1, get: (g) => fmtPct(g.o2) }, { label: '8× overview', num: 1, get: (g) => fmtPct(g.o8) }, { label: '32× overview', num: 1, get: (g) => fmtPct(g.o32) },
    { label: '8× overview RMSE ÷ range vs block mean', num: 1, get: (g) => fmtG(g.rmse8) },
  ], Object.keys(LAYOUT).map((l) => {
    const rs = rows.filter((r) => r.layout === l)
    return { l, n: rs.length, size: d3.median(rs, (r) => r.bytes / flat(r).bytes), cog: d3.median(rs, (r) => r.bytes / by.get(r.dataset).find((x) => x.layout === 'cog').bytes),
      enc: d3.median(rs, (r) => r.enc_s / flat(r).enc_s), dec: d3.median(rs, (r) => r.dec_s / flat(r).dec_s),
      o2: d3.median(rs, (r) => r.overview['2'].bytes / r.bytes), o8: d3.median(rs, (r) => r.overview['8'].bytes / r.bytes), o32: d3.median(rs, (r) => r.overview['32'].bytes / r.bytes), rmse8: d3.median(rs, (r) => r.overview['8'].rmse) }
  }))

  const ds = [...by.keys()]
  table($('#perds'), [{ label: 'Chunk', get: (d) => dsLabel(d) }, { label: 'Full-res only: ratio', num: 1, get: (d) => fmtX(by.get(d).find((x) => x.layout === 'flat').ratio) },
    ...Object.keys(LAYOUT).filter((l) => l !== 'flat').map((l) => ({ label: l, num: 1, get: (d) => { const r = by.get(d).find((x) => x.layout === l); return r ? fmtX(r.bytes / by.get(d).find((x) => x.layout === 'flat').bytes) : '–' } }))], ds)

  // best coder per layout, and the stock pyramid codecs
  const all = P.filter((r) => r.mode === moS.value)
  const best = d3.rollups(all.filter((r) => r.backend !== 'stock'), (g) => d3.least(g, (r) => r.bytes), (r) => r.dataset, (r) => r.layout)
  const bflat = new Map(best.map(([d, ls]) => [d, new Map(ls).get('flat').bytes]))
  const cand = [...Object.keys(LAYOUT).map((l) => ({ label: LAYOUT[l] + ' (best of the three coders)', rs: best.map(([d, ls]) => ({ d, r: new Map(ls).get(l) })).filter((x) => x.r) })),
    ...[...new Set(all.filter((r) => r.backend === 'stock').map((r) => r.layout))].map((l) => ({ label: l, rs: all.filter((r) => r.backend === 'stock' && r.layout === l).map((r) => ({ d: r.dataset, r })) }))]
  table($('#best'), [{ label: 'Format', get: (c) => c.label }, { label: 'Chunks', num: 1, get: (c) => c.rs.length }, { label: 'Compression ratio (median)', num: 1, get: (c) => fmtX(d3.median(c.rs, (x) => x.r.ratio)) },
    { label: 'Size vs best full-res-only', num: 1, get: (c) => fmtX(d3.median(c.rs, (x) => x.r.bytes / bflat.get(x.d))) }], cand.filter((c) => c.rs.length))
}
draw(); window.addEventListener('resize', draw)
