import { STAGES, catalog, header, json } from './shared/common.js';
header('index');
const $ = (id) => document.getElementById(id), [specs, rows] = await Promise.all([json('./results/specimens.json'), catalog()]);
const near = rows.filter((r) => ['H', 'dbh', 'cd'].every((k) => Math.abs(r.fit_error[k]) < 0.02)).length; $('near').textContent = `${near} of ${rows.length}`;
$('specs').innerHTML = '<tr><th>Species</th><th>Size</th><th class="n">DBH</th><th class="n">Height</th><th class="n">Crown diameter</th><th class="n">Crown base</th><th>Setting</th></tr>' + specs.map((r) => `<tr><td>${r.common_name}, <i>${r.scientific_name}</i></td><td>${STAGES[r.size_class]}</td><td class="n">${r.dbh_cm} cm</td><td class="n">${r.height_m} m</td><td class="n">${r.crown_diameter_m} m</td><td class="n">${r.crown_base_height_m} m</td><td>${r.setting}</td></tr>`).join('');
