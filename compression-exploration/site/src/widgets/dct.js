// JPEG-style 8×8 DCT with a quality-scaled quantization table.
import * as d3 from 'd3'
import { frame, slider, select, stats, h } from '../lib/ui.js'
import { field2d } from '../lib/gen.js'

const QL = [16, 11, 10, 16, 24, 40, 51, 61, 12, 12, 14, 19, 26, 58, 60, 55, 14, 13, 16, 24, 40, 57, 69, 56, 14, 17, 22, 29, 51, 87, 80, 62,
  18, 22, 37, 56, 68, 109, 103, 77, 24, 35, 55, 64, 81, 104, 113, 92, 49, 64, 78, 87, 103, 121, 120, 101, 72, 92, 95, 98, 112, 100, 103, 99]
const ZIGZAG = (() => {
  const z = []
  for (let s = 0; s < 15; s++) {
    const cells = []
    for (let y = 0; y < 8; y++) { const x = s - y; if (x >= 0 && x < 8) cells.push(y * 8 + x) }
    z.push(...(s % 2 ? cells : cells.reverse()))
  }
  return z
})()
const C = (u) => (u === 0 ? Math.SQRT1_2 : 1)
function dct2(b) {
  const o = new Float64Array(64)
  for (let v = 0; v < 8; v++) for (let u = 0; u < 8; u++) {
    let s = 0
    for (let y = 0; y < 8; y++) for (let x = 0; x < 8; x++) s += b[y * 8 + x] * Math.cos(((2 * x + 1) * u * Math.PI) / 16) * Math.cos(((2 * y + 1) * v * Math.PI) / 16)
    o[v * 8 + u] = 0.25 * C(u) * C(v) * s
  }
  return o
}
function idct2(c) {
  const o = new Float64Array(64)
  for (let y = 0; y < 8; y++) for (let x = 0; x < 8; x++) {
    let s = 0
    for (let v = 0; v < 8; v++) for (let u = 0; u < 8; u++) s += C(u) * C(v) * c[v * 8 + u] * Math.cos(((2 * x + 1) * u * Math.PI) / 16) * Math.cos(((2 * y + 1) * v * Math.PI) / 16)
    o[y * 8 + x] = 0.25 * s
  }
  return o
}
export function qtable(quality) {
  const s = quality < 50 ? 5000 / quality : 200 - 2 * quality
  return QL.map((q) => Math.max(1, Math.floor((q * s + 50) / 100)))
}

function grid(vals, title, color, fmtv) {
  const sz = 26
  const svg = d3.create('svg').attr('width', 8 * sz).attr('height', 8 * sz + 16)
  svg.append('text').attr('y', 11).attr('font-size', 11).text(title)
  const g = svg.append('g').attr('transform', 'translate(0,16)')
  vals.forEach((v, i) => {
    g.append('rect').attr('x', (i % 8) * sz).attr('y', Math.floor(i / 8) * sz).attr('width', sz - 1).attr('height', sz - 1).attr('fill', color(v))
    if (fmtv) g.append('text').attr('x', (i % 8) * sz + sz / 2).attr('y', Math.floor(i / 8) * sz + sz / 2 + 3).attr('text-anchor', 'middle').attr('font-size', 8).style('fill', d3.hsl(color(v)).l < 0.45 ? '#fff' : '#111').text(fmtv(v))
  })
  return svg.node()
}

export default function init(root) {
  const { controls, body } = frame(root, 'JPEG: 8×8 DCT, quantization table, zig-zag')
  const st = stats(body)
  const row = h('div', { style: { display: 'flex', gap: '1rem', flexWrap: 'wrap' } })
  const zz = h('div', { class: 'mono small', style: { marginTop: '.5rem', wordBreak: 'break-all' } })
  body.append(row, zz)
  let quality = 50, kind = 'smooth'
  const render = () => {
    const f = field2d(16, 16, { seed: 2, edge: kind === 'edge', noise: kind === 'noise' ? 0.08 : 0 })
    const block = []
    for (let y = 0; y < 8; y++) for (let x = 0; x < 8; x++) block.push(Math.round(Math.max(0, Math.min(255, f[(y + 4) * 16 + x + 4] * 255))))
    const coef = dct2(block.map((v) => v - 128))
    const Q = qtable(quality)
    const qc = Array.from(coef, (c, i) => Math.round(c / Q[i]))
    const rec = idct2(qc.map((q, i) => q * Q[i])).map((v) => Math.max(0, Math.min(255, Math.round(v + 128))))
    const nz = qc.filter((v) => v !== 0).length
    const err = rec.map((v, i) => v - block[i])
    const zzs = ZIGZAG.map((i) => qc[i])
    let last = 63
    while (last > 0 && zzs[last] === 0) last--
    zz.textContent = 'zig-zag: ' + zzs.slice(0, last + 1).join(' ') + ' EOB  (then run-length + Huffman coded)'
    st([['nonzero coefficients', `${nz} / 64`], ['max |error|', d3.max(err, Math.abs)], ['RMSE', Math.sqrt(d3.mean(err, (e) => e * e)).toFixed(2)]])
    const gray = (v) => d3.interpolateGreys(1 - v / 255)
    const cc = d3.scaleSequential(d3.interpolatePuOr).domain([-60, 60])
    row.replaceChildren(
      grid(block, 'input (8-bit)', gray),
      grid(Array.from(coef), 'DCT coefficients', cc, (v) => Math.round(v)),
      grid(qc, `quantized (q=${quality})`, (v) => (v === 0 ? 'var(--panel)' : cc(v * 8)), (v) => v || ''),
      grid(rec, 'reconstruction', gray),
    )
  }
  select(controls, { label: 'block', value: kind, options: [['smooth', 'smooth'], ['edge', 'sharp edge'], ['noise', 'noisy']], onchange: (v) => { kind = v; render() } })
  slider(controls, { label: 'quality', min: 1, max: 100, value: quality, oninput: (v) => { quality = v; render() } })
  render()
}
