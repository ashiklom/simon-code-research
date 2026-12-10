// Byte shuffle / bit shuffle visualizer with real DEFLATE sizes.
import { frame, slider, select, stats, h } from '../lib/ui.js'
import { signal1d } from '../lib/gen.js'
import { deflateSize, byteShuffle, bitShuffle } from '../lib/deflate.js'

function makeData(kind, noise, keep) {
  const n = 4096
  const s = signal1d(n, { seed: 11, noise })
  const f = new Float32Array(n)
  for (let i = 0; i < n; i++) f[i] = 280 + 15 * s[i]
  if (keep < 23) {
    const u = new Uint32Array(f.buffer)
    const drop = 23 - keep
    const half = 1 << (drop - 1), mask = ~((1 << drop) - 1) >>> 0
    for (let i = 0; i < n; i++) u[i] = ((u[i] + half - 1 + ((u[i] >>> drop) & 1)) & mask) >>> 0
  }
  if (kind === 'int16') {
    const a = new Int16Array(n)
    for (let i = 0; i < n; i++) a[i] = Math.round((f[i] - 250) * 100)
    return { bytes: new Uint8Array(a.buffer), size: 2 }
  }
  return { bytes: new Uint8Array(f.buffer), size: 4 }
}

function drawStream(canvas, bytes, perRow = 128, px = 3) {
  // The byte stream exactly as the compressor sees it, laid out row by row.
  const rows = Math.ceil(bytes.length / perRow)
  canvas.width = perRow * px
  canvas.height = rows * px
  const ctx = canvas.getContext('2d')
  for (let i = 0; i < bytes.length; i++) {
    const v = bytes[i]
    ctx.fillStyle = `hsl(${(v * 1.4) % 360} 65% ${30 + (v / 255) * 40}%)`
    ctx.fillRect((i % perRow) * px, Math.floor(i / perRow) * px, px, px)
  }
}

export default function init(root) {
  const { controls, body } = frame(root, 'Shuffle: regrouping bytes (or bits) of similar significance')
  const st = stats(body)
  const c1 = h('canvas'), c2 = h('canvas')
  const pane = h('div', { style: { display: 'flex', gap: '2rem', flexWrap: 'wrap', alignItems: 'flex-start' } },
    h('figure', { class: 'figure' }, c1, h('figcaption', {}, 'original byte stream (128 bytes per row; colour = byte value)')),
    h('figure', { class: 'figure' }, c2, h('figcaption', {}, 'after byte shuffle: low-byte plane first, then up to the sign/exponent plane')))
  body.append(pane)
  let kind = 'float32', noise = 0.002, keep = 23
  select(controls, { label: 'type', value: kind, options: [['float32', 'float32 temperature'], ['int16', 'int16 scaled ×100']], onchange: (v) => { kind = v; render() } })
  slider(controls, { label: 'noise', min: 0, max: 0.2, step: 0.002, value: noise, fmt: (v) => v.toFixed(3), oninput: (v) => { noise = v; render() } })
  slider(controls, { label: 'mantissa bits kept', min: 2, max: 23, value: keep, oninput: (v) => { keep = v; render() } })
  let ticket = 0
  async function render() {
    const my = ++ticket
    const { bytes, size } = makeData(kind, noise, keep)
    const bs = byteShuffle(bytes, size), bits = bitShuffle(bytes, size)
    drawStream(c1, bytes)
    drawStream(c2, bs)
    const [a, b, c] = await Promise.all([deflateSize(bytes), deflateSize(bs), deflateSize(bits)])
    if (my !== ticket) return
    const r = (x) => (bytes.length / x).toFixed(2) + '×'
    st([['raw', bytes.length + ' B'], ['DEFLATE', `${a} B (${r(a)})`], ['shuffle + DEFLATE', `${b} B (${r(b)})`], ['bitshuffle + DEFLATE', `${c} B (${r(c)})`]])
  }
  render()
}
