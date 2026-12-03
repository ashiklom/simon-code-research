// Usage: node tests/shot.mjs <page> [hash] [out.png] : load a viewer page, click the centre, screenshot.
import { createRequire } from 'node:module'
const { chromium } = createRequire(import.meta.url)('playwright') // pre-installed globally in the build session
const [page_, hash = '', out = `/tmp/shot-${page_}.png`] = process.argv.slice(2)
const base = process.env.BASE || 'http://localhost:5173'
const browser = await chromium.launch({ args: ['--use-gl=angle', '--use-angle=swiftshader', '--enable-unsafe-swiftshader', '--ignore-gpu-blocklist'] })
const page = await browser.newPage({ viewport: { width: 1400, height: 850 } })
const errors = []
page.on('console', (m) => { if (m.type() === 'error') errors.push(m.text().slice(0, 300)) })
page.on('pageerror', (e) => errors.push('PAGEERROR ' + String(e).slice(0, 400)))
page.on('requestfailed', (r) => errors.push('REQFAILED ' + r.url().slice(0, 120)))
await page.goto(`${base}/${page_}.html${hash ? '#' + hash : ''}`)
await page.waitForFunction(() => window.__y3d?.ready, null, { timeout: 120000 }).catch((e) => errors.push('not ready: ' + e.message))
await page.waitForTimeout(Number(process.env.WAIT || 6000))
const [cx, cy] = (process.env.CLICK || '840,485').split(',').map(Number)
await page.mouse.click(cx, cy)
await page.waitForTimeout(1500)
await page.screenshot({ path: out })
console.log(JSON.stringify({ hud: await page.locator('#hud').textContent(), info: (await page.locator('#infobody').textContent()).replace(/\s+/g, ' ').slice(0, 300), errors: [...new Set(errors)].slice(0, 12) }, null, 1))
await browser.close()
