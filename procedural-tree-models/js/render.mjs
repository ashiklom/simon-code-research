// Render composed trees to images. stdin: JSON lines { mesh, out, ...options }. Several pages run in parallel.
import { createServer } from 'node:http';
import { readFile, writeFile, mkdir } from 'node:fs/promises';
import { createRequire } from 'node:module';
import { dirname, resolve, extname } from 'node:path';
import { fileURLToPath } from 'node:url';
const { chromium } = createRequire(import.meta.url)('playwright');
const root = resolve(dirname(fileURLToPath(import.meta.url)), '..'), width = +(process.argv[2] ?? 512), pages = +(process.argv[3] ?? 3);
let txt = ''; for await (const c of process.stdin) txt += c;
const jobs = txt.trim().split('\n').filter(Boolean).map((l) => JSON.parse(l));
const allowed = new Set(jobs.map((j) => resolve(j.mesh)));
const mime = { '.html': 'text/html', '.js': 'text/javascript', '.webp': 'image/webp' };
const srv = createServer(async (q, r) => {
  const u = new URL(q.url, 'http://x'), f = u.pathname === '/mesh' ? u.searchParams.get('f') : resolve(root, '.' + u.pathname);
  try { if (u.pathname === '/mesh' ? !allowed.has(f) : !f.startsWith(root)) throw 0; const b = await readFile(f); r.writeHead(200, { 'content-type': mime[extname(f)] ?? 'application/octet-stream' }); r.end(b); } catch { r.writeHead(404); r.end(); }
}).listen(0, '127.0.0.1');
await new Promise((ok) => srv.once('listening', ok));
const br = await chromium.launch({ args: ['--use-gl=angle', '--use-angle=swiftshader', '--enable-unsafe-swiftshader', '--ignore-gpu-blocklist'] });
let bad = 0;
await Promise.all(Array.from({ length: Math.min(pages, jobs.length) }, async () => {
  const p = await br.newPage(); p.on('pageerror', (e) => console.error('page', e.message)); p.on('console', (m) => m.type() === 'error' && !/404/.test(m.text()) && console.error(m.text()));
  await p.goto(`http://127.0.0.1:${srv.address().port}/js/render.html?w=${width}`); await p.waitForFunction('window.ready');
  for (let j; (j = jobs.shift());) {
    try { const { mesh, out, ...o } = j; const { url } = await p.evaluate(([m, o]) => draw('/mesh?f=' + encodeURIComponent(m), o), [resolve(mesh), o]); await mkdir(dirname(out), { recursive: true }); await writeFile(out, Buffer.from(url.split(',')[1], 'base64')); }
    catch (e) { bad++; console.error(j.out, e.message); }
  }
}));
await br.close(); srv.close(); process.exit(bad ? 1 : 0);
