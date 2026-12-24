// JSON-lines worker for the three JavaScript generators. One request per stdin line, one reply per stdout line.
import { createInterface } from 'node:readline';
import { readFileSync } from 'node:fs';
import { writeTmsh } from './tmsh.mjs';
import * as GEN from './generators.mjs';

globalThis.document = { createElementNS: () => ({ addEventListener() {}, removeEventListener() {}, set src(v) {} }) };
globalThis.self = globalThis;
const habits = JSON.parse(readFileSync(new URL('../src/ptm/habits.json', import.meta.url)));
const libs = {
  eztree: () => import('@dgreenheck/ez-tree'),
  async seedthree() {
    const { SPECIES, placeholderAssets } = await import('../vendor/seedthree/src/api/seedthree.js'), { buildTree } = await import('../vendor/seedthree/src/core/tree.js'), made = {};
    return { SPECIES, buildTree, assets: (k) => (made[k] ??= placeholderAssets(k)) };
  },
  treejs: async () => ({ createPlant: (await import('@casmo/tree.js')).createPlant, species: await import('@casmo/tree.js/species'), style: (await import('@casmo/tree.js/styles/realistic')).default }),
}, lib = {};
console.warn = console.info = () => {};
for await (const line of createInterface({ input: process.stdin })) {
  if (!line.trim()) continue;
  try {
    const q = JSON.parse(line); q.habit = habits[q.species];
    const l = (lib[q.tool] ??= await libs[q.tool]()), g = GEN[q.tool];
    const { arrays, object, objectScale, ...meta } = g.build(g.params(q, l), q, l);
    writeTmsh(q.out, arrays, { tool: q.tool, ...meta });
    process.stdout.write(JSON.stringify({ ok: true, ms: meta.ms }) + '\n');
  } catch (e) { process.stdout.write(JSON.stringify({ ok: false, error: String(e.stack ?? e) }) + '\n'); }
}
