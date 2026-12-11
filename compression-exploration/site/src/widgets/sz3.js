// SZ-style prediction + error-bounded linear quantization on a 1-D signal.
import * as d3 from 'd3'
import { frame, slider, select, stats, h } from '../lib/ui.js'
import { signal1d, entropy } from '../lib/gen.js'
import { huffmanCodes } from './huffman.js'

const RADIUS = 32768

/** Returns {recon, codes, order, unpred}; codes[i] = 0 marks "unpredictable" (stored exactly), like SZ3. */
export function szCompress(x, eb, predictor) {
  const n = x.length
  const recon = new Float64Array(n)
  const codes = []
  const order = [] // processing order (for display)
  let unpred = 0
  const q = (i, pred) => {
    const diff = x[i] - pred
    const qi = Math.round(diff / (2 * eb))
    if (Math.abs(qi) < RADIUS - 1) {
      const r = pred + 2 * eb * qi
      if (Math.abs(r - x[i]) <= eb) { recon[i] = r; codes.push(qi + RADIUS); order.push(i); return }
    }
    recon[i] = x[i]; codes.push(0); order.push(i); unpred++
  }
  if (predictor === 'none') for (let i = 0; i < n; i++) q(i, 0)
  else if (predictor === 'lorenzo') for (let i = 0; i < n; i++) q(i, i ? recon[i - 1] : 0)
  else if (predictor === 'lorenzo2') for (let i = 0; i < n; i++) q(i, i > 1 ? 2 * recon[i - 1] - recon[i - 2] : i ? recon[i - 1] : 0)
  else {
    // multilevel interpolation: anchor at 0, then strides 2^(L-1) .. 1
    let L = Math.ceil(Math.log2(n - 1))
    q(0, 0)
    q(n - 1, recon[0]) // second anchor (n = 2^L + 1 so every other point is an odd multiple of some stride)
    for (let level = L; level >= 1; level--) {
      const s = 1 << (level - 1)
      for (let i = s; i < n; i += 2 * s) {
        const a = recon[i - s]
        const hasB = i + s < n
        let pred
        if (predictor === 'cubic' && i - 3 * s >= 0 && i + 3 * s < n) pred = (-recon[i - 3 * s] + 9 * a + 9 * recon[i + s] - recon[i + 3 * s]) / 16
        else if (hasB) pred = (a + recon[i + s]) / 2
        else pred = a
        q(i, pred)
      }
    }
  }
  return { recon, codes, order, unpred }
}

export default function init(root) {
  const { controls, body } = frame(root, 'SZ3: predict from reconstructed neighbours, quantize the residual with a hard error bound')
  const st = stats(body)
  const plot = h('div', { class: 'hscroll' }), hist = h('div', { class: 'hscroll', style: { minWidth: '0', maxWidth: '100%' } })
  body.append(plot, h('div', { style: { display: 'flex', gap: '1rem', flexWrap: 'wrap' } }, hist))
  let ebLog = -2, pred = 'interp', noise = 0.01, jump = false
  const render = () => {
    const x = signal1d(513, { seed: 41, noise, jump })
    const range = d3.max(x) - d3.min(x)
    const eb = range * 10 ** ebLog
    const { recon, codes, unpred } = szCompress(x, eb, pred)
    const counts = d3.rollup(codes, (v) => v.length, (d) => d)
    const H = entropy([...counts.values()])
    const { codes: hc } = huffmanCodes(counts)
    const huff = codes.reduce((a, c) => a + hc.get(c).length, 0) + unpred * 64
    let maxe = 0
    for (let i = 0; i < x.length; i++) maxe = Math.max(maxe, Math.abs(recon[i] - x[i]))
    st([
      ['error bound eb', eb.toPrecision(3) + ` (${(10 ** ebLog).toExponential(0)} × range)`],
      ['max |error|', maxe.toPrecision(3) + (maxe <= eb * (1 + 1e-12) ? ' ✓' : ' ✗')],
      ['distinct codes', counts.size], ['code entropy', H.toFixed(2) + ' bits'],
      ['Huffman size', (huff / x.length).toFixed(2) + ' bits/value (vs 64)'], ['unpredictable', unpred],
    ])
    // signal plot
    const W = 680, Hh = 200, m = { l: 36, r: 8, t: 8, b: 20 }
    const xs = d3.scaleLinear().domain([0, x.length - 1]).range([m.l, W - m.r])
    const ys = d3.scaleLinear().domain(d3.extent(x)).nice().range([Hh - m.b, m.t])
    const svg = d3.create('svg').attr('viewBox', `0 0 ${W} ${Hh}`).attr('width', '100%').style('max-width', W + 'px').style('--w', W + 'px')
    const line = d3.line().x((_, i) => xs(i)).y((v) => ys(v))
    svg.append('path').attr('d', d3.area().x((_, i) => xs(i)).y0((v) => ys(v - eb)).y1((v) => ys(v + eb))(Array.from(x))).attr('fill', 'var(--c3)').attr('opacity', 0.2)
    svg.append('path').attr('d', line(Array.from(x))).attr('fill', 'none').attr('stroke', 'var(--muted)').attr('stroke-width', 1)
    svg.append('path').attr('d', line(Array.from(recon))).attr('fill', 'none').attr('stroke', 'var(--c4)').attr('stroke-width', 1.2)
    svg.append('g').attr('class', 'axis').attr('transform', `translate(${m.l},0)`).call(d3.axisLeft(ys).ticks(4))
    svg.append('text').attr('x', m.l + 6).attr('y', 14).attr('font-size', 10).style('fill', 'var(--muted)').text('original (grey), ±eb band (green), reconstruction (red)')
    plot.replaceChildren(svg.node())
    // code histogram (centered on 0)
    const ent = [...counts].filter(([c]) => c !== 0).map(([c, k]) => [c - RADIUS, k]).sort((a, b) => a[0] - b[0])
    const W2 = 420, H2 = 150
    const lim = Math.min(40, d3.max(ent, (d) => Math.abs(d[0])) || 1)
    const xb = d3.scaleBand().domain(d3.range(-lim, lim + 1)).range([30, W2 - 5]).padding(0.1)
    const yb = d3.scaleLinear().domain([0, d3.max(ent, (d) => d[1])]).range([H2 - 22, 6])
    const s2 = d3.create('svg').attr('viewBox', `0 0 ${W2} ${H2}`).attr('width', W2)
    s2.append('g').selectAll('rect').data(ent.filter((d) => Math.abs(d[0]) <= lim)).join('rect')
      .attr('x', (d) => xb(d[0])).attr('width', xb.bandwidth()).attr('y', (d) => yb(d[1])).attr('height', (d) => yb(0) - yb(d[1])).attr('fill', 'var(--c3)')
    s2.append('g').attr('class', 'axis').attr('transform', `translate(0,${H2 - 22})`).call(d3.axisBottom(xb).tickValues(xb.domain().filter((v) => v % Math.max(1, Math.round(lim / 5)) === 0)))
    s2.append('text').attr('x', 32).attr('y', 12).attr('font-size', 10).style('fill', 'var(--muted)').text('quantization codes (residual / 2eb)')
    hist.replaceChildren(s2.node())
  }
  select(controls, { label: 'predictor', value: pred, options: [['interp', 'linear interpolation (multilevel)'], ['cubic', 'cubic interpolation (multilevel)'], ['lorenzo', 'Lorenzo (previous value)'], ['lorenzo2', '2nd-order Lorenzo'], ['none', 'none (quantize values)']], onchange: (v) => { pred = v; render() } })
  slider(controls, { label: 'log₁₀ eb/range', min: -5, max: -0.5, step: 0.25, value: ebLog, fmt: (v) => v.toFixed(2), oninput: (v) => { ebLog = v; render() } })
  slider(controls, { label: 'noise', min: 0, max: 0.3, step: 0.005, value: noise, fmt: (v) => v.toFixed(3), oninput: (v) => { noise = v; render() } })
  const cb = h('input', { type: 'checkbox' })
  cb.addEventListener('change', () => { jump = cb.checked; render() })
  controls.append(h('label', {}, cb, 'add a discontinuity'))
  render()
}
