import { defineConfig } from 'vite'

// Relative base so the site works under /simon-code-research/partial-chunk-reads/.
export default defineConfig({
  base: './',
  build: { outDir: '../_site', emptyOutDir: true },
})
