import '../style.css'
import * as d3 from 'd3'
import { h, select } from '../lib/ui.js'
import { loadJSON, loadResults, meets, nav, f, FAMILIES, familyOf, pareto } from '../lib/results.js'
import { sortableTable, tip, esc, seqStep, seqStyle } from '../lib/table.js'

nav('Results')

const KIND_LABEL = { realistic: 'simulated, realistic', real: 'real data', worst: 'simulated worst cases', large: 'large real data (≥ 256 MB, reduced codec set)' }
const css = (v) => getComputedStyle(document.documentElement).getPropertyValue(v).trim()

async function main() {
  const [{ recs, tols }, dsl, M] = await Promise.all([loadResults(), loadJSON('datasets'), loadJSON('matrix')])
  const have = new Set(recs.map((r) => r.ds))
  const datasets = dsl.filter((d) => have.has(d.name))
  const colName = Object.fromEntries(M.cols.map((c) => [c.key, c.name]))
  const byDs = d3.group(recs, (r) => r.ds)

  document.getElementById('summary').append(h('p', { class: 'note' },
    `${recs.filter((r) => r.ratio != null).length.toLocaleString()} measurements on ${datasets.length} datasets. `,
    h('a', { href: 'datasets.html' }, 'Dataset descriptions'), ' · ', h('a', { href: 'matrix.html' }, 'Matrix view'), ' · ', h('a', { href: 'methods.html' }, 'Methods & implementations')))

  // ------------------------------------------------------------ lossless heatmap (default level)
  const defaults = {}
  for (const r of recs) if (r.kind === 'lossless' && r.ratio != null) (defaults[r.col] ??= new Set()).add(r.param)
  const lossless = recs.filter((r) => r.kind === 'lossless' && r.ratio != null && r.exact)
  // default level = the level recorded in lossless_default_level; approximate: the middle level of those measured
  const LEVEL = { deflate: '6', zstd: '3', brotli: '6', lzma: '6', pcodec: '8', lz4hc: '9', bzip2: '9' }
  const cols = M.cols.filter((c) => c.family !== 'native' && c.key !== 'none').map((c) => c.key)
  const hm = document.getElementById('hm-lossless')
  {
    const rowsByKind = d3.group(datasets, (d) => d.kind)
    const cell = (ds, c) => lossless.find((r) => r.ds === ds && r.col === c && (LEVEL[c] == null || r.param === LEVEL[c]))
    const table = h('table', { class: 'hm' })
    table.append(h('thead', {}, h('tr', {}, h('th', {}), cols.map((c) => h('th', {}, h('div', {}, colName[c] || c))))))
    const tb = h('tbody')
    for (const [kind, dss] of rowsByKind) {
      tb.append(h('tr', {}, h('th', { colspan: cols.length + 1, style: { textAlign: 'left', paddingTop: '.5rem', color: 'var(--muted)' } }, h('span', {}, KIND_LABEL[kind] || kind))))
      for (const d of dss) {
        const cells = cols.map((c) => cell(d.name, c))
        const best = Math.max(...cells.map((x) => x?.ratio ?? 0))
        tb.append(h('tr', {}, h('th', { title: d.title }, d.name), cells.map((x, i) => {
          if (!x) return h('td', {})
          const td = h('td', { class: x.ratio === best ? 'best' : '', style: seqStyle(seqStep(x.ratio, 1, 20)) }, f.ratio(x.ratio))
          td.addEventListener('mousemove', (ev) => tip(`<b>${esc(d.name)}</b> · ${esc(x.pipe)}<br>ratio <b>${f.ratio(x.ratio)}</b><br>compress <b>${f.speed(x.enc)}</b> MB/s · decompress <b>${f.speed(x.dec)}</b> MB/s`, ev))
          td.addEventListener('mouseleave', () => tip(null))
          return td
        })))
      }
    }
    table.append(tb)
    hm.append(table, h('p', { class: 'note' }, 'Colour: log scale from 1× (light) to ≥20× (dark).'))
  }

  // ------------------------------------------------------------ lossy heatmap by family
  let tol = tols[1]
  select(document.getElementById('tol-filter'), {
    label: 'tolerance', value: String(tol), options: tols.map((t) => [String(t), `max err ≤ ${t} × range`]), onchange: (v) => { tol = +v; lossyHm(); dsView() },
  })
  function lossyHm() {
    const box = document.getElementById('hm-lossy')
    box.innerHTML = ''
    const fams = [['lossless', 'best lossless'], ...FAMILIES.filter(([k]) => k !== 'novel' || recs.some((r) => r.kind === 'novel'))]
    const table = h('table', { class: 'hm' })
    table.append(h('thead', {}, h('tr', {}, h('th', {}), fams.map(([, n]) => h('th', {}, h('div', {}, n))))))
    const tb = h('tbody')
    for (const d of datasets) {
      const rs = (byDs.get(d.name) || []).filter((r) => r.ratio != null && !r.err && meets(r, tol))
      const best = {}
      for (const r of rs) {
        const fam = familyOf(r)
        if (!best[fam] || r.ratio > best[fam].ratio) best[fam] = r
      }
      const top = Math.max(...Object.values(best).map((r) => r.ratio))
      tb.append(h('tr', {}, h('th', { title: d.title }, d.name), fams.map(([k]) => {
        const x = best[k]
        if (!x) return h('td', {}, '')
        const td = h('td', { class: x.ratio === top ? 'best' : '', style: seqStyle(seqStep(x.ratio, 1, 200)) }, f.ratio(x.ratio))
        td.addEventListener('mousemove', (ev) => tip(`<b>${esc(d.name)}</b><br>${esc(x.pipe)}<br>ratio <b>${f.ratio(x.ratio)}</b> · max err/range <b>${f.err(x.rel)}</b><br>compress <b>${f.speed(x.enc)}</b> MB/s · decompress <b>${f.speed(x.dec)}</b> MB/s`, ev))
        td.addEventListener('mouseleave', () => tip(null))
        return td
      })))
    }
    table.append(tb)
    box.append(table, h('p', { class: 'note' }, 'Colour: log scale from 1× to ≥200×. Blank: the family cannot reach this tolerance on this dataset, or does not apply to its type.'))
  }
  lossyHm()

  // ------------------------------------------------------------ per-dataset view
  let ds = datasets.find((d) => d.name === 'real_era5_t2m_f32')?.name || datasets[0].name
  select(document.getElementById('ds-filter'), {
    label: 'dataset', value: ds, options: datasets.map((d) => [d.name, `${d.name} (${d.stats.dtype}, ${d.stats.shape.join('×')})`]), onchange: (v) => { ds = v; dsView() },
  })
  let speedKey = 'enc'
  select(document.getElementById('ds-filter'), {
    label: 'speed chart', value: 'enc', options: [['enc', 'compression speed'], ['dec', 'decompression speed']], onchange: (v) => { speedKey = v; dsView() },
  })

  function dsView() {
    const meta = datasets.find((d) => d.name === ds)
    document.getElementById('ds-desc').textContent = `${meta.title}. ${meta.description || ''}`
    const rs = (byDs.get(ds) || []).filter((r) => r.ratio != null && !r.err)
    charts(rs)
    const t = document.getElementById('table')
    t.innerHTML = ''
    const ok = rs.filter((r) => meets(r, tol))
    t.append(h('p', { class: 'note' }, `${ok.length} pipelines meet max err ≤ ${tol} × range on ${ds} (lossless ones included). Click a header to sort.`))
    sortableTable(t, [
      { key: 'pipe', label: 'pipeline' },
      { key: 'fam', label: 'family', value: (r) => (familyOf(r) === 'lossless' ? 'lossless' : FAMILIES.find((x) => x[0] === familyOf(r))[1]) },
      { key: 'ratio', label: 'ratio', num: true, fmt: f.ratio, bar: true, log: true },
      { key: 'enc', label: 'compress MB/s', num: true, fmt: f.speed },
      { key: 'dec', label: 'decompress MB/s', num: true, fmt: f.speed },
      { key: 'rel', label: 'max err / range', num: true, fmt: f.err },
      { key: 'psnr', label: 'PSNR dB', num: true, fmt: (x) => f.psnr(x) },
    ], ok, { sort: 'ratio' })
    const errs = (byDs.get(ds) || []).filter((r) => r.err)
    if (errs.length) {
      t.append(h('details', { class: 'note' }, h('summary', {}, `${errs.length} pipelines failed on this dataset`),
        h('ul', {}, errs.slice(0, 80).map((r) => h('li', {}, h('code', {}, r.pipe), ': ', r.err)))))
    }
  }

  // The charts are drawn at their container's width; redraw them (only them) when that width changes.
  let chartRecs = [], chartW = 0
  function charts(rs = chartRecs) {
    chartRecs = rs
    chartW = document.getElementById('rd').clientWidth
    rdChart(document.getElementById('rd'), rs)
    speedChart(document.getElementById('speed'), rs)
  }
  // An SVG that is W×H in user units and shrinks with its container if that gets narrower before a redraw.
  const chartSvg = (el, W, H) => d3.select(el).append('svg').attr('width', W).attr('height', H).attr('viewBox', `0 0 ${W} ${H}`)
    .style('max-width', '100%').style('height', 'auto')

  function rdChart(el, rs) {
    el.innerHTML = ''
    el.append(h('h4', {}, 'Compression ratio vs max error (best per family)'))
    const W = Math.min(640, el.clientWidth || 560), H = 360, m = { l: 52, r: 12, t: 8, b: 40 }
    const lossy = rs.filter((r) => r.rel > 0 && isFinite(r.rel) && !r.nanmis)
    const exact = rs.filter((r) => r.exact)
    const bestExact = exact.reduce((a, b) => (b.ratio > (a?.ratio ?? 0) ? b : a), null)
    const xs = lossy.map((r) => r.rel)
    const x = d3.scaleLog().domain([Math.max(1e-9, d3.min(xs) ?? 1e-6), Math.max(1, d3.max(xs) ?? 1)]).range([m.l, W - m.r]).clamp(true)
    const ys = [...lossy.map((r) => r.ratio), bestExact?.ratio ?? 1]
    const y = d3.scaleLog().domain([Math.min(1, d3.min(ys)), d3.max(ys) * 1.1]).range([H - m.b, m.t]).nice()
    const svg = chartSvg(el, W, H).attr('role', 'img').attr('aria-label', 'rate distortion chart')
    svg.append('g').attr('class', 'axis grid').attr('transform', `translate(0,${H - m.b})`).call(d3.axisBottom(x).ticks(6, '.0e').tickSize(-(H - m.t - m.b)))
    svg.append('g').attr('class', 'axis grid').attr('transform', `translate(${m.l},0)`).call(d3.axisLeft(y).ticks(6, '~g').tickSize(-(W - m.l - m.r)))
    svg.append('text').attr('x', (m.l + W - m.r) / 2).attr('y', H - 6).attr('text-anchor', 'middle').attr('font-size', 11).attr('fill', 'currentColor').text('max |error| / data range (log)')
    svg.append('text').attr('transform', `translate(12,${(H - m.b + m.t) / 2}) rotate(-90)`).attr('text-anchor', 'middle').attr('font-size', 11).text('compression ratio (log)')
    for (const t of tols) {
      svg.append('line').attr('x1', x(t)).attr('x2', x(t)).attr('y1', m.t).attr('y2', H - m.b).attr('stroke', css('--muted')).attr('stroke-dasharray', '2 3').attr('opacity', 0.6)
    }
    if (bestExact) {
      svg.append('line').attr('x1', m.l).attr('x2', W - m.r).attr('y1', y(bestExact.ratio)).attr('y2', y(bestExact.ratio)).attr('stroke', css('--fg')).attr('stroke-width', 1).attr('stroke-dasharray', '6 3')
      svg.append('text').attr('x', W - m.r - 4).attr('y', y(bestExact.ratio) - 4).attr('text-anchor', 'end').attr('font-size', 10).text(`best lossless: ${bestExact.pipe} ${f.ratio(bestExact.ratio)}×`)
    }
    const groups = d3.group(lossy, familyOf)
    const legend = h('div', { class: 'legend' })
    FAMILIES.forEach(([k, name], i) => {
      const pts = groups.get(k)
      if (!pts) return
      const color = css(`--s${i + 1}`)
      const g = svg.append('g')
      g.selectAll('circle').data(pts).join('circle').attr('cx', (d) => x(d.rel)).attr('cy', (d) => y(d.ratio)).attr('r', 2.5).attr('fill', color).attr('opacity', 0.25)
      const fr = pareto(pts.map((d) => ({ x: d.rel, y: d.ratio, d })))
      g.append('path').attr('d', d3.line().curve(d3.curveStepAfter).x((p) => x(p.x)).y((p) => y(p.y))(fr)).attr('fill', 'none').attr('stroke', color).attr('stroke-width', 2)
      g.selectAll('circle.f').data(fr).join('circle').attr('class', 'f').attr('cx', (p) => x(p.x)).attr('cy', (p) => y(p.y)).attr('r', 4).attr('fill', color).attr('stroke', css('--bg')).attr('stroke-width', 2)
        .on('mousemove', (ev, p) => tip(`<b>${esc(p.d.pipe)}</b><br>ratio <b>${f.ratio(p.d.ratio)}</b> · max err/range <b>${f.err(p.d.rel)}</b><br>PSNR ${f.psnr(p.d.psnr)} dB · compress ${f.speed(p.d.enc)} MB/s · decompress ${f.speed(p.d.dec)} MB/s`, ev))
        .on('mouseleave', () => tip(null))
      legend.append(h('span', {}, h('i', { style: { background: color } }), name))
    })
    el.append(legend, h('p', { class: 'note' }, 'Lines: Pareto frontier of each family (no pipeline in that family is both smaller and more accurate). Faint dots: every measured setting. Dashed verticals: the four tolerances.'))
  }

  function speedChart(el, rs) {
    el.innerHTML = ''
    const label = speedKey === 'enc' ? 'compression' : 'decompression'
    el.append(h('h4', {}, `Ratio vs ${label} speed at tolerance ${tol}`))
    const W = Math.min(640, el.clientWidth || 560), H = 360, m = { l: 52, r: 12, t: 8, b: 40 }
    const pts = rs.filter((r) => meets(r, tol) && r[speedKey] > 0)
    const lossless = pts.filter((r) => r.exact)
    const lossy = pts.filter((r) => !r.exact)
    const x = d3.scaleLog().domain(d3.extent(pts, (r) => r.ratio).map((v, i) => (i ? v * 1.15 : v / 1.15))).range([m.l, W - m.r]).nice()
    const y = d3.scaleLog().domain(d3.extent(pts, (r) => r[speedKey]).map((v, i) => (i ? v * 1.5 : v / 1.5))).range([H - m.b, m.t]).nice()
    const svg = chartSvg(el, W, H)
    svg.append('g').attr('class', 'axis grid').attr('transform', `translate(0,${H - m.b})`).call(d3.axisBottom(x).ticks(6, '~g').tickSize(-(H - m.t - m.b)))
    svg.append('g').attr('class', 'axis grid').attr('transform', `translate(${m.l},0)`).call(d3.axisLeft(y).ticks(6, '~g').tickSize(-(W - m.l - m.r)))
    svg.append('text').attr('x', (m.l + W - m.r) / 2).attr('y', H - 6).attr('text-anchor', 'middle').attr('font-size', 11).text('compression ratio (log)')
    svg.append('text').attr('transform', `translate(12,${(H - m.b + m.t) / 2}) rotate(-90)`).attr('text-anchor', 'middle').attr('font-size', 11).text(`${label} MB/s (log)`)
    const series = [[lossless, css('--s1'), 'lossless'], [lossy, css('--s2'), 'lossy, meets tolerance']]
    for (const [data, color] of series) {
      svg.append('g').selectAll('circle').data(data).join('circle').attr('cx', (d) => x(d.ratio)).attr('cy', (d) => y(d[speedKey])).attr('r', 4)
        .attr('fill', color).attr('opacity', 0.75).attr('stroke', css('--bg')).attr('stroke-width', 1)
        .on('mousemove', (ev, d) => tip(`<b>${esc(d.pipe)}</b><br>ratio <b>${f.ratio(d.ratio)}</b><br>compress <b>${f.speed(d.enc)}</b> MB/s · decompress <b>${f.speed(d.dec)}</b> MB/s<br>max err/range ${f.err(d.rel)}`, ev))
        .on('mouseleave', () => tip(null))
    }
    // label the speed–ratio Pareto front
    const front = pareto(pts.map((d) => ({ x: -d[speedKey], y: d.ratio, d }))).map((p) => p.d)
    svg.append('path').attr('d', d3.line().x((d) => x(d.ratio)).y((d) => y(d[speedKey]))(front.sort((a, b) => a.ratio - b.ratio))).attr('fill', 'none').attr('stroke', css('--muted')).attr('stroke-dasharray', '3 3')
    const lab = front.filter((_, i, a) => a.length <= 7 || i % Math.ceil(a.length / 7) === 0 || i === a.length - 1)
    svg.append('g').selectAll('text').data(lab).join('text').attr('x', (d) => x(d.ratio) + 6).attr('y', (d) => y(d[speedKey]) - 6).attr('font-size', 10).text((d) => d.pipe.length > 34 ? d.pipe.slice(0, 33) + '…' : d.pipe)
      // a label that would run past the right edge (narrow screens) goes to the left of its point instead
      .each(function (d) { if (x(d.ratio) + 6 + this.getComputedTextLength() > W) d3.select(this).attr('x', x(d.ratio) - 6).attr('text-anchor', 'end') })
    el.append(h('div', { class: 'legend' }, series.map(([, c, n]) => h('span', {}, h('i', { style: { background: c } }), n))),
      h('p', { class: 'note' }, 'Dashed: the speed–ratio Pareto front (labelled). Up and to the right is better.'))
  }

  dsView()
  // Mobile browsers fire resize when the address bar shows/hides; only a width change needs a redraw,
  // and redrawing the leaderboard would reset its sort order.
  new ResizeObserver(() => { if (document.getElementById('rd').clientWidth !== chartW) charts() }).observe(document.querySelector('.charts'))
}

main().catch((e) => {
  document.getElementById('summary').textContent = 'Failed to load results: ' + e
  console.error(e)
})
