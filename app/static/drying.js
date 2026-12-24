'use strict';
/* Séchage des bobines et humidité mesurée par l'AMS. Utilise les outils de app.js, chargé juste après.
   Températures au four ventilé et besoin de séchage : page de Bambu Lab ci-dessous, relevée en décembre 2026. */
const DRY_PAGE = 'https://wiki.bambulab.com/en/filament-acc/filament/dry-filament';
const DRY = [      // matière, températures, durée, séchage exigé avant emploi
  [/^PLA.*(wood|bois)/i, '55 à 65 °C', '8 h', true], [/^PLA/i, '50 à 60 °C', '8 h', false], [/^(PETG|PCTG)/i, '60 à 70 °C', '8 h', false],
  [/^(ABS|ASA)/i, '75 à 85 °C', '8 h', false], [/^TPU/i, '65 à 75 °C', '8 h', true], [/^PC/i, '75 à 85 °C', '8 h', true],
  [/^(PVA|BVOH)/i, '75 à 85 °C', '8 à 12 h', true], [/^PPA/i, '100 à 130 °C', '8 à 12 h', true], [/^PPS/i, '110 à 140 °C', '8 à 12 h', true],
  [/^(PA|PET)/i, '75 à 85 °C', '8 à 12 h', true],
];
const dryRule = s => { const r = DRY.find(([m]) => m.test(/support/i.test(spoolKind(s)) ? '' : spoolKind(s))); return r ? { heat: r[1], time: r[2], must: r[3] } : null; };
const dryAge = s => s.dried_at ? Math.round((new Date().setHours(0, 0, 0, 0) - new Date(s.dried_at * 1000).setHours(0, 0, 0, 0)) / 864e5) : null;
const dryDue = s => !s.archived && S.dry_days > 0 && s.dried_at && !/^PLA/i.test(s.material) && dryAge(s) > S.dry_days;
const dryText = s => { const n = dryAge(s); return n === null ? 'Aucun séchage noté' : n < 1 ? 'Séchée aujourd\'hui' : `Séchée le ${dayText(s.dried_at, new Date(s.dried_at * 1000).getFullYear() !== new Date().getFullYear())}, il y a ${count(n, 'jour')}`; };
const today = () => { const d = new Date(); return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`; };

/* ------------------------------------------------------------ humidité : mêmes règles que Bambu Studio */
function airOf(u, p) {
  const type = amsType(u, p), a = u.air || {};
  if (type === 2 || type === 5) return null;       // l'AMS lite n'a pas de capteur, mais envoie quand même « 5 »
  const left = a.dry_min > 0 ? `, séchage en cours, encore ${a.dry_min >= 60 ? `${Math.floor(a.dry_min / 60)} h ` : ''}${a.dry_min % 60} min` : '';
  if (type === 1) return a.level ? { text: `Humidité : ${['très élevée', 'élevée', 'moyenne', 'faible', 'très faible'][a.level - 1]}${left}`, bad: a.level < 3 } : null;
  return a.percent ? { text: `Humidité : ${a.percent} %${left}`, bad: a.percent >= 40 } : null;
}
const airHtml = (u, p) => { const a = airOf(u, p); return a ? ` <span class="air ${a.bad ? 'warn' : ''}">${a.text}</span>` : ''; };

/* ------------------------------------------------------------ onglet */
function renderDrying() {
  const p = S.printer, units = p.units.map(u => [u, airOf(u, p)]).filter(([, a]) => a), rank = s => dryDue(s) ? 0 : (dryRule(s) || {}).must ? 1 : /^PLA/i.test(s.material) ? 3 : 2;
  const list = S.spools.filter(s => !s.archived).sort((a, b) => rank(a) - rank(b) || (a.dried_at || 0) - (b.dried_at || 0));
  const row = s => {
    const r = dryRule(s);
    return `<article class="need">${spoolArt(s)}<div><div class="needhead"><strong>${esc(spoolName(s))}</strong></div>
      <p class="small ${dryDue(s) ? 'warn' : 'soft'}">${dryText(s)}${dryDue(s) ? ', à refaire' : ''}.${s.slot !== null ? ` ${esc(slotName(s.slot))}.` : s.location ? ` ${esc(s.location)}.` : ''}</p>
      <p class="small soft">${r ? `${r.must ? '<b>Séchage nécessaire avant d\'imprimer</b>' : 'Séchage conseillé avant d\'imprimer'} : ${r.heat} pendant ${r.time}.` : 'Température à lire sur la notice de la bobine.'}</p>
      <div class="row"><button data-act="dried" data-id="${s.id}" ${dryAge(s) === 0 ? 'disabled' : ''}>Séchée aujourd'hui</button><button class="link small" data-act="dry-date" data-id="${s.id}">Autre date</button></div></div></article>`;
  };
  setHtml(`${units.map(([u, a]) => `<p class="${a.bad ? 'warn' : ''}"><strong>${AMS_NAMES[amsType(u, p)] || 'AMS'}${u.id < 4 ? ` ${'ABCD'[u.id]}` : ''}.</strong> ${a.text}.</p>`).join('')}
    ${units.length ? '<p class="small soft">Mesure envoyée par l\'AMS. Bambu Lab conseille moins de 20 % pour garder un filament sec.</p>' : p.has_ams && p.units.length ? '<p class="small soft">L\'AMS lite ne mesure pas l\'humidité. Avec un AMS qui la mesure, elle s\'affichera ici et dans le schéma de l\'imprimante.</p>' : ''}
    <p class="small soft">Températures conseillées par <a href="${DRY_PAGE}" target="_blank" rel="noopener noreferrer">Bambu Lab pour ses filaments</a>, dans un four ventilé ou un déshydrateur. Pour une autre marque, suivez sa notice.</p>
    <label class="after">Me rappeler le séchage après (jours)<input id="dry-days" inputmode="numeric" value="${S.dry_days || ''}" placeholder="Jamais"><small>Pour tous les filaments sauf le PLA, à partir du dernier séchage noté. Bambu Lab ne donne pas de délai fixe : il dépend de votre rangement.</small></label>
    <div class="after">${list.map(row).join('') || '<div class="empty"><p>Aucune bobine enregistrée pour le moment.</p></div>'}</div>`);
  $('#dry-days').onchange = guard(async e => { await api('PUT', '/api/settings', { dry_days: e.target.value || 0 }); await refresh(); toast('Réglage enregistré'); });
}
async function setDried(id, date) { await api('PATCH', `/api/spools/${id}`, { dried: date }); await changed(date ? 'Séchage noté' : 'Date effacée'); }
function dryDialog(s) {
  open(`<h2>Dernier séchage</h2><p><strong>${esc(spoolName(s))}</strong></p><form><label>Date<input name="date" type="date" max="${today()}" value="${s.dried_at ? new Date(s.dried_at * 1000 - new Date(s.dried_at * 1000).getTimezoneOffset() * 6e4).toISOString().slice(0, 10) : today()}"><small>Laissez vide pour effacer la date.</small></label>
    <div class="actions"><button class="main">Enregistrer</button>${cancel}</div></form>`, f => setDried(s.id, f.date));
}
const DRYING_ACTIONS = { dried: b => setDried(+b.dataset.id, today()), 'dry-date': b => dryDialog(byId(+b.dataset.id)) };
