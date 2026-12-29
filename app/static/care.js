'use strict';
/* Messages de l'imprimante et carnet d'entretien (alerts.py et care.py). Utilise les outils de app.js, chargé juste après. */
const LEVELS = { error: 'Erreur', warning: 'Avertissement', care: 'Entretien', info: 'Information' };
/* Ce que veut dire la gravité, d'après l'aide de Bambu Lab. */
const ADVICE = {
  error: 'L\'impression s\'arrête ou ne peut pas démarrer. Corrigez la cause avant de relancer.',
  warning: 'L\'impression peut être en pause. Corrigez la cause, puis reprenez depuis l\'imprimante.',
  care: 'L\'impression n\'est pas bloquée. Faites cet entretien dès que possible.',
  info: 'L\'impression n\'est pas bloquée.',
};
const dayText = (at, year) => new Date(at * 1000).toLocaleDateString('fr-FR', { day: 'numeric', month: 'long', ...(year && { year: 'numeric' }) });
const dateTime = at => new Date(at * 1000).toLocaleString('fr-FR', { day: 'numeric', month: 'long', year: 'numeric', hour: '2-digit', minute: '2-digit' });
const helpLink = a => `<a class="button" href="${esc(a.link.url)}" target="_blank" rel="noopener noreferrer">${a.link.exact ? 'Aide Bambu Lab, en anglais' : a.code.length < 10 ? 'Liste des codes Bambu Lab, en anglais' : 'Chercher ce code chez Bambu Lab'}</a>`;
const alertText = a => esc(a.text || 'Message sans explication connue de l\'application.');

function alertsHtml() {
  if (!S.alerts.length) return '';
  const item = a => `<article class="message ${a.level}"><p class="small"><strong>${LEVELS[a.level]}</strong> <span class="num">${a.code}</span></p>
    <p>${alertText(a)}</p><p class="small">${ADVICE[a.level]}</p>
    <div class="row">${helpLink(a)}${a.level === 'care' ? '<button data-tab="care">Voir le carnet d\'entretien</button>' : ''}</div></article>`;
  const [first, ...rest] = S.alerts;
  return `<div class="messages" role="status">${item(first)}${rest.length ? `<details><summary>${rest.length > 1 ? `${rest.length} autres messages` : 'Un autre message'}</summary>${rest.map(item).join('')}</details>` : ''}</div>`;
}

/* ------------------------------------------------------------ journal */
const journal = { alerts: [], more: false, live: '', shown: 0 };
const liveCodes = () => S.alerts.map(a => a.id).join();
async function loadAlerts(more) {
  const page = await api('GET', `/api/alerts?offset=${more ? journal.alerts.length : 0}`);
  journal.alerts = more ? journal.alerts.concat(page.alerts) : page.alerts;
  journal.more = page.more; journal.live = liveCodes(); journal.shown = journal.alerts.length;
  if (tab === 'alerts') renderAlerts();
}
function lasted(a) {
  if (!a.ended_at) return S.alerts.some(x => x.id === a.id) ? 'En cours' : 'Fin non observée';
  const m = Math.round((a.ended_at - a.started_at) / 60);
  return m < 1 ? 'Moins d\'une minute' : m < 60 ? `${m} min` : m < 1440 ? `${Math.floor(m / 60)} h ${m % 60 ? `${m % 60} min` : ''}`.trim() : count(Math.round(m / 1440), 'jour');
}
function renderAlerts() {
  setHtml(`<p class="soft">Les erreurs, avertissements et demandes d'entretien reçus pendant que l'application était connectée à l'imprimante.</p>
    ${journal.alerts.map(a => `<article class="entry ${a.level}"><p class="small"><strong>${LEVELS[a.level]}</strong> <span class="soft">${dateTime(a.started_at)}. ${lasted(a)}.</span></p>
      <p>${alertText(a)}</p>
      <p class="small soft">${a.print ? `Impression : ${esc(a.print)}.` : 'Hors impression.'} Code <span class="num">${a.code}</span></p>${helpLink(a)}</article>`).join('')
      || '<div class="empty"><p>Aucun message de l\'imprimante pour le moment.</p><p class="soft">Ils s\'ajouteront ici tout seuls.</p></div>'}
    ${journal.more ? '<p class="after"><button data-act="more-alerts">Afficher plus</button></p>' : ''}`);
}

/* ------------------------------------------------------------ carnet d'entretien */
let care = null;
async function loadCare() { care = await api('GET', '/api/care'); if (tab === 'care') renderCare(); }
// Heures décimales en « 42 min », « 3 h » ou « 12 h 5 min ». Une durée non nulle affiche au moins 1 min.
const hoursText = h => {
  const m = h > 0 ? Math.max(1, Math.round(h * 60)) : 0, full = Math.floor(m / 60);
  return [full ? `${full.toLocaleString('fr-FR')} h` : '', m % 60 || !full ? `${m % 60} min` : ''].filter(Boolean).join(' ');
};
function when(t) {
  if (t.asked) return 'Demandé par l\'imprimante';
  const n = Math.abs(t.left);
  if (t.unit === 'days') return t.due ? n < 1 ? 'À faire aujourd\'hui' : `En retard de ${count(Math.floor(n), 'jour')}` : `Dans ${count(Math.ceil(n), 'jour')}`;
  if (t.unit === 'hours') return t.due ? 'Limite d\'heures atteinte' : `Dans ${hoursText(n)} d'impression`;
  return t.due ? 'Nombre de bobines atteint' : `Dans environ ${n < 1 ? 'moins d\'une bobine' : count(Math.round(n), 'bobine')}`.replace('environ moins', 'moins');
}
function renderCare() {
  const page = `<a href="${esc(care.source)}" target="_blank" rel="noopener noreferrer">page d'entretien de Bambu Lab</a>`;
  if (!care.tasks.length) {
    return setHtml(`<div class="empty"><p>${care.ready ? 'Les fréquences d\'entretien de ce modèle ne sont pas encore dans l\'application.' : 'Connectez votre imprimante pour ouvrir son carnet d\'entretien.'}</p>
      <p class="soft">En attendant, consultez la ${page}, en anglais.</p>${care.ready ? '' : '<p><button class="main" data-act="settings">Connecter mon imprimante</button></p>'}</div>`);
  }
  setHtml(`<p class="soft">Fréquences conseillées par Bambu Lab pour la ${esc(care.model)}. Le détail des gestes est sur la ${page}, en anglais.</p>
    <div class="tasks">${care.tasks.map(t => `<article class="task${t.due ? ' due' : ''}"><h3>${esc(t.name)}</h3><p class="when">${when(t)}</p>
      <progress max="1" value="${t.due ? 1 : t.used}"></progress>
      <p class="small">${esc(t.how)}</p>
      <p class="small soft">${cap(t.every)}${t.limit ? `, ou toutes les ${hoursText(t.limit)}` : ''}. ${t.done.length ? `Fait le ${dayText(t.done[0].at, true)}` : 'Jamais noté'}, ${hoursText(t.hours)} d'impression depuis.</p>
      <div class="row"><button class="${t.due ? 'main' : ''}" data-act="care-done" data-task="${t.key}">C'est fait</button><button class="link small" data-act="care-more" data-task="${t.key}">Dates et heures</button>${t.supplies.map(supplyLink).join('')}</div></article>`).join('')}</div>
    <p class="small soft after">Le carnet a commencé le ${dayText(care.start, true)}. Il ne sait pas ce qui a été fait avant : notez-le avec « Dates et heures ». Il compte ${hoursText(care.hours)} d'impression${care.first ? ` depuis le ${dayText(care.first, true)}` : ''}, seulement celles que l'application a suivies jusqu'au bout. Une bobine compte pour 1 kg de filament utilisé.</p>
    <p class="small soft">Courroies, chaussette en silicone, buse : à vérifier en cas d'usure, de défaut ou de message de l'imprimante.</p>`);
}
const taskOf = b => care.tasks.find(t => t.key === b.dataset.task);
async function careDone(t, date) {
  await api('POST', `/api/care/${t.key}`, { date });
  await changed(t.asked ? 'Entretien noté. Le message partira quand l\'imprimante ne l\'enverra plus.' : 'Entretien noté');
}
function careDialog(t) {
  const today = new Date(), iso = new Date(today - today.getTimezoneOffset() * 60000).toISOString().slice(0, 10);
  open(`<h2>${esc(t.name)}</h2><form>
    <label class="wide">Rappel aussi toutes les… heures d'impression<input name="hours" type="number" min="1" max="10000" step="1" value="${t.limit || ''}" placeholder="Aucun"><small>Facultatif. Bambu Lab ne donne pas de limite en heures, cette valeur est donc la vôtre. Le rappel arrive à la première limite atteinte.</small></label>
    <label class="wide">Noter un entretien fait un autre jour<input name="date" type="date" max="${iso}"></label>
    ${t.done.length ? `<div class="wide"><p class="small soft">Entretiens notés</p><ul class="printers">${t.done.map(d => `<li><span>${dayText(d.at, true)}</span><button type="button" data-act="care-undo" data-id="${d.id}">Retirer</button></li>`).join('')}</ul></div>` : ''}
    <div class="actions"><button class="main">Enregistrer</button>${cancel}</div></form>`, async f => {
    if (String(t.limit || '') !== f.hours) await api('PUT', `/api/care/${t.key}`, { hours: f.hours });
    if (f.date) return careDone(t, f.date);
    await changed('Rappel enregistré');
  });
}
const CARE_ACTIONS = {
  'more-alerts': () => loadAlerts(true),
  'care-done': b => careDone(taskOf(b)),
  'care-more': b => careDialog(taskOf(b)),
  'care-undo': async b => { await api('DELETE', `/api/care/${b.dataset.id}`); await changed('Entretien retiré'); },
};
