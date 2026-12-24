// Opens every page of the built (or dev) site and uses it: node tests/browser.mjs [base url] [page …]
// Fails on console errors, failed requests, or a control that does not do what it says.
import { createRequire } from 'node:module';
import { readFileSync } from 'node:fs';
import assert from 'node:assert/strict';
import validator from 'gltf-validator';
const { chromium } = createRequire(import.meta.url)('playwright');
const [base = 'http://localhost:5179', ...only] = process.argv.slice(2);
const browser = await chromium.launch({ args: ['--use-angle=swiftshader', '--enable-unsafe-swiftshader', '--ignore-gpu-blocklist'] });
const T = { timeout: 90000 }, n = (p, s) => p.locator(s).count();

/** Pixels of the 3D view, to tell whether a control changed the picture. */
const shot = async (p) => (await p.locator('.view canvas').first().screenshot({ timeout: 60000 })).toString('base64');
const differs = async (p, before, what) => { for (let i = 0; i < 20; i++) { if ((await shot(p)) !== before) return; await p.waitForTimeout(400); } assert.fail(`${what} did not change the picture`); };

const cesium = {
  async 'compare: seasons, materials, line-ups'(p) {
    const ready = () => p.waitForFunction(() => window.__ready?.() && !document.getElementById('status').textContent, null, T);
    await p.goto(`${base}/compare.html?shot#by=size&species=ACRU&tool=eztree`); await ready();
    let a = await shot(p); await p.getByRole('button', { name: 'Winter' }).click(); await differs(p, a, 'Winter'); assert.match(p.url(), /season=winter/);
    a = await shot(p); await p.getByRole('button', { name: 'Shared' }).click(); await p.waitForTimeout(500); await ready(); await differs(p, a, 'Shared materials'); assert.match(p.url(), /mat=shared/);
    await p.selectOption('#p-tool', 'treegen'); await p.waitForTimeout(500); await ready(); assert.match(p.url(), /tool=treegen/);
    await p.getByRole('button', { name: 'By variant' }).click(); await p.waitForTimeout(500); await ready(); assert.match(p.url(), /by=variant/);
    await p.locator('#next').click(); assert.match(await p.locator('#info').innerText(), /simulated tree/);
    a = await shot(p); await p.locator('#under').click(); await differs(p, a, 'From below');
    a = await shot(p); await p.locator('#c-dims').uncheck(); await p.waitForTimeout(500); await ready(); await differs(p, a, 'Dimensions');
  },
  async 'compare: clicking a tree, eight tools'(p) {
    await p.goto(`${base}/compare.html?shot#by=tool&species=QUPA&stage=juvenile`); await p.waitForFunction(() => window.__ready?.(), null, T);
    await p.locator('#next').click(); await p.waitForTimeout(2500); await p.evaluate(() => { document.getElementById('info').innerHTML = ''; });
    const b = await p.locator('.view canvas').first().boundingBox();
    for (const y of [0.5, 0.45]) { await p.mouse.click(b.x + b.width / 2, b.y + b.height * y); await p.waitForTimeout(700); if (await n(p, '#info table')) break; }
    assert.match(await p.locator('#info').innerText(), /ez-tree/);
  },
};
const pages = {
  async index(p) { await p.goto(`${base}/index.html`); await p.waitForSelector('#credits td', T); assert.equal(await n(p, '#specs tr'), 19); assert.match(await p.locator('#near').innerText(), /\d+ of 336/); assert(await p.locator('figure img').evaluate((i) => i.decode().then(() => i.naturalWidth > 0))); },
  async tools(p) {
    await p.goto(`${base}/tools.html`); await p.waitForSelector('#survey td', T); const all = await n(p, '#tools tr'); assert(all > 20);
    await p.selectOption('#f-built', 'yes'); assert.equal(await n(p, '#tools tr'), 9); await p.selectOption('#f-license', 'permissive'); assert.equal(await n(p, '#tools tr'), 4); assert.match(p.url(), /license=permissive/);
    await p.reload(); await p.waitForSelector('#survey td', T); assert.equal(await n(p, '#tools tr'), 4);
  },
  async results(p) { await p.goto(`${base}/results.html`); await p.waitForFunction(() => document.getElementById('val')?.textContent, null, T); assert.match(await p.locator('#val').innerText(), /with 0 errors/); assert.equal(await n(p, '#t-look tr'), 9); assert(await n(p, 'svg circle') > 100); },
  async catalog(p) {
    await p.goto(`${base}/catalog.html`); await p.waitForSelector('.cell', T); const c = await n(p, '.cell'); assert(c >= 8);
    await p.locator('.cell button').first().click(); await p.waitForFunction(() => document.getElementById('pp')?.textContent.length > 100, null, T); await p.locator('#x').click();
    for (const i of [0, 3]) await p.locator('.cell input').nth(i).check();
    await p.getByRole('link', { name: /compare/i }).last().click(); await p.waitForURL(/compare\.html#.*ids=/); await p.waitForFunction(() => window.__ready?.(), null, T);
  },
  ...cesium,
  ...Object.fromEntries(['eztree', 'seedthree', 'treejs'].map((tool) => [`play-${tool}`, async (p) => {
    const shown = async () => { await p.waitForFunction(() => window.__shown, null, T); return p.evaluate(() => window.__shown); };
    await p.goto(`${base}/play-${tool}.html`); await shown();
    await p.fill('#H', '12'); await p.locator('#H').press('Tab'); await p.waitForTimeout(300); let s = await shown(); assert(Math.abs(s.m.H - 12) < 0.05, `height ${s.m.H}`);
    await p.selectOption('#species', 'ACRU'); await p.waitForTimeout(300); s = await shown(); assert(Math.abs(s.m.dbh / (await p.inputValue('#dbh') / 100) - 1) < 0.08, `dbh ${s.m.dbh}`);
    let a = await shot(p); await p.locator('#dims').uncheck(); await differs(p, a, 'Dimensions');
    if (await n(p, '#winter')) { a = await shot(p); await p.locator('#winter').check(); await differs(p, a, 'No leaves'); await p.locator('#winter').uncheck(); }
    if (tool === 'treejs') { a = await shot(p); await p.locator('#live-season').fill('0.95'); await differs(p, a, 'Season'); await p.locator('#live-season').fill('0.35'); }
    const before = s.tris; await p.evaluate(() => { const d = [...document.querySelectorAll('#params details')].find((x) => /Leaves/.test(x.textContent.slice(0, 20))); d.open = true; const i = d.querySelector('input[type=range]'); i.value = +i.max / 2; i.dispatchEvent(new Event('input')); });
    await p.waitForFunction((t) => window.__shown?.tris !== t, before, T); assert.match(await p.locator('#edits').innerText(), /1 changed/);
    const tris = (await shown()).tris, link = p.url(); assert.match(link, /edits=/);
    const [d] = await Promise.all([p.waitForEvent('download', T), p.locator('#glb').click()]), glb = readFileSync(await d.path());
    const r = await validator.validateBytes(new Uint8Array(glb)); assert.equal(r.issues.numErrors, 0, JSON.stringify(r.issues.messages.slice(0, 3))); assert(r.info.totalTriangleCount === Math.round(tris), `${r.info.totalTriangleCount} vs ${tris}`);
    const q = await p.context().newPage(); await q.goto(link); await q.waitForFunction(() => window.__shown, null, T); const t2 = await q.evaluate(() => window.__shown.tris); await q.close(); assert.equal(t2, tris, 'a shared link rebuilds the same tree');
    return `GLB ${(glb.length / 1e6).toFixed(1)} MB; ${await p.locator('#scene canvas').getAttribute('data-engine') ?? ''}`;
  }])),
};

let failed = 0; const queue = Object.entries(pages).filter(([k]) => !only.length || only.some((o) => k.startsWith(o)));
await Promise.all([0, 1, 2].map(async () => {
  for (let job; (job = queue.shift());) {
    const [name, run] = job, ctx = await browser.newContext({ viewport: { width: 820, height: 480 }, acceptDownloads: true }), bad = [], t = Date.now(), p = await ctx.newPage();
    ctx.on('page', (q) => watch(q)); const watch = (q) => { q.on('pageerror', (e) => bad.push(e.message)); q.on('console', (m) => m.type() === 'error' && bad.push(m.text())); q.on('response', (r) => r.status() >= 400 && bad.push(`${r.status()} ${r.url()}`)); }; watch(p);
    let note = ''; try { note = (await run(p)) ?? ''; } catch (e) { bad.push(e.message.slice(0, 500)); }
    if (bad.length) failed++; console.log(`${bad.length ? 'FAIL' : 'ok  '} ${name} (${((Date.now() - t) / 1000).toFixed(0)} s) ${note}`); for (const b of new Set(bad)) console.log('     ' + b.slice(0, 400));
    await ctx.close();
  }
}));
await browser.close(); process.exit(failed ? 1 : 0);
