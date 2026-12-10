// Deterministic random numbers and small synthetic signals for the widgets.

export function rng(seed = 1) {
  // mulberry32
  let a = seed >>> 0
  return () => {
    a = (a + 0x6d2b79f5) >>> 0
    let t = a
    t = Math.imul(t ^ (t >>> 15), t | 1)
    t ^= t + Math.imul(t ^ (t >>> 7), t | 61)
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296
  }
}

export function gauss(r) {
  let u = 0
  while (u === 0) u = r()
  return Math.sqrt(-2 * Math.log(u)) * Math.cos(2 * Math.PI * r())
}

/** Smooth 1-D signal: sum of a few sinusoids + red noise + optional white noise and jump. */
export function signal1d(n, { seed = 3, noise = 0.02, smooth = 1, jump = false, spikes = 0 } = {}) {
  const r = rng(seed)
  const out = new Float64Array(n)
  let red = 0
  const p1 = r() * 6, p2 = r() * 6
  for (let i = 0; i < n; i++) {
    const t = i / n
    red = 0.97 * red + 0.03 * gauss(r)
    out[i] =
      smooth * (Math.sin(2 * Math.PI * 2 * t + p1) + 0.5 * Math.sin(2 * Math.PI * 5.3 * t + p2) + 2 * red) +
      noise * gauss(r) +
      (jump && t > 0.62 ? 1.5 : 0)
  }
  for (let k = 0; k < spikes; k++) out[Math.floor(r() * n)] += (r() < 0.5 ? -1 : 1) * (1 + 2 * r())
  return out
}

/** Smooth 2-D field (sum of random Gaussian bumps + gradient), values roughly in [0,1]. */
export function field2d(nx, ny, { seed = 5, bumps = 9, noise = 0, edge = false } = {}) {
  const r = rng(seed)
  const b = Array.from({ length: bumps }, () => [r() * nx, r() * ny, (0.12 + 0.3 * r()) * nx, r() * 2 - 0.8])
  const out = new Float64Array(nx * ny)
  for (let y = 0; y < ny; y++)
    for (let x = 0; x < nx; x++) {
      let v = 0.4 + 0.3 * (y / ny)
      for (const [cx, cy, s, a] of b) v += 0.35 * a * Math.exp(-((x - cx) ** 2 + (y - cy) ** 2) / (s * s))
      if (edge && x + 0.6 * y > nx * 0.9) v += 0.35
      out[y * nx + x] = v + noise * gauss(r)
    }
  return out
}

export function histogram(values) {
  const m = new Map()
  for (const v of values) m.set(v, (m.get(v) || 0) + 1)
  return m
}

export function entropy(counts) {
  let n = 0
  for (const c of counts) n += c
  let h = 0
  for (const c of counts) if (c > 0) h -= (c / n) * Math.log2(c / n)
  return h
}
