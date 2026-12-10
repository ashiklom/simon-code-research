// LZ77 sliding-window parser (greedy, like DEFLATE/zstd fast levels) with hover highlighting.
import { frame, textInput, slider, stats, h, select } from '../lib/ui.js'

export function lz77(s, window, minMatch = 3, maxMatch = 258) {
  const toks = []
  let i = 0
  while (i < s.length) {
    let best = 0, dist = 0
    for (let j = Math.max(0, i - window); j < i; j++) {
      let k = 0
      while (k < maxMatch && i + k < s.length && s[j + k] === s[i + k]) k++ // overlap allowed (j+k may pass i)
      if (k >= best) { best = k; dist = i - j } // prefer the nearest
    }
    if (best >= minMatch) { toks.push({ type: 'match', pos: i, len: best, dist }); i += best }
    else { toks.push({ type: 'lit', pos: i, ch: s[i] }); i++ }
  }
  return toks
}

const PRESETS = {
  text: 'to be or not to be, that is the question; to be or not to be',
  floats: '0.25,0.25,0.25,0.26,0.26,0.27,0.27,0.27,0.28,0.28',
  bytes: '3F 80 00 00 3F 80 00 01 3F 80 00 03 3F 80 00 02 3F 80 00 07',
  run: 'aaaaaaaaaaaaaaaaaaaaaaaaaaaaab',
}

export default function init(root) {
  const { controls, body } = frame(root, 'LZ77: replacing repeats with (distance, length) back-references')
  const strip = h('div', { class: 'strip' })
  const toks = h('div', { class: 'tokens' })
  const st = stats(body)
  body.append(strip, toks, h('p', { class: 'small muted' }, 'Hover a token to see where its bytes come from. Blue = literal, orange = copied from earlier.'))
  let text = PRESETS.text, win = 32
  const input = textInput(controls, { label: 'input', value: text, size: 44, oninput: (v) => { text = v.slice(0, 160); render() } })
  select(controls, {
    label: 'example', value: 'text',
    options: [['text', 'English'], ['floats', 'float text'], ['bytes', 'float32 bytes (hex)'], ['run', 'long run']],
    onchange: (v) => { text = PRESETS[v]; input.value = text; render() },
  })
  slider(controls, { label: 'window', min: 4, max: 160, value: win, oninput: (v) => { win = v; render() } })
  function render() {
    const t = lz77(text, win)
    const spans = [...text].map((c) => h('span', {}, c === ' ' ? '·' : c))
    t.forEach((tok) => {
      if (tok.type === 'lit') spans[tok.pos].className = 'lit'
      else for (let k = 0; k < tok.len; k++) spans[tok.pos + k].className = 'match'
    })
    strip.replaceChildren(...spans)
    const els = t.map((tok) => {
      const e = h('span', { class: tok.type }, tok.type === 'lit' ? `'${tok.ch === ' ' ? '·' : tok.ch}'` : `⟨d=${tok.dist}, len=${tok.len}⟩`)
      e.addEventListener('mouseenter', () => {
        e.classList.add('hl')
        if (tok.type === 'match') for (let k = 0; k < tok.len; k++) { spans[tok.pos - tok.dist + k]?.classList.add('src'); spans[tok.pos + k].classList.add('cur') }
        else spans[tok.pos].classList.add('cur')
      })
      e.addEventListener('mouseleave', () => { e.classList.remove('hl'); spans.forEach((s) => s.classList.remove('src', 'cur')) })
      return e
    })
    toks.replaceChildren(...els)
    const nl = t.filter((x) => x.type === 'lit').length, nm = t.length - nl
    // rough DEFLATE fixed-Huffman cost: literal 8-9 bits, match ~ 7-8 bit length code + 5 bit distance code + extra bits
    const est = nl * 8.5 + t.filter((x) => x.type === 'match').reduce((a, m) => a + 8 + 5 + Math.max(0, Math.floor(Math.log2(m.dist)) - 1) + Math.max(0, Math.floor(Math.log2(m.len)) - 2), 0)
    st([['input', `${text.length} bytes = ${8 * text.length} bits`], ['tokens', `${nl} literals + ${nm} matches`], ['≈ DEFLATE fixed-Huffman size', `${Math.round(est)} bits`]])
  }
  render()
}
