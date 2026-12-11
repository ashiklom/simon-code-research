// Bitwise real information content (Klöwer et al. 2021, as in xbitinfo / BitInformation.jl).
import * as d3 from 'd3'
import { frame, slider, select, stats } from '../lib/ui.js'
import { signal1d } from '../lib/gen.js'
import { toBits, bitround } from '../lib/float.js'

function binEnt(p) { return p <= 0 || p >= 1 ? 0 : -p * Math.log2(p) - (1 - p) * Math.log2(1 - p) }

export function bitInformation(arr) {
  const n = arr.length - 1
  const bits = Array.from(arr, toBits)
  const info = new Float64Array(32)
  const z = 2.326 // 99% one-sided normal quantile
  const hfree = 1 - binEnt(0.5 + (0.5 * z) / Math.sqrt(n))
  for (let k = 0; k < 32; k++) {
    const sh = 31 - k
    const c = [0, 0, 0, 0]
    for (let j = 0; j < n; j++) c[(((bits[j] >>> sh) & 1) << 1) | ((bits[j + 1] >>> sh) & 1)]++
    const p = c.map((x) => x / n)
    const pa = [p[0] + p[1], p[2] + p[3]], pb = [p[0] + p[2], p[1] + p[3]]
    let mi = 0
    for (let a = 0; a < 2; a++) for (let b = 0; b < 2; b++) {
      const pij = p[(a << 1) | b]
      if (pij > 0) mi += pij * Math.log2(pij / (pa[a] * pb[b]))
    }
    info[k] = mi > hfree ? mi : 0
  }
  return info
}

export default function init(root) {
  const { controls, body } = frame(root, 'xbitinfo: how many mantissa bits carry real information?')
  const st = stats(body)
  const chart = document.createElement('div')
  const sig = document.createElement('div')
  chart.className = sig.className = 'hscroll'
  body.append(chart, sig)
  let noise = 0.01, level = 0.99, scale = 'kelvin'
  const render = () => {
    const raw = signal1d(4000, { seed: 21, noise })
    const off = scale === 'kelvin' ? 280 : 0, mul = scale === 'kelvin' ? 10 : 1
    const arr = Float32Array.from(raw, (v) => off + mul * v)
    const info = bitInformation(arr)
    const total = info.reduce((a, b) => a + b, 0)
    let cum = 0, lastBit = 31
    for (let k = 0; k < 32; k++) { cum += info[k]; if (cum >= level * total) { lastBit = k; break } }
    const keep = Math.max(0, lastBit - 8)
    const rounded = arr.map((v) => bitround(v, keep))
    let maxe = 0
    for (let i = 0; i < arr.length; i++) maxe = Math.max(maxe, Math.abs(rounded[i] - arr[i]))
    st([['total information', total.toFixed(2) + ' bits/value'], [`keepbits for ${(level * 100).toFixed(1)}%`, keep], ['max abs error after BitRound', maxe.toPrecision(3)]])
    // bar chart
    const W = 640, H = 170, m = { l: 36, r: 8, t: 8, b: 30 }
    const x = d3.scaleBand().domain(d3.range(32)).range([m.l, W - m.r]).padding(0.12)
    const y = d3.scaleLinear().domain([0, 1]).range([H - m.b, m.t])
    const svg = d3.create('svg').attr('viewBox', `0 0 ${W} ${H}`).attr('width', '100%').style('max-width', W + 'px').style('--w', W + 'px')
    svg.append('g').selectAll('rect').data(d3.range(32)).join('rect')
      .attr('x', (k) => x(k)).attr('width', x.bandwidth()).attr('y', m.t).attr('height', H - m.b - m.t)
      .attr('fill', (k) => (k === 0 ? 'var(--c4)' : k < 9 ? 'var(--c6)' : 'var(--c1)')).attr('opacity', (k) => (k > lastBit ? 0.06 : 0.12))
    svg.append('g').selectAll('rect').data(info).join('rect')
      .attr('x', (_, k) => x(k)).attr('width', x.bandwidth()).attr('y', (v) => y(v)).attr('height', (v) => y(0) - y(v))
      .attr('fill', (_, k) => (k === 0 ? 'var(--c4)' : k < 9 ? 'var(--c6)' : 'var(--c1)'))
    svg.append('line').attr('x1', x(lastBit) + x.bandwidth() + 1).attr('x2', x(lastBit) + x.bandwidth() + 1).attr('y1', m.t).attr('y2', H - m.b).attr('stroke', 'var(--c4)').attr('stroke-dasharray', '3 2')
    svg.append('g').attr('class', 'axis').attr('transform', `translate(0,${H - m.b})`).call(d3.axisBottom(x).tickValues([9, 16, 24, 31]).tickFormat((k) => 'mant ' + (k - 8)))
    svg.append('text').attr('x', x(0) + x.bandwidth() / 2).attr('y', H - m.b + 14).attr('text-anchor', 'middle').attr('font-size', 10).style('fill', 'var(--muted)').text('s')
    svg.append('text').attr('x', (x(1) + x(8) + x.bandwidth()) / 2).attr('y', H - m.b + 14).attr('text-anchor', 'middle').attr('font-size', 10).style('fill', 'var(--muted)').text('exponent bits')
    svg.append('g').attr('class', 'axis').attr('transform', `translate(${m.l},0)`).call(d3.axisLeft(y).ticks(4))
    svg.append('text').attr('x', m.l + 4).attr('y', m.t + 10).attr('font-size', 10).style('fill', 'var(--muted)').text('real information (bits/value) per bit position')
    chart.replaceChildren(svg.node())
    // signal preview
    const W2 = 640, H2 = 125
    const xs = d3.scaleLinear().domain([0, 400]).range([0, W2])
    const ys = d3.scaleLinear().domain(d3.extent(arr.slice(0, 400))).nice().range([H2 - 4, 20])
    const s2 = d3.create('svg').attr('viewBox', `0 0 ${W2} ${H2}`).attr('width', '100%').style('max-width', W2 + 'px').style('--w', W2 + 'px')
    const line = d3.line().x((_, i) => xs(i)).y((v) => ys(v))
    s2.append('path').attr('d', line(Array.from(arr.slice(0, 400)))).attr('fill', 'none').attr('stroke', 'var(--muted)').attr('stroke-width', 1)
    s2.append('path').attr('d', line(Array.from(rounded.slice(0, 400)))).attr('fill', 'none').attr('stroke', 'var(--c4)').attr('stroke-width', 1.2).attr('opacity', 0.8)
    s2.append('text').attr('x', 4).attr('y', 12).attr('font-size', 10).style('fill', 'var(--muted)').text('first 400 values: original (grey) vs BitRound to the keepbits (red)')
    sig.replaceChildren(s2.node())
  }
  slider(controls, { label: 'noise', min: 0, max: 0.3, step: 0.005, value: noise, fmt: (v) => v.toFixed(3), oninput: (v) => { noise = v; render() } })
  select(controls, { label: 'info level', value: '0.99', options: [['0.9', '90%'], ['0.99', '99%'], ['0.999', '99.9%'], ['0.9999', '99.99%']], onchange: (v) => { level = +v; render() } })
  select(controls, { label: 'units', value: scale, options: [['kelvin', '280 + 10·s (K)'], ['anom', 'anomaly s']], onchange: (v) => { scale = v; render() } })
  render()
}
