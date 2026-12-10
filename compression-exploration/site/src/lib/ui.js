// Small DOM helpers shared by the widgets.

export function h(tag, attrs = {}, ...children) {
  const e = document.createElement(tag)
  for (const [k, v] of Object.entries(attrs || {})) {
    if (v == null || v === false) continue
    if (k === 'class') e.className = v
    else if (k === 'style' && typeof v === 'object') Object.assign(e.style, v)
    else if (k.startsWith('on')) e.addEventListener(k.slice(2), v)
    else if (k === 'html') e.innerHTML = v
    else e.setAttribute(k, v === true ? '' : v)
  }
  for (const c of children.flat()) {
    if (c == null || c === false) continue
    e.append(c instanceof Node ? c : document.createTextNode(String(c)))
  }
  return e
}

/** Create a widget frame inside the placeholder element and return its parts. */
export function frame(root, title) {
  root.classList.add('widget')
  root.innerHTML = ''
  const t = h('div', { class: 'wtitle' }, title)
  const controls = h('div', { class: 'controls' })
  const body = h('div', { class: 'wbody' })
  root.append(t, controls, body)
  return { controls, body }
}

export function slider(parent, { label, min, max, step = 1, value, fmt = (v) => v, oninput }) {
  const out = h('b', {}, fmt(value))
  const inp = h('input', { type: 'range', min, max, step, value })
  inp.addEventListener('input', () => {
    out.textContent = fmt(+inp.value)
    oninput(+inp.value)
  })
  parent.append(h('label', {}, label, inp, out))
  return {
    get value() { return +inp.value },
    set(v) { inp.value = v; out.textContent = fmt(+v) },
    input: inp,
  }
}

export function select(parent, { label, options, value, onchange }) {
  const s = h('select', {}, options.map(([v, t]) => h('option', { value: v, selected: v === value }, t)))
  s.addEventListener('change', () => onchange(s.value))
  parent.append(label ? h('label', {}, label, s) : s)
  return s
}

export function button(parent, text, onclick) {
  const b = h('button', { type: 'button' }, text)
  b.addEventListener('click', onclick)
  parent.append(b)
  return b
}

export function textInput(parent, { label, value, size = 40, oninput }) {
  const i = h('input', { type: 'text', value, size })
  i.addEventListener('input', () => oninput(i.value))
  parent.append(h('label', {}, label, i))
  return i
}

export function stats(parent) {
  const s = h('div', { class: 'stats' })
  parent.append(s)
  return (items) => {
    s.innerHTML = ''
    for (const [k, v] of items) s.append(h('span', {}, k + ': ', h('b', {}, v)))
  }
}

export const fmt = {
  bits: (x) => (x >= 100 ? x.toFixed(0) : x.toFixed(2)) + ' bits',
  pct: (x) => (100 * x).toFixed(1) + '%',
  num: (x, d = 3) => (Math.abs(x) >= 1e5 || (Math.abs(x) < 1e-3 && x !== 0) ? x.toExponential(d - 1) : (+x.toPrecision(d)).toString()),
}
