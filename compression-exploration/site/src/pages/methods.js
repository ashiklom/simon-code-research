import '../style.css'
import { h } from '../lib/ui.js'
import { loadJSON, nav } from '../lib/results.js'
import { sortableTable } from '../lib/table.js'

nav('Methods')

async function main() {
  const [impl, env] = await Promise.all([loadJSON('implementations'), loadJSON('env').catch(() => null)])
  const c = document.getElementById('content')
  c.append(
    h('h2', { id: 'measure' }, 'What is measured'),
    h('ul', {},
      h('li', {}, h('b', {}, 'Ratio'), ' = uncompressed bytes ÷ compressed bytes. Container overhead is excluded: each codec\'s raw output is measured (Blosc2 and GRIB2 include their own headers).'),
      h('li', {}, h('b', {}, 'Speed'), ' = MB of uncompressed data per second, single-threaded, each benchmark process pinned to its own core. Steps that take longer than 0.1 s are timed once (on 16–64 MB inputs that is most of them); faster steps are timed as the median of up to three runs after a warm-up run. For pipelines the lossy and lossless stage times are added.'),
      h('li', {}, h('b', {}, 'Error'), ' = max |decompressed − original| ÷ (max − min of the finite original values), plus RMSE and PSNR = 20·log₁₀(range / RMSE). Lossless pipelines are checked for bit-identical output; NaN positions must be preserved (a NaN turned into a number, or the reverse, disqualifies a result).'),
      h('li', {}, h('b', {}, 'Tolerances'), ' 10⁻², 10⁻³, 10⁻⁴, 10⁻⁵ of the data range. Error-bounded codecs (SZ3, ZFP accuracy mode, SPERR, LERC, EBCC, scale–offset) get the bound ε × range directly. For rounding rows the coarsest setting whose error meets each tolerance is found on a ≤2 M-value subsample, then measured on the full array. Codecs without a point-wise bound (JPEG family, TTHRESH, ZFP precision/rate, fpzip) are swept over a parameter grid.'),
      h('li', {}, h('b', {}, 'One implementation per algorithm'), ': where several libraries implement the same algorithm (DEFLATE in zlib, libdeflate, NCO and numcodecs; BitRound in numcodecs, netCDF-C and NCO …) only the one expected to be fastest is benchmarked, listed below with the alternatives it stands in for.'),
    ),
  )
  if (env) {
    c.append(h('h2', { id: 'env' }, 'Machine and versions'),
      h('p', {}, `CPU: ${env.cpu || 'unknown'} (${env.machine}), Python ${env.python}. ${env.timing}.`),
      env.timing_note ? h('p', { class: 'callout' }, env.timing_note) : '',
      h('details', {}, h('summary', {}, 'package versions'), h('pre', {}, JSON.stringify(env.packages, null, 1))))
  }
  c.append(h('h2', { id: 'impl' }, 'Implementations used'))
  sortableTable(c, [
    { key: 'stage', label: 'stage' },
    { key: 'algorithm', label: 'algorithm' },
    { key: 'key', label: 'key' },
    { key: 'implementation', label: 'implementation used' },
    { key: 'alternatives', label: 'other implementations (not benchmarked)' },
    { key: 'note', label: 'note' },
  ], impl.impl, { sort: 'stage', desc: false, scroll: false })
  c.append(h('h2', { id: 'frontends' }, 'Where these algorithms are available'))
  for (const [k, v] of Object.entries(impl.notes)) c.append(h('p', {}, h('b', {}, k === 'ncks' ? 'NCO (ncks)' : k === 'zarr' ? 'Zarr' : k), ': ', v))
  c.append(h('p', {}, 'NCO\'s BitGroom, Granular BitRound and DigitRound were checked against the implementations used here: on float32 test data with 2, 3 and 5 significant digits, ',
    h('code', {}, 'ncks --qnt_alg=…'), ' and the in-memory implementations give bit-identical arrays (tests/test_ncks_equivalence.py).'))
  c.append(h('h2', { id: 'not-tested' }, 'Not tested'))
  sortableTable(c, [
    { key: 'algorithm', label: 'algorithm' },
    { key: 'kind', label: 'what it is' },
    { key: 'reason', label: 'why not' },
  ], impl.not_tested, { sort: 'algorithm', desc: false, scroll: false })
  c.append(h('h2', { id: 'repro' }, 'Reproducing'),
    h('pre', {}, h('code', {}, 'cd compression-exploration\npixi install\npixi run cx simulate      # simulated datasets -> data/\npixi run cx download      # real-data subsets -> data/ (public buckets)\npixi run cx bench --workers 3\npixi run cx summarize     # results/*.csv and site/public/data/*.json\nmise run site')))
}

main().catch((e) => {
  document.getElementById('content').textContent = 'Failed to load: ' + e
  console.error(e)
})
