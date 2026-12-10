// Float-specialised lossless coders: Gorilla XOR and ALP decimal re-encoding.
import { frame, select, stats, h } from '../lib/ui.js'
import { rng, gauss } from '../lib/gen.js'

const f64 = new Float64Array(1)
const u64 = new BigUint64Array(f64.buffer)
const bitsOf = (x) => { f64[0] = x; return u64[0] }
const clz = (b) => (b === 0n ? 64 : 64 - b.toString(2).length)
const ctz = (b) => { if (b === 0n) return 64; let n = 0; while (!(b & 1n)) { b >>= 1n; n++ } return n }

function gorilla(vals) {
  let prevLead = -1, prevTrail = -1, bits = 64
  const rows = []
  for (let i = 1; i < vals.length; i++) {
    const x = bitsOf(vals[i]) ^ bitsOf(vals[i - 1])
    let cost, how
    if (x === 0n) { cost = 1; how = "'0' identical" }
    else {
      const lz = Math.min(31, clz(x)), tz = ctz(x)
      if (prevLead >= 0 && lz >= prevLead && tz >= prevTrail) { cost = 2 + (64 - prevLead - prevTrail); how = "'10' reuse window" }
      else { cost = 2 + 5 + 6 + (64 - lz - tz); how = "'11' new window"; prevLead = lz; prevTrail = tz }
    }
    bits += cost
    rows.push({ v: vals[i], x, cost, how })
  }
  return { bits, rows }
}

function alp(vals) {
  // choose exponent e (0..14) minimising exceptions + packed width; f (factor) fixed at 0 for simplicity
  let best = null
  for (let e = 0; e <= 14; e++) {
    const ints = [], exc = []
    for (const v of vals) {
      const d = Math.round(v * 10 ** e)
      if (Math.abs(d) < 2 ** 52 && d / 10 ** e === v) ints.push(d)
      else { exc.push(v); ints.push(0) }
    }
    const lo = Math.min(...ints), hi = Math.max(...ints)
    const w = hi > lo ? Math.ceil(Math.log2(hi - lo + 1)) : 0
    const bits = 64 + 8 + vals.length * w + exc.length * (64 + 16)
    if (!best || bits < best.bits) best = { e, w, exc: exc.length, bits, ints: ints.slice(0, 9), lo }
  }
  return best
}

function makeVals(kind) {
  const r = rng(17)
  let t = 20
  return Array.from({ length: 256 }, (_, i) => {
    t += 0.1 * gauss(r)
    if (kind === 'decimal') return Math.round(t * 10) / 10
    if (kind === 'steady') return i % 17 < 12 ? 21.5 : 21.75
    if (kind === 'full') return t
    return Math.round(t * 100) / 100
  })
}

export default function init(root) {
  const { controls, body } = frame(root, 'Float time series: Gorilla XOR vs ALP decimal encoding')
  const st = stats(body)
  const tbl = h('div', { class: 'table-wrap' })
  body.append(tbl)
  let kind = 'decimal'
  const render = () => {
    const vals = makeVals(kind)
    const g = gorilla(vals), a = alp(vals)
    st([['raw float64', vals.length * 64 + ' bits'], ['Gorilla', `${g.bits} bits (${(g.bits / vals.length).toFixed(1)} /value)`],
      ['ALP', `${a.bits} bits (${(a.bits / vals.length).toFixed(1)} /value; e=${a.e}, width ${a.w}, ${a.exc} exceptions)`]])
    tbl.replaceChildren(h('table', { class: 'small' }, h('tr', {}, ['value', 'XOR with previous (64 bits)', 'Gorilla code', 'bits', `ALP int (×10^${a.e})`].map((c) => h('th', {}, c))),
      g.rows.slice(0, 8).map((r, i) => h('tr', {}, h('td', { class: 'mono' }, r.v), h('td', { class: 'mono', style: { fontSize: '.7rem' } }, r.x.toString(2).padStart(64, '0').replace(/0/g, '·')),
        h('td', {}, r.how), h('td', {}, r.cost), h('td', { class: 'mono' }, a.ints[i + 1] - a.lo)))))
  }
  select(controls, { label: 'series', value: kind, options: [['decimal', '1-decimal readings (21.3, 21.4 …)'], ['twodec', '2-decimal readings'], ['steady', 'mostly repeated values'], ['full', 'full-precision random walk']], onchange: (v) => { kind = v; render() } })
  render()
}
