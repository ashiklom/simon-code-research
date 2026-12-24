// Survey dimensions -> @casmo/tree.js species definition. Its crownOutline takes a height, a radius and a
// profile, so it is the only generator here that accepts a surveyed crown almost directly.
import { clamp, count, sizeFactor } from './common.js';

export const BASE = { ACPL: 'maple', QUPA: 'redOak', GLTR: 'ash', ACRU: 'maple', QURU: 'redOak', PIST: 'pine' };
const TINT = { ACPL: null, QUPA: null, GLTR: '#7d9a45', ACRU: '#4f7a3a', QURU: null, PIST: '#4a7060' };

export function treejsDefinition(styled, { species, stage, ask, habit, mods = {} }) {
  const d = structuredClone(styled), k = sizeFactor[stage], ex = habit.excurrent === 1, pine = species === 'PIST';
  const R = ask.cd / 2, cb = clamp(ask.cb / ask.H, 0.03, 0.75), dens = mods.density ?? 1;
  delete d.fruit; delete d.flowers;
  d.tree.sculpts = [];
  const trunkFrac = ex ? 0.97 : species === 'GLTR' ? 0.62 : 0.8;
  const tl = ask.H * trunkFrac, start = clamp(ask.cb / tl, 0.04, 0.85);
  Object.assign(d.tree.trunk, { length: tl, lengthVariation: 0, radius: ask.dbh / 2 / (1 - (ex ? 0.95 : 0.65) * (1.37 / tl)), taper: ex ? 0.05 : 0.35, bend: ex ? 0.02 : 0.07, sections: 12, sides: 12 });
  const n = count(habit, stage, mods);
  const [a0, a1] = habit.angle, mid = (a0 + a1) / 2;
  // the maple preset stops at two orders of branching; give it the third the other broadleaves have
  if (!ex && d.tree.branches.length === 2) d.tree.branches.push({ ...structuredClone(d.tree.branches[1]), length: 0.5 });
  const [L1, L2, L3] = d.tree.branches;
  const lp = [];
  for (let i = 0; i <= 6; i++) {
    const t = Math.min(1, start + ((1 - start) * i) / 6), h = clamp((t * tl - ask.cb) / (ask.H - ask.cb), 0, 1);
    let r = habit.profile[0][1];
    for (let j = 1; j < habit.profile.length; j++) if (h >= habit.profile[j - 1][0]) { const [x0, y0] = habit.profile[j - 1], [x1, y1] = habit.profile[j]; r = y0 + (y1 - y0) * clamp((h - x0) / (x1 - x0), 0, 1); }
    lp.push({ t, value: Math.max(ex ? 0.1 : 0.45, r) });
  }
  Object.assign(L1, { count: ex ? Math.round(n * 0.8) : clamp(Math.round(n * 0.62), 5, 40), start, end: ex ? 0.985 : 0.96, angle: mid, angleVariation: 0.1, length: R / tl / Math.sin(Math.min(80, a0) * Math.PI / 180) * (ex ? 0.95 : 0.8),
    radius: ex ? 0.3 : 0.5, taper: 0.35, sides: 6, sections: 6, gravity: species === 'QUPA' ? 0.12 : species === 'GLTR' ? 0.18 : pine ? -0.05 : -0.05,
    lengthProfile: lp, angleProfile: [{ t: start, value: a0 / mid }, { t: 1, value: a1 / mid }] });
  Object.assign(L2, { count: Math.max(2, Math.round((ex ? 6 : 5) * dens)), start: 0.3, end: 1, sides: 4, sections: 3, length: ex ? 0.42 : 0.5 });
  delete L2.lengthProfile;
  if (L3) { Object.assign(L3, { count: Math.max(1, Math.round((stage === 'juvenile' ? 2 : 3) * dens)), sides: 3, sections: 2 }); if (ex) d.tree.branches.length = 2; }
  d.tree.crownOutline = { height: ask.H, radius: R, strength: 0.9, profile: [{ t: Math.max(0, cb - 0.04), value: 0 }, ...habit.profile.map(([t, v]) => ({ t: Math.min(0.995, cb + t * (1 - cb)), value: v })), { t: 1, value: 0 }] };
  d.leaves.size *= k * (ex ? 0.62 : 0.72); d.leaves.count = Math.max(4, Math.round(d.leaves.count * (ex ? 0.45 : 0.24) * (mods.leaves ?? 1)));
  if (pine) { d.leaves.count = Math.round(d.leaves.count * 1.8); d.materials.bark.color = '#8d8378'; } // the preset is an orange-barked Scots pine
  if (TINT[species]) for (const s of d.season?.leafColor ?? []) if (s.t >= 0.15 && s.t <= 0.55) s.value = TINT[species];
  return d;
}
