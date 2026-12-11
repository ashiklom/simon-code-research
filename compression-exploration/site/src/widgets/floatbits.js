// IEEE-754 float32 bit explorer with the rounding family (shave/set/groom/round/GBR/DigitRound/Quantize).
import { frame, slider, textInput, h, fmt } from '../lib/ui.js'
import * as F from '../lib/float.js'

function bitsEl(x, keep, orig) {
  const s = F.bitString(x), o = orig != null ? F.bitString(orig) : s
  const wrap = h('span', { class: 'bits' })
  for (let i = 0; i < 32; i++) {
    let cls = i === 0 ? 's' : i < 9 ? 'e' : 'm'
    if (i >= 9 && keep != null && i - 9 >= keep) cls = 'drop'
    const sp = h('span', { class: cls + (s[i] !== o[i] ? ' chg' : '') }, s[i])
    wrap.append(sp)
    if (i === 0 || i === 8) wrap.append(h('span', {}, ' '))
  }
  return wrap
}

export default function init(root) {
  const { controls, body } = frame(root, 'float32 bits and the rounding family')
  const head = h('div', { class: 'out hscroll' })
  const tbl = h('div', { class: 'table-wrap' })
  body.append(head, tbl, h('div', { class: 'legend' },
    h('span', {}, h('i', { style: { background: 'color-mix(in srgb, var(--c4) 30%, transparent)' } }), 'sign'),
    h('span', {}, h('i', { style: { background: 'color-mix(in srgb, var(--c6) 30%, transparent)' } }), 'exponent (8)'),
    h('span', {}, h('i', { style: { background: 'color-mix(in srgb, var(--c1) 22%, transparent)' } }), 'mantissa (23)'),
    h('span', {}, h('i', { style: { outline: '1.5px solid var(--c2)' } }), 'bit changed')))
  let x = 287.35193, keep = 7, nsd = 3, digits = 1
  const render = () => {
    const xf = Math.fround(x)
    head.replaceChildren(h('div', {}, 'value ', h('b', {}, xf.toPrecision(9)), '  =  ', bitsEl(xf)))
    const g = F.granularBitround(xf, nsd), d = F.digitround(xf, nsd)
    const rows = [
      ['BitShave', `zero the last ${23 - keep} mantissa bits`, F.shave(xf, keep), keep],
      ['BitSet', 'set them to one', F.setbits(xf, keep), keep],
      ['BitGroom', 'alternate shave (even i) / set (odd i)', F.bitgroom(xf, keep, 1), keep],
      ['BitRound', 'round-to-nearest-even at bit ' + keep, F.bitround(xf, keep), keep],
      ['Granular BitRound', `per-value bits for ${nsd} significant digits`, g.value, g.keep],
      ['DigitRound', `${nsd} digits, binary-exponent estimate, mid-interval`, d.value, d.keep],
      ['Quantize (numcodecs)', `absolute step 2^−${Math.ceil(Math.log2(10 ** digits))} ≤ 10^−${digits}`, F.quantizeDigits(xf, digits), null],
    ]
    tbl.replaceChildren(h('table', { class: 'small' },
      h('tr', {}, ['method', 'bits', 'value', 'abs error', 'rel error'].map((c) => h('th', {}, c))),
      rows.map(([m, rule, v, k]) => h('tr', {}, h('td', {}, m, h('div', { class: 'small muted', style: { maxWidth: '13rem' } }, rule)), h('td', {}, bitsEl(v, k, xf)),
        h('td', { class: 'mono' }, v.toPrecision(9)), h('td', { class: 'mono' }, fmt.num(Math.abs(v - xf), 2)),
        h('td', { class: 'mono' }, fmt.num(Math.abs(v - xf) / Math.abs(xf || 1), 2))))))
  }
  textInput(controls, { label: 'value', value: String(x), size: 12, oninput: (v) => { if (isFinite(+v) && v.trim() !== '') { x = +v; render() } } })
  slider(controls, { label: 'keepbits', min: 0, max: 23, value: keep, oninput: (v) => { keep = v; render() } })
  slider(controls, { label: 'significant digits', min: 1, max: 7, value: nsd, oninput: (v) => { nsd = v; render() } })
  slider(controls, { label: 'Quantize digits', min: 0, max: 6, value: digits, oninput: (v) => { digits = v; render() } })
  render()
}
