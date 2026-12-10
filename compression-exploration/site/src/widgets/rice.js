// CCSDS-121 / szip / libaec style: unit-delay prediction + adaptive Rice coding per block.
import { frame, slider, stats, h } from '../lib/ui.js'
import { signal1d } from '../lib/gen.js'

const mapRes = (d) => (d >= 0 ? 2 * d : -2 * d - 1) // map signed residual to non-negative (zigzag)

function riceBits(v, k) { return (v >> k) + 1 + k }
function riceStr(v, k) {
  const q = v >> k
  return '1'.repeat(Math.min(q, 30)) + (q > 30 ? '…' : '') + '0' + (k ? (v & ((1 << k) - 1)).toString(2).padStart(k, '0') : '')
}

export default function init(root) {
  const { controls, body } = frame(root, 'Rice coding with per-block k (szip / libaec / CCSDS-121)')
  const st = stats(body)
  const tbl = h('div', { class: 'table-wrap' })
  const ex = h('div', { class: 'mono small', style: { marginTop: '.5rem', wordBreak: 'break-all' } })
  body.append(tbl, ex)
  let noise = 0.01, J = 16, nbit = 14
  const render = () => {
    const n = 256
    const s = signal1d(n, { seed: 31, noise })
    const lo = Math.min(...s), hi = Math.max(...s)
    const x = Array.from(s, (v) => Math.round(((v - lo) / (hi - lo)) * (2 ** nbit - 1)))
    const res = x.map((v, i) => (i === 0 ? v : mapRes(v - x[i - 1])))
    let total = nbit // reference sample
    const rows = []
    for (let b = 0; b * J < n; b++) {
      const blk = res.slice(b * J, (b + 1) * J).filter((_, i) => b > 0 || i > 0)
      let best = { k: -1, bits: blk.length * nbit, name: 'no compression' }
      if (blk.every((v) => v === 0)) best = { k: 0, bits: 4, name: 'zero block' }
      else for (let k = 0; k < nbit; k++) {
        const bits = blk.reduce((a, v) => a + riceBits(v, k), 0)
        if (bits < best.bits) best = { k, bits, name: k === 0 ? 'fundamental sequence (k=0)' : `split-sample k=${k}` }
      }
      total += best.bits + 4 // + option id
      if (b < 6) rows.push([b, blk.slice(0, 6).join(', ') + (blk.length > 6 ? ', …' : ''), best.name, (best.bits / blk.length).toFixed(2)])
    }
    st([['raw', `${n} × ${nbit} bits = ${n * nbit}`], ['coded', `${total} bits`], ['ratio', (n * nbit / total).toFixed(2) + '×'], ['bits/sample', (total / n).toFixed(2)]])
    tbl.replaceChildren(h('table', { class: 'small' }, h('tr', {}, ['block', 'mapped residuals', 'chosen option', 'bits/sample'].map((c) => h('th', {}, c))),
      rows.map((r) => h('tr', {}, r.map((c) => h('td', {}, c))))))
    const k = 2
    ex.textContent = `Rice(k=${k}) codewords for residuals 0..6: ` + [0, 1, 2, 3, 4, 5, 6].map((v) => `${v}→${riceStr(v, k)}`).join('  ')
  }
  slider(controls, { label: 'noise', min: 0, max: 0.3, step: 0.005, value: noise, fmt: (v) => v.toFixed(3), oninput: (v) => { noise = v; render() } })
  slider(controls, { label: 'block size J', min: 8, max: 64, step: 8, value: J, oninput: (v) => { J = v; render() } })
  slider(controls, { label: 'bits per sample', min: 8, max: 16, value: nbit, oninput: (v) => { nbit = v; render() } })
  render()
}
