import { defineConfig } from 'vite'
import { resolve } from 'node:path'
import { readdirSync } from 'node:fs'

// Multi-page site; every top-level *.html is an entry. Relative base so the
// site works under /simon-code-research/sparse-vs-compression/.
const pages = Object.fromEntries(
  readdirSync(__dirname)
    .filter((f) => f.endsWith('.html'))
    .map((f) => [f.replace(/\.html$/, ''), resolve(__dirname, f)]),
)

export default defineConfig({
  base: './',
  build: { outDir: '../_site', emptyOutDir: true, target: 'es2022', rollupOptions: { input: pages } },
})
