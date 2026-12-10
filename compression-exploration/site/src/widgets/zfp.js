// ZFP on one 4×4 block: block-floating-point, lifting transform, sequency order, negabinary, bit planes.
import * as d3 from 'd3'
import { frame, slider, select, stats, h } from '../lib/ui.js'
import { field2d, rng, gauss } from '../lib/gen.js'

const PERM = [0, 1, 4, 5, 2, 8, 6, 9, 3, 12, 10, 7, 13, 11, 14, 15] // zfp 2-D sequency order
const NBMASK = 0xaaaaaaaa

function fwdLift(p, o, s) {
  let x = p[o], y = p[o + s], z = p[o + 2 * s], w = p[o + 3 * s]
  x += w; x >>= 1; w -= x
  z += y; z >>= 1; y -= z
  x += z; x >>= 1; z -= x
  w += y; w >>= 1; y -= w
  w += y >> 1; y -= w >> 1
  p[o] = x; p[o + s] = y; p[o + 2 * s] = z; p[o + 3 * s] = w
}
function invLift(p, o, s) {
  let x = p[o], y = p[o + s], z = p[o + 2 * s], w = p[o + 3 * s]
  y += w >> 1; w -= y >> 1
  y += w; w <<= 1; w -= y
  z += x; x <<= 1; x -= z
  y += z; z <<= 1; z -= y
  w += x; x <<= 1; x -= w
  p[o] = x; p[o + s] = y; p[o + 2 * s] = z; p[o + 3 * s] = w
}
const toNB = (x) => ((x + NBMASK) ^ NBMASK) >>> 0
const fromNB = (u) => (((u ^ NBMASK) - NBMASK) | 0)

/** Count bits of zfp's embedded group-testing coder for `planes` most significant bit planes. */
function embeddedBits(nb, planes) {
  let bits = 0, n = 0
  for (let k = 31; k >= 32 - planes; k--) {
    let x = 0
    for (let i = 0; i < 16; i++) x |= ((nb[i] >>> k) & 1) << i
    bits += n; x >>>= n // first n coefficients (already significant) are sent verbatim
    let nn = n
    while (nn < 16) {
      bits++ // group test: any remaining one bits?
      if (!x) break
      while (nn < 15) { bits++; if (x & 1) break; x >>>= 1; nn++ }
      x >>>= 1; nn++
    }
    n = Math.max(n, nn)
  }
  return bits
}

export function zfpBlock(vals, planes) {
  const emax = Math.max(...vals.map((v) => (v === 0 ? -1074 : Math.floor(Math.log2(Math.abs(v))) + 1)))
  const scale = 2 ** (30 - 2 - emax) // 2 guard bits for transform growth (zfp float32: 30-bit ints)
  const q = Int32Array.from(vals, (v) => Math.round(v * scale))
  const c = Int32Array.from(q)
  for (let y = 0; y < 4; y++) fwdLift(c, 4 * y, 1)
  for (let x = 0; x < 4; x++) fwdLift(c, x, 4)
  const seq = PERM.map((i) => c[i])
  const nb = seq.map(toNB)
  const keepMask = planes >= 32 ? 0xffffffff : (~((2 ** (32 - planes)) - 1)) >>> 0
  const nbT = nb.map((u) => (u & keepMask) >>> 0)
  const back = new Int32Array(16)
  PERM.forEach((i, k) => (back[i] = fromNB(nbT[k])))
  for (let x = 0; x < 4; x++) invLift(back, x, 4)
  for (let y = 0; y < 4; y++) invLift(back, 4 * y, 1)
  const recon = Array.from(back, (v) => v / scale)
  return { emax, seq, nb, recon, bits: 9 + embeddedBits(nb, planes) }
}

function heat(values, title, scheme, fmtv, domain) {
  const sz = 34
  const ext = domain || d3.extent(values)
  const col = d3.scaleSequential(scheme).domain(ext)
  const svg = d3.create('svg').attr('width', 4 * sz + 2).attr('height', 4 * sz + 18)
  svg.append('text').attr('x', 0).attr('y', 11).attr('font-size', 11).text(title)
  const g = svg.append('g').attr('transform', 'translate(0,16)')
  values.forEach((v, i) => {
    const x = (i % 4) * sz, y = Math.floor(i / 4) * sz
    g.append('rect').attr('x', x).attr('y', y).attr('width', sz - 2).attr('height', sz - 2).attr('rx', 3).attr('fill', col(v))
    g.append('text').attr('x', x + sz / 2 - 1).attr('y', y + sz / 2 + 3).attr('text-anchor', 'middle').attr('font-size', 8.5).style('fill', d3.hsl(col(v)).l < 0.45 ? '#fff' : '#111').text(fmtv(v))
  })
  return svg.node()
}

export default function init(root) {
  const { controls, body } = frame(root, 'ZFP: one 4×4 block through the pipeline')
  const st = stats(body)
  const row = h('div', { style: { display: 'flex', gap: '1.2rem', flexWrap: 'wrap' } })
  const planesEl = h('div', { style: { overflowX: 'auto', marginTop: '.6rem' } })
  body.append(row, planesEl)
  let kind = 'smooth', planes = 16
  const render = () => {
    let vals
    if (kind === 'smooth') { const f = field2d(32, 32, { seed: 8 }); vals = [0, 1, 2, 3].flatMap((y) => [0, 1, 2, 3].map((x) => f[(10 + y) * 32 + 12 + x] * 100)) }
    else if (kind === 'noise') { const r = rng(4); vals = Array.from({ length: 16 }, () => 50 + 10 * gauss(r)) }
    else if (kind === 'edge') vals = Array.from({ length: 16 }, (_, i) => ((i % 4) + Math.floor(i / 4) > 3 ? 80 : 20) + (i % 3))
    else vals = Array.from({ length: 16 }, () => 42)
    const { emax, seq, nb, recon, bits } = zfpBlock(vals, planes)
    const err = recon.map((v, i) => v - vals[i])
    const maxe = d3.max(err, Math.abs)
    st([['common exponent emax', emax], ['bit planes kept', planes], ['bits for block (≈ zfp embedded coder)', bits], ['bits/value', (bits / 16).toFixed(2) + ' (raw float32: 32)'], ['max |error|', maxe.toPrecision(3)]])
    const coefMag = Array(16)
    PERM.forEach((i, k) => (coefMag[i] = seq[k]))
    row.replaceChildren(
      heat(vals, 'input block', d3.interpolateViridis, (v) => v.toFixed(1)),
      heat(coefMag.map((v) => Math.sign(v) * Math.log2(1 + Math.abs(v))), 'transform coefs (signed log₂)', d3.interpolatePuOr, (v) => v.toFixed(0), [-30, 30]),
      heat(recon, 'reconstruction', d3.interpolateViridis, (v) => v.toFixed(1), d3.extent(vals)),
      heat(err, 'error', d3.interpolateRdBu, (v) => (Math.abs(v) < 0.005 ? '0' : v.toFixed(2)), [-maxe || -1, maxe || 1]),
    )
    // bit plane matrix: columns = coefficients in sequency order, rows = planes (MSB first)
    const cs = 14, rs = 7
    const svg = d3.create('svg').attr('width', 16 * cs + 90).attr('height', 32 * rs + 20)
    svg.append('text').attr('x', 0).attr('y', 10).attr('font-size', 10).style('fill', 'var(--muted)').text('negabinary bit planes (rows, MSB at top) × coefficients in sequency order (cols)')
    const g = svg.append('g').attr('transform', 'translate(60,16)')
    for (let k = 31; k >= 0; k--) {
      const yy = (31 - k) * rs
      if (k % 4 === 3) g.append('text').attr('x', -6).attr('y', yy + rs - 1).attr('text-anchor', 'end').attr('font-size', 8).style('fill', 'var(--muted)').text('plane ' + k)
      for (let c = 0; c < 16; c++) {
        const bit = (nb[c] >>> k) & 1
        g.append('rect').attr('x', c * cs).attr('y', yy).attr('width', cs - 1).attr('height', rs - 1)
          .attr('fill', bit ? (31 - k < planes ? 'var(--c5)' : 'var(--muted)') : 'var(--panel)').attr('opacity', 31 - k < planes ? 1 : 0.35)
      }
    }
    g.append('line').attr('x1', -4).attr('x2', 16 * cs).attr('y1', planes * rs - 0.5).attr('y2', planes * rs - 0.5).attr('stroke', 'var(--c4)').attr('stroke-width', 1.5)
    planesEl.replaceChildren(svg.node())
  }
  select(controls, { label: 'block', value: kind, options: [['smooth', 'smooth field'], ['edge', 'sharp edge'], ['noise', 'white noise'], ['const', 'constant']], onchange: (v) => { kind = v; render() } })
  slider(controls, { label: 'precision (bit planes)', min: 1, max: 32, value: planes, oninput: (v) => { planes = v; render() } })
  render()
}
