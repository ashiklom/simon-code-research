// Shared by the offline worker and the browser playgrounds.
// ask = { H, dbh, cd, cb } in metres: the dimensions requested from the generator. The fitting loop
// nudges these until the *measured* tree matches the survey record.
export const clamp = (x, lo, hi) => Math.min(hi, Math.max(lo, x));
export const lerp = (a, b, t) => a + (b - a) * t;
export const count = (habit, stage, mods) => Math.max(3, Math.round(habit.primaries[stage] * (mods?.density ?? 1)));
export const profileAt = (habit, t) => {
  const p = habit.profile;
  if (t <= p[0][0]) return p[0][1];
  for (let i = 1; i < p.length; i++) if (t <= p[i][0]) return lerp(p[i - 1][1], p[i][1], (t - p[i - 1][0]) / (p[i][0] - p[i - 1][0]));
  return p.at(-1)[1];
};
export const sizeFactor = { juvenile: 0.5, mid: 0.8, mature: 1 }; // foliage cards shrink on small trees
