// Screenshot of the comparison page for the overview: node js/lineup.mjs <site url> <out.png>
import { createRequire } from 'node:module';
const { chromium } = createRequire(import.meta.url)('playwright');
const [base = 'http://localhost:5179', out = 'data/lineup.png'] = process.argv.slice(2);
const b = await chromium.launch(), p = await b.newPage({ viewport: { width: 1170, height: 270 }, deviceScaleFactor: 2 });
p.on('pageerror', (e) => console.log('error', e.message));
await p.addInitScript(() => document.addEventListener('DOMContentLoaded', () => { const s = document.createElement('style'); s.textContent = 'header.top,.side{display:none!important}.stage{display:block!important;height:100vh!important}.view{height:100vh!important}'; document.head.append(s); }));
await p.goto(`${base}/compare.html?shot#by=tool&species=ACRU`);
await p.waitForFunction(() => window.__ready?.(), null, { timeout: 150000 });
await p.evaluate(() => { document.getElementById('all').click(); }); // frame again at the wide size
await p.waitForTimeout(12000); await p.waitForFunction(() => window.__ready?.(), null, { timeout: 60000 });
await p.screenshot({ path: out, timeout: 120000 }); await b.close();
