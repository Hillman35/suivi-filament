'use strict';
/* Statistiques (stats.py). Utilise les outils de app.js, chargé juste après. */
const SPANS = { 12: '12 derniers mois', 3: '3 derniers mois', 1: 'Ce mois-ci', 0: 'Depuis le début' };
let stats = null, statSpan = 12, allFilaments = false;
async function loadStats() { stats = await api('GET', `/api/stats?months=${statSpan}`); if (tab === 'stats') renderStats(); }
const monthName = (m, how = 'long') => { const [y, n] = m.split('-'); return new Date(y, n - 1, 1).toLocaleDateString('fr-FR', { month: how, ...(how === 'long' && { year: 'numeric' }) }); };
const weightText = g => g >= 1000 ? `${(g / 1000).toLocaleString('fr-FR', { maximumFractionDigits: 2 })} kg` : grams(g);
const rate = t => t.done + t.failed ? Math.round(t.done / (t.done + t.failed) * 100) : null;
const outcome = t => [t.done && count(t.done, 'réussie'), t.failed && `${t.failed} arrêtée${t.failed > 1 ? 's' : ''} ou ratée${t.failed > 1 ? 's' : ''}`, t.unknown && `${t.unknown} à la fin non observée`].filter(Boolean).join(', ') || 'Aucune impression suivie';

/* Haut de l'échelle : 1, 2 ou 5 fois une puissance de dix. */
function scaleTop(v) { const p = 10 ** Math.floor(Math.log10(v || 1)); return [1, 2, 5, 10].map(k => k * p).find(k => k >= v); }
function monthChart(months) {
  const top = scaleTop(Math.max(...months.map(m => m.grams))), most = months.reduce((a, m) => m.grams > a.grams ? m : a), every = Math.ceil(months.length / 12);
  return `<div class="chart" role="img" aria-label="Filament utilisé par mois, détaillé dans le tableau ci-dessous"><div class="axis small soft num"><span>${weightText(top)}</span><span>${weightText(top / 2)}</span><span>0</span></div>
    <div class="columns">${months.map((m, i) => `<div class="column ${i > months.length / 2 ? 'right' : ''}" tabindex="0"><span class="tip small"><strong>${cap(monthName(m.month))}</strong><br>${weightText(m.grams)}${m.cost ? `, ${euros(m.cost)}` : ''}<br>${outcome(m)}</span>
      <span class="plot"><i style="height:${m.grams / top * 100}%">${m === most && m.grams ? `<b class="small num">${weightText(m.grams)}</b>` : ''}</i></span><span class="small soft">${i % every ? '' : monthName(m.month, 'short')}</span></div>`).join('')}</div></div>
    <details><summary>Voir le tableau</summary><table class="small num"><thead><tr><th>Mois</th><th>Filament</th><th>Coût</th><th>Réussies</th><th>Arrêtées ou ratées</th></tr></thead><tbody>${[...months].reverse().map(m =>
      `<tr><td>${cap(monthName(m.month))}</td><td>${weightText(m.grams)}</td><td>${m.cost ? euros(m.cost) : ''}</td><td>${m.done}</td><td>${m.failed}</td></tr>`).join('')}</tbody></table></details>`;
}
function filamentChart(list) {
  const shown = allFilaments ? list : list.slice(0, 8), top = list[0].grams, all = list.reduce((t, f) => t + f.grams, 0);
  return `<div class="ranking">${shown.map(f => `<div class="rank"><i class="dot" style="background:${color(f.color_hex)}"></i><div><div class="needhead"><span>${esc(f.known ? `${spoolKind(f)} ${f.color_name}`.trim() : `${f.material || 'Filament'}, bobine non précisée`)}${f.known && f.brand ? ` <span class="small soft">${esc(f.brand)}</span>` : ''}</span><span class="num">${weightText(f.grams)}</span></div>
    <div class="track"><i style="width:${Math.max(f.grams / top * 100, .5)}%"></i></div><span class="small soft">${Math.round(f.grams / all * 100) || 'Moins de 1'} % du total, ${count(f.prints, 'impression')}</span></div></div>`).join('')}</div>
    ${list.length > 8 ? `<p class="after"><button data-act="all-filaments">${allFilaments ? 'Voir les 8 premiers' : `Voir les ${list.length} filaments`}</button></p>` : ''}`;
}
function renderStats() {
  const t = stats.total, some = t.done + t.failed + t.unknown || t.grams, r = rate(t), tried = t.done + t.failed;
  const tile = (name, value, note) => `<div class="tile"><span class="small soft">${name}</span><strong>${value}</strong><span class="small soft">${note}</span></div>`;
  setHtml(`<div class="bar"><label>Période<select id="span">${Object.entries(SPANS).sort((a, b) => (b[0] === '12') - (a[0] === '12') || (+a[0] || 99) - (+b[0] || 99)).map(([k, v]) => `<option value="${k}" ${+k === statSpan ? 'selected' : ''}>${v}</option>`).join('')}</select></label></div>
    ${some ? `<div class="tiles">${tile('Filament utilisé', weightText(t.grams), t.lost ? `dont ${weightText(t.lost)} dans des impressions arrêtées ou ratées` : 'aucune perte dans une impression ratée')}
      ${tile('Impressions réussies', r === null ? 'Aucune' : `${r} %`, outcome(t))}
      ${tile('Temps d\'impression', hoursText(t.hours), t.unknown ? 'sans les impressions à la fin non observée' : 'du lancement à la fin')}
      ${tile('Coût', t.cost ? euros(t.cost) : 'Inconnu', t.unpriced_g >= 1 ? `sans ${weightText(t.unpriced_g)} de filament dont le prix manque` : 'filament et électricité')}</div>
    ${tried ? `<div class="outcome" role="img" aria-label="${r} % réussies">${t.done ? `<i class="good" style="flex:${t.done}"></i>` : ''}${t.failed ? `<i class="bad" style="flex:${t.failed}"></i>` : ''}</div>
      <p class="small legend"><span><i class="good"></i>✓ Réussies : ${t.done}</span><span><i class="bad"></i>✕ Arrêtées ou ratées : ${t.failed}</span></p>` : ''}
    ${stats.months.length > 1 && t.grams ? `<h2 class="part">Filament par mois</h2>${monthChart(stats.months)}` : ''}
    ${stats.filaments.length ? `<h2 class="part">Filaments les plus utilisés</h2>${filamentChart(stats.filaments)}` : ''}`
    : '<div class="empty"><p>Aucune impression sur cette période.</p><p class="soft">Les statistiques se remplissent avec l\'historique.</p></div>'}`);
  $('#span').onchange = guard(async e => { statSpan = +e.target.value; allFilaments = false; await loadStats(); });
}
const STATS_ACTIONS = { 'all-filaments': () => { allFilaments = !allFilaments; renderStats(); } };
