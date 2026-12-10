// Entropy + Huffman tree builder from typed text.
import * as d3 from 'd3'
import { frame, textInput, stats, h, fmt } from '../lib/ui.js'
import { entropy } from '../lib/gen.js'

export function huffmanCodes(freq) {
  // freq: Map symbol -> count. Returns {codes: Map, tree}
  let nodes = [...freq].map(([s, c]) => ({ s, c }))
  if (nodes.length === 1) return { codes: new Map([[nodes[0].s, '0']]), tree: { c: nodes[0].c, children: [nodes[0]] } }
  let order = 0
  nodes.forEach((n) => (n.o = order++))
  while (nodes.length > 1) {
    nodes.sort((a, b) => a.c - b.c || a.o - b.o)
    const [a, b] = nodes.splice(0, 2)
    nodes.push({ c: a.c + b.c, children: [a, b], o: order++ })
  }
  const codes = new Map()
  const walk = (n, p) => {
    if (n.children) n.children.forEach((ch, i) => walk(ch, p + i))
    else codes.set(n.s, p || '0')
  }
  walk(nodes[0], '')
  return { codes, tree: nodes[0] }
}

const show = (s) => (s === ' ' ? '␣' : s === '\n' ? '⏎' : s)

export default function init(root) {
  const { controls, body } = frame(root, 'Entropy and Huffman coding of a string')
  const svgWrap = h('div', { style: { overflowX: 'auto' } })
  const table = h('div', { class: 'table-wrap' })
  const st = stats(body)
  const enc = h('div', { class: 'out mono small', style: { wordBreak: 'break-all', marginTop: '.5rem' } })
  body.append(svgWrap, table, enc)
  const render = (text) => {
    if (!text) text = 'a'
    const freq = new Map()
    for (const ch of text) freq.set(ch, (freq.get(ch) || 0) + 1)
    const { codes, tree } = huffmanCodes(freq)
    const n = text.length
    const H = entropy([...freq.values()])
    let huffBits = 0
    for (const [s, c] of freq) huffBits += c * codes.get(s).length
    st([
      ['symbols', n],
      ['distinct', freq.size],
      ['fixed-width code', `${Math.max(1, Math.ceil(Math.log2(freq.size)))} bits/sym`],
      ['Shannon entropy H', fmt.bits(H) + '/sym'],
      ['Huffman', fmt.bits(huffBits / n) + '/sym'],
      ['8-bit ASCII', `${8 * n} bits → Huffman ${huffBits} bits`],
    ])
    // tree
    const hier = d3.hierarchy(tree, (d) => d.children)
    const leaves = hier.leaves().length
    const W = Math.max(320, leaves * 34), Hh = (hier.height + 1) * 46
    d3.tree().size([W - 30, Hh - 40])(hier)
    const svg = d3.create('svg').attr('width', W).attr('height', Hh).attr('viewBox', `-15 -15 ${W} ${Hh}`)
    svg.append('g').selectAll('path').data(hier.links()).join('path')
      .attr('d', (l) => `M${l.source.x},${l.source.y}L${l.target.x},${l.target.y}`)
      .attr('stroke', 'var(--border)').attr('fill', 'none')
    svg.append('g').selectAll('text').data(hier.links()).join('text')
      .attr('x', (l) => l.source.x + 0.3 * (l.target.x - l.source.x) + (l.target.x < l.source.x ? -7 : 7))
      .attr('y', (l) => l.source.y + 0.3 * (l.target.y - l.source.y) + 3).attr('font-size', 10).attr('text-anchor', 'middle')
      .style('fill', 'var(--muted)').text((l) => (l.source.children.indexOf(l.target) === 0 ? '0' : '1'))
    const nodes = svg.append('g').selectAll('g').data(hier.descendants()).join('g').attr('transform', (d) => `translate(${d.x},${d.y})`)
    nodes.append('circle').attr('r', (d) => (d.children ? 9 : 12))
      .attr('fill', (d) => (d.children ? 'var(--panel)' : 'color-mix(in srgb, var(--c1) 25%, var(--bg))'))
      .attr('stroke', (d) => (d.children ? 'var(--border)' : 'var(--c1)'))
    nodes.append('text').attr('text-anchor', 'middle').attr('dy', 4).attr('font-size', (d) => (d.children ? 9 : 12))
      .text((d) => (d.children ? d.data.c : show(d.data.s)))
    nodes.filter((d) => !d.children).append('text').attr('text-anchor', 'middle').attr('dy', 25).attr('font-size', 9)
      .style('fill', 'var(--muted)').text((d) => d.data.c)
    svgWrap.replaceChildren(svg.node())
    // table
    const rows = [...freq].sort((a, b) => b[1] - a[1])
    table.replaceChildren(h('table', { class: 'small' },
      h('tr', {}, h('th', {}, 'symbol'), h('th', {}, 'count'), h('th', {}, 'p'), h('th', {}, '−log₂p (ideal bits)'), h('th', {}, 'Huffman code'), h('th', {}, 'bits')),
      rows.map(([s, c]) => h('tr', {}, h('td', { class: 'mono' }, show(s)), h('td', {}, c), h('td', {}, (c / n).toFixed(3)),
        h('td', {}, (-Math.log2(c / n)).toFixed(2)), h('td', { class: 'mono' }, codes.get(s)), h('td', {}, codes.get(s).length)))))
    const bitstr = [...text].slice(0, 60).map((c) => codes.get(c)).join(' ')
    enc.textContent = 'encoded: ' + bitstr + (text.length > 60 ? ' …' : '')
  }
  textInput(controls, { label: 'text', value: 'abracadabra, a bad banana', size: 36, oninput: render })
  render('abracadabra, a bad banana')
}
