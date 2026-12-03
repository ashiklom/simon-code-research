// Load-and-interact benchmark for every framework page -> ../results/bench.json
// Usage: [PICK_ONLY=1] node tests/bench.mjs [page | page:format:model ...]   (BASE=http://localhost:4173 by default: `vite preview` of the built site)
// Headless Chromium here renders with SwiftShader (software GL), so frame times are only
// comparable with each other, not with a real GPU. One fresh browser per run.
import { createRequire } from 'node:module'
import { gzipSync } from 'node:zlib'
import { readFileSync, writeFileSync, existsSync } from 'node:fs'
const { chromium } = createRequire(import.meta.url)('playwright')
const base = process.env.BASE || 'http://localhost:4173'
const OUT = new URL('../../results/bench.json', import.meta.url)
const RUNS = [
  ['cesium', 'tiles3d', 'ct-lod1'], ['cesium', 'tiles3d', 'ct-lod22'], ['cesium', 'tiles3d', 'ct-dsm'],
  ['cesium', 'b3dm', 'ct-lod22'], ['cesium', 'i3s', 'ct-lod22'],
  ['deckgl', 'tiles3d', 'ct-lod1'], ['deckgl', 'tiles3d', 'ct-lod22'], ['deckgl', 'tiles3d', 'ct-dsm'],
  ['deckgl', 'i3s', 'ct-lod22'], ['deckgl', 'geojson', 'ct-lod1'],
  ['maplibre', 'geojson', 'ct-lod1'], ['maplibre', 'pmtiles', 'ct-lod1'],
  ['three', 'tiles3d', 'ct-lod1'], ['three', 'tiles3d', 'ct-lod22'], ['three', 'tiles3d', 'ct-dsm'],
  ['arcgis', 'i3s', 'ct-lod1'], ['arcgis', 'i3s', 'ct-lod22'], ['arcgis', 'geojson', 'ct-lod1'],
  ['giro3d', 'tiles3d', 'ct-lod1'], ['giro3d', 'tiles3d', 'ct-lod22'], ['giro3d', 'tiles3d', 'ct-dsm'],
]
const only = process.argv.slice(2)
const results = existsSync(OUT) ? JSON.parse(readFileSync(OUT)) : []

async function run(pg, format, model) {
  const browser = await chromium.launch({ args: ['--use-gl=angle', '--use-angle=swiftshader', '--enable-unsafe-swiftshader', '--ignore-gpu-blocklist', '--enable-precise-memory-info'] })
  const page = await browser.newPage({ viewport: { width: 1400, height: 850 } })
  const cdp = await page.context().newCDPSession(page)
  await cdp.send('Performance.enable')
  const net = { code: { n: 0, bytes: 0, gzip: 0 }, data: { n: 0, bytes: 0, gzip: 0 }, external: { n: 0, bytes: 0 } }
  const errors = []
  let lastNet = Date.now()
  const pending = []
  page.on('pageerror', (e) => errors.push(String(e).slice(0, 200)))
  page.on('request', () => { lastNet = Date.now() })
  page.on('response', (r) => {
    lastNet = Date.now()
    pending.push((async () => {
      if (/^(blob|data):/.test(r.url())) return // in-memory objects, not downloads
      const u = new URL(r.url())
      const body = await Promise.race([r.body().catch(() => null), new Promise((res) => setTimeout(() => res(null), 20000))])
      if (!body) return
      const k = u.origin !== new URL(base).origin ? 'external' : u.pathname.includes('/data/') ? 'data' : 'code'
      net[k].n++
      net[k].bytes += body.length
      if (k !== 'external') net[k].gzip += gzipSync(body, { level: 6 }).length
    })())
  })
  const t0 = Date.now()
  await page.goto(`${base}/${pg}.html#m=${model}&f=${format}`)
  const log = (s) => process.env.DEBUG && console.error(pg, s, Date.now() - t0)
  let ready = null
  try { await page.waitForFunction(() => window.__y3d?.ready, null, { timeout: 180000 }); ready = Date.now() - t0 } catch (e) { errors.push('not ready') }
  // settled: no network activity for 2.5 s (all tiles for the start view are in)
  while (Date.now() - lastNet < 2500 && Date.now() - t0 < 240000) await page.waitForTimeout(250)
  const settled = Date.now() - t0 - 2500
  log('settled')
  await page.waitForTimeout(1500)
  await Promise.race([Promise.all(pending), new Promise((r) => setTimeout(r, 15000))])
  const netLoad = JSON.parse(JSON.stringify(net)) // before the click, which fetches the attribute tables
  // click the middle of the view: does a building come back?
  // (cameras differ slightly between frameworks, so try a few points until one hits a building)
  for (const [x, y] of [[840, 485], [700, 420], [760, 560], [600, 500], [900, 600]]) {
    await page.mouse.click(x, y)
    if (await page.locator('#infobody h3').waitFor({ state: 'visible', timeout: 8000 }).then(() => true, () => false)) break
  }
  const picked = (await page.locator('#infobody h3').textContent().catch(() => '')) || ''
  const clip = { x: 420, y: 150, width: 520, height: 420 }
  const shotA = process.env.PICK_ONLY && await page.screenshot({ clip })
  if (process.env.PICK_ONLY) {
    await page.mouse.move(700, 450); await page.mouse.down()
    for (let i = 0; i < 6; i++) { await page.mouse.move(700 + 40 * i, 450 + 15 * i); await page.waitForTimeout(100) }
    await page.mouse.up(); await page.waitForTimeout(2500)
    const moved = !shotA.equals(await page.screenshot({ clip }))
    await browser.close()
    return { picked: picked.trim(), drag_moves_view: moved, errors: [...new Set(errors)].slice(0, 5) }
  }
  // interaction: drag across the view for up to 8 s and record rAF frame intervals
  await page.evaluate(() => { window.__ft = []; let p = performance.now(); const f = (t) => { window.__ft.push(t - p); p = t; window.__raf = requestAnimationFrame(f) }; window.__raf = requestAnimationFrame(f) })
  await page.mouse.move(700, 450)
  await page.mouse.down()
  const td = Date.now()
  for (let i = 0; i < 100 && Date.now() - td < 8000; i++) { await page.mouse.move(700 + 200 * Math.sin(i / 16), 450 + 80 * Math.sin(i / 9)); await page.waitForTimeout(50) }
  await page.mouse.up()
  log('dragged')
  const ft = (await page.evaluate(() => { cancelAnimationFrame(window.__raf); return window.__ft })).slice(2).sort((a, b) => a - b)
  const q = (p) => Math.round(ft[Math.min(ft.length - 1, Math.floor(p * ft.length))] * 10) / 10
  const m = Object.fromEntries((await cdp.send('Performance.getMetrics')).metrics.map((x) => [x.name, x.value]))
  const hud = await page.locator('#hud').textContent()
  log('picked')
  await Promise.race([Promise.all(pending), new Promise((r) => setTimeout(r, 15000))])
  await browser.close()
  return {
    page: pg, format, model, ready_ms: ready, settled_ms: settled,
    hud_init_ms: Number(/viewer init: (\d+)/.exec(hud)?.[1] ?? NaN), hud_load_ms: Number(/load [\w-]+: (\d+)/.exec(hud)?.[1] ?? NaN),
    frame_ms_median: q(0.5), frame_ms_p95: q(0.95), frames: ft.length,
    heap_mb: Math.round(m.JSHeapUsedSize / 1e5) / 10, net: netLoad, picked: picked.trim(), errors: [...new Set(errors)].slice(0, 5),
  }
}

for (const [pg, format, model] of RUNS) {
  if (only.length && !only.includes(pg) && !only.includes(`${pg}:${format}:${model}`)) continue
  let r
  try { r = await run(pg, format, model) } catch (e) { r = { page: pg, format, model, errors: [String(e).slice(0, 300)] } }
  const i = results.findIndex((x) => x.page === pg && x.format === format && x.model === model)
  if (process.env.PICK_ONLY && i >= 0) r = { ...results[i], ...r } // refresh only the click check
  if (i >= 0) results[i] = r; else results.push(r)
  writeFileSync(OUT, JSON.stringify(results, null, 1))
  console.log(JSON.stringify(r))
}
