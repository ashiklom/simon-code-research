// LERC: per-block min + uniform quantization with maxZError + bit stuffing.
import * as d3 from 'd3'
import { frame, slider, select, stats, h } from '../lib/ui.js'
import { field2d } from '../lib/gen.js'

export function lercCost(vals, nx, ny, bs, maxZ) {
  const blocks = []
  let bits = 0, maxe = 0
  const recon = new Float64Array(vals.length)
  for (let by = 0; by < ny; by += bs)
    for (let bx = 0; bx < nx; bx += bs) {
      let lo = Infinity, hi = -Infinity, cnt = 0
      for (let y = by; y < Math.min(ny, by + bs); y++) for (let x = bx; x < Math.min(nx, bx + bs); x++) { const v = vals[y * nx + x]; lo = Math.min(lo, v); hi = Math.max(hi, v); cnt++ }
      const q = maxZ > 0 ? Math.ceil((hi - lo) / (2 * maxZ)) : 0
      const nb = q > 0 ? Math.ceil(Math.log2(q + 1)) : 0
      const hdr = nb === 0 ? 1 + 32 : 1 + 32 + 6 // flag + block min (+ bit width)
      bits += hdr + cnt * nb
      for (let y = by; y < Math.min(ny, by + bs); y++) for (let x = bx; x < Math.min(nx, bx + bs); x++) {
        const v = vals[y * nx + x]
        const r = maxZ > 0 ? lo + 2 * maxZ * Math.round((v - lo) / (2 * maxZ)) : v
        recon[y * nx + x] = Math.min(r, hi)
        maxe = Math.max(maxe, Math.abs(recon[y * nx + x] - v))
      }
      blocks.push({ bx, by, nb })
    }
  return { bits, blocks, maxe, recon }
}

export default function init(root) {
  const { controls, body } = frame(root, 'LERC: block-wise quantization to maxZError + bit stuffing')
  const st = stats(body)
  const row = h('div', { style: { display: 'flex', gap: '1.5rem', flexWrap: 'wrap' } })
  body.append(row)
  let bs = 8, zLog = -2, kind = 'smooth'
  const render = () => {
    const N = 64
    const f = field2d(N, N, { seed: 12, noise: kind === 'noisy' ? 0.02 : 0, edge: kind === 'edge' })
    const vals = Array.from(f, (v) => 1000 * v)
    const range = d3.max(vals) - d3.min(vals)
    const maxZ = range * 10 ** zLog
    const { bits, blocks, maxe } = lercCost(vals, N, N, bs, maxZ)
    st([['maxZError', maxZ.toPrecision(3)], ['max |error|', maxe.toPrecision(3)], ['size', `${(bits / 8).toFixed(0)} B vs ${N * N * 4} B float32`], ['bits/value', (bits / (N * N)).toFixed(2)], ['ratio', ((N * N * 32) / bits).toFixed(1) + '×']])
    const px = 4
    const canvas = h('canvas', { width: N * px, height: N * px })
    const ctx = canvas.getContext('2d')
    const col = d3.scaleSequential(d3.interpolateViridis).domain(d3.extent(vals))
    for (let y = 0; y < N; y++) for (let x = 0; x < N; x++) { ctx.fillStyle = col(vals[y * N + x]); ctx.fillRect(x * px, y * px, px, px) }
    const c2 = h('canvas', { width: N * px, height: N * px })
    const ctx2 = c2.getContext('2d')
    const maxnb = d3.max(blocks, (b) => b.nb) || 1
    const col2 = d3.scaleSequential(d3.interpolateMagma).domain([0, Math.max(maxnb, 1)])
    ctx2.font = '10px sans-serif'
    for (const b of blocks) {
      ctx2.fillStyle = col2(b.nb); ctx2.fillRect(b.bx * px, b.by * px, bs * px - 1, bs * px - 1)
      if (bs >= 8) { ctx2.fillStyle = b.nb > maxnb / 2 ? '#000' : '#fff'; ctx2.fillText(b.nb, b.bx * px + 3, b.by * px + 12) }
    }
    row.replaceChildren(h('figure', { class: 'figure' }, canvas, h('figcaption', {}, 'input (64×64)')),
      h('figure', { class: 'figure' }, c2, h('figcaption', {}, 'bits per value in each block')))
  }
  select(controls, { label: 'field', value: kind, options: [['smooth', 'smooth'], ['edge', 'with sharp edge'], ['noisy', 'noisy']], onchange: (v) => { kind = v; render() } })
  slider(controls, { label: 'block size', min: 4, max: 32, step: 4, value: bs, oninput: (v) => { bs = v; render() } })
  slider(controls, { label: 'log₁₀ maxZError/range', min: -5, max: -1, step: 0.25, value: zLog, fmt: (v) => v.toFixed(2), oninput: (v) => { zLog = v; render() } })
  render()
}
