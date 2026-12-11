// pcodec-style binning: entropy-coded bins + raw offset bits, with optimal adjacent-bin merging.
import * as d3 from 'd3'
import { frame, slider, select, stats } from '../lib/ui.js'
import { rng, gauss, entropy } from '../lib/gen.js'

const offsetBits = (w) => (w <= 0 ? 0 : Math.ceil(Math.log2(w + 1)))

/** Optimal binning (dynamic programming over merges of initial quantile bins), like pco's bin_optimization. */
export function optimizeBins(sorted, maxBinsLog, metaBits = 48) {
  const n = sorted.length
  const B = Math.min(1 << maxBinsLog, n)
  // initial equal-count bins on unique boundaries
  const init = []
  let start = 0
  for (let b = 1; b <= B; b++) {
    let end = Math.floor((b * n) / B)
    if (end <= start) continue
    while (end < n && sorted[end] === sorted[end - 1]) end++
    init.push([start, end])
    start = end
    if (start >= n) break
  }
  if (start < n) init.push([start, n])
  const m = init.length
  const cost = (i, j) => {
    // merge init bins i..j into one
    const lo = sorted[init[i][0]], hi = sorted[init[j][1] - 1]
    const count = init[j][1] - init[i][0]
    return metaBits + count * (Math.log2(n / count) + offsetBits(hi - lo))
  }
  const best = new Float64Array(m + 1).fill(Infinity)
  const prev = new Int32Array(m + 1)
  best[0] = 0
  for (let j = 1; j <= m; j++)
    for (let i = 0; i < j; i++) {
      const c = best[i] + cost(i, j - 1)
      if (c < best[j]) { best[j] = c; prev[j] = i }
    }
  const bins = []
  for (let j = m; j > 0; j = prev[j]) {
    const i = prev[j]
    const lo = sorted[init[i][0]], hi = sorted[init[j - 1][1] - 1]
    bins.push({ lo, hi, count: init[j - 1][1] - init[i][0], obits: offsetBits(hi - lo) })
  }
  bins.reverse()
  return { bins, totalBits: best[m] }
}

function makeData(kind, n, seed = 7) {
  const r = rng(seed)
  switch (kind) {
    case 'normal': return Array.from({ length: n }, () => Math.round(1000 + 120 * gauss(r)))
    case 'lognormal': return Array.from({ length: n }, () => Math.round(Math.exp(6 + 0.6 * gauss(r))))
    case 'bimodal': return Array.from({ length: n }, () => Math.round(r() < 0.7 ? 300 + 25 * gauss(r) : 2000 + 200 * gauss(r)))
    case 'uniform': return Array.from({ length: n }, () => Math.floor(r() * 4096))
    case 'mult': return Array.from({ length: n }, () => 1000 * Math.round(50 + 10 * gauss(r)) + Math.round(3 * gauss(r)))
    case 'walk': { let x = 50000; return Array.from({ length: n }, () => (x += Math.round(40 * gauss(r)))) }
  }
}

export default function init(root) {
  const { controls, body } = frame(root, 'pcodec binning: bins (entropy-coded) + offsets (raw bits)')
  const st = stats(body)
  const st2 = stats(body)
  const chart = document.createElement('div')
  chart.className = 'hscroll'
  body.append(chart)
  let kind = 'lognormal', binsLog = 6, delta = 0
  const render = () => {
    let data = makeData(kind, 20000)
    for (let o = 0; o < delta; o++) data = data.slice(1).map((v, i) => v - data[i])
    const sorted = Float64Array.from(data).sort()
    const counts = d3.rollup(data, (v) => v.length, (d) => d)
    const H = entropy([...counts.values()])
    const range = sorted[sorted.length - 1] - sorted[0]
    const { bins, totalBits } = optimizeBins(sorted, binsLog)
    const n = data.length
    const binEnt = entropy(bins.map((b) => b.count))
    const offs = bins.reduce((a, b) => a + b.count * b.obits, 0) / n
    st([
      ['values', n], ['range', range], ['fixed-width', offsetBits(range) + ' bits/value'],
      ['empirical entropy H(x)', H.toFixed(2) + ' bits/value'],
      ['pcodec-style', (totalBits / n).toFixed(2) + ' bits/value'],
      ['bins', bins.length],
    ])
    st2([['bin entropy (tANS part)', binEnt.toFixed(2)], ['mean offset bits', offs.toFixed(2)], ['metadata', ((bins.length * 48) / n).toFixed(3) + ' bits/value']])
    if (kind === 'mult' && delta === 0) {
      const l0 = Float64Array.from(data, (v) => Math.round(v / 1000)).sort()
      const l1 = Float64Array.from(data, (v) => v - 1000 * Math.round(v / 1000)).sort()
      const a = optimizeBins(l0, binsLog).totalBits, b = optimizeBins(l1, binsLog).totalBits
      st2([['bin entropy (tANS part)', binEnt.toFixed(2)], ['mean offset bits', offs.toFixed(2)],
        ['IntMult mode x = 1000·l₀ + l₁', ((a + b) / n).toFixed(2) + ' bits/value (vs classic ' + (totalBits / n).toFixed(2) + ')']])
    }
    // histogram with bins
    const W = 680, Hh = 210, m = { l: 40, r: 10, t: 10, b: 28 }
    const hiShow = sorted[Math.floor(0.995 * (n - 1))] + 1 // clip the extreme tail for display
    const x = d3.scaleLinear().domain([sorted[0], hiShow]).range([m.l, W - m.r])
    const hb = d3.bin().domain(x.domain()).thresholds(120)(data.filter((v) => v < hiShow))
    const y = d3.scaleLinear().domain([0, d3.max(hb, (d) => d.length)]).range([Hh - m.b, m.t])
    const svg = d3.create('svg').attr('viewBox', `0 0 ${W} ${Hh}`).attr('width', '100%').style('max-width', W + 'px').style('--w', W + 'px')
    svg.append('g').selectAll('rect').data(bins).join('rect')
      .attr('x', (b) => x(Math.min(b.lo, hiShow))).attr('width', (b) => Math.max(1, x(Math.min(b.hi + 1, hiShow)) - x(Math.min(b.lo, hiShow)))).attr('y', m.t).attr('height', Hh - m.t - m.b)
      .attr('fill', (_, i) => (i % 2 ? 'var(--c5)' : 'var(--c2)')).attr('opacity', 0.13)
      .append('title').text((b) => `bin [${b.lo}, ${b.hi}]  count=${b.count}  offset bits=${b.obits}  ANS cost=${Math.log2(n / b.count).toFixed(2)} bits`)
    svg.append('g').selectAll('rect').data(hb).join('rect')
      .attr('x', (d) => x(d.x0)).attr('width', (d) => Math.max(0.5, x(d.x1) - x(d.x0) - 0.5)).attr('y', (d) => y(d.length)).attr('height', (d) => y(0) - y(d.length))
      .attr('fill', 'var(--c1)')
    svg.append('g').attr('class', 'axis').attr('transform', `translate(0,${Hh - m.b})`).call(d3.axisBottom(x).ticks(8))
    svg.append('g').attr('class', 'axis').attr('transform', `translate(${m.l},0)`).call(d3.axisLeft(y).ticks(4))
    svg.append('text').attr('x', W - m.r).attr('y', m.t + 10).attr('text-anchor', 'end').attr('font-size', 10).style('fill', 'var(--muted)').text('histogram (blue) and pcodec bins (shaded); top 0.5% tail not drawn; hover a bin')
    chart.replaceChildren(svg.node())
  }
  select(controls, { label: 'data', value: kind, options: [['lognormal', 'lognormal'], ['normal', 'normal'], ['bimodal', 'bimodal'], ['uniform', 'uniform 0..4095'], ['mult', 'multiples of 1000 + noise'], ['walk', 'random walk']], onchange: (v) => { kind = v; render() } })
  slider(controls, { label: 'max bins 2^k, k =', min: 0, max: 8, value: binsLog, oninput: (v) => { binsLog = v; render() } })
  slider(controls, { label: 'delta order', min: 0, max: 2, value: delta, oninput: (v) => { delta = v; render() } })
  render()
}
