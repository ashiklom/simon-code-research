import '../style.css'
import { h, select } from '../lib/ui.js'
import { loadJSON, loadResults, meets, nav, f } from '../lib/results.js'
import { tip, esc, seqStep, seqStyle, sortableTable } from '../lib/table.js'

nav('New combinations')

// re-implemented lossy stage -> the integrated codec(s) it comes from
const STAGES = [
  ['sz3-pred', 'SZ3 interpolation predictor', ['sz3'], 'Multilevel cubic interpolation with SZ3\'s level-wise error bound and linear quantizer (radius 32768), ported to numba from SZ3 3.x. Outputs one signed integer code per value; unpredictable values are stored separately.'],
  ['sz3-lorenzo', 'Lorenzo predictor', ['sz3-lr'], 'First-order 3-D Lorenzo prediction from already-reconstructed neighbours, with the same quantizer (the core of SZ 1.4/2.x).'],
  ['lerc-block', 'LERC-style block quantization', ['lerc'], 'Per 8×8 block: subtract the block minimum and quantize with step 2·eb. LERC then bit-stuffs each block with the minimum number of bits; here the integer grid goes to another encoder.'],
  ['cdf97', 'CDF 9/7 wavelet', ['sperr', 'j2k-lossy', 'htj2k-lossy', 'ebcc'], 'Full-depth multilevel CDF 9/7 wavelet (the JPEG 2000 / SPERR filter) with uniform quantization of all coefficients. Unlike SPERR this is not point-wise error-bounded: the step is swept and each result is placed at the tolerance it actually meets.'],
  ['dct8', '8×8 DCT', ['jpeg', 'jpeg12'], 'Orthonormal 8×8 DCT-II with one flat quantization step for all coefficients (no perceptual table, no 8/12-bit limit): JPEG\'s transform applied to full-precision floats.'],
]

async function main() {
  const [{ recs, tols }, dsl] = await Promise.all([loadResults(), loadJSON('datasets')])
  const c = document.getElementById('content')
  const novel = recs.filter((r) => r.kind === 'novel')
  if (!novel.length) {
    c.append(h('p', { class: 'callout' }, 'The new combinations are the next step of this experiment; their results will appear here.'))
  }
  const have = new Set(recs.map((r) => r.ds))
  const datasets = dsl.filter((d) => have.has(d.name))
  const ok = (r) => r.ratio != null && !r.err && !r.na

  c.append(h('h2', { id: 'stages' }, 'The lossy stages'),
    h('ul', {}, STAGES.map(([k, n, , d]) => h('li', {}, h('b', {}, n), ': ', d))),
    h('p', {}, 'Side information that a file format would have to carry (outlier values, NaN masks, block minima) is compressed with zstd and counted in every compressed size. ',
      'Codes are kept in array order, so spatial codecs (JPEG-LS, JPEG 2000, JPEG XL lossless, PNG) can exploit their remaining correlation. Code: ',
      h('code', {}, 'src/cx/novel.py'), '; tests: ', h('code', {}, 'tests/test_roundtrip.py'), '.'))

  let tol = tols[1]
  const fl = h('div', { class: 'filters' })
  c.append(h('h2', { id: 'vs-native' }, 'Best new combination vs the integrated codec'), fl)
  select(fl, { label: 'tolerance', value: String(tol), options: tols.map((t) => [String(t), `max err ≤ ${t} × range`]), onchange: (v) => { tol = +v; render() } })
  const box1 = h('div', { class: 'table-wrap' })
  const box2 = h('div', { class: 'table-wrap' })
  c.append(h('p', {}, 'Each cell compares the best re-implemented lossy stage + lossless codec with the best integrated codec it was taken from, on the same dataset at the same tolerance. ',
    'Values above 1 mean that pairing the lossy stage with another encoder compresses more than the original codec does. Hover for the pipelines. Blank: neither meets the tolerance, or the stage does not apply.'), box1)
  c.append(h('h2', { id: 'backends' }, 'Which lossless encoder works best after each lossy stage?'),
    h('p', {}, 'For every lossy stage (rows), the number of datasets on which each lossless codec gave the highest ratio at the selected tolerance. Composable rows from the benchmark are included for comparison.'), box2)
  const box3 = h('div')
  c.append(h('h2', { id: 'sz3check' }, 'Check: the SZ3 port with SZ3\'s own encoder'),
    h('p', {}, 'With Huffman + zstd as encoder, the re-implemented interpolation predictor should land close to native SZ3. It does not reproduce SZ3\'s automatic tuning ',
      '(choice between linear and cubic interpolation, interpolation direction, Lorenzo fallback, anchor grid) and keeps codes in array order rather than SZ3\'s level order, so somewhat lower ratios are expected.'), box3)

  function render() {
    // 1) ratio best-new / best-native
    box1.innerHTML = ''
    const table = h('table', { class: 'hm' })
    table.append(h('thead', {}, h('tr', {}, h('th', {}), STAGES.map(([, n, nat]) => h('th', {}, h('div', {}, `${n} vs ${nat.join('/')}`))))))
    const tb = h('tbody')
    for (const d of datasets) {
      const rs = recs.filter((r) => r.ds === d.name && ok(r) && meets(r, tol))
      tb.append(h('tr', {}, h('th', {}, d.name), STAGES.map(([k, , nat]) => {
        const nv = rs.filter((r) => r.kind === 'novel' && r.row === k)
        const nt = rs.filter((r) => (r.kind === 'native' || r.kind === 'image') && nat.includes(r.pipe.split('(')[0]))
        const bn = nv.reduce((a, b) => (b.ratio > (a?.ratio ?? 0) ? b : a), null)
        const bt = nt.reduce((a, b) => (b.ratio > (a?.ratio ?? 0) ? b : a), null)
        if (!bn && !bt) return h('td', {})
        const td = h('td', {})
        if (bn && bt) {
          const q = bn.ratio / bt.ratio
          td.textContent = q.toFixed(2)
          const step = q >= 1 ? Math.min(7, Math.round(Math.log2(q) * 3) + 1) : 0
          Object.assign(td.style, q >= 1 ? seqStyle(step) : { color: 'var(--muted)' })
        } else td.textContent = bn ? 'only new' : 'only native'
        td.addEventListener('mousemove', (ev) => tip(`<b>${esc(d.name)}</b> at ${tol}<br>new: ${bn ? `${esc(bn.pipe)} <b>${f.ratio(bn.ratio)}×</b> (${f.speed(bn.enc)}/${f.speed(bn.dec)} MB/s)` : '–'}<br>integrated: ${bt ? `${esc(bt.pipe)} <b>${f.ratio(bt.ratio)}×</b> (${f.speed(bt.enc)}/${f.speed(bt.dec)} MB/s)` : '–'}`, ev))
        td.addEventListener('mouseleave', () => tip(null))
        return td
      })))
    }
    table.append(tb)
    box1.append(table)

    // 2) back-end wins per lossy stage
    box2.innerHTML = ''
    const rows = [...STAGES.map(([k, n]) => [k, n, 'novel']), ['bitround', 'BitRound', 'chain'], ['gbr', 'Granular BitRound', 'chain'], ['scaleoffset', 'scale–offset', 'chain']]
    const wins = {}
    const cols = new Set()
    for (const [k, , kind] of rows) {
      wins[k] = {}
      for (const d of datasets) {
        const rs = recs.filter((r) => r.ds === d.name && r.kind === kind && r.row === k && ok(r) && meets(r, tol) && r.col !== 'none')
        if (!rs.length) continue
        // compare back ends at the same lossy parameter: take the coarsest parameter that meets tol, then the best col
        const best = rs.reduce((a, b) => (b.ratio > a.ratio ? b : a))
        wins[k][best.col] = (wins[k][best.col] || 0) + 1
        cols.add(best.col)
      }
    }
    const cl = [...cols].sort()
    const t2 = h('table', { class: 'hm' })
    t2.append(h('thead', {}, h('tr', {}, h('th', {}), cl.map((x) => h('th', {}, h('div', {}, x))))))
    const tb2 = h('tbody')
    for (const [k, n, kind] of rows) {
      const tot = Object.values(wins[k]).reduce((a, b) => a + b, 0)
      tb2.append(h('tr', {}, h('th', {}, `${n}${kind === 'novel' ? ' (new)' : ''}`), cl.map((x) => {
        const v = wins[k][x] || 0
        return h('td', { style: v ? seqStyle(Math.min(7, Math.round((7 * v) / Math.max(1, tot)))) : {} }, v || '')
      })))
    }
    t2.append(tb2)
    box2.append(t2)

    // 3) SZ3 check
    box3.innerHTML = ''
    const rows3 = []
    for (const d of datasets) {
      const rs = recs.filter((r) => r.ds === d.name && ok(r) && meets(r, tol))
      const port = rs.filter((r) => r.kind === 'novel' && r.row === 'sz3-pred' && r.col === 'huffzstd').reduce((a, b) => (b.ratio > (a?.ratio ?? 0) ? b : a), null)
      const nat = rs.filter((r) => r.kind === 'native' && r.pipe.startsWith('sz3(')).reduce((a, b) => (b.ratio > (a?.ratio ?? 0) ? b : a), null)
      const bestPort = rs.filter((r) => r.kind === 'novel' && r.row === 'sz3-pred').reduce((a, b) => (b.ratio > (a?.ratio ?? 0) ? b : a), null)
      if (port || nat) rows3.push({ ds: d.name, nat: nat?.ratio, port: port?.ratio, q: port && nat ? port.ratio / nat.ratio : null, best: bestPort?.ratio, bestcol: bestPort?.pipe.split('→ ')[1] })
    }
    sortableTable(box3, [
      { key: 'ds', label: 'dataset' },
      { key: 'nat', label: 'native SZ3', num: true, fmt: f.ratio },
      { key: 'port', label: 'port + Huffman/zstd', num: true, fmt: f.ratio },
      { key: 'q', label: 'port ÷ native', num: true, fmt: (x) => (x == null ? '–' : x.toFixed(2)) },
      { key: 'best', label: 'port + best encoder', num: true, fmt: f.ratio },
      { key: 'bestcol', label: 'best encoder' },
    ], rows3, { sort: 'ds', desc: false, scroll: false })
  }
  render()
}

main().catch((e) => {
  document.getElementById('content').textContent = 'Failed to load: ' + e
  console.error(e)
})
