// JavaScript port of src/ptm/measure.py and of the fitting loop in src/ptm/fit.py, for the browser playgrounds.

function hullPerimeter(pts) {
  const p = [...pts].sort((a, b) => a[0] - b[0] || a[1] - b[1]); if (p.length < 3) return 0;
  const half = (ps) => { const h = []; for (const q of ps) { while (h.length > 1) { const [a, b] = [h.at(-2), h.at(-1)]; if ((b[0] - a[0]) * (q[1] - a[1]) - (b[1] - a[1]) * (q[0] - a[0]) > 0) break; h.pop(); } h.push(q); } h.pop(); return h; };
  const h = [...half(p), ...half(p.reverse())]; let s = 0; h.forEach((a, i) => { const b = h[(i + 1) % h.length]; s += Math.hypot(a[0] - b[0], a[1] - b[1]); }); return s;
}

/** Diameter of a tape pulled around the stem at breast height, ignoring other stems. */
export function girthDiameter(pos, idx, y = 1.37) {
  const id = new Map(), pts = [], parent = [], find = (i) => { while (parent[i] !== i) i = parent[i] = parent[parent[i]]; return i; };
  const node = (p) => { const k = Math.round(p[0] * 1e4) + ',' + Math.round(p[1] * 1e4); if (!id.has(k)) { id.set(k, pts.length); parent.push(pts.length); pts.push(p); } return id.get(k); };
  for (let t = 0; t < idx.length; t += 3) {
    const h = [pos[idx[t] * 3 + 1], pos[idx[t + 1] * 3 + 1], pos[idx[t + 2] * 3 + 1]]; if (!(Math.min(...h) < y && Math.max(...h) >= y)) continue;
    const s = [];
    for (const [a, b] of [[0, 1], [1, 2], [2, 0]]) if (h[a] < y !== h[b] < y) { const f = (y - h[a]) / (h[b] - h[a]), p = idx[t + a] * 3, q = idx[t + b] * 3; s.push([pos[p] + (pos[q] - pos[p]) * f, pos[p + 2] + (pos[q + 2] - pos[p + 2]) * f]); }
    if (s.length === 2) parent[find(node(s[0]))] = find(node(s[1]));
  }
  const groups = new Map(); pts.forEach((p, i) => { const r = find(i); groups.has(r) ? groups.get(r).push(p) : groups.set(r, [p]); });
  return Math.max(0, ...[...groups.values()].map((g) => hullPerimeter(g) / Math.PI));
}

/** arrays: the output of a generator's build(). Metres. */
export function measure(arrays) {
  const [wp] = arrays.wood_pos, [wi] = arrays.wood_idx, [lp] = arrays.leaf_pos, [o] = arrays.card_o, [d] = arrays.card_d, [s] = arrays.card_s;
  let top = -Infinity; for (let i = 1; i < wp.length; i += 3) top = Math.max(top, wp[i]);
  const n = lp.length / 3, col = (f) => { const a = new Float64Array(n); for (let i = 0; i < n; i++) a[i] = f(lp[i * 3], lp[i * 3 + 1], lp[i * 3 + 2]); return a.sort(); };
  const at = (a, q) => { const x = q * (a.length - 1), i = Math.floor(x); return a[i] + (a[Math.min(i + 1, a.length - 1)] - a[i]) * (x - i); };
  top = Math.max(top, at(col((x, y) => y), 0.9995));
  let cd = 0; for (let k = 0; k < 18; k++) { const [c, z] = [Math.cos((k * Math.PI) / 18), Math.sin((k * Math.PI) / 18)], a = col((x, y, w) => x * c + w * z); cd += (at(a, 0.9995) - at(a, 0.0005)) / 18; }
  const cards = Array.from(s, (v, i) => [o[i * 3 + 1] + 0.5 * d[i * 3 + 1] * v, v * v]).sort((a, b) => a[0] - b[0]), all = cards.reduce((a, b) => a + b[1], 0);
  let acc = 0, cb = cards[0]?.[0] ?? 0; for (const [y, w] of cards) { acc += w; if (acc >= 0.02 * all) { cb = y; break; } }
  return { H: top, dbh: girthDiameter(wp, wi), cd, cb };
}

const lim = (x) => Math.min(1.35, Math.max(0.74, x)), clamp = (x, a, b) => Math.min(b, Math.max(a, x));
/** Ask, measure, adjust. attempt(ask) returns measurements; resolves to the best ask. */
export async function fit(t, attempt, { iters = 8, onStep = async () => {} } = {}) {
  let ask = { ...t }, best = null;
  const run = async (a) => {
    const m = attempt(a), eH = m.H / t.H - 1, ec = m.cd / t.cd - 1, eb = (m.cb - t.cb) / t.H, ed = (m.dbh * t.cd) / m.cd / t.dbh - 1, score = Math.abs(eH) + Math.abs(ec) + 1.5 * Math.abs(ed) + 0.7 * Math.abs(eb);
    if (!best || score < best.score) best = { score, ask: { ...a }, m, ed }; await onStep(m);
    return { m, done: Math.max(Math.abs(eH), Math.abs(ec), Math.abs(ed)) < 0.01 && Math.abs(eb) < 0.015 };
  };
  for (let i = 0; i < iters; i++) {
    const { m, done } = await run(ask); if (done) break; const g = i < 5 ? 0.95 : 0.6;
    ask = { H: clamp(ask.H * lim(t.H / m.H) ** g, 0.6 * t.H, 1.6 * t.H), cd: clamp(ask.cd * lim(t.cd / Math.max(m.cd, 0.1)) ** g, 0.4 * t.cd, 2.5 * t.cd),
      dbh: clamp(ask.dbh * lim(((t.dbh / Math.max(m.dbh, 0.001)) * m.cd) / t.cd) ** g, 0.4 * t.dbh, 2.5 * t.dbh), cb: clamp(ask.cb + 0.8 * g * (t.cb - m.cb), 0.02 * t.H, 0.75 * t.H) };
  }
  for (let i = 0; i < 2 && Math.abs(best.ed) >= 0.01; i++) await run({ ...best.ask, dbh: best.ask.dbh / (1 + best.ed) });
  return best;
}
