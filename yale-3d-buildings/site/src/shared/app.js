// Shared UI for every framework page: model toggles, attribute panel, HUD.
// Each page supplies an adapter: { name, formats: [...], init(ctx), setModel(id, on, format), highlight?(model, fid) }
import './style.css'

export { DATA, I3S }
export { PAGES } from './pages.js'
import { PAGES, BASEMAPS, basemapId, DATA, I3S } from './pages.js'
// Same starting view everywhere: Cross Campus, looking north
export const START = { lon: -72.9285, lat: 41.3105, range: 1100, heading: 0, pitch: -38 }
export const FORMAT_LABELS = {
  tiles3d: '3D Tiles 1.1 (GLB + metadata)', b3dm: '3D Tiles 1.0 (b3dm)', i3s: 'I3S scene layer',
  glb: 'Single glTF (GLB)', geojson: 'GeoJSON footprints, extruded', pmtiles: 'PMTiles vector tiles, extruded',
}

const cache = new Map()
export function getJSON(url) {
  if (!cache.has(url)) cache.set(url, fetch(url).then((r) => { if (!r.ok) throw new Error(`${r.status} ${url}`); return r.json() }))
  return cache.get(url)
}
export const hexToRgb = (h) => [1, 3, 5].map((i) => parseInt(h.slice(i, i + 2), 16))
export const keyStore = {
  get: (k) => localStorage.getItem(`y3d-key-${k}`) || '',
  set: (k, v) => (v ? localStorage.setItem(`y3d-key-${k}`, v) : localStorage.removeItem(`y3d-key-${k}`)),
}

const esc = (s) => String(s).replace(/[&<>"]/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]))
const fmt = (v) => (typeof v === 'number' ? (Number.isInteger(v) ? String(v) : v.toFixed(2)) : typeof v === 'object' ? JSON.stringify(v) : String(v))
function table(obj) {
  const rows = Object.entries(obj || {}).filter(([, v]) => v !== null && v !== undefined && v !== '' && typeof v !== 'object')
  if (!rows.length) return '<div class="empty">none</div>'
  return `<table>${rows.map(([k, v]) => `<tr><td>${esc(k)}</td><td>${esc(fmt(v))}</td></tr>`).join('')}</table>`
}

export async function startApp(adapter) {
  document.body.classList.add('viewer-page')
  const page = location.pathname.split('/').pop().replace('.html', '') || 'index'
  document.body.insertAdjacentHTML('afterbegin', `
    <div id="side">
      <button class="side-close" type="button" title="close" aria-label="close panel">×</button>
      <h1>Yale 3D buildings</h1>
      <div class="sub">${esc(adapter.name)} · <a href="./index.html">overview</a></div>
      <div class="nav">${PAGES.map(([p, t]) => `<a href="./${p}.html" class="${p === page ? 'on' : ''}">${t}</a>`).join('')}</div>
      <h2>Building model</h2>
      <label class="row"><input type="checkbox" id="multi"> compare (show several at once)</label>
      <div id="models"></div>
      <h2>Storage format</h2>
      <select id="format"></select>
      <div class="note" id="formatnote"></div>
      <h2>Basemap</h2>
      <select id="basemap">${Object.entries(BASEMAPS).map(([k, b]) => `<option value="${k}" ${k === basemapId() ? 'selected' : ''}>${b.label}</option>`).join('')}</select>
      <div id="extra"></div>
      <h2>About this page</h2>
      <div class="note">${adapter.about || ''}</div>
      <div class="note" style="margin-top:8px">Click a building for its name and attributes. More:
        <a href="./sources.html">sources</a> · <a href="./frameworks.html">frameworks</a> · <a href="./formats.html">formats</a></div>
    </div>
    <div id="sideback"></div>
    <button id="sidebtn" type="button" aria-controls="side" aria-expanded="false">☰ Models</button>
    <div id="view"></div>
    <div id="hud">loading…</div>
    <div id="info"><button class="close" title="close">×</button><div id="infobody"></div></div>`)
  const $ = (id) => document.getElementById(id)
  const manifest = await getJSON(`${DATA}/manifest.json`)
  const models = Object.fromEntries(manifest.models.map((m) => [m.id, m]))
  const params = new URLSearchParams(location.hash.slice(1))
  const state = {
    on: new Set((params.get('m') || 'ct-lod1').split(',').filter((m) => models[m])),
    format: adapter.formats.includes(params.get('f')) ? params.get('f') : adapter.formats[0],
    multi: false,
  }
  if (!state.on.size) state.on.add('ct-lod1')
  state.multi = state.on.size > 1
  $('multi').checked = state.multi
  $('format').innerHTML = adapter.formats.map((f) => `<option value="${f}">${FORMAT_LABELS[f] || f}</option>`).join('')
  $('format').value = state.format

  const hud = { fps: 0, lines: {} }
  let frames = 0, last = performance.now()
  const t0 = performance.now()
  function tick() {
    frames++
    const now = performance.now()
    if (now - last >= 1000) { hud.fps = Math.round((frames * 1000) / (now - last)); frames = 0; last = now; drawHud() }
    requestAnimationFrame(tick)
  }
  function drawHud() {
    const extra = Object.entries(hud.lines).map(([k, v]) => `${k}: ${v}`).join('\n')
    $('hud').textContent = `${hud.fps} fps (page rAF)\n${extra}`
  }
  const supported = (m) => adapter.supports ? adapter.supports(models[m], state.format) : true

  function drawModels() {
    $('models').innerHTML = manifest.models.map((m) => {
      const ok = supported(m.id)
      return `<label class="model ${ok ? '' : 'off'}" title="${ok ? '' : 'not available in this format/framework'}">
        <input type="${state.multi ? 'checkbox' : 'radio'}" name="model" value="${m.id}" ${state.on.has(m.id) && ok ? 'checked' : ''} ${ok ? '' : 'disabled'}>
        <span class="chip" style="background:${m.color}"></span>
        <span>${esc(m.title)}<small>${m.features.toLocaleString()} features · ${m.triangles.toLocaleString()} triangles</small></span></label>`
    }).join('')
  }
  const shown = new Map() // model -> format currently displayed
  async function apply() {
    const want = new Set([...state.on].filter(supported))
    for (const [m, f] of [...shown]) {
      if (!want.has(m) || f !== state.format) { await adapter.setModel(models[m], false, f); shown.delete(m) }
    }
    for (const m of want) {
      if (!shown.has(m)) {
        const t = performance.now()
        shown.set(m, state.format)
        try {
          await adapter.setModel(models[m], true, state.format)
          hud.lines[`load ${m}`] = `${Math.round(performance.now() - t)} ms`
        } catch (e) { console.error(e); hud.lines[`load ${m}`] = `error: ${e.message}` }
        drawHud()
      }
    }
    const tris = [...want].reduce((s, m) => s + models[m].triangles, 0)
    hud.lines.triangles = tris.toLocaleString()
    drawHud()
    history.replaceState(null, '', `#m=${[...state.on].join(',')}&f=${state.format}`)
  }
  $('models').addEventListener('change', (e) => {
    const id = e.target.value
    if (state.multi) { e.target.checked ? state.on.add(id) : state.on.delete(id) } else { state.on.clear(); state.on.add(id) }
    apply()
  })
  $('multi').addEventListener('change', (e) => {
    state.multi = e.target.checked
    if (!state.multi && state.on.size > 1) { const f = [...state.on][0]; state.on.clear(); state.on.add(f) }
    drawModels(); apply()
  })
  $('format').addEventListener('change', (e) => { state.format = e.target.value; drawModels(); apply() })
  $('info').querySelector('.close').addEventListener('click', () => { $('info').style.display = 'none'; adapter.highlight?.(null) })
  // Phones: #side is a drawer (CSS), opened by #sidebtn and closed by its × button, the backdrop or Esc
  const setSide = (open) => {
    document.body.classList.toggle('side-open', open)
    $('sidebtn').setAttribute('aria-expanded', String(open))
  }
  $('sidebtn').addEventListener('click', () => setSide(true))
  $('sideback').addEventListener('click', () => setSide(false))
  $('side').querySelector('.side-close').addEventListener('click', () => setSide(false))
  document.addEventListener('keydown', (e) => { if (e.key === 'Escape') setSide(false) })

  async function pick(modelId, fid) {
    if (modelId == null || fid == null || fid < 0) { $('info').style.display = 'none'; adapter.highlight?.(null); return }
    const [feat, attrs] = await Promise.all([getJSON(`${DATA}/features/${modelId}.json`), getJSON(`${DATA}/attributes.json`)])
    const row = feat.rows[fid]
    if (!row) return
    const f = Object.fromEntries(feat.columns.map((c, i) => [c, row[i]]))
    const a = attrs[f.bldg_id] || null
    const name = f.name || a?.name || a?.address || 'Unnamed building'
    const src = Object.fromEntries(Object.entries(f).filter(([k]) => k.startsWith('src_')).map(([k, v]) => [k.slice(4), v]))
    const model = Object.fromEntries(Object.entries(f).filter(([k]) => !k.startsWith('src_') && !['name', 'cx', 'cy'].includes(k)))
    const fac = a?.yale?.facilities || []
    $('infobody').innerHTML = `
      <h3>${esc(name)}</h3>
      <div>${a?.is_yale ? '<span class="tag yale">Yale</span>' : ''}<span class="tag" style="background:${models[modelId].color}33">${esc(models[modelId].title)}</span>
        ${f.height_missing ? '<span class="tag">no height in source</span>' : ''}</div>
      <h4>This model's feature</h4>${table(model)}
      <h4>Attributes from this source</h4>${table(src)}
      ${a ? `<h4>Yale (campus data)</h4>${table({ ...a.yale, facilities: undefined })}
        ${fac.length > 1 ? `<div class="note">This state footprint covers ${fac.length} Yale facilities: ${fac.map((x) => esc(x.name)).join('; ')}</div>` : ''}
        ${a.yale_extra ? `<h4>Yale (added attributes)</h4>${table(a.yale_extra)}` : ''}
        <h4>CT 2023 footprint (canonical building)</h4>${table({ bldg_id: f.bldg_id, address: a.address, footprint_area_m2: a.footprint_area_m2, ...a.ct })}
        <h4>2023 lidar</h4>${table(a.lidar)}
        <h4>OpenStreetMap</h4>${table(a.osm)}
        <h4>USA Structures</h4>${table(a.usa_structures)}`
      : '<h4>Canonical building</h4><div class="empty">No CT 2023 footprint overlaps this feature.</div>'}`
    $('info').style.display = 'block'
    $('info').scrollTop = 0
    adapter.highlight?.(modelId, fid)
  }

  $('basemap').addEventListener('change', (e) => {
    localStorage.setItem('y3d-basemap', e.target.value)
    const p = new URLSearchParams(location.hash.slice(1))
    p.set('b', e.target.value)
    location.hash = p.toString()
    location.reload()
  })
  const ctx = { container: $('view'), extra: $('extra'), manifest, models, state, pick, hud, drawHud, START, t0, basemap: BASEMAPS[basemapId()], aerial: basemapId() === 'aerial' }
  await adapter.init(ctx)
  hud.lines['viewer init'] = `${Math.round(performance.now() - t0)} ms`
  drawModels()
  await apply()
  requestAnimationFrame(tick)
  window.__y3d = { ctx, adapter, apply, state, shown, ready: true }
  return ctx
}

// Bring-your-own-key field (stored only in this browser's localStorage)
export function keyField(ctx, id, label, onChange) {
  ctx.extra.insertAdjacentHTML('beforeend', `<h2>${label}</h2><input type="password" id="key-${id}" placeholder="paste key (kept in this browser only)" autocomplete="off"><div class="note" id="keynote-${id}"></div>`)
  const el = document.getElementById(`key-${id}`)
  el.value = keyStore.get(id)
  const note = (t, err) => { const n = document.getElementById(`keynote-${id}`); n.textContent = t; n.className = err ? 'err' : 'note' }
  const fire = () => { keyStore.set(id, el.value.trim()); Promise.resolve(onChange(el.value.trim(), note)).catch((e) => note(e.message, true)) }
  el.addEventListener('change', fire)
  if (el.value) fire()
}
