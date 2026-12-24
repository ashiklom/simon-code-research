// Cesium static copy and page list adapted from yale-3d-buildings/site/vite.config.js
import { defineConfig } from 'vite';
import { viteStaticCopy } from 'vite-plugin-static-copy';
import { resolve } from 'node:path';
import { createRequire } from 'node:module';
import { createReadStream, existsSync, readdirSync, statSync } from 'node:fs';

const here = import.meta.dirname, root = resolve(here, '..');
const pages = ['index', 'tools', 'catalog', 'compare', 'results', 'play-eztree', 'play-seedthree', 'play-treejs'].filter((p) => existsSync(resolve(here, `${p}.html`)));

// The generated tiles, textures and thumbnails live in ../data and are published on S3. Locally they are served from disk.
const TYPES = { csv: 'text/csv', geojson: 'application/geo+json', json: 'application/json', webp: 'image/webp', glb: 'model/gltf-binary' };
function localData() {
  const mw = (req, res, next) => {
    const path = decodeURIComponent((req.url || '').split('?')[0]), i = Math.max(path.indexOf('/data/'), path.indexOf('/results/'));
    if (i < 0) return next();
    const f = resolve(root, '.' + path.slice(i));
    if (!/\/(data\/(tiles|tex|thumbs)|results)\//.test(f) || !f.startsWith(root) || !existsSync(f) || !statSync(f).isFile()) { res.statusCode = 404; return res.end(); }
    res.setHeader('Content-Type', TYPES[f.split('.').pop()] ?? 'application/octet-stream');
    createReadStream(f).pipe(res);
  };
  return { name: 'local-data', configureServer: (s) => { s.middlewares.use(mw); }, configurePreviewServer: (s) => { s.middlewares.use(mw); } };
}

// SeedThree needs three.js 0.184, installed inside vendor/seedthree; the other pages use the newer one in the root
const seedthree = resolve(root, 'vendor/seedthree') + '/', fromSeedthree = createRequire(seedthree + 'package.json');
const threeForSeedthree = {
  name: 'three-for-seedthree', enforce: 'pre',
  resolveId(id, importer) {
    if (!/^three($|\/)/.test(id) || !importer?.startsWith(seedthree)) return;
    const base = resolve(fromSeedthree.resolve('three'), '../..');
    return id === 'three' ? `${base}/build/three.module.js` : id === 'three/webgpu' ? `${base}/build/three.webgpu.js` : id === 'three/tsl' ? `${base}/build/three.tsl.js` : resolve(base, id.replace(/^three\/addons\//, 'three/examples/jsm/').slice(6));
  },
};

export default defineConfig({
  root: here,
  base: './',
  define: { CESIUM_BASE_URL: JSON.stringify('./cesium/') },
  plugins: [
    threeForSeedthree,
    localData(),
    viteStaticCopy({
      targets: [
        ...['Workers', 'ThirdParty', 'Assets', 'Widgets'].map((d) => ({ src: `../node_modules/cesium/Build/Cesium/${d}/**/*`, dest: `cesium/${d}`, rename: { stripBase: 5 } })),
        { src: '../node_modules/@casmo/tree.js/dist/textures/realistic/*', dest: 'treejs-textures/realistic', rename: { stripBase: 6 } },
        { src: '../results/*.{json,csv,geojson}', dest: 'results', rename: { stripBase: 1 } },
        { src: '../results/params/*.json', dest: 'results/params', rename: { stripBase: 2 } },
      ],
    }),
  ],
  optimizeDeps: { exclude: ['three', '@casmo/tree.js'] },
  build: { target: 'es2022', outDir: '../_site', emptyOutDir: true, chunkSizeWarningLimit: 6000, rollupOptions: { input: Object.fromEntries(pages.map((p) => [p, resolve(here, `${p}.html`)])) } },
});
