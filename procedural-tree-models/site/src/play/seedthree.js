import { THREE, OrbitControls, GLTFExporter, SPECIES, buildAssets, buildTree, setWind } from '../../../vendor/seedthree/deps.js';
import { DATA } from '../shared/common.js';
import { BASE } from '../../../js/params/seedthree.js';
import { play } from './app.js';

const LV = ['trunk', 'branches', 'twigs', 'end twigs'], per = (key, label, a, b, step, from = 1, to = 2) => LV.slice(from, to + 1).map((l, i) => [`params.${key}.${from + i}`, `${label}, ${l}`, a, b, step]);
const loader = new THREE.TextureLoader(), made = {};
async function loadTexture(path, { srgb }) { // only the maps that exist for our six base species are published
  const m = path.match(/(bark|leaves)\/(\w+)\.png$/); if (!m || /dry/.test(m[2])) return null;
  const t = await loader.loadAsync(`${DATA}/tex/play-seedthree/${m[1]}/${m[2]}.webp`); t.wrapS = t.wrapT = THREE.RepeatWrapping; t.colorSpace = srgb ? THREE.SRGBColorSpace : THREE.NoColorSpace; t.anisotropy = 8; return t;
}
play({
  tool: 'seedthree', THREE, OrbitControls, GLTFExporter,
  about: 'SeedThree running in your browser with its own node materials, on WebGPU where available and WebGL 2 otherwise. It is alpha software.',
  renderer: async () => { const r = new THREE.WebGPURenderer({ antialias: true, forceWebGL: /[?&]webgl/.test(location.search) }); await r.init(); return r; },
  lib: async ({ status }) => { status('Loading textures…'); await Promise.all([...new Set(Object.values(BASE))].map(async (k) => { made[k] = await buildAssets({ species: k, loadTexture }); })); return { SPECIES, buildTree, assets: (k) => made[k] }; },
  controls: [
    ['Crown', [['params.shape', 'Crown shape', { Conical: 0, Spherical: 1, Hemispherical: 2, Cylindrical: 3, 'Tapered cylindrical': 4, Flame: 5, 'Inverse conical': 6, 'Tend flame': 7 }], ['params.baseSize', 'Clear stem, share of height', 0.02, 0.8, 0.01], ['params.attractionUp', 'Growth toward light', -2, 3, 0.05]]],
    ['Number of branches', [['params.branches.1', 'Branches', 3, 120, 1], ['params.branchSpacing.2', 'Twig spacing, m', 0.08, 1.2, 0.01], ...per('whorlSize', 'Per whorl', 1, 7, 1)]],
    ['Angles', [...per('downAngle', 'Angle from parent', 0, 140, 1), ['params.downAngleProgress.1', 'Change toward the top', -90, 60, 1], ...per('rotate', 'Rotation', 0, 180, 1), ...per('curve', 'Curve', -90, 90, 1, 0, 2), ...per('curveBack', 'Curve back', -120, 120, 1, 0, 1), ...per('curveV', 'Waviness', 0, 200, 1, 0, 2)]],
    ['Length and thickness', [...per('length', 'Length, share of parent', 0.02, 1.6, 0.01), ['params.ratio', 'Radius to height', 0.005, 0.06, 0.0005], ['params.ratioPower', 'Radius falls off as length to the', 0.6, 2.5, 0.05], ['params.flare', 'Root flare', 0, 2, 0.05]]],
    ['Leaves', [['foliage.leavesPerBranch', 'Leaves per twig', 0, 80, 1], ['foliage.size', 'Size, m', 0.05, 1.5, 0.01], ['foliage.sizeVar', 'Size variation', 0, 1, 0.01], ['foliage.downAngle', 'Angle', 0, 100, 1], ['foliage.quads', 'Cards per leaf', { One: 1, 'Two, crossed': 2 }]]],
  ],
  prepare: (g) => { const o = g.levels[0].object; g.remove(o); o.visible = true; return o; }, // the nearest, most detailed level
  winter: (o, on) => o.traverse((m) => { if (m.isInstancedMesh) m.visible = !on; }),
  live: [['wind', 'Wind', 0, 2, 0.05, 0.3]],
  frame: (o, s, l) => { setWind({ strength: l.wind }); },
});
