// 2-D LeGall 5/3 wavelet (JPEG2000's reversible filter, here in floating point) + dead-zone quantization.
import * as d3 from 'd3'
import { frame, slider, select, stats, h } from '../lib/ui.js'
import { field2d, entropy } from '../lib/gen.js'

function fwd1(a) {
  const n = a.length, h2 = n >> 1
  const d = new Float64Array(h2), s = new Float64Array(h2)
  for (let i = 0; i < h2; i++) d[i] = a[2 * i + 1] - (a[2 * i] + (2 * i + 2 < n ? a[2 * i + 2] : a[2 * i])) / 2
  for (let i = 0; i < h2; i++) s[i] = a[2 * i] + ((i ? d[i - 1] : d[0]) + d[i]) / 4
  return [...s, ...d]
}
function inv1(c) {
  const n = c.length, h2 = n >> 1
  const s = c.slice(0, h2), d = c.slice(h2), a = new Float64Array(n)
  for (let i = 0; i < h2; i++) a[2 * i] = s[i] - ((i ? d[i - 1] : d[0]) + d[i]) / 4
  for (let i = 0; i < h2; i++) a[2 * i + 1] = d[i] + (a[2 * i] + (2 * i + 2 < n ? a[2 * i + 2] : a[2 * i])) / 2
  return Array.from(a)
}
function apply2(img, N, size, f) {
  for (let y = 0; y < size; y++) { const r = f(img.slice(y * N, y * N + size)); for (let x = 0; x < size; x++) img[y * N + x] = r[x] }
  for (let x = 0; x < size; x++) { const col = []; for (let y = 0; y < size; y++) col.push(img[y * N + x]); const r = f(col); for (let y = 0; y < size; y++) img[y * N + x] = r[y] }
}
export function dwt2(img, N, levels) { const o = Array.from(img); for (let l = 0; l < levels; l++) apply2(o, N, N >> l, fwd1); return o }
export function idwt2(c, N, levels) {
  const o = Array.from(c)
  for (let l = levels - 1; l >= 0; l--) {
    const size = N >> l
    for (let x = 0; x < size; x++) { const col = []; for (let y = 0; y < size; y++) col.push(o[y * N + x]); const r = inv1(col); for (let y = 0; y < size; y++) o[y * N + x] = r[y] }
    for (let y = 0; y < size; y++) { const r = inv1(o.slice(y * N, y * N + size)); for (let x = 0; x < size; x++) o[y * N + x] = r[x] }
  }
  return o
}

function draw(vals, N, color, px = 3) {
  const c = h('canvas', { width: N * px, height: N * px })
  const ctx = c.getContext('2d')
  for (let i = 0; i < vals.length; i++) { ctx.fillStyle = color(vals[i]); ctx.fillRect((i % N) * px, Math.floor(i / N) * px, px, px) }
  return c
}

export default function init(root) {
  const { controls, body } = frame(root, 'Wavelets (JPEG2000 / SPERR family): multi-level subbands + quantization')
  const st = stats(body)
  const row = h('div', { style: { display: 'flex', gap: '.8rem', flexWrap: 'wrap' } })
  body.append(row)
  let levels = 3, stepLog = -2, kind = 'edge'
  const render = () => {
    const N = 64
    const img = Array.from(field2d(N, N, { seed: 9, edge: kind === 'edge', noise: kind === 'noise' ? 0.03 : 0 }), (v) => 100 * v)
    const range = d3.max(img) - d3.min(img)
    const c = dwt2(img, N, levels)
    const step = range * 10 ** stepLog
    const q = c.map((v) => Math.sign(v) * Math.floor(Math.abs(v) / step)) // dead-zone quantizer
    const deq = q.map((k) => (k === 0 ? 0 : Math.sign(k) * (Math.abs(k) + 0.5) * step))
    const rec = idwt2(deq, N, levels)
    const err = rec.map((v, i) => v - img[i])
    const mse = d3.mean(err, (e) => e * e)
    const counts = d3.rollup(q, (v) => v.length, (d) => d)
    const H = entropy([...counts.values()])
    st([['nonzero coefficients', (100 * q.filter((v) => v).length / q.length).toFixed(1) + '%'], ['coef entropy ≈', H.toFixed(2) + ' bits/value'],
      ['max |error|', d3.max(err, Math.abs).toPrecision(3)], ['PSNR', (10 * Math.log10((range * range) / mse)).toFixed(1) + ' dB']])
    const col = d3.scaleSequential(d3.interpolateViridis).domain(d3.extent(img))
    const cc = (v) => d3.interpolateGreys(Math.min(1, Math.log2(1 + Math.abs(v)) / 7))
    const ec = d3.scaleSequential(d3.interpolateRdBu).domain([-step * 2, step * 2])
    row.replaceChildren(
      h('figure', { class: 'figure' }, draw(img, N, col), h('figcaption', {}, 'input')),
      h('figure', { class: 'figure' }, draw(c, N, cc), h('figcaption', {}, `subbands (${levels} levels; LL top-left)`)),
      h('figure', { class: 'figure' }, draw(rec, N, col), h('figcaption', {}, 'reconstruction')),
      h('figure', { class: 'figure' }, draw(err, N, ec), h('figcaption', {}, 'error')),
    )
  }
  select(controls, { label: 'image', value: kind, options: [['edge', 'smooth + edge'], ['smooth', 'smooth'], ['noise', 'noisy']], onchange: (v) => { kind = v; render() } })
  slider(controls, { label: 'levels', min: 1, max: 5, value: levels, oninput: (v) => { levels = v; render() } })
  slider(controls, { label: 'log₁₀ step/range', min: -4, max: -0.5, step: 0.25, value: stepLog, fmt: (v) => v.toFixed(2), oninput: (v) => { stepLog = v; render() } })
  render()
}
