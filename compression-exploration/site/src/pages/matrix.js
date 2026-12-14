import '../style.css'
import { h, select } from '../lib/ui.js'
import { loadJSON, loadResults, meets, nav, f } from '../lib/results.js'
import { sortableTable, tip, esc, seqStep, seqStyle } from '../lib/table.js'

nav('Matrix')

const COMPOSABLE_GROUPS = new Set(['none', 'rounding / casting (array → array, composable)'])
const COMPOSABLE_ROWS = new Set(['scaleoffset'])

async function main() {
  const [M, { recs, tols }, dsl] = await Promise.all([loadJSON('matrix'), loadResults(), loadJSON('datasets')])
  const L = new Set(M.cols.filter((c) => c.family !== 'native').map((c) => c.key))
  const chain = new Set(M.chain_cols)
  const nativeCells = new Map()
  for (const n of M.natives) {
    const k = n.row + '|' + n.col
    if (!nativeCells.has(k)) nativeCells.set(k, [])
    nativeCells.get(k).push(n)
  }
  const novelCells = new Map()
  for (const n of M.novel || []) {
    const k = n.row + '|' + n.col
    if (!novelCells.has(k)) novelCells.set(k, [])
    novelCells.get(k).push(n)
  }
  const rowInfo = Object.fromEntries(M.rows.map((r) => [r.key, r]))
  const colInfo = Object.fromEntries(M.cols.map((c) => [c.key, c]))
  const composable = (r) => r === 'none' || COMPOSABLE_GROUPS.has(rowInfo[r].group) || COMPOSABLE_ROWS.has(r)

  function status(r, c) {
    const k = r + '|' + c
    if (nativeCells.has(k)) return 'native'
    if (novelCells.has(k)) return 'novel'
    if (r === 'none') return L.has(c) ? 'existing' : 'gap'
    if (composable(r)) return L.has(c) ? (chain.has(c) ? 'existing' : 'skip') : 'gap'
    return 'gap'
  }
  const STATUS = {
    native: ['native', 'one library does both stages (SZ3, ZFP, SPERR, LERC, JPEG …)'],
    existing: ['composable today', 'lossy array → lossless codec, both from existing libraries (numcodecs, Zarr, NCO, ecCodes …)'],
    skip: ['composable, not benchmarked', 'possible with existing software; this lossless column runs only on the lossless-only row'],
    novel: ['new combination', 'implemented for this experiment (custom code)'],
    gap: ['no existing software', 'the lossy stage only exists inside an integrated codec'],
  }

  // index records by dataset and cell
  const byDs = new Map()
  for (const r of recs) {
    if (!byDs.has(r.ds)) byDs.set(r.ds, new Map())
    const m = byDs.get(r.ds)
    for (const c of r.col === '*' ? [...chain] : [r.col]) {
      const k = r.row + '|' + c
      if (!m.has(k)) m.set(k, [])
      m.get(k).push(r)
    }
  }
  const dsNames = dsl.map((d) => d.name).filter((n) => byDs.has(n))
  const state = { ds: '', tol: String(tols[1]), metric: 'ratio', sel: null }
  const fl = document.getElementById('filters')
  select(fl, {
    label: 'dataset', value: '', options: [['', 'status only (all datasets)'], ...dsl.filter((d) => byDs.has(d.name)).map((d) => [d.name, `${d.name} (${d.stats.dtype}, ${d.stats.shape.join('×')})`])],
    onchange: (v) => { state.ds = v; render() },
  })
  select(fl, {
    label: 'tolerance', value: state.tol, options: [['0', 'lossless (bit-exact)'], ...tols.map((t) => [String(t), `max err ≤ ${t} × range`])],
    onchange: (v) => { state.tol = v; render() },
  })
  select(fl, {
    label: 'show', value: 'ratio', options: [['ratio', 'compression ratio (best)'], ['enc', 'compression MB/s (fastest)'], ['dec', 'decompression MB/s (fastest)']],
    onchange: (v) => { state.metric = v; render() },
  })
  const counter = h('span', { class: 'note' })
  fl.append(counter)

  const cols = M.cols
  function cellRecs(r, c) {
    return byDs.get(state.ds)?.get(r + '|' + c) || []
  }

  function render() {
    const T = +state.tol
    const legend = document.getElementById('legend')
    legend.innerHTML = ''
    const box = document.getElementById('matrix')
    box.innerHTML = ''
    const values = new Map()
    if (state.ds) {
      for (const row of M.rows) for (const c of cols) {
        let rs = cellRecs(row.key, c.key).filter((x) => !x.na && !x.err && x.ratio != null && meets(x, T))
        // a cell that belongs to an integrated codec shows that codec, not this experiment's re-implementation of it
        if (nativeCells.has(row.key + '|' + c.key)) rs = rs.filter((x) => !x.control)
        if (!rs.length) continue
        const best = rs.reduce((a, b) => ((b[state.metric] ?? -1) > (a[state.metric] ?? -1) ? b : a))
        values.set(row.key + '|' + c.key, best)
      }
    }
    const vals = [...values.values()].map((v) => v[state.metric]).filter((v) => v > 0)
    const lo = Math.min(...vals), hi = Math.max(...vals)
    const bestOverall = vals.length ? Math.max(...vals) : null
    if (state.ds) {
      const unit = state.metric === 'ratio' ? '×' : ' MB/s'
      legend.append(h('span', {}, 'colour: ', ...[0, 2, 4, 6, 7].map((s) => h('span', {}, h('i', { style: { background: `var(--seq-${s})` } }))),
        ` log scale ${vals.length ? f.ratio(lo) + unit + ' → ' + f.ratio(hi) + unit : ''}`),
        h('span', {}, h('i', { style: { outline: '1px dashed var(--border)' } }), 'no pipeline meets the tolerance / not applicable'),
        h('span', {}, h('i', { class: 'hatch', style: { background: 'repeating-linear-gradient(45deg, var(--panel), var(--panel) 3px, transparent 3px, transparent 6px)' } }), 'not applicable to this dtype/shape'),
        h('span', {}, 'outlined: best in table'))
    } else {
      for (const [k, [name, desc]] of Object.entries(STATUS)) {
        if (k === 'novel' && !novelCells.size) continue
        legend.append(h('span', { title: desc }, h('i', { class: `swatch st-${k}`, style: k === 'gap' || k === 'skip' ? { outline: '1px dashed var(--border)', background: k === 'skip' ? 'var(--panel)' : 'none' } : { background: `var(--st-${k})` } }), name))
      }
    }
    const table = h('table', { class: 'mx' })
    const thead = h('thead', {}, h('tr', {}, h('th', {}), cols.map((c) => h('th', { class: chain.has(c.key) ? 'chain' : '', title: `${c.name}${c.impl ? ' — ' + c.impl : ''}` }, h('div', {}, c.name)))))
    const tbody = h('tbody')
    let group = null
    let nCells = { existing: 0, native: 0, novel: 0, measured: 0 }
    for (const row of M.rows) {
      if (row.group !== group) {
        group = row.group
        if (group !== 'none') tbody.append(h('tr', {}, h('th', { class: 'group', colspan: cols.length + 1 }, h('span', {}, group))))
      }
      const tr = h('tr', {}, h('th', { title: row.desc || '' }, row.name))
      for (const c of cols) {
        const st = status(row.key, c.key)
        const k = row.key + '|' + c.key
        const td = h('td')
        if (!state.ds) {
          td.className = `st-${st}`
          if (st === 'gap' || st === 'skip') td.classList.add('none')
          if (st in nCells) nCells[st]++
        } else {
          const v = values.get(k)
          const rs = cellRecs(row.key, c.key)
          if (v) {
            nCells.measured++
            const s = seqStep(v[state.metric], lo, hi)
            Object.assign(td.style, seqStyle(s))
            td.textContent = state.metric === 'ratio' ? f.ratio(v.ratio) : f.speed(v[state.metric])
            if (v[state.metric] === bestOverall) td.classList.add('best')
            if (v[state.metric] === bestOverall) td.style.boxShadow = 'inset 0 0 0 2px var(--fg)'
          } else if (rs.length && rs.every((x) => x.na)) {
            td.className = 'st-na'
          } else {
            td.className = rs.length ? 'st-gap' : 'st-gap none'
            if (rs.length) td.textContent = rs.some((x) => x.err) && rs.every((x) => x.err || x.na) ? '!' : '·'
          }
        }
        if (state.sel === k) td.classList.add('sel')
        td.addEventListener('mousemove', (ev) => tip(cellTip(row, c, st, values.get(k), cellRecs(row.key, c.key)), ev))
        td.addEventListener('mouseleave', () => tip(null))
        td.addEventListener('click', () => { state.sel = k; render(); detail(row, c, st) })
        tr.append(td)
      }
      tbody.append(tr)
    }
    table.append(thead, tbody)
    box.append(table)
    counter.textContent = state.ds
      ? `${nCells.measured} cells reach this tolerance`
      : `${nCells.native} native cells · ${nCells.existing} composable cells benchmarked${novelCells.size ? ` · ${nCells.novel} new` : ''}`
  }

  function cellTip(row, c, st, v, rs) {
    let s = `<b>${esc(row.name)}</b> → <b>${esc(c.name)}</b><br><span class="muted">${esc(STATUS[st][0])}</span>`
    const nat = nativeCells.get(row.key + '|' + c.key)
    if (nat) s += `<br>${nat.map((n) => esc(n.name) + ' <span class="muted">(' + esc(n.impl) + ')</span>').join('<br>')}`
    if (state.ds) {
      if (v) s += `<br>best: <b>${esc(v.pipe)}</b><br>ratio <b>${f.ratio(v.ratio)}</b> · enc <b>${f.speed(v.enc)}</b> MB/s · dec <b>${f.speed(v.dec)}</b> MB/s<br>max err/range <b>${f.err(v.rel)}</b> · PSNR <b>${f.psnr(v.psnr)}</b> dB`
      else if (rs.length && rs.every((x) => x.na)) s += `<br>n/a: ${esc(rs[0].na)}`
      else if (rs.length) {
        const e = rs.find((x) => x.err)
        s += `<br>${rs.filter((x) => x.ratio != null).length} settings measured; none meets this tolerance` + (e ? `<br>error: ${esc(e.err.slice(0, 160))}` : '')
      }
    }
    return s + '<br><span class="muted">click for all settings</span>'
  }

  function detail(row, c, st) {
    const d = document.getElementById('detail')
    d.innerHTML = ''
    d.append(h('h3', {}, `${row.name} → ${c.name}`))
    d.append(h('p', { class: 'note' }, `${STATUS[st][0]}: ${STATUS[st][1]}. `,
      row.impl ? `Lossy stage: ${row.impl}. ` : '', c.impl ? `Lossless stage: ${c.impl}. ` : '', row.alternatives ? `Other implementations of the lossy stage: ${row.alternatives}.` : ''))
    const nat = nativeCells.get(row.key + '|' + c.key)
    if (nat) d.append(h('ul', { class: 'note' }, nat.map((n) => h('li', {}, h('b', {}, n.name), ` — ${n.impl}; parameter: ${n.param}${n.note ? '; ' + n.note : ''}`))))
    if (!state.ds) {
      d.append(h('p', { class: 'note' }, 'Pick a dataset above to see every measured setting of this cell.'))
      return
    }
    const rs = cellRecs(row.key, c.key)
    if (!rs.length) { d.append(h('p', { class: 'note' }, 'Nothing measured in this cell for this dataset.')); return }
    const T = +state.tol
    sortableTable(d, [
      { key: 'pipe', label: 'pipeline' },
      { key: 'ratio', label: 'ratio', num: true, fmt: f.ratio, bar: true, log: true },
      { key: 'enc', label: 'enc MB/s', num: true, fmt: f.speed },
      { key: 'dec', label: 'dec MB/s', num: true, fmt: f.speed },
      { key: 'rel', label: 'max err / range', num: true, fmt: f.err },
      { key: 'psnr', label: 'PSNR dB', num: true, fmt: f.psnr },
      { key: 'ok', label: `meets ${T || 'lossless'}`, value: (r) => (meets(r, T) ? 'yes' : r.na ? 'n/a' : r.err ? 'error' : 'no') },
      { key: 'note', label: 'note', value: (r) => r.na || r.err || (r.nanmis ? `${r.nanmis} NaN mismatches` : '') },
    ], rs, { sort: 'ratio', rowClass: (r) => (meets(r, T) ? '' : 'bad') })
  }

  render()
  // notes
  const notes = document.getElementById('notes')
  notes.append(h('h2', {}, 'Reading the matrix'),
    h('ul', {},
      h('li', {}, h('b', {}, 'Composable rows'), ' (rounding, casting, scale–offset) output an ordinary array, so any lossless codec can follow them. NCO, netCDF-C, numcodecs/Zarr and HDF5 filter pipelines chain them this way today. ',
        `The lossy rows are benchmarked against a representative set of ${M.chain_cols.length} lossless columns; the remaining columns run only on the lossless (top) row.`),
      h('li', {}, h('b', {}, 'Integrated rows'), ' (SZ3 prediction, LERC, ZFP, wavelets, DCT, Tucker) exist only inside one codec, which pairs them with its own encoder. The other cells in those rows are combinations that no existing software offers', novelCells.size ? '; this experiment fills them with its own re-implementations of the lossy stages. A re-implemented stage followed by its own codec\'s encoder only rebuilds that codec; such controls are not shown in the integrated codec\'s cell (see ' : '; filling them is the next step of this experiment.', novelCells.size ? h('a', { href: 'novel.html' }, 'New combinations') : '', novelCells.size ? ').' : ''),
      h('li', {}, h('b', {}, 'Image codecs'), ' need integers of ≤16 bits. Integer data is fed directly (after an offset to unsigned); float data is first quantized to a 16-bit grid (8/12-bit for JPEG), which limits how small the error can get.'),
      h('li', {}, h('b', {}, 'Speeds'), ' are single-threaded MB/s of uncompressed data for the whole pipeline (lossy + lossless stage). Codecs available only as WebAssembly (SPERR, TTHRESH, EBCC) or pure Python (ALP) are slower than their native builds. Cells re-run after the integer and NaN fixes were timed on a CPU about 1.5× faster than the rest; see ', h('a', { href: 'methods.html' }, 'Methods'), '.'),
    ))
}

main().catch((e) => {
  document.getElementById('matrix').textContent = 'Failed to load results: ' + e
  console.error(e)
})
