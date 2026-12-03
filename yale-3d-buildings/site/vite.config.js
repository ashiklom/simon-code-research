import { defineConfig } from 'vite'
import { viteStaticCopy } from 'vite-plugin-static-copy'
import { resolve } from 'node:path'

const pages = ['index', 'cesium', 'deckgl', 'maplibre', 'three', 'arcgis', 'giro3d', 'sources', 'frameworks', 'formats']

// Relative base so the site works under /simon-code-research/yale-3d-buildings/
export default defineConfig({
  base: './',
  define: { CESIUM_BASE_URL: JSON.stringify('./cesium/') },
  plugins: [
    viteStaticCopy({
      targets: ['Workers', 'ThirdParty', 'Assets', 'Widgets'].map((d) => ({
        src: `node_modules/cesium/Build/Cesium/${d}/**/*`,
        dest: `cesium/${d}`,
        rename: { stripBase: 5 },
      })),
    }),
  ],
  build: {
    outDir: '../_site',
    emptyOutDir: true,
    chunkSizeWarningLimit: 6000,
    rollupOptions: { input: Object.fromEntries(pages.map((p) => [p, resolve(__dirname, `${p}.html`)])) },
  },
})
