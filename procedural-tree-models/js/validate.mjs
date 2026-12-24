// Runs the Khronos glTF validator on every GLB and the 3D Tiles validator on every tileset; writes results/validation.json.
import { readFileSync, readdirSync, writeFileSync } from 'node:fs';
import { createRequire } from 'node:module';
import { Worker, isMainThread, parentPort, workerData } from 'node:worker_threads';
const root = new URL('..', import.meta.url).pathname, tiles = root + 'data/tiles/', req = createRequire(import.meta.url);
if (isMainThread) {
  const dirs = readdirSync(tiles).flatMap((d) => ['native', 'shared'].map((m) => `${d}/${m}`)), n = 4, total = { tilesets: 0, glbs: 0, errors: 0, codes: {}, failures: [] };
  await Promise.all(Array.from({ length: n }, (_, k) => new Promise((ok, no) => new Worker(new URL(import.meta.url), { workerData: dirs.filter((_, i) => i % n === k) }).on('error', no).on('message', (r) => {
    total.tilesets += r.tilesets; total.glbs += r.glbs; total.errors += r.errors; total.failures.push(...r.failures); for (const [c, v] of Object.entries(r.codes)) total.codes[c] = (total.codes[c] ?? 0) + v; }).on('exit', ok))));
  total.failures = total.failures.slice(0, 50); writeFileSync(root + 'results/validation.json', JSON.stringify(total, null, 1) + '\n'); console.log(JSON.stringify(total, null, 1)); process.exit(total.errors || total.tilesets !== dirs.length ? 1 : 0);
} else {
  const gltf = req('gltf-validator'), { Validators } = req('3d-tiles-validator'), out = { tilesets: 0, glbs: 0, errors: 0, codes: {}, failures: [] }, cache = new Map();
  const add = (sev, code, where) => { const k = `${['error', 'warning', 'info', 'hint'][sev]} ${code}`; out.codes[k] = (out.codes[k] ?? 0) + 1; if (sev === 0) { out.errors++; out.failures.push(`${where}: ${code}`); } };
  for (const d of workerData) {
    for (const i of [0, 1, 2]) {
      const r = await gltf.validateBytes(new Uint8Array(readFileSync(`${tiles}${d}/${i}.glb`)), { maxIssues: 0, externalResourceFunction: async (u) => { const p = `${tiles}${d}/${u}`, k = u; if (!cache.has(k)) cache.set(k, new Uint8Array(readFileSync(p))); return cache.get(k); } });
      out.glbs++; for (const m of r.issues.messages) add(m.severity, m.code, `${d}/${i}.glb`);
    }
    const r = await Validators.validateTilesetFile(`${tiles}${d}/tileset.json`); out.tilesets++;
    const walk = (x, top) => { for (const m of x) { if (m.severity === 'ERROR') add(0, m.type, `${d}/tileset.json ${m.message}`.slice(0, 300)); else if (top) add(m.severity === 'WARNING' ? 1 : 2, m.type, d); if (m.causes) walk(m.causes); } }; walk(r.issues, true);
  }
  parentPort.postMessage(out);
}
