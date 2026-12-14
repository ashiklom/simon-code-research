// Load and decode the benchmark results (site/public/data/*.json, written by `cx summarize`).

const cache = {}
export function loadJSON(name) {
  cache[name] ??= fetch(`./data/${name}.json`).then((r) => {
    if (!r.ok) throw new Error(`${name}.json: HTTP ${r.status}`)
    return r.json()
  })
  return cache[name]
}

export async function loadResults() {
  const raw = await loadJSON('results')
  const S = raw.strings
  const col = Object.fromEntries(raw.columns.map((c, i) => [c, i]))
  const str = (i) => (i < 0 ? null : S[i])
  const num = (x) => (x === 'inf' ? Infinity : x === '-inf' ? -Infinity : x)
  const recs = raw.rows.map((r) => markControl({
    ds: str(r[col.ds]),
    kind: str(r[col.kind]),
    row: str(r[col.row]),
    col: str(r[col.col]),
    pipe: str(r[col.pipe]),
    param: str(r[col.param]),
    ratio: r[col.ratio],
    enc: r[col.enc],
    dec: r[col.dec],
    rel: num(r[col.rel]),
    psnr: num(r[col.psnr]),
    exact: !!r[col.exact],
    nanmis: r[col.nanmis],
    tol: r[col.tol],
    na: str(r[col.na]),
    err: str(r[col.err]),
  }))
  return { recs, tols: raw.tols }
}

// A re-implemented predictor followed by the re-implemented SZ encoder (Huffman + zstd) is the integrated codec rebuilt,
// not a new combination: it is a control for the port. Mark it and say so in its label.
// (lossy stage | encoder) -> the integrated codec that the pair rebuilds
export const CONTROL_OF = {
  'sz3-pred|huffzstd': 'SZ3',
  'sz3-lorenzo|huffzstd': 'SZ2-style Lorenzo',
  'scaleoffset|huffzstd': 'SZ3 without prediction',
  'lerc-block|lerc0': 'LERC',
}
export function isControl(r) {
  return (r.kind === 'novel' || r.kind === 'chain') && `${r.row}|${r.col}` in CONTROL_OF
}
function markControl(r) {
  if (isControl(r)) {
    r.control = true
    r.pipe = `${r.pipe} [re-implementation of ${CONTROL_OF[`${r.row}|${r.col}`]}]`
  }
  return r
}

/** Does record r meet tolerance T (0 = lossless)? */
export function meets(r, T) {
  if (r.tol == null) return false
  if (T === 0) return r.tol === 0
  return r.tol === 0 || r.tol <= T
}

// Pipeline families for rate–distortion plots (fixed order = fixed colour slot).
export const FAMILIES = [
  ['rounding', 'bit rounding / truncation → lossless'],
  ['scaleoffset', 'scale–offset → lossless'],
  ['sz3', 'SZ3'],
  ['zfp', 'ZFP'],
  ['wavelet', 'SPERR, EBCC, TTHRESH'],
  ['lerc', 'LERC'],
  ['image', 'image codecs (JPEG family)'],
  ['novel', 'new combinations (this experiment)'],
]
const ROUNDING = new Set(['bitround', 'bitgroom', 'gbr', 'digitround', 'bitshave', 'xbitinfo', 'quantize', 'half'])
export function familyOf(r) {
  if (r.kind === 'lossless') return 'lossless'
  if (r.kind === 'novel') return 'novel'
  if (r.kind === 'chain') return ROUNDING.has(r.row) ? 'rounding' : r.row === 'scaleoffset' ? 'scaleoffset' : 'rounding'
  const n = r.pipe.split('(')[0]
  if (n.startsWith('sz3')) return 'sz3'
  if (n.startsWith('zfp')) return 'zfp'
  if (n === 'lerc') return 'lerc'
  if (n === 'fpzip-lossy') return 'rounding'
  if (r.kind === 'image') return 'image'
  return 'wavelet'
}

export const SERIES = ['--s1', '--s2', '--s3', '--s4', '--s5', '--s6', '--s7', '--s8']

export const f = {
  ratio: (x) => (x == null ? '–' : x >= 100 ? x.toFixed(0) : x >= 10 ? x.toFixed(1) : x.toFixed(2)),
  speed: (x) => (x == null ? '–' : x >= 100 ? x.toFixed(0) : x >= 10 ? x.toFixed(1) : x.toPrecision(2)),
  err: (x) => (x == null ? '–' : x === 0 ? '0' : x.toExponential(1)),
  psnr: (x) => (x == null ? '–' : x === Infinity ? '∞' : x.toFixed(1)),
}

export function datasetLabel(m) {
  return `${m.name} · ${m.stats.dtype} ${m.stats.shape.join('×')}`
}

/** Pareto frontier: maximize ratio, minimize err. Input points {x: err, y: ratio}. */
export function pareto(points) {
  const p = points.filter((d) => d.y != null && d.x != null && isFinite(d.x)).sort((a, b) => a.x - b.x || b.y - a.y)
  const out = []
  let best = -Infinity
  for (const d of p) if (d.y > best) { out.push(d); best = d.y }
  return out
}

export function nav(active) {
  const items = [['./', 'How they work'], ['matrix.html', 'Matrix'], ['results.html', 'Results'], ['novel.html', 'New combinations'], ['datasets.html', 'Datasets'], ['methods.html', 'Methods']]
  const bar = document.querySelector('.topbar')
  if (bar) {
    // Expose the topbar's real height (it wraps on narrow screens) for sticky elements below it.
    const setH = () => document.documentElement.style.setProperty('--topbar-h', bar.offsetHeight + 'px')
    new ResizeObserver(setH).observe(bar)
    setH()
  }
  const nav = document.querySelector('.topbar nav')
  if (!nav) return
  nav.innerHTML = ''
  for (const [href, t] of items) {
    const a = document.createElement('a')
    a.href = href
    a.textContent = t
    if (t === active) a.className = 'active'
    nav.append(a)
  }
  // On phones the nav is one horizontally scrolling row: bring the current page's link into view.
  const cur = nav.querySelector('a.active')
  if (cur && nav.scrollWidth > nav.clientWidth) {
    const n = nav.getBoundingClientRect(), c = cur.getBoundingClientRect()
    if (c.right > n.right - 8) nav.scrollLeft += c.right - n.right + 24
  }
}
