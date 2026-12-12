// Methods page: real byte layouts of the five co-* formats and a side-by-side table.
import * as d3 from 'd3'
import { get, $, el, fmtBytes, fmtPct, fmtX, fmtMs, dsLabel, select, table, showTip, hideTip } from './lib.js'

const [MAPS, R] = await Promise.all(['bytemaps.json', 'results.json'].map(get))

// role of each section: the colours match the byte maps on the main page
const KINDS = [
  ['header', 'table of contents', 'var(--k-header)'],
  ['meta', 'summary (statistics, filters)', 'var(--k-meta)'],
  ['coarse', 'coarse version', 'var(--k-coarse)'],
  ['data', 'details for the full data', 'var(--k-data)'],
]
const kindColor = Object.fromEntries(KINDS.map(([k, , c]) => [k, c]))
const DESC = {
  header: 'table of contents: section names, offsets and lengths', plane0: 'most significant byte of every value', plane1: 'second byte', plane2: 'third byte', plane3: 'least significant byte',
  bins: 'bin table: exact lowest / highest value and count per bin', sums: 'sum and sum of squares per bin', idx: 'bin number of every value', off: 'position of every value inside its bin',
  mins: 'minimum of every 8 × 8 block', widths: 'bits per value in every block', means: 'mean of every block', body: 'packed differences, block after block',
  LL: 'averages at the coarsest scale (64×)',
}
const FORMATS = [
  { id: 'planes', codecs: ['co-planes'], kind: (n) => (n === 'header' ? 'header' : n === 'plane0' ? 'coarse' : 'data') },
  { id: 'hist', codecs: ['co-hist'], kind: (n) => (n === 'header' ? 'header' : n === 'bins' || n === 'sums' ? 'meta' : n === 'idx' ? 'coarse' : 'data') },
  { id: 'block', codecs: ['co-block'], kind: (n) => (n === 'header' ? 'header' : n === 'body' ? 'data' : 'meta') },
  { id: 'levels', codecs: ['co-levels', 'co-levels-eb'], kind: (n) => (n === 'header' ? 'header' : +n.slice(1) >= 4 ? 'coarse' : 'data') },
  { id: 'wavelet', codecs: ['co-wavelet-haar', 'co-wavelet-haar-eb'], kind: (n) => (n === 'header' ? 'header' : n === 'LL' || +n.slice(1) >= 4 ? 'coarse' : 'data') },
]
const desc = (n) => DESC[n] ?? (n[0] === 'L' ? `points added at interpolation level ${n.slice(1)} (spacing ${2 ** (+n.slice(1) - 1)})` : n[0] === 'D' ? `differences refining ${2 ** +n.slice(1)}× averages to ${2 ** (+n.slice(1) - 1) || 1}×`.replace('to 1×', 'to full resolution') : n)

document.querySelectorAll('.lg').forEach((d) => d.replaceChildren(...KINDS.map(([, l, c]) => el('span', {}, el('span', { class: 'sq', style: `background:${c}` }), l))))

const datasets = [...new Set(MAPS.filter((m) => m.mine).map((m) => m.dataset))]
const pick = el('div', { class: 'filters' })
$('#ds-pick').append(pick)
const sel = select(pick, 'Chunk', datasets.map((d) => [d, dsLabel(d)]), draw, datasets.includes('real_era5_t2m_f32') ? 'real_era5_t2m_f32' : datasets[0])

function bar(box, m, f) {
  const W = 960, H = 74, x = d3.scaleLinear([0, m.size], [0, W])
  const svg = d3.create('svg').attr('viewBox', `0 0 ${W} ${H}`).attr('width', '100%').attr('role', 'img').attr('aria-label', `Byte layout of ${m.label}`)
  svg.append('g').selectAll('rect').data(m.segments).join('rect')
    .attr('x', (s) => x(s[1])).attr('y', 22).attr('height', 26).attr('width', (s) => Math.max(1.5, x(s[1] + s[2]) - x(s[1]) - 1))
    .attr('fill', (s) => kindColor[f.kind(s[0])]).attr('rx', 2)
    .on('mousemove', (ev, s) => showTip(ev, [['bytes', fmtBytes(s[2])], ['of the file', fmtPct(s[2] / m.size)], ['starts at', fmtBytes(s[1])]], `${s[0]}: ${desc(s[0])}`)).on('mouseleave', hideTip)
  const r = Math.min(16384, m.size)
  svg.append('path').attr('d', `M${x(0)},16 v-6 H${x(r)} v6`).attr('fill', 'none').attr('stroke', 'var(--read)').attr('stroke-width', 2)
  svg.append('text').attr('x', x(r) + 6).attr('y', 14).text(r >= m.size ? 'first 16 KB read = whole file' : 'first 16 KB read')
  svg.append('text').attr('x', 0).attr('y', 66).text('0')
  svg.append('text').attr('x', W).attr('y', 66).attr('text-anchor', 'end').text(`${fmtBytes(m.size)} (raw ${fmtBytes(m.raw)})`)
  box.append(svg.node())
}

function draw() {
  const ds = sel.value
  for (const f of FORMATS) {
    const box = $('#m-' + f.id)
    box.replaceChildren()
    const m = MAPS.find((m) => m.dataset === ds && f.codecs.includes(m.codec))
    if (!m) { box.append(el('p', { class: 'note', text: 'No byte map for this chunk.' })); continue }
    box.append(el('p', { class: 'note', text: m.label + (m.codec.endsWith('-eb') ? ' (lossy, max error 10⁻³ × range)' : ' (lossless)') }))
    bar(box, m, f)
    let cum = 0
    const rows = m.segments.map((s) => { cum += s[2]; return { s, cum } })
    const t = el('div', { class: 'scroll' })
    table(t, [
      { label: 'Section', get: (r) => el('span', {}, el('span', { class: 'sq', style: `background:${kindColor[f.kind(r.s[0])]}` }), r.s[0]) },
      { label: 'Holds', get: (r) => desc(r.s[0]) },
      { label: 'Size', num: 1, get: (r) => fmtBytes(r.s[2]) },
      { label: 'Read up to here', num: 1, get: (r) => fmtPct(r.cum / m.size) },
    ], rows)
    box.append(t)
    if (m.uses?.length) {
      const u = el('div', { class: 'scroll' })
      table(u, [{ label: 'Partial read', get: (x) => x.label.replace(/^U\d /, '') }, { label: 'Bytes', num: 1, get: (x) => fmtBytes(x.bytes) }, { label: 'Share of file', num: 1, get: (x) => fmtPct(x.bytes / m.size) },
        { label: 'Requests', num: 1, get: (x) => x.requests }, { label: 'Modelled time, remote', num: 1, get: (x) => fmtMs(x.t_remote) }], m.uses)
      box.append(u)
    }
  }
}
draw()

// side by side: median over large chunks, size relative to the best stock codec of the same kind
const enc = R.encodings.filter((e) => e.size === 'large' && e.ok)
const best = d3.rollup(enc.filter((e) => !e.mine), (v) => ({ ll: d3.min(v.filter((e) => !e.lossy), (e) => e.bytes), ly: d3.min(v.filter((e) => e.lossy && e.codec === 'sz3'), (e) => e.bytes) }), (e) => e.dataset)
const ROWS = [
  ['co-planes', 'shuffle', 'reduced precision', 'top byte planes'],
  ['co-hist', 'pcodec binning', 'statistics, value filters', 'bin table (+ sums)'],
  ['co-block', 'LERC, GRIB2', '8× overview, find, windows', 'block minima, widths, means'],
  ['co-block-eb', 'LERC, GRIB2', 'as above, lossy', 'as above'],
  ['co-levels', 'SZ3', 'overviews (samples)', 'coarse interpolation levels'],
  ['co-levels-eb', 'SZ3', 'overviews (samples), lossy', 'as above'],
  ['co-wavelet-haar', 'JPEG 2000', 'overviews (averages), mean, variance', 'coarse averages + energies'],
  ['co-wavelet-haar-eb', 'JPEG 2000', 'as above, lossy', 'as above'],
  ['co-wavelet-53', 'JPEG 2000', 'overviews (smoothed samples)', 'coarse band'],
  ['co-wavelet-53-eb', 'JPEG 2000', 'as above, lossy', 'as above'],
]
table($('#m-compare'), [
  { label: 'Format', get: (r) => r[0] }, { label: 'Same idea as', get: (r) => r[1] }, { label: 'Partial reads it serves', get: (r) => r[2] }, { label: 'What comes first', get: (r) => r[3] },
  { label: 'Size vs best stock', num: 1, get: (r) => { const v = enc.filter((e) => e.codec === r[0]).map((e) => e.bytes / (e.lossy ? best.get(e.dataset)?.ly : best.get(e.dataset)?.ll)).filter(Number.isFinite); return v.length ? fmtX(d3.median(v)) : '–' } },
  { label: 'Full decode, CPU', num: 1, get: (r) => fmtMs(d3.median(enc.filter((e) => e.codec === r[0]), (e) => e.dec_s)) },
  { label: 'Chunks', num: 1, get: (r) => enc.filter((e) => e.codec === r[0]).length },
], ROWS)
