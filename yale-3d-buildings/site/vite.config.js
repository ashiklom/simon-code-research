import { defineConfig } from 'vite'
import { viteStaticCopy } from 'vite-plugin-static-copy'
import { resolve, join } from 'node:path'
import { existsSync, readFileSync, statSync } from 'node:fs'

// I3S resources are addressed without file extensions (.../SceneServer/layers/0). GitHub Pages
// answers such directory URLs with their index.html; make the dev and preview servers do the same.
function i3sIndex(rootDir) {
  const mw = (req, res, next) => {
    const path = decodeURIComponent((req.url || '').split('?')[0])
    const i = path.indexOf('/data/i3s/')
    if (i < 0) return next()
    const dir = join(rootDir, path.slice(i))
    if (existsSync(dir) && statSync(dir).isDirectory() && existsSync(join(dir, 'index.html'))) {
      res.setHeader('Content-Type', 'text/html')
      return res.end(readFileSync(join(dir, 'index.html')))
    }
    next()
  }
  return {
    name: 'i3s-index',
    configureServer: (s) => { s.middlewares.use(mw) },
    configurePreviewServer: (s) => { s.middlewares.use(mw) },
  }
}

const pages = ['index', 'cesium', 'deckgl', 'maplibre', 'three', 'arcgis', 'giro3d', 'sources', 'lidar', 'frameworks', 'formats']

// Relative base so the site works under /simon-code-research/yale-3d-buildings/
export default defineConfig({
  base: './',
  define: { CESIUM_BASE_URL: JSON.stringify('./cesium/') },
  plugins: [
    i3sIndex(process.env.Y3D_PREVIEW ? resolve(import.meta.dirname, '../_site') : resolve(import.meta.dirname, 'public')),
    viteStaticCopy({
      targets: [
        ...['Workers', 'ThirdParty', 'Assets', 'Widgets'].map((d) => ({
          src: `node_modules/cesium/Build/Cesium/${d}/**/*`,
          dest: `cesium/${d}`,
          rename: { stripBase: 5 },
        })),
        // committed analysis outputs, read by the written pages
        { src: '../results/*.json', dest: 'results', rename: { stripBase: 2 } },
        { src: '../figures/*.png', dest: 'figures', rename: { stripBase: 2 } },
      ],
    }),
  ],
  worker: { format: 'es' },
  build: {
    outDir: '../_site',
    emptyOutDir: true,
    chunkSizeWarningLimit: 6000,
    rollupOptions: { input: Object.fromEntries(pages.map((p) => [p, resolve(import.meta.dirname, `${p}.html`)])) },
  },
})
