'use strict';
/* Pièces de rechange et consommables de l'imprimante (parts.py). Utilise les outils de app.js, chargé juste après. */
let parts = null, partsTimer, partWatch = null;
const partView = { words: '', stock: false, only: '' };
const PART_GROUPS = [
  ['use', 'Consommables', 'Lubrifiants, colle, lames, nettoyage : ce qui s\'use ou se termine.'],
  ['extra', 'Buses, plateaux et accessoires', ''],
  ['spare', 'Pièces de l\'imprimante', ''],
  ['ams', 'Pièces de l\'AMS', ''],
];
/* Depuis le carnet d'entretien : article de la boutique -> texte du bouton. */
const SUPPLY = { 'lubricant-oil': 'Trouver l\'huile', 'lubricant-grease': 'Trouver la graisse', 'replacement-filament-cutter': 'Trouver la lame', 'ptfe-tubes': 'Trouver les tubes', 'activated-carbon-air-filter-x1-p1-series': 'Trouver le filtre' };
const supplyLink = key => `<button class="link small" data-act="supply" data-key="${key}">${SUPPLY[key]}</button>`;

async function loadParts(refresh) {
  parts = await api(refresh ? 'POST' : 'GET', refresh ? '/api/parts/refresh' : '/api/parts');
  clearTimeout(partsTimer);
  if (tab !== 'parts') return;
  renderParts();
  if (parts.loading) partsTimer = setTimeout(() => { if (tab === 'parts') loadParts().catch(() => {}); }, 1500);
}
function partOffer(o, mixed) {
  const note = [mixed && `pour ${o.for}`, o.detail && cap(o.detail)].filter(Boolean).join(', '), price = o.price && o.currency === 'EUR' ? euros(o.price) : 'Prix non lu';
  return `<div class="offer"><span class="small"><strong>${price}</strong>${note ? `, ${esc(note)}` : ''}<br>
    <span class="${o.stock ? 'ok' : 'warn'}">${o.stock ? 'En stock en ligne' : `En rupture${o.back ? `, retour prévu le ${new Date(o.back * 1000).toLocaleDateString('fr-FR')}` : ''}`}</span></span>
    <a class="button ${o.stock ? 'main' : ''}" href="${esc(o.url)}" target="_blank" rel="noopener noreferrer">${o.stock ? 'Acheter' : 'Voir'}</a></div>`;
}
function partCard(p) {
  const list = [...p.offers].sort((a, b) => b.stock - a.stock), [first, rest] = [list.slice(0, 2), list.slice(2)];
  const mentions = [...new Set(p.offers.map(o => o.for))], offer = o => partOffer(o, mentions.length > 1);
  const stated = mentions.map(t => /^all series$/i.test(t) ? 'toutes les séries' : /^all ams series$/i.test(t) ? 'tous les AMS' : t).join(', ');
  return `<article class="color part" data-part="${esc(p.offers[0].id)}">${photo(`piece${p.offers[0].id}`, '<i class="dot nophoto"></i>', null, false)}<div><strong>${esc(p.name)}</strong>
    <div class="small soft">${esc(p.title)}</div><div class="small soft">Compatible : ${esc(stated)}</div></div>
    <div class="shop">${first.map(offer).join('')}${rest.length ? `<details><summary class="small">${rest.length > 1 ? `${rest.length} autres versions` : 'Une autre version'}</summary>${rest.map(offer).join('')}</details>` : ''}</div></article>`;
}
function renderParts() {
  if (!$('#part-list')) {
    setHtml(`<div class="bar"><input id="part-words" class="grow" type="search" placeholder="Chercher une pièce, par exemple courroie ou huile" aria-label="Chercher une pièce" value="${esc(partView.words)}">
      <label class="check"><input type="checkbox" id="part-stock" ${partView.stock ? 'checked' : ''}> En stock seulement</label><button data-act="parts-refresh">Actualiser</button></div>
      <div id="part-ams"></div><div id="part-state" role="status"></div><div id="part-list"></div>`);
    $('#part-words').oninput = e => { partView.words = e.target.value; partView.only = ''; listParts(); };
    $('#part-stock').onchange = e => { partView.stock = e.target.checked; listParts(); };
  }
  const model = parts.own ? '' : `<label class="bar">Votre imprimante <select id="part-model"><option value="">Choisir un modèle</option>${parts.models.map(m => `<option ${m === parts.model ? 'selected' : ''}>${esc(m)}</option>`).join('')}</select></label>`;
  const box = $('#part-ams'), html = `${model}${parts.known ? `<div class="pills" role="group" aria-label="Vos AMS"><span class="small soft">Vos AMS :</span>${parts.ams_choices.map(a => `<button type="button" data-act="part-ams" data-ams="${a}" aria-pressed="${parts.ams.includes(a)}">${a}</button>`).join('')}</div>` : ''}`;
  if (box.dataset.html !== html) {
    box.innerHTML = box.dataset.html = html;
    if ($('#part-model')) $('#part-model').onchange = guard(async e => { if (!e.target.value) return; await api('PUT', '/api/parts', { model: e.target.value }); await loadParts(); });
  }
  const w = parts.loading;
  $('#part-state').innerHTML = !parts.known ? `<div class="empty"><p>${parts.model ? `Les pièces de la ${esc(parts.model)} ne sont pas encore connues de l'application.` : 'Choisissez votre modèle pour voir ses pièces.'}</p><p class="soft">Une fois l'imprimante connectée, son modèle est repris tout seul.</p></div>`
    : w ? `<p>Lecture de la boutique Bambu Lab…${w.total ? ` ${w.done} fiches sur ${w.total}` : ''}</p>${w.total ? `<progress max="${w.total}" value="${w.done}"></progress>` : ''}`
    : parts.failed ? `<p class="warn">Une partie de la boutique n'a pas pu être lue.${parts.items.length ? ' La liste peut être incomplète ou ancienne.' : ' Vérifiez la connexion Internet, puis réessayez dans quelques minutes.'}</p>` : '';
  listParts();
}
function listParts() {
  if (!parts.known) return $('#part-list').innerHTML = '';
  const want = plain(partView.words).split(/\s+/).filter(Boolean);
  const found = parts.items.filter(p => (!partView.only || p.key === partView.only) && (!partView.stock || p.offers.some(o => o.stock)) && want.every(x => plain(`${p.name} ${p.title}`).includes(x)));
  const open = new Set([...document.querySelectorAll('.part details[open]')].map(x => x.closest('.part').dataset.part));
  $('#part-list').innerHTML = (partView.only ? '<p><button data-act="parts-all">Voir toutes les pièces</button></p>' : '')
    + (PART_GROUPS.map(([key, name, help]) => {
      const list = found.filter(p => p.group === key).sort((a, b) => a.name.localeCompare(b.name, 'fr'));
      return list.length ? `<section class="range"><h2>${name}${key === 'spare' ? ` ${esc(parts.model)}` : ''} <span class="small soft">${list.length}</span></h2>${help ? `<p class="soft small">${help}</p>` : ''}<div class="spools">${list.map(partCard).join('')}</div></section>` : '';
    }).join('') || (parts.loading || parts.failed && !parts.items.length ? '' : `<div class="empty"><p>${partView.only ? 'Bambu Lab n\'indique pas cet article pour votre modèle.' : 'Aucun article ne correspond.'}</p></div>`))
    + `<p class="small soft">Seuls les articles que Bambu Lab indique compatibles avec ${esc([parts.model, ...parts.ams].join(', '))} sont affichés. Une pièce absente n'est pas vendue sur la boutique, ou sa compatibilité n'y est pas précisée. <a href="${esc(parts.url)}" target="_blank" rel="noopener noreferrer">Voir la page de Bambu Lab</a>${parts.at ? `. Prix et stock lus le ${new Date(parts.at * 1000).toLocaleString('fr-FR', { dateStyle: 'short', timeStyle: 'short' })}` : ''}.</p>`;
  document.querySelectorAll('.part').forEach(x => { if (open.has(x.dataset.part) && x.querySelector('details')) x.querySelector('details').open = true; });
  if (partWatch) partWatch.disconnect();        // une photo n'est demandée que lorsque l'article apparaît à l'écran
  partWatch = new IntersectionObserver(seen => { const next = seen.filter(x => x.isIntersecting).map(x => { partWatch.unobserve(x.target); return `piece${x.target.dataset.part}`; }); if (next.length) askPhotos(next); }, { rootMargin: '300px' });
  document.querySelectorAll('.part').forEach(x => partWatch.observe(x));
}
const PARTS_ACTIONS = {
  'parts-refresh': async () => { await loadParts(true); if (!parts.loading) toast('Prix et stock déjà lus il y a moins de 10 minutes'); },
  'parts-all': () => { partView.only = ''; listParts(); },
  'part-ams': async b => {
    const a = b.dataset.ams, ams = parts.ams.includes(a) ? parts.ams.filter(x => x !== a) : [...parts.ams, a];
    await api('PUT', '/api/parts', { ams }); await loadParts();
  },
  supply: async b => { Object.assign(partView, { only: b.dataset.key, words: '', stock: false }); await show('parts'); },
};
