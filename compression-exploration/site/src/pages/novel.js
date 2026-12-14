import '../style.css'
import { h, select } from '../lib/ui.js'
import { loadJSON, loadResults, meets, nav, f, CONTROL_OF } from '../lib/results.js'
import { tip, esc, seqStep, seqStyle, sortableTable } from '../lib/table.js'

nav('New combinations')

// re-implemented lossy stage -> the integrated codec(s) it comes from
const STAGES = [
  ['sz3-pred', 'SZ3 interpolation predictor', ['sz3'], 'Multilevel cubic interpolation with SZ3\'s level-wise error bound and linear quantizer (radius 32768), ported to numba from SZ3 3.x. Outputs one signed integer code per value; unpredictable values are stored separately. For integer data the working bound is just under ⌊eb⌋ + ½, so that rounding the result to an integer stays within the bound (the same bin width as native SZ3).'],
  ['sz3-lorenzo', 'Lorenzo predictor', ['sz3-lr'], 'First-order 3-D Lorenzo prediction from already-reconstructed neighbours, with the same quantizer (the core of SZ 1.4/2.x).'],
  ['lerc-block', 'LERC-style block quantization', ['lerc'], 'Per 8×8 block: subtract the block minimum and quantize with step 2·eb (for integer data the odd integer step 2⌊eb⌋+1, computed exactly). LERC then bit-stuffs each block with the minimum number of bits; here the integer grid goes to another encoder.'],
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
  select(fl, { label: 'tolerance', value: String(tol), options: tols.map((t) => [String(t), `max err ≤ ${t} × range`]), onchange: (v) => { tol = +v; render() } })
  const box1 = h('div', { class: 'table-wrap' })
  const box2 = h('div', { class: 'table-wrap' })
  const box3 = h('div')
  const box4 = h('div')

  c.append(h('h2', { id: 'sz3check' }, 'Control: SZ3 rebuilt from its parts'), fl,
    h('p', {}, 'Pairing a re-implemented lossy stage with its own codec\'s encoder rebuilds that codec. These pairs are ', h('b', {}, 'controls, not new combinations'),
      ': they check that the re-implementation is faithful, so that swapping in other encoders below is a fair test. They are labelled "re-implementation of …" on every page, ',
      'and the matrix shows the original codec, not the control, in its cell. The pairs are ',
      Object.entries(CONTROL_OF).map(([k, v], i, a) => [h('code', {}, k.replace('|', ' → ')), ` (${v})`, i < a.length - 1 ? ', ' : '']).flat(), '.'),
    h('p', {}, 'The most important one is the SZ3 interpolation predictor followed by Huffman + zstd, which is SZ3\'s own pipeline. ',
      h('b', {}, 'The encoder is identical'), ': fed the same quantization codes, SZ3\'s Huffman + zstd and the re-implemented one produce the same size to within 0.5% ',
      '(checked by passing the port\'s codes through SZ3 in its no-prediction mode, which stores integers exactly). ',
      'Integers and missing values are also treated the same way in both: integer data use the bin width 2⌊eb⌋+1 that keeps the rounded result within the bound, and NaN is ',
      'replaced by the mean and restored from a compressed bit mask, which is counted in the size (SZ3 itself has no NaN support).'),
    h('p', {}, 'Every remaining difference comes from the ', h('b', {}, 'prediction step'), '. Native SZ3 tunes itself on a sample of the data: linear or cubic interpolation, ',
      'which dimension to interpolate along first, and how much tighter the error bound is on the coarse levels; for 1-D data it also tries the Lorenzo predictor. ',
      'It also stores a grid of anchor points and works block by block. The port always uses cubic interpolation with SZ3\'s default settings over the whole array. ',
      'So native SZ3 should match or beat the port. Where the port comes out ahead, its fixed settings happened to suit that dataset better than the setting chosen from SZ3\'s small sample; ',
      'that is a tuning accident, not a better algorithm. The port is also 3–4× slower (numba, with the Huffman bit packing in Python).'), box3)

  c.append(h('h2', { id: 'swap' }, 'Swapping the encoder behind a fixed predictor'),
    h('p', {}, 'The fair test of a new encoder: the same re-implemented predictor, at the same error bound, followed by SZ3\'s Huffman + zstd or by another lossless codec. ',
      'Values above 1 mean the other encoder compresses the quantization codes better than SZ3\'s encoder does. Because the predictor is the same, this isolates the encoder.'), box4)

  c.append(h('h2', { id: 'vs-native' }, 'Best new combination vs the integrated codec'),
    h('p', {}, 'Each cell compares the best re-implemented lossy stage + lossless codec with the best integrated codec it was taken from, on the same dataset at the same tolerance. ',
      'Controls are left out, so a value above 1 means a different encoder beats the original codec. For the two predictors, the result also includes the prediction difference shown in the control table, ',
      'which usually favours native SZ3. Hover for the pipelines. Blank: neither meets the tolerance, or the stage does not apply.'), box1)
  c.append(h('h2', { id: 'backends' }, 'Which lossless encoder works best after each lossy stage?'),
    h('p', {}, 'For every lossy stage (rows), the number of datasets on which each lossless codec gave the highest ratio at the selected tolerance. Composable rows from the benchmark are included for comparison.'), box2)

  function render() {
    // 1) ratio best-new / best-native
    box1.innerHTML = ''
    const table = h('table', { class: 'hm' })
    table.append(h('thead', {}, h('tr', {}, h('th', {}), STAGES.map(([, n, nat]) => h('th', {}, h('div', {}, `${n} vs ${nat.join('/')}`))))))
    const tb = h('tbody')
    for (const d of datasets) {
      const rs = recs.filter((r) => r.ds === d.name && ok(r) && meets(r, tol))
      tb.append(h('tr', {}, h('th', {}, d.name), STAGES.map(([k, , nat]) => {
        const nv = rs.filter((r) => r.kind === 'novel' && r.row === k && !r.control)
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

    // 3) control: port + SZ3's encoder vs native SZ3
    box3.innerHTML = ''
    const best = (xs) => xs.reduce((a, b) => (b.ratio > (a?.ratio ?? 0) ? b : a), null)
    const rows3 = []
    const rows4 = []
    for (const d of datasets) {
      const rs = recs.filter((r) => r.ds === d.name && ok(r) && meets(r, tol))
      const port = best(rs.filter((r) => r.kind === 'novel' && r.row === 'sz3-pred' && r.col === 'huffzstd'))
      const nat = best(rs.filter((r) => r.kind === 'native' && r.pipe.startsWith('sz3(')))
      if (port || nat) rows3.push({ ds: d.name, nat: nat?.ratio, port: port?.ratio, q: port && nat ? port.ratio / nat.ratio : null, ne: nat?.enc, pe: port?.enc })
      const lor = best(rs.filter((r) => r.kind === 'novel' && r.row === 'sz3-lorenzo' && r.col === 'huffzstd'))
      const other = best(rs.filter((r) => r.kind === 'novel' && r.row === 'sz3-pred' && r.col !== 'huffzstd'))
      const lother = best(rs.filter((r) => r.kind === 'novel' && r.row === 'sz3-lorenzo' && r.col !== 'huffzstd'))
      if (port && other) rows4.push({ ds: d.name, port: port.ratio, other: other.ratio, col: other.col, g: other.ratio / port.ratio, lg: lor && lother ? lother.ratio / lor.ratio : null, lcol: lother?.col })
    }
    const q3 = rows3.map((r) => r.q).filter((x) => x != null).sort((a, b) => a - b)
    const med = (xs) => (xs.length ? xs[Math.floor((xs.length - 1) / 2)] : null)
    box3.append(h('p', { class: 'small muted' }, q3.length ? `At this tolerance: port ÷ native SZ3 median ${med(q3).toFixed(2)}, port ahead by more than 5% on ${q3.filter((x) => x > 1.05).length} of ${q3.length} datasets.` : ''))
    const t3 = h('div')
    box3.append(t3)
    sortableTable(t3, [
      { key: 'ds', label: 'dataset' },
      { key: 'nat', label: 'native SZ3', num: true, fmt: f.ratio },
      { key: 'port', label: 'SZ3 port + Huffman/zstd (control)', num: true, fmt: f.ratio },
      { key: 'q', label: 'port ÷ native', num: true, fmt: (x) => (x == null ? '–' : x.toFixed(2)) },
      { key: 'ne', label: 'native MB/s (compress)', num: true, fmt: f.speed },
      { key: 'pe', label: 'port MB/s (compress)', num: true, fmt: f.speed },
    ], rows3, { sort: 'ds', desc: false, scroll: false })

    // 4) encoder swap at a fixed predictor
    box4.innerHTML = ''
    const g4 = rows4.map((r) => r.g).sort((a, b) => a - b)
    box4.append(h('p', { class: 'small muted' }, g4.length ? `At this tolerance (SZ3 predictor): best other encoder ÷ Huffman + zstd median ${med(g4).toFixed(2)}; another encoder wins by more than 5% on ${g4.filter((x) => x > 1.05).length} of ${g4.length} datasets.` : ''))
    const t4 = h('div')
    box4.append(t4)
    sortableTable(t4, [
      { key: 'ds', label: 'dataset' },
      { key: 'port', label: 'SZ3 predictor + Huffman/zstd', num: true, fmt: f.ratio },
      { key: 'other', label: '+ best other encoder', num: true, fmt: f.ratio },
      { key: 'col', label: 'that encoder' },
      { key: 'g', label: 'gain', num: true, fmt: (x) => x.toFixed(2) },
      { key: 'lg', label: 'gain, Lorenzo predictor', num: true, fmt: (x) => (x == null ? '–' : x.toFixed(2)) },
      { key: 'lcol', label: 'Lorenzo: best other encoder' },
    ], rows4, { sort: 'g', desc: true, scroll: false })
  }
  render()
}

main().catch((e) => {
  document.getElementById('content').textContent = 'Failed to load: ' + e
  console.error(e)
})
