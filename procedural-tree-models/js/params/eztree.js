// Survey dimensions -> ez-tree options. ez-tree's wander and growth force depend on branch radius in its
// own units, so trees are grown 100 units tall and scaled to metres afterwards.
import { clamp, count, sizeFactor } from './common.js';

const U = 100;
const LOOK = {
  ACPL: { bark: 'oak', leaf: 'aspen', barkTint: 0xb8b0a8, leafTint: 0x8fb070 },
  QUPA: { bark: 'oak', leaf: 'oak', barkTint: 0xb5afa8, leafTint: 0xcfe0b0 },
  GLTR: { bark: 'oak', leaf: 'ash', barkTint: 0xa8a29a, leafTint: 0xe0f0a8 },
  ACRU: { bark: 'birch', leaf: 'aspen', barkTint: 0xa39b92, leafTint: 0xa8c088 },
  QURU: { bark: 'oak', leaf: 'oak', barkTint: 0xa09a94, leafTint: 0xb8cc98 },
  PIST: { bark: 'pine', leaf: 'pine', barkTint: 0x9a9088, leafTint: 0xc8e0d0 },
};

export function eztreeOptions({ species, stage, ask, habit, seed, mods = {} }) {
  const u = U / ask.H, R = (ask.cd / 2) * u, r0 = (ask.dbh / 2) * u, cb = clamp(ask.cb * u, 3, 70);
  const look = LOOK[species], n = count(habit, stage, mods), dens = mods.density ?? 1;
  const excurrent = habit.excurrent === 1, leafK = sizeFactor[stage];
  const o = {
    seed, bark: { type: look.bark, tint: look.barkTint, flatShading: false, textured: true, textureScale: { x: species === 'PIST' ? 1 : 2, y: species === 'PIST' ? 1 : 5 } },
    trellis: { enabled: false },
  };
  if (excurrent) {
    // 'evergreen' mode: one leader; child length falls off linearly up the trunk, giving a cone
    const pine = species === 'PIST';
    o.type = 'evergreen';
    const meanAngle = (habit.angle[0] * 0.6 + habit.angle[1] * 0.4);
    const L1 = R / (1 - cb / U) / Math.sin((meanAngle * Math.PI) / 180);
    const twigs = Math.max(3, Math.round({ juvenile: 5, mid: 7, mature: pine ? 9 : 9 }[stage]));
    o.branch = {
      levels: 2,
      angle: { 1: meanAngle, 2: pine ? 48 : 46, 3: 40 },
      children: { 0: n, 1: twigs, 2: 0 },
      force: { direction: { x: 0, y: 1, z: 0 }, strength: pine ? 0.012 : 0.004 },
      gnarliness: { 0: 0.01, 1: 0.05, 2: 0.06, 3: 0 },
      length: { 0: U, 1: L1, 2: L1 * 0.42, 3: 1 },
      radius: { 0: r0 / Math.max(0.6, 1 - (1.37 * u) / U), 1: pine ? 0.3 : 0.26, 2: 0.5, 3: 0.7 },
      sections: { 0: 14, 1: 7, 2: 4, 3: 1 },
      segments: { 0: 10, 1: 5, 2: 3, 3: 3 },
      start: { 1: cb / U, 2: pine ? 0.25 : 0.15, 3: 0.2 },
      taper: { 0: 0.95, 1: 0.8, 2: 0.8, 3: 0.7 },
      twist: { 0: 0, 1: 0, 2: 0, 3: 0 },
    };
    o.leaves = { type: look.leaf, billboard: 'double', angle: pine ? 38 : 48, count: Math.round((pine ? 9 : 8) * (mods.leaves ?? 1)), start: 0.1,
      size: (pine ? 0.95 : 0.72) * leafK * u, sizeVariance: 0.3, tint: look.leafTint, alphaTest: 0.35 };
    return o;
  }
  // 'deciduous' mode: every branch is continued by one of the next level, so height = L0 + L1 + L2 + L3
  const open = species === 'GLTR', oak = species === 'QURU', red = species === 'ACRU';
  const a1 = open ? 52 : oak ? 62 : red ? 44 : 52;
  const reach = R / (0.5 * Math.sin((a1 * Math.PI) / 180) + 0.42);
  const L1 = reach * 0.52, L2 = reach * 0.34, L3 = reach * 0.24;
  const L0 = Math.max(U * 0.3, U - 0.9 * (L1 + L2 + L3));
  const c0 = clamp(Math.round(n * 0.62), 4, 40);
  o.type = 'deciduous';
  o.branch = {
    levels: 3,
    angle: { 1: a1, 2: open ? 46 : 44, 3: 42 },
    children: { 0: c0, 1: Math.max(2, Math.round((stage === 'juvenile' ? 3 : 4) * dens)), 2: Math.max(1, Math.round(3 * dens)) },
    force: { direction: { x: 0, y: 1, z: 0 }, strength: open ? 0.002 : red ? 0.014 : 0.008 },
    gnarliness: { 0: 0.03, 1: open ? 0.13 : 0.09, 2: open ? 0.18 : 0.13, 3: 0.1 },
    length: { 0: L0, 1: L1, 2: L2, 3: L3 },
    radius: { 0: r0 / (1 - 0.55 * Math.min(0.5, (1.37 * u) / L0)), 1: 0.55, 2: 0.6, 3: 0.6 },
    sections: { 0: 10, 1: 7, 2: 5, 3: 3 },
    segments: { 0: 10, 1: 6, 2: 4, 3: 3 },
    start: { 1: clamp(cb / L0, 0.08, 0.85), 2: 0.22, 3: 0.15 },
    taper: { 0: 0.55, 1: 0.6, 2: 0.6, 3: 0.7 },
    twist: { 0: 0.05, 1: 0, 2: 0, 3: 0 },
  };
  o.leaves = { type: look.leaf, billboard: 'double', angle: 50, count: Math.round((open ? 8 : 9) * (mods.leaves ?? 1)), start: 0.05,
    size: (open ? 0.75 : 0.62) * leafK * u, sizeVariance: 0.35, tint: look.leafTint, alphaTest: 0.4 };
  return o;
}
export const EZ_UNITS = U;
