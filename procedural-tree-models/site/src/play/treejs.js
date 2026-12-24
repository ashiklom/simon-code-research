import * as THREE from 'three/webgpu';
import { OrbitControls } from 'three/examples/jsm/controls/OrbitControls.js';
import { GLTFExporter } from 'three/examples/jsm/exporters/GLTFExporter.js';
import { createPlant, sceneWind, setTextureOptions } from '@casmo/tree.js';
import { ash, maple, pine, redOak } from '@casmo/tree.js/species';
import realistic from '@casmo/tree.js/styles/realistic';
import { play } from './app.js';

setTextureOptions({ basePath: new URL('./treejs-textures/', location.href).href });
const per = (key, label, a, b, step) => ['branches', 'twigs', 'end twigs'].map((l, i) => [`tree.branches.${i}.${key}`, `${label}, ${l}`, a, b, step]);
play({
  tool: 'treejs', THREE, OrbitControls, GLTFExporter, lib: async () => ({ createPlant, species: { ash, maple, pine, redOak }, style: realistic }),
  about: 'Casmo tree.js 2.0 beta running in your browser in its “realistic” style, on WebGPU where available and WebGL 2 otherwise. Season and growth are its own live settings.',
  renderer: async () => { const r = new THREE.WebGPURenderer({ antialias: true, forceWebGL: /[?&]webgl/.test(location.search) }); await r.init(); return r; },
  controls: [
    ['Trunk', [['tree.trunk.length', 'Length, m', 1, 40, 0.1], ['tree.trunk.radius', 'Radius, m', 0.02, 1.2, 0.005], ['tree.trunk.taper', 'Tip radius, share of base', 0, 1, 0.01], ['tree.trunk.bend', 'Bend', 0, 0.5, 0.01], ['tree.trunk.flare', 'Root flare', 0, 2, 0.05]]],
    ['Number of branches', [...per('count', 'Count', 0, 80, 1), ...per('start', 'First at', 0, 0.95, 0.01)]],
    ['Angles', [...per('angle', 'Angle', 5, 130, 1), ...per('gravity', 'Pull of gravity', -0.5, 0.8, 0.01), ...per('bend', 'Bend', 0, 0.6, 0.01), ...per('spiral', 'Rotation', 30, 180, 0.5)]],
    ['Length and thickness', [...per('length', 'Length, share of parent', 0.05, 1.4, 0.01), ...per('radius', 'Radius, share of parent', 0.1, 1, 0.01)]],
    ['Crown outline', [['tree.crownOutline.radius', 'Radius, m', 0.5, 20, 0.1], ['tree.crownOutline.strength', 'Strength', 0, 1, 0.01]]],
    ['Leaves', [['leaves.count', 'Leaves per twig', 0, 60, 1], ['leaves.size', 'Size, m', 0.05, 2, 0.01], ['leaves.sizeVariation', 'Size variation', 0, 1, 0.01], ['leaves.angle', 'Angle', 0, 100, 1]]],
  ],
  live: [['season', 'Season', 0, 1, 0.01, 0.35, (v) => (v < 0.25 ? 'spring' : v < 0.5 ? 'summer' : v < 0.75 ? 'autumn' : 'winter')], ['growth', 'Growth', 0.05, 1, 0.01, 1], ['wind', 'Wind', 0, 2, 0.05, 0.3]],
  frame: (p, s, l) => { if (p.season !== l.season) p.season = l.season; if (p.growth !== l.growth) p.growth = l.growth; if (sceneWind.strength !== l.wind) sceneWind.strength = l.wind; },
});
