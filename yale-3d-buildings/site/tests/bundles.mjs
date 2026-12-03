// Static complexity metrics per framework page -> ../results/bundles.json
//  - JS/CSS the built page loads up front (entry + modulepreloads), raw and gzip
//  - adapter size: non-blank, non-comment lines of src/viewers/<page>.js
import { readFileSync, writeFileSync } from 'node:fs'
import { gzipSync } from 'node:zlib'
const site = new URL('../../_site/', import.meta.url)
const PK = { cesium: ['cesium'], deckgl: ['deck.gl', '@loaders.gl/3d-tiles', 'maplibre-gl'], maplibre: ['maplibre-gl', 'pmtiles'], three: ['three', '3d-tiles-renderer'], arcgis: ['@arcgis/core'], giro3d: ['@giro3d/giro3d', 'three', 'ol'] }
const ver = (p) => JSON.parse(readFileSync(new URL(`../node_modules/${p}/package.json`, import.meta.url))).version
const loc = (f) => readFileSync(new URL(`../src/${f}`, import.meta.url), 'utf8').split('\n').filter((l) => l.trim() && !l.trim().startsWith('//')).length
const out = {}
for (const pg of Object.keys(PK)) {
  const html = readFileSync(new URL(`${pg}.html`, site), 'utf8')
  const files = [...html.matchAll(/(?:src|href)="\.\/(assets\/[^"]+)"/g)].map((m) => m[1])
  let raw = 0, gz = 0
  for (const f of new Set(files)) { const b = readFileSync(new URL(f, site)); raw += b.length; gz += gzipSync(b, { level: 6 }).length }
  out[pg] = { upfront_files: new Set(files).size, upfront_bytes: raw, upfront_gzip_bytes: gz, adapter_loc: loc(`viewers/${pg}.js`), packages: Object.fromEntries(PK[pg].map((p) => [p, ver(p)])) }
}
out.shared = { app_loc: loc('shared/app.js'), geo_loc: loc('shared/geo.js'), threepick_loc: loc('shared/threepick.js'), maplibre_loc: loc('shared/maplibre.js') }
writeFileSync(new URL('../../results/bundles.json', import.meta.url), JSON.stringify(out, null, 1))
console.log(JSON.stringify(out, null, 1))
