// Asymmetric numeral systems stepper (bit-renormalized rANS, equivalent in spirit to tANS/FSE).
import { frame, textInput, slider, stats, h, fmt } from '../lib/ui.js'
import { entropy } from '../lib/gen.js'
import { huffmanCodes } from './huffman.js'

function quantizeFreqs(freq, M) {
  // Normalize counts to sum to M, each >= 1 (like tANS table weights).
  const total = [...freq.values()].reduce((a, b) => a + b, 0)
  const syms = [...freq.keys()]
  let f = syms.map((s) => Math.max(1, Math.round((freq.get(s) * M) / total)))
  let sum = f.reduce((a, b) => a + b, 0)
  while (sum !== M) {
    // adjust the largest entries
    const i = f.indexOf(Math.max(...f))
    if (sum > M) { if (f[i] > 1) { f[i]--; sum-- } else break } else { f[i]++; sum++ }
  }
  const cum = []
  let c = 0
  for (const x of f) { cum.push(c); c += x }
  return { syms, f, cum }
}

export default function init(root) {
  const { controls, body } = frame(root, 'ANS: encoding symbols into one integer state')
  const st = stats(body)
  const tbl = h('div', { class: 'table-wrap' })
  body.append(tbl)
  let text = 'aaabaaacaaab', logM = 4
  const render = () => {
    const t = text || 'a'
    const freq = new Map()
    for (const ch of t) freq.set(ch, (freq.get(ch) || 0) + 1)
    let M = 1 << logM
    while (M < freq.size) M *= 2
    const { syms, f, cum } = quantizeFreqs(freq, M)
    const idx = new Map(syms.map((s, i) => [s, i]))
    // encode in reverse (ANS is LIFO); display in encode order
    let x = M
    const rows = []
    let emitted = 0
    const seq = [...t].reverse()
    for (const s of seq) {
      const i = idx.get(s), fs = f[i]
      const before = x
      let out = ''
      while (x >= 2 * fs) { out = (x & 1) + out; x >>= 1 }
      emitted += out.length
      const mid = x
      x = Math.floor(x / fs) * M + cum[i] + (x % fs)
      rows.push({ s, fs, before, out, mid, after: x })
    }
    const finalBits = Math.log2(x)
    const H = entropy([...freq.values()])
    const { codes } = huffmanCodes(freq)
    let huff = 0
    for (const ch of t) huff += codes.get(ch).length
    st([
      ['table size M', M],
      ['weights', syms.map((s, i) => `${s}:${f[i]}`).join(' ')],
      ['bits emitted', emitted],
      ['+ final state', `${x} (${finalBits.toFixed(1)} bits)`],
      ['ANS total', fmt.bits(emitted + finalBits)],
      ['entropy bound n·H', fmt.bits(t.length * H)],
      ['Huffman', huff + ' bits'],
    ])
    tbl.replaceChildren(h('table', { class: 'small grid-table' },
      h('tr', {}, ['step', 'symbol', 'weight fₛ', 'state in', 'bits flushed', 'state after flush', 'state out = ⌊x/fₛ⌋·M + cₛ + x mod fₛ'].map((c) => h('th', {}, c))),
      rows.map((r, k) => h('tr', {}, h('td', {}, k + 1), h('td', { style: { textAlign: 'center' } }, r.s), h('td', {}, r.fs), h('td', {}, r.before),
        h('td', { class: 'mono' }, r.out || '—'), h('td', {}, r.mid), h('td', {}, r.after)))))
  }
  textInput(controls, { label: 'message', value: text, size: 22, oninput: (v) => { text = v.slice(0, 40); render() } })
  slider(controls, { label: 'log₂ table size', min: 2, max: 8, value: logM, oninput: (v) => { logM = v; render() } })
  render()
}
