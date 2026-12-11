// Static pipeline diagrams: a row of boxes connected by arrows.
// <div class="pipeline" data-steps='[["label","sub","kind"],...]'></div>
// kind: data | lossy | transform | entropy | lz | meta

const COLORS = {
  data: 'var(--c1)',
  lossy: 'var(--c4)',
  transform: 'var(--c5)',
  entropy: 'var(--c3)',
  lz: 'var(--c2)',
  meta: 'var(--muted)',
}

export function drawPipeline(el) {
  const steps = JSON.parse(el.dataset.steps)
  const boxW = +(el.dataset.box || 132), boxH = 54, gap = 30
  const W = steps.length * boxW + (steps.length - 1) * gap
  const ns = 'http://www.w3.org/2000/svg'
  const svg = document.createElementNS(ns, 'svg')
  svg.setAttribute('viewBox', `0 0 ${W} ${boxH + 4}`)
  svg.setAttribute('width', '100%')
  svg.style.maxWidth = W + 'px'
  svg.style.setProperty('--pw', W + 'px') // phones: min width so labels stay readable (style.css)
  svg.setAttribute('role', 'img')
  svg.setAttribute('aria-label', steps.map((s) => s[0]).join(' → '))
  const defs = document.createElementNS(ns, 'defs')
  defs.innerHTML = `<marker id="arr-${el.id || Math.random().toString(36).slice(2)}" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse"><path d="M0,0L10,5L0,10z" fill="currentColor"/></marker>`
  svg.append(defs)
  const markerId = defs.firstChild.id
  steps.forEach(([label, sub, kind], i) => {
    const x = i * (boxW + gap)
    const g = document.createElementNS(ns, 'g')
    const c = COLORS[kind] || COLORS.meta
    g.innerHTML = `<rect x="${x + 1}" y="2" width="${boxW - 2}" height="${boxH - 2}" rx="7" fill="color-mix(in srgb, ${c} 14%, transparent)" stroke="${c}" stroke-width="1.5"/>
      <text x="${x + boxW / 2}" y="${sub ? 24 : 33}" text-anchor="middle" font-size="12.5" font-weight="600">${label}</text>
      ${sub ? `<text x="${x + boxW / 2}" y="41" text-anchor="middle" font-size="10.5" style="fill:var(--muted)">${sub}</text>` : ''}`
    svg.append(g)
    if (i < steps.length - 1) {
      const line = document.createElementNS(ns, 'line')
      line.setAttribute('x1', x + boxW + 2)
      line.setAttribute('x2', x + boxW + gap - 3)
      line.setAttribute('y1', boxH / 2 + 1)
      line.setAttribute('y2', boxH / 2 + 1)
      line.setAttribute('stroke', 'currentColor')
      line.setAttribute('stroke-width', '1.5')
      line.setAttribute('marker-end', `url(#${markerId})`)
      svg.append(line)
    }
  })
  el.style.color = 'var(--muted)'
  el.style.overflowX = 'auto'
  el.style.margin = '1rem 0'
  el.append(svg)
}

export function drawAllPipelines() {
  document.querySelectorAll('.pipeline').forEach(drawPipeline)
}
