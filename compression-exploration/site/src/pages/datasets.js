import '../style.css'
import { h } from '../lib/ui.js'
import { loadJSON, loadResults, nav, f, meets } from '../lib/results.js'

nav('Datasets')

const KIND = {
  realistic: ['Simulated, realistic', 'Seeded generators that mimic the statistics of common science arrays (spectra, skewness, fill values, integer sensors).'],
  real: ['Real climate and remote-sensing data', 'Subsets (16–64 MB) cut from public cloud buckets: ERA5 (ARCO, Google Cloud), CMIP6 (Google Cloud), GOES-19, Sentinel-2, Copernicus DEM, MUR SST and GHCN-Daily (AWS Open Data).'],
  worst: ['Simulated worst cases', 'Each is built to defeat a specific class of compressor; the box under each card explains why.'],
  large: ['Large real datasets (≥ 256 MB)', 'Full-size arrays from the same buckets, run with a reduced set of codecs (the best of each family, default levels) to check that the conclusions hold at scale.'],
}

function fmtNum(x) {
  if (x == null) return '–'
  const a = Math.abs(x)
  if (a !== 0 && (a >= 1e6 || a < 1e-3)) return x.toExponential(3)
  return (+x.toPrecision(5)).toString()
}

async function main() {
  const [dsl, { recs }] = await Promise.all([loadJSON('datasets'), loadResults().catch(() => ({ recs: [] }))])
  const content = document.getElementById('content')
  const groups = {}
  for (const d of dsl) (groups[d.kind] ??= []).push(d)
  const toc = h('p', {}, Object.keys(KIND).filter((k) => groups[k]).map((k) => h('a', { href: '#' + k, style: { marginRight: '1rem' } }, KIND[k][0])))
  content.append(toc)
  for (const k of Object.keys(KIND)) {
    if (!groups[k]) continue
    content.append(h('h2', { id: k }, KIND[k][0]), h('p', { class: 'note' }, KIND[k][1]))
    const cards = h('div', { class: 'cards' })
    for (const d of groups[k]) {
      const s = d.stats
      const mine = recs.filter((r) => r.ds === d.name && r.ratio != null && !r.err)
      const bestLossless = mine.filter((r) => meets(r, 0)).reduce((a, b) => (b.ratio > (a?.ratio ?? 0) ? b : a), null)
      const best3 = mine.filter((r) => meets(r, 1e-3)).reduce((a, b) => (b.ratio > (a?.ratio ?? 0) ? b : a), null)
      cards.append(h('div', { class: 'card', id: d.name },
        h('img', { src: `./thumbs/${d.name}.webp`, alt: `preview of ${d.name}`, loading: 'lazy', width: 320, height: 200 }),
        h('h3', {}, d.title),
        h('div', {}, h('code', {}, d.name), ' ', h('span', { class: 'kind' }, d.kind)),
        h('p', {}, d.description || ''),
        h('div', { class: 'kv' },
          h('span', {}, 'shape'), h('span', {}, `${s.shape.join(' × ')}${d.dims ? ' (' + d.dims.join(', ') + ')' : ''}`),
          h('span', {}, 'type, size'), h('span', {}, `${s.dtype}, ${(s.nbytes / 2 ** 20).toFixed(1)} MiB`),
          d.units ? [h('span', {}, 'units'), h('span', {}, d.units)] : [],
          h('span', {}, 'range'), h('span', {}, `${fmtNum(s.min)} … ${fmtNum(s.max)}`),
          h('span', {}, 'mean ± sd'), h('span', {}, `${fmtNum(s.mean)} ± ${fmtNum(s.std)}`),
          s.nan_fraction ? [h('span', {}, 'NaN'), h('span', {}, `${(100 * s.nan_fraction).toFixed(1)}%`)] : [],
          s.zero_fraction > 0.01 ? [h('span', {}, 'zeros'), h('span', {}, `${(100 * s.zero_fraction).toFixed(1)}%`)] : [],
          h('span', { title: 'distinct values in a sample of up to 2^20 values' }, 'distinct (sample)'), h('span', {}, s.distinct_in_sample?.toLocaleString() ?? '–'),
          h('span', { title: 'Shannon entropy of the values in the sample, in bits per value (an upper bound for order-0 coders on this sample size)' }, 'value entropy'), h('span', {}, s.sample_entropy_bits != null ? `${s.sample_entropy_bits.toFixed(2)} bits/value` : '–'),
          h('span', { title: 'correlation between consecutive values along the last axis' }, 'lag-1 autocorr.'), h('span', {}, s.lag1_autocorr != null ? s.lag1_autocorr.toFixed(3) : '–'),
          bestLossless ? [h('span', {}, 'best lossless'), h('span', {}, `${f.ratio(bestLossless.ratio)}× (${bestLossless.pipe})`)] : [],
          best3 ? [h('span', {}, 'best at 10⁻³'), h('span', {}, `${f.ratio(best3.ratio)}× (${best3.pipe})`)] : [],
        ),
        d.source ? h('p', { class: 'note' }, 'Source: ', d.source) : null,
        d.worst_for ? h('div', { class: 'worst' }, h('b', {}, 'Worst case for: '), d.worst_for, h('br'), d.why) : null,
      ))
    }
    content.append(cards)
  }
}

main().catch((e) => {
  document.getElementById('content').textContent = 'Failed to load: ' + e
  console.error(e)
})
