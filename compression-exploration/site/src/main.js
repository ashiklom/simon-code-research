import './style.css'
import { drawAllPipelines } from './lib/diagram.js'
import { nav } from './lib/results.js'

const WIDGETS = {
  huffman: () => import('./widgets/huffman.js'),
  ans: () => import('./widgets/ans.js'),
  lz77: () => import('./widgets/lz77.js'),
  shuffle: () => import('./widgets/shuffle.js'),
  floatbits: () => import('./widgets/floatbits.js'),
  bitinfo: () => import('./widgets/bitinfo.js'),
  rice: () => import('./widgets/rice.js'),
  pcodec: () => import('./widgets/pcodec.js'),
  sz3: () => import('./widgets/sz3.js'),
  zfp: () => import('./widgets/zfp.js'),
  lerc: () => import('./widgets/lerc.js'),
  dct: () => import('./widgets/dct.js'),
  wavelet: () => import('./widgets/wavelet.js'),
  xorfloat: () => import('./widgets/xorfloat.js'),
}

export function mountWidgets() {
  // Lazy-mount widgets when they approach the viewport.
  const io = new IntersectionObserver((entries) => {
    for (const e of entries) {
      if (!e.isIntersecting) continue
      io.unobserve(e.target)
      const name = e.target.dataset.widget
      WIDGETS[name]?.().then((m) => m.default(e.target)).catch((err) => {
        e.target.textContent = `widget "${name}" failed: ${err}`
        console.error(err)
      })
    }
  }, { rootMargin: '400px' })
  document.querySelectorAll('[data-widget]').forEach((el) => io.observe(el))
}

export function buildToc() {
  const toc = document.querySelector('.toc')
  if (!toc) return
  const ol = document.createElement('ol')
  let sub = null
  const links = []
  document.querySelectorAll('main h2[id], main h3[id]').forEach((hd) => {
    const li = document.createElement('li')
    const a = document.createElement('a')
    a.href = '#' + hd.id
    a.textContent = hd.dataset.toc || hd.textContent
    li.append(a)
    links.push([hd, a])
    if (hd.tagName === 'H2') { ol.append(li); sub = document.createElement('ol'); li.append(sub) }
    else (sub || ol).append(li)
  })
  toc.append(ol)
  const spy = () => {
    let cur = links[0]
    for (const l of links) if (l[0].getBoundingClientRect().top < 120) cur = l
    links.forEach(([, a]) => a.classList.toggle('active', a === cur?.[1]))
  }
  document.addEventListener('scroll', spy, { passive: true })
  spy()
}

nav('How they work')
drawAllPipelines()
buildToc()
mountWidgets()
