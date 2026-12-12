// Appendix pages: shared style, plus the DCT demo on the DCT page.
import * as d3 from 'd3'
import { get, $, el, fmtPct, select, legend, showTip, hideTip, SERIES } from './lib.js'

// orthonormal DCT-II and its inverse (N = 240: direct O(N^2) is fine)
function dct(x) {
  const N = x.length, out = new Float64Array(N)
  for (let k = 0; k < N; k++) { let s = 0; for (let n = 0; n < N; n++) s += x[n] * Math.cos((Math.PI * k * (n + 0.5)) / N); out[k] = s * Math.sqrt((k ? 2 : 1) / N) }
  return out
}
function idct(c, keep) {
  const N = c.length, out = new Float64Array(N)
  for (const k of keep) { const w = c[k] * Math.sqrt((k ? 2 : 1) / N); for (let n = 0; n < N; n++) out[n] += w * Math.cos((Math.PI * k * (n + 0.5)) / N) }
  return out
}

function chart(box, xs, series, { yLabel, height = 300, xTicks }) {
  const W = 960, H = height, m = { l: 56, r: 24, t: 10, b: 34 }
  const x = d3.scaleLinear(d3.extent(xs), [m.l, W - m.r])
  const y = d3.scaleLinear(d3.extent(series.flatMap((s) => s.values)), [H - m.b - 6, m.t]).nice()
  const svg = d3.create('svg').attr('viewBox', `0 0 ${W} ${H}`).attr('width', '100%').attr('role', 'img').attr('aria-label', yLabel)
  svg.append('g').attr('transform', `translate(0,${H - m.b})`).call(xTicks(d3.axisBottom(x)).tickSize(-(H - m.b - m.t))).call((g) => g.select('.domain').remove())
  svg.append('g').attr('transform', `translate(${m.l},0)`).call(d3.axisLeft(y).ticks(5).tickSize(-(W - m.l - m.r))).call((g) => g.select('.domain').remove())
  svg.append('text').attr('x', -(H - m.b + m.t) / 2).attr('y', 14).attr('transform', 'rotate(-90)').attr('text-anchor', 'middle').text(yLabel)
  for (const s of series) svg.append('path').attr('d', d3.line((v, i) => x(xs[i]), (v) => y(v))(s.values)).attr('fill', 'none').attr('stroke', s.color).attr('stroke-width', s.width ?? 2)
  const hover = svg.append('line').attr('y1', m.t).attr('y2', H - m.b).attr('stroke', 'var(--axis)').style('display', 'none')
  svg.append('rect').attr('x', m.l).attr('y', m.t).attr('width', W - m.l - m.r).attr('height', H - m.b - m.t).attr('fill', 'transparent')
    .on('mousemove', (ev) => {
      const [px] = d3.pointer(ev), i = Math.max(0, Math.min(xs.length - 1, Math.round(x.invert(px) - xs[0])))
      hover.style('display', null).attr('x1', x(xs[i])).attr('x2', x(xs[i]))
      showTip(ev, series.map((s) => [s.label, s.values[i].toFixed(2)]), s0label(i))
    }).on('mouseleave', () => { hover.style('display', 'none'); hideTip() })
  let s0label = (i) => `step ${i}`
  box.replaceChildren(svg.node())
  return { setLabel: (f) => { s0label = f } }
}

if ($('#basis')) {
  const N = 240, xs = d3.range(N), ks = [1, 2, 3]
  const series = ks.map((k, i) => ({ label: `wave ${k}`, color: SERIES[i], values: xs.map((n) => Math.cos((Math.PI * k * (n + 0.5)) / N)) }))
  legend($('#basis-legend'), series.map((s) => ({ label: s.label + ` (${s.label.slice(5) / 2} cycle${s.label.slice(5) == 2 ? '' : 's'})`, color: s.color })))
  chart($('#basis'), xs, series, { yLabel: 'value', height: 200, xTicks: (a) => a.ticks(6) })
}

if ($('#dct-demo')) {
  const S = await get('eof_series.json')
  $('#dct-where').textContent = `${S.lat.toFixed(2)}° N, ${S.lon.toFixed(2)}° E, from ${S.start.slice(0, 10)}`
  const v = S.values, mean = d3.mean(v), a = v.map((x) => x - mean), c = dct(a), e = Array.from(c, (x) => x * x), tot = d3.sum(e)
  const byEnergy = d3.range(c.length).sort((i, j) => e[j] - e[i]), byFreq = d3.range(1, c.length)
  const root = $('#dct-demo'), f = el('div', { class: 'filters' }), tiles = el('div', { class: 'tiles' }), lg = el('div', { class: 'legend' }), box = el('div')
  root.append(f, el('div', { class: 'card' }, tiles, lg, box))
  const order = select(f, 'Keep waves', [['energy', 'largest first'], ['freq', 'slowest first']], draw)
  const lab = el('label', {}, 'Number of waves: ', el('b', { text: '1' })), rng = el('input', { type: 'range', min: 1, max: 60, value: 1 })
  lab.append(rng); f.append(lab); rng.addEventListener('input', draw)
  const span = select(f, 'Show', [['40', 'first 10 days'], ['240', 'all 60 days']], draw)
  const t0 = new Date(S.start + 'Z').getTime(), dt = S.step_hours * 3600e3
  function draw() {
    const k = +rng.value; lab.querySelector('b').textContent = k
    const keep = (order.value === 'energy' ? byEnergy : byFreq).slice(0, k), r = idct(c, keep)
    const share = d3.sum(keep, (i) => e[i]) / tot, rmse = Math.sqrt(d3.mean(a, (x, i) => (x - r[i]) ** 2))
    tiles.replaceChildren(
      el('div', { class: 'tile' }, el('div', { class: 'v', text: fmtPct(share) }), el('div', { class: 'l', text: 'of the variance' })),
      el('div', { class: 'tile' }, el('div', { class: 'v', text: rmse.toFixed(2) + ' K' }), el('div', { class: 'l', text: `RMS error (SD of series ${d3.deviation(a).toFixed(1)} K)` })),
      el('div', { class: 'tile' }, el('div', { class: 'v', text: keep.slice(0, 6).join(', ') + (k > 6 ? ', …' : '') }), el('div', { class: 'l', text: 'wave numbers kept' })))
    const n = +span.value
    const series = [{ label: 'temperature − mean (K)', color: 'var(--sA)', width: 1.25, values: a.slice(0, n) }, { label: `from ${k} wave${k > 1 ? 's' : ''}`, color: 'var(--c1)', values: Array.from(r).slice(0, n) }]
    legend(lg, series.map((s) => ({ label: s.label, color: s.color })))
    const ch = chart(box, d3.range(n), series, { yLabel: 'K, mean removed', xTicks: (ax) => ax.tickValues(d3.range(0, n, n > 40 ? 40 : 8)).tickFormat((i) => new Date(t0 + i * dt).toISOString().slice(5, 10)) })
    ch.setLabel((i) => new Date(t0 + i * dt).toISOString().slice(0, 16).replace('T', ' ') + ' UTC')
  }
  draw()
}
