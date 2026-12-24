import * as THREE from 'three';
import { OrbitControls } from 'three/examples/jsm/controls/OrbitControls.js';
import { GLTFExporter } from 'three/examples/jsm/exporters/GLTFExporter.js';
import { Tree } from '@dgreenheck/ez-tree';
import { play } from './app.js';

const LV = ['trunk', 'branches', 'twigs', 'end twigs'], per = (key, label, a, b, step, from = 0, to = 3) => LV.slice(from, to + 1).map((l, i) => [`branch.${key}.${from + i}`, `${label}, ${l}`, a, b, step]);
play({
  tool: 'eztree', sky: 6, /* its leaf material is dark under ordinary skylight */ THREE, OrbitControls, GLTFExporter, lib: async () => ({ Tree }),
  about: 'ez-tree 1.1 running in your browser with its own materials. Trees are grown 100 units tall, as its defaults expect, and then scaled to meters.',
  renderer: async () => new THREE.WebGLRenderer({ antialias: true }),
  controls: [
    ['Type and levels', [['type', 'Tree type', { Deciduous: 'deciduous', Evergreen: 'evergreen' }], ['branch.levels', 'Branching levels', 0, 3, 1]]],
    ['Number of branches', [...per('children', 'Children', 0, 100, 1, 0, 2), ...per('start', 'First child at', 0, 0.9, 0.01, 1, 3)]],
    ['Angles', [...per('angle', 'Angle', 0, 180, 1, 1, 3), ...per('gnarliness', 'Gnarliness', -0.3, 0.5, 0.01), ...per('twist', 'Twist', -0.5, 0.5, 0.01), ['branch.force.strength', 'Growth force, upward', -0.05, 0.05, 0.001]]],
    ['Length and thickness', [...per('length', 'Length', 0.5, 100, 0.5), ...per('radius', 'Radius', 0.05, 5, 0.01), ...per('taper', 'Taper', 0, 1, 0.01)]],
    ['Mesh detail', [...per('sections', 'Sections', 1, 20, 1), ...per('segments', 'Sides', 3, 16, 1)]],
    ['Leaves', [['leaves.type', 'Leaf texture', { Ash: 'ash', Aspen: 'aspen', Oak: 'oak', Pine: 'pine' }], ['leaves.billboard', 'Cards per leaf', { One: 'single', 'Two, crossed': 'double' }], ['leaves.count', 'Leaves per branch', 0, 60, 1], ['leaves.size', 'Size', 0.5, 15, 0.1], ['leaves.sizeVariance', 'Size variation', 0, 1, 0.01], ['leaves.angle', 'Angle', 0, 100, 1], ['leaves.start', 'First leaf at', 0, 1, 0.01], ['leaves.tint', 'Tint', 'color']]],
    ['Bark', [['bark.type', 'Bark texture', { Birch: 'birch', Oak: 'oak', Pine: 'pine', Willow: 'willow' }], ['bark.tint', 'Tint', 'color']]],
  ],
  winter: (t, on) => { t.leavesMesh.visible = !on; },
  live: [['wind', 'Leaf flutter', 0, 1, 0.05, 0.3]],
  frame: (t, s, l) => { t.update(s * l.wind); },
});
