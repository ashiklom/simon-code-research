// Survey dimensions -> a SeedThree species preset (its Weber-Penn parameters are already in metres).
import { clamp, count, sizeFactor } from './common.js';

export const BASE = { ACPL: 'norwayMaple', QUPA: 'englishOak', GLTR: 'europeanAsh', ACRU: 'redMaple', QURU: 'whiteOak', PIST: 'pine' };
const SHAPE = { ACPL: 7, QUPA: 0, GLTR: 5, ACRU: 7, QURU: 2, PIST: 0 };

export function seedthreePreset(SPECIES, { species, stage, ask, habit, mods = {} }) {
  const base = SPECIES[BASE[species]], sp = structuredClone({ ...base, controls: undefined, fruit: undefined });
  const p = sp.params, R = ask.cd / 2, k = sizeFactor[stage], pine = species === 'PIST';
  p.scale = ask.H; p.scaleV = 0;
  p.ratio = (ask.dbh / 2 / ask.H) / Math.max(0.6, 1 - 1.37 / ask.H);
  p.baseSize = clamp(ask.cb / ask.H, 0.02, 0.8);
  p.levels = 3; p.shape = SHAPE[species]; p.flare = 0.45; p.baseSplits = 0;
  p.trunkForkHeight = null;
  const up = habit.angle[1] - habit.angle[0];
  p.downAngle = [0, habit.angle[0], species === 'GLTR' ? 48 : 52, 50];
  p.downAngleProgress = [0, up, 0, 0];
  p.downAngleV = [0, 8, 12, 12];
  p.curve = [2, pine ? 6 : 10, 10, 0]; p.curveBack = [0, -habit.sweep * 1.5, 0, 0]; p.curveV = [species === 'GLTR' ? 24 : 8, species === 'GLTR' ? 60 : 26, 40, 40];
  p.length = [1, clamp(R / ask.H / Math.sin((habit.angle[0] * 0.8 + habit.angle[1] * 0.2) * Math.PI / 180), 0.05, 1.6), pine ? 0.26 : 0.34, 0.14];
  p.lengthV = [0, 0.03, 0.06, 0.05];
  p.lengthMin = [0, 0, Math.min(0.5, R * 0.2), 0]; p.lengthMax = [null, null, Math.max(0.6, R * 0.35), null];
  p.branches = [0, count(habit, stage, mods), 20, 0];
  p.whorlSize = [1, habit.whorl, habit.opposite ? 2 : 1, 1];
  p.rotate = [0, habit.whorl > 1 ? 36 : 137, habit.opposite ? 90 : 137, 137];
  p.rotateV = [0, 14, 10, 10];
  p.branchStart = [0, p.baseSize, pine ? 0.2 : 0.14, 0.1];
  p.branchSpacing = [0, 0, { juvenile: 0.15, mid: 0.24, mature: 0.36 }[stage] / (mods.density ?? 1), 0]; p.branchMin = [0, 0, 3, 0]; p.branchMax = null;
  p.attractionUp = species === 'QUPA' ? 0.15 : 0.45;
  p.radialSegments = [12, 6, 4, 3]; p.curveRes = [12, 6, 3, 3];
  sp.foliage.size *= k; sp.foliage.quads = 1;
  sp.foliage.leavesPerBranch = Math.round(sp.foliage.leavesPerBranch * (mods.leaves ?? (species === 'GLTR' ? 1.5 : 0.8)));
  sp.foliage.trunkClearRadius = 0.3 * k;
  return sp;
}
