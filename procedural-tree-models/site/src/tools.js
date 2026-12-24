import { esc, header, json } from './shared/common.js';
header('tools');
const $ = (id) => document.getElementById(id), { checked, tools } = await json('./results/tools.json');
const LICENSE = { permissive: 'Permissive (MIT, BSD)', copyleft: 'Copyleft (GPL, LGPL, CeCILL-C)', unclear: 'Unclear', closed: 'Not open source' }, PLAY = ['eztree', 'seedthree', 'treejs'];
const gen = tools.filter((t) => t.group === 'generator'), h = new URLSearchParams(location.hash.slice(1)), S = { kind: '', language: '', license: '', built: '' };
for (const k in S) S[k] = h.get(k) ?? '';
const month = (d) => (d ? new Date(`${d}-15T12:00:00Z`).toLocaleDateString('en-US', { month: 'short', year: 'numeric', timeZone: 'UTC' }) : '–');
const row = (t) => `<tr><td class="what"><a href="${esc(t.url)}"><b>${esc(t.name)}</b></a>${t.built ? ` <span class="tag">Built here</span>` : ''}<br>${esc(t.description)}
  ${t.presets ? `<div class="note">Species: ${esc(t.presets)}.</div>` : ''}${t.exports ? `<div class="note">Exports: ${esc(t.exports.join(', '))}.</div>` : ''}
  <div class="note">${[...(t.built ? [`<a href="./compare.html#by=size&tool=${t.built}&species=ACRU">See its trees</a>`] : []), ...(PLAY.includes(t.built) ? [`<a href="./play-${t.built}.html">Play with it</a>`] : []), ...Object.entries(t.links).map(([n, u]) => `<a href="${esc(u)}">${esc(n)}</a>`)].join(' · ')}</div></td>
  <td>${esc(t.runs_in)}</td><td>${esc(t.language.join(', ')) || '–'}</td><td class="lic">${esc(t.license)}</td><td>${esc(t.version ?? '–')}</td><td class="n" style="white-space:nowrap">${month(t.last_activity)}</td><td class="n">${t.stars ?? '–'}</td></tr>`;
const head = '<tr><th>Tool</th><th>Runs in</th><th>Language</th><th>License</th><th>Version</th><th class="n">Last change</th><th class="n">GitHub stars</th></tr>';
const uniq = (f) => Object.fromEntries([...new Set(gen.flatMap(f))].sort().map((v) => [v, v]));
const FILTERS = { kind: ['Type', uniq((t) => t.kind)], language: ['Language', uniq((t) => t.language)], license: ['License', LICENSE], built: ['Built here', { yes: 'Yes', no: 'No' }] };
$('filters').innerHTML = Object.entries(FILTERS).map(([k, [t, o]]) => `<label>${t}<select id="f-${k}"><option value="">All</option>${Object.entries(o).map(([v, n]) => `<option value="${v}"${S[k] === v ? ' selected' : ''}>${n}</option>`).join('')}</select></label>`).join('');
function draw() {
  const r = gen.filter((t) => (!S.kind || t.kind === S.kind) && (!S.language || t.language.includes(S.language)) && (!S.license || t.license_class === S.license) && (!S.built || !!t.built === (S.built === 'yes')));
  $('tools').innerHTML = head + r.map(row).join(''); $('count').textContent = r.length === gen.length ? `${gen.length} tools` : `${r.length} of ${gen.length} tools`;
}
for (const k in S) $(`f-${k}`).onchange = (e) => { S[k] = e.target.value; history.replaceState(null, '', '#' + new URLSearchParams(Object.entries(S).filter(([, v]) => v))); draw(); };
draw(); $('survey').innerHTML = head + tools.filter((t) => t.group === 'survey').map(row).join('');
$('checked').textContent = new Date(`${checked}T12:00:00Z`).toLocaleDateString('en-US', { dateStyle: 'long', timeZone: 'UTC' });
