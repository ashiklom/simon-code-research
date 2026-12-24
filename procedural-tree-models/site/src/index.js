import { STAGES, catalog, header, json } from './shared/common.js';
header('index');
const $ = (id) => document.getElementById(id), [specs, rows] = await Promise.all([json('./results/specimens.json'), catalog()]);
const near = rows.filter((r) => ['H', 'dbh', 'cd'].every((k) => Math.abs(r.fit_error[k]) < 0.02)).length; $('near').textContent = `${near} of ${rows.length}`;
$('specs').innerHTML = '<tr><th>Species</th><th>Size</th><th class="n">DBH</th><th class="n">Height</th><th class="n">Crown diameter</th><th class="n">Crown base</th><th>Setting</th></tr>' + specs.map((r) => `<tr><td>${r.common_name}, <i>${r.scientific_name}</i></td><td>${STAGES[r.size_class]}</td><td class="n">${r.dbh_cm.toFixed(1)} cm</td><td class="n">${r.height_m.toFixed(1)} m</td><td class="n">${r.crown_diameter_m.toFixed(1)} m</td><td class="n">${r.crown_base_height_m.toFixed(1)} m</td><td>${r.setting}</td></tr>`).join('');

const a = (u, t) => `<a href="${u}">${t}</a>`, ph = ['japanese_camphor_bark', 'bark_willow_02', 'trident_maple_bark', 'tree_bark_03', 'chinese_hackberry_bark', 'pine_bark'];
$('credits').innerHTML = '<tr><th>What</th><th>Source</th><th>License</th></tr>' + [
  ['Shared bark', `${a('https://polyhaven.com/textures/bark', 'Poly Haven')}: ${ph.map((p) => a(`https://polyhaven.com/a/${p}`, p.replaceAll('_', ' '))).join(', ')}, recolored for each species`, 'CC0'],
  ['Shared leaves and needles', 'Drawn by this project’s own code', '–'],
  ['ez-tree bark and leaves', a('https://github.com/dgreenheck/ez-tree', 'dgreenheck/ez-tree'), 'MIT'],
  ['SeedThree bark and leaves', `${a('https://github.com/SkyeShark/SeedThree', 'SkyeShark/SeedThree')}; its README says that some come from public-domain photographs and most from an image-generating model`, 'MIT'],
  ['tree.js bark and leaves', a('https://github.com/Casmo/tree.js', 'Casmo/tree.js'), 'MIT'],
  ['Sapling Tree Gen bark and leaves', a('https://extensions.blender.org/add-ons/sapling-tree-gen/', 'Blender Extensions'), 'GPL-3.0-or-later'],
  ['Helios bark and leaves', a('https://github.com/PlantSimulationLab/PyHelios', 'PlantSimulationLab/PyHelios'), 'MIT and LGPL-2.1-or-later'],
  ['Height and crown equations', `${a('https://github.com/USDAForestService/ForestVegetationSimulator', 'USDA Forest Service, Forest Vegetation Simulator')}. These describe forest trees, so I shortened street and park trees by judgment.`, 'Public domain'],
  ['3D viewers', `${a('https://cesium.com/platform/cesiumjs/', 'CesiumJS')} and ${a('https://threejs.org/', 'three.js')}`, 'Apache-2.0 and MIT'],
].map((r) => `<tr>${r.map((c) => `<td>${c}</td>`).join('')}</tr>`).join('');
