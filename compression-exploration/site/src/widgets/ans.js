// ANS stepper. The state always lies in [M, 2M), so each state is one of M "slots"; this is tANS with an
// unspread (contiguous) slot layout, computed arithmetically so every step can be shown.
import { frame, textInput, slider, stats, h, fmt } from '../lib/ui.js'
import { entropy } from '../lib/gen.js'
import { huffmanCodes } from './huffman.js'

const COLORS = ['var(--c1)', 'var(--c2)', 'var(--c3)', 'var(--c5)', 'var(--c6)', 'var(--c4)']

function quantizeFreqs(freq, M) {
  // Share the M slots among the symbols in proportion to their counts, each symbol getting at least one.
  const total = [...freq.values()].reduce((a, b) => a + b, 0)
  const syms = [...freq.keys()].sort((a, b) => freq.get(b) - freq.get(a) || (a < b ? -1 : 1))
  const f = syms.map((s) => Math.max(1, Math.round((freq.get(s) * M) / total)))
  let sum = f.reduce((a, b) => a + b, 0)
  while (sum !== M) {
    const i = f.indexOf(Math.max(...f))
    if (sum > M) { if (f[i] > 1) { f[i]--; sum-- } else break } else { f[i]++; sum++ }
  }
  const cum = []
  let c = 0
  for (const x of f) { cum.push(c); c += x }
  return { syms, f, cum }
}

export function ansEncode(t, M, syms, f, cum) {
  const idx = new Map(syms.map((s, i) => [s, i]))
  let x = M // start in slot 0
  const steps = [], stack = []
  for (let p = t.length - 1; p >= 0; p--) { // last symbol first, so the decoder gets the first one back first
    const s = t[p], i = idx.get(s), fs = f[i]
    const before = x
    let out = ''
    while (x >= 2 * fs) { out = (x & 1) + out; stack.push(x & 1); x >>= 1 } // write low bits until x is one of fs values
    const shrunk = x
    x = M + cum[i] + (x - fs) // that value picks one of the symbol's fs slots
    steps.push({ pos: p, s, fs, before, out, shrunk, after: x, ideal: Math.log2(M / fs) })
  }
  return { steps, final: x, stack }
}

export function ansDecode(x, n, M, syms, f, cum, stack) {
  const bits = [...stack]
  let out = ''
  for (let k = 0; k < n; k++) {
    const slot = x - M
    let i = 0
    while (!(slot >= cum[i] && slot < cum[i] + f[i])) i++
    out += syms[i]
    x = f[i] + slot - cum[i] // undo "pick a slot"
    while (x < M) x = 2 * x + bits.pop() // read the written bits back, newest first
  }
  return out
}

export default function init(root) {
  const { controls, body } = frame(root, 'ANS: storing a message in one number')
  const strip = h('div', { class: 'ans-slots' })
  const caption = h('p', { class: 'small muted' })
  body.append(strip, caption)
  const st = stats(body)
  const tbl = h('div', { class: 'table-wrap' })
  const note = h('p', { class: 'small muted' })
  const check = h('p', { class: 'small' })
  body.append(note, tbl, check)
  let text = 'aaabaaacaaab', logM = 4
  const render = () => {
    const t = text || 'a'
    const freq = new Map()
    for (const ch of t) freq.set(ch, (freq.get(ch) || 0) + 1)
    let M = 1 << logM
    while (M < freq.size) M *= 2
    const { syms, f, cum } = quantizeFreqs(freq, M)
    const color = (i) => (i < COLORS.length ? COLORS[i] : 'var(--muted)')
    const owner = []
    syms.forEach((s, i) => { for (let k = 0; k < f[i]; k++) owner.push(i) })
    const cells = owner.map((i, k) => h('div', { class: 'slot', style: { background: color(i) }, title: `slot ${k}: '${syms[i]}'` },
      h('span', { class: 'sym' }, syms[i] === ' ' ? '·' : syms[i]), h('span', { class: 'num' }, k)))
    strip.replaceChildren(...cells)
    caption.textContent = `The ${M} slots of the table. ` + syms.map((s, i) => `'${s}' owns ${f[i]} (≈ ${(100 * f[i] / M).toFixed(0)}% of the message)`).join(', ') +
      '. Hover a row below to see which slot that step lands in.'

    const { steps, final, stack } = ansEncode([...t], M, syms, f, cum)
    const emitted = stack.length
    const finalBits = Math.log2(M) + 1
    const H = entropy([...freq.values()])
    const { codes } = huffmanCodes(freq)
    let huff = 0
    for (const ch of t) huff += codes.get(ch).length
    const idealSum = steps.reduce((a, r) => a + r.ideal, 0)
    st([
      ['bits written by the steps', emitted],
      ['ideal cost Σ log₂(M/fₛ)', idealSum.toFixed(1) + ' bits'],
      ['+ final state', `${final} (${finalBits.toFixed(0)} bits to store)`],
      ['ANS total', fmt.bits(emitted + finalBits)],
      ['entropy bound', fmt.bits(t.length * H)],
      ['Huffman, for comparison', huff + ' bits'],
    ])
    note.textContent = `The steps wrote ${emitted} bits, close to the ideal ${idealSum.toFixed(1)}, against ${huff} for Huffman. ` +
      `ANS also has to store its final state once (${finalBits.toFixed(0)} bits here). On a short message that fixed cost is large; on a long one it is negligible.`
    const head = ['step', 'symbol (position)', 'its slots fₛ of M', 'state before', 'bits written out', 'shrunk state (one of fₛ values)', 'new state', 'ideal cost log₂(M/fₛ)']
    const rows = steps.map((r, k) => {
      const tr = h('tr', {}, h('td', {}, k + 1), h('td', { style: { textAlign: 'center' } }, `'${r.s === ' ' ? '·' : r.s}' (${r.pos + 1})`), h('td', {}, `${r.fs} / ${M}`),
        h('td', {}, `${r.before} · slot ${r.before - M}`), h('td', { class: 'mono' }, r.out || '—'), h('td', {}, r.shrunk), h('td', {}, `${r.after} · slot ${r.after - M}`),
        h('td', {}, r.ideal.toFixed(2)))
      tr.addEventListener('mouseenter', () => { tr.classList.add('hl'); cells[r.after - M]?.classList.add('cur'); cells[r.before - M]?.classList.add('src') })
      tr.addEventListener('mouseleave', () => { tr.classList.remove('hl'); cells.forEach((c) => c.classList.remove('cur', 'src')) })
      return tr
    })
    tbl.replaceChildren(h('table', { class: 'small grid-table ans-table' }, h('tr', {}, head.map((c) => h('th', {}, c))), rows))
    const back = ansDecode(final, t.length, M, syms, f, cum, stack)
    check.textContent = `Decoder check: starting from state ${final} and reading the ${emitted} bits back, newest first, it recovers "${back}" ` +
      (back === t ? '✓ (identical to the message)' : '✗ (mismatch)')
  }
  textInput(controls, { label: 'message', value: text, size: 22, oninput: (v) => { text = v.slice(0, 40); render() } })
  slider(controls, { label: 'table size M = 2^', min: 2, max: 8, value: logM, oninput: (v) => { logM = v; render() } })
  render()
}
