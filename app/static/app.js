'use strict';
const $ = (q, root = document) => root.querySelector(q);
const esc = v => String(v ?? '').replace(/[&<>"']/g, c => `&#${c.charCodeAt(0)};`);
const grams = v => `${Math.round(v).toLocaleString('fr-FR')} g`;
const grams1 = v => `${(+v).toLocaleString('fr-FR', { maximumFractionDigits: 1 })} g`;
/* Part restante. Une bobine entamée n'affiche ni 100 % ni 0 % par simple arrondi. */
const percent = s => {
  const p = Math.min(Math.max(s.remaining_g / s.initial_g * 100, 0), 100);
  return `${p > 0 && p < 1 ? 'moins de 1' : p > 99 && p < 100 ? 99 : Math.round(p)} %`;
};
const level = s => { const p = Math.round(s.remaining_g / s.initial_g * 100); return p > 50 ? 'high' : p >= 25 ? 'half' : p >= 10 ? 'low' : 'end'; };
const euros = v => v.toLocaleString('fr-FR', { style: 'currency', currency: 'EUR' });
const color = v => /^[0-9A-Fa-f]{6}$/.test(v || '') ? `#${v}` : '#888888';
const cap = t => t[0].toUpperCase() + t.slice(1);
// Numéros d'emplacement : voir tracker.py. Lettre de l'AMS et position, comme sur l'écran de l'imprimante.
function slotName(s) {
  const p = S.printer, rack = p.slots.some(x => x.slot >= 28 && x.slot < 44);
  if (s >= 247) return !p.dual ? 'Bobine externe' : rack ? `Bobine externe, buse ${256 - s}` : `Bobine externe ${p.nozzles[s]}`;
  if (s >= 28) return `${s >= 37 ? 'AMS 3P' : 'AMS 3H'}, emplacement ${slotCode(s)}`;
  if (s >= 24) return `AMS lite, emplacement ${slotCode(s)}`;
  return s >= 16 ? `AMS HT ${s - 15}` : `Emplacement ${slotCode(s)}`;
}
const slotCode = s => s >= 247 ? S.printer.dual && s >= 254 && !S.printer.units.some(u => u.id === 32 || u.id === 33) ? `Ext ${cap(S.printer.nozzles[s])[0]}` : 'Ext' : s >= 37 ? s - 36 : s >= 28 ? s - 27 : s >= 24 ? s - 23 : s >= 16 ? `HT${s - 15}` : 'ABCD'[s >> 2] + (s % 4 + 1);
const spoolKind = s => [s.material, s.variant].filter(Boolean).join(' ');
const spoolColor = s => [s.color_name, s.color_code && `(${s.color_code})`].filter(Boolean).join(' ');
const spoolName = s => [spoolKind(s), spoolColor(s)].filter(Boolean).join(' ');
const PRINT_STATUS = { done: 'Terminée', failed: 'Arrêtée ou ratée', unknown: 'Fin non observée', manual: 'Ajout manuel' };
const MATERIALS = ['PLA', 'PLA-CF', 'PETG', 'PETG-CF', 'TPU', 'ABS', 'ASA', 'PVA', 'PA', 'PC'];

let S = null, tab = 'spools', history = { prints: [], more: false };
let filter = '', showArchived = false;

/* Ouverte depuis DSM (et donc par QuickConnect), la page passe par api.cgi, qui vérifie la session DSM. */
const DSM = location.pathname.startsWith('/webman/3rdparty/');
/* Versions Windows et Mac : la page est servie par l'ordinateur lui-même. */
const onPC = () => S && S.machine !== 'NAS', onMac = () => S && S.machine === 'Mac';
/* Après une mise à jour, le navigateur peut garder l'ancienne page, ou la fenêtre être restée ouverte.
   La page connaît sa version par l'adresse de ce script ; si le serveur en a une autre, elle se recharge
   à une adresse nouvelle, donc jamais gardée en mémoire. Une seule fois par version, pour ne pas tourner en rond. */
const PAGE_VERSION = new URL(document.currentScript.src).searchParams.get('v');
function outdated() {
  const here = new URL(location.href);
  if (!DSM || !PAGE_VERSION || !S || !S.version || S.version === PAGE_VERSION || here.searchParams.get('v') === S.version) return false;
  here.searchParams.set('v', S.version);
  location.replace(here);
  return true;
}
let synoToken = '';
const link = (url, method) => !DSM ? url
  : `api.cgi?p=${encodeURIComponent(url)}${method ? `&m=${method}` : ''}${synoToken ? `&SynoToken=${encodeURIComponent(synoToken)}` : ''}`;
class NoSession extends Error {}
class Locked extends Error {}       // cet appareil n'a pas encore donné le code d'accès de l'imprimante

async function findToken() {
  synoToken = new URLSearchParams(location.search).get('SynoToken') || '';
  for (const w of [window.opener, window.parent]) {
    try { synoToken = synoToken || w.SYNO.SDS.Session.SynoToken || ''; } catch { /* fenêtre absente ou étrangère */ }
  }
  try {
    const session = await (await fetch('/webman/login.cgi', { cache: 'no-store' })).json();
    synoToken = session.SynoToken || synoToken;
  } catch { /* pas de jeton : la session peut suffire */ }
}

async function api(method, url, body) {
  const send = () => fetch(link(url, method === 'GET' ? '' : method), method === 'GET' ? {} : {
    method: DSM ? 'POST' : method, headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body || {}) });
  let res = await send();
  if (DSM) {
    let data = await res.json();
    if (data._status === 401) { await findToken(); res = await send(); data = await res.json(); }
    if (data._status === 401) throw new NoSession(data._error);
    if (data._status === 423) throw new Locked(data._error);
    if (data._error) throw new Error(data._error);
    return data;
  }
  if (res.status === 423) throw new Locked(await res.text());
  if (!res.ok) throw new Error((await res.text()).slice(0, 200) || 'Erreur du serveur');
  return res.json();
}
/* Même chose pour un fichier : renvoie son contenu, à lire au fur et à mesure. */
async function fetchFile(url) {
  const send = () => fetch(link(url), { cache: 'no-store' });
  const problem = async r => DSM && /json/.test(r.headers.get('Content-Type') || '') ? r.json() : r.ok ? null : { _error: (await r.text()).slice(0, 200) };
  let res = await send(), error = await problem(res);
  if (error && error._status === 401) { await findToken(); res = await send(); error = await problem(res); }
  if (error) throw error._status === 401 ? new NoSession(error._error) : new Error(error._error || 'Erreur du serveur');
  return res;
}
let toastTimer;
function toast(text) {
  const t = $('#toast');
  t.textContent = text; t.classList.add('show');
  clearTimeout(toastTimer); toastTimer = setTimeout(() => t.classList.remove('show'), 3500);
}

/* La bobine vue de côté : l'anneau de filament s'amincit comme sur la vraie. */
function disc(hex, ratio) {
  const flange = 46, core = 17;
  if (ratio === null) return `<svg viewBox="0 0 100 100" aria-hidden="true"><circle cx="50" cy="50" r="${flange - 1}" fill="none" stroke="var(--line)" stroke-width="2" stroke-dasharray="5 5"/></svg>`;
  const r = Math.min(Math.max(ratio, 0), 1);
  const outer = Math.sqrt(core ** 2 + r * ((flange - 4) ** 2 - core ** 2));   // surface proportionnelle au poids
  return `<svg viewBox="0 0 100 100" aria-hidden="true"><circle cx="50" cy="50" r="${flange}" fill="var(--flange)"/>
    <circle cx="50" cy="50" r="${outer}" fill="${color(hex)}" stroke="rgb(0 0 0/.25)" stroke-width="1"/>
    ${[.3, .6, .85].filter(() => r > .08).map(k => `<circle cx="50" cy="50" r="${core + (outer - core) * k}" fill="none" stroke="rgb(128 128 128/.35)" stroke-width=".8"/>`).join('')}
    <circle cx="50" cy="50" r="${core}" fill="var(--flange)"/><circle cx="50" cy="50" r="9" fill="var(--panel)"/></svg>`;
}
const spoolDisc = s => disc(s.color_hex, s.remaining_g / s.initial_g);

/* Photo officielle de la couleur, comme sur la boutique Bambu ; sans photo, le dessin prévu reste affiché. */
const photos = {};          // code -> adresse de l'image, ou null si la boutique n'en a pas
const wanted = new Set();
let photoTimer;
function askPhotos(codes) {
  codes.filter(c => !(c in photos)).forEach(c => wanted.add(c));
  clearTimeout(photoTimer); if (wanted.size) photoTimer = setTimeout(loadPhotos, 60);
}
function photo(code, fallback, level = null, ask = true) {
  if (!code) return fallback;
  if (ask) askPhotos([code]);
  return `<span class="art" data-photo="${esc(code)}"${level === null ? '' : ` data-level style="--level:${Math.round(Math.min(Math.max(level, 0), 1) * 100)}%"`}>${photos[code] ? photoHtml(code) : fallback}</span>`;
}
const photoHtml = code => `<img src="${photos[code]}" alt=""><i></i>`;
async function loadPhotos() {
  while (wanted.size) {
    const codes = [...wanted].slice(0, 40);
    codes.forEach(c => { wanted.delete(c); photos[c] = null; });
    let found;
    try { found = await api('GET', `/api/photos?codes=${codes.join(',')}`); } catch { continue; }
    for (const [code, p] of Object.entries(found))
      if (p) photos[code] = URL.createObjectURL(new Blob([Uint8Array.from(atob(p.data), c => c.charCodeAt(0))], { type: p.type }));
    document.querySelectorAll('[data-photo]').forEach(x => { if (codes.includes(x.dataset.photo) && photos[x.dataset.photo]) x.innerHTML = photoHtml(x.dataset.photo); });
  }
}
const spoolArt = s => photo(s.color_code, spoolDisc(s), s.remaining_g / s.initial_g);
const byId = id => S.spools.find(s => s.id === id);

/* ------------------------------------------------------------ imprimante */
function renderPrinter() {
  const p = S.printer, box = $('#printer');
  const label = { unconfigured: 'Imprimante à configurer', connecting: 'Connexion…', waiting: 'En attente de données',
    offline: 'Imprimante injoignable', refused: 'Code d\'accès refusé',
    online: { RUNNING: 'Impression en cours', PAUSE: 'En pause', PREPARE: 'Préparation', SLICING: 'Préparation' }[p.gcode_state] || 'Imprimante prête' }[p.status];
  const n = S.actions.length;
  $('#alert').hidden = !n;
  $('#gear').title = n ? `Réglages. À faire : ${S.actions.map(a => a.text).join(' ')}` : 'Réglages';
  $('#gear').setAttribute('aria-label', n ? 'Réglages, une action est requise' : 'Réglages');
  $('#todo').hidden = !S.todo; $('#todo').textContent = S.todo;
  $('#todo').title = 'Impressions à compléter';
  const buy = S.shopping.filter(m => m.missing).length;
  $('#to-buy').hidden = !buy; $('#to-buy').textContent = buy; $('#to-buy').title = 'Filaments à racheter';
  $('#care-due').hidden = !S.care; $('#care-due').textContent = S.care; $('#care-due').title = 'Entretiens à faire';

  const state = `<p class="status ${p.status}"><i></i><span>${label}</span></p>`;
  const nobody = p.status === 'unconfigured';
  $('h1').textContent = tab === 'settings' ? 'Réglages' : 'Statut de l\'imprimante';
  box.hidden = tab === 'settings';
  let html = alertsHtml() + `<div class="machine">${machine(p.frame)}<div><strong>${p.model ? `Bambu Lab ${esc(p.model)}` : nobody ? 'Aucune imprimante connectée' : 'Imprimante Bambu Lab'}</strong>
    ${nobody ? '<p class="small soft">Une fois connectée, son modèle, ses bobines et l\'impression en cours s\'affichent ici.</p><button class="main" data-act="settings">Connecter mon imprimante</button>' : state}</div>
    ${nobody ? '' : `<div class="reread"><button data-act="reread" aria-label="Actualiser l'état de l'imprimante"><svg viewBox="0 0 24 24" aria-hidden="true"><path d="M20 11a8 8 0 1 0-2.3 6.3M20 4v7h-7"/></svg><span>Actualiser</span></button><span id="read-at" class="small soft num"></span></div>`}</div>`;
  if (!nobody || p.slots.some(sl => sl.spool_id)) html += diagram(p) + commands() + watchHtml();

  const a = S.active, online = p.status === 'online';
  if (!a && online) html += stageHtml(p.stage);        // calibration lancée depuis l'imprimante
  if (a) {
    const left = p.remaining_min ? `, encore ${p.remaining_min >= 60 ? `${Math.floor(p.remaining_min / 60)} h ` : ''}${p.remaining_min % 60} min` : '';
    html += `<div class="job">${a.has_cover ? `<img src="${esc(link(`/covers/${a.id}.png`))}" alt="">` : ''}<div><h3>${esc(a.name)}</h3>${online ? stageHtml(p.stage) : ''}
      <progress max="100" value="${a.progress}"></progress>
      <span class="small soft num">${Math.round(a.progress)} %${left}</span>
      ${a.usages.map(u => `<div class="use"><i class="dot" style="background:${color(u.color_hex)}"></i><span>${esc(u.spool_id ? spoolName(byId(u.spool_id)) : `${u.material}, bobine à préciser`)}</span><span class="num">${grams1(u.planned_g)}</span></div>`).join('')
        || `<div class="small soft">${esc(a.note || 'Lecture du poids prévu…')}</div>${a.note && !a.has_data ? `<button class="link small" data-act="attach-sliced" data-print="${a.id}">Joindre le fichier découpé</button>` : ''}`}${costLine(a, true)}</div></div>`;
    for (const s of S.spools.filter(s => s.reserved_g > s.remaining_g))
      html += `<p class="notice">Il reste ${grams(s.remaining_g)} de ${esc(spoolName(s))} et l'impression en demande ${grams(s.reserved_g)}.${esc(relief(s))}</p>`;
  }
  if (box.dataset.html !== html) { box.innerHTML = html; box.dataset.html = html; keepCamera(); }
  drawPaths();
  if ($('#read-at')) {        // hors du reste : il change à chaque message
    const at = p.read_at && new Date(p.read_at * 1000), today = at && at.toDateString() === new Date().toDateString();
    $('#read-at').textContent = at ? `Lu ${today ? 'à' : `le ${at.toLocaleDateString('fr-FR', { day: 'numeric', month: 'short' })} à`} ${at.toLocaleTimeString('fr-FR')}` : 'Pas encore lu';
  }
  if ($('#need')) $('#need').textContent = p.need;
  showMode();
  if ($('#printer-state')) $('#printer-state').innerHTML = p.status === 'unconfigured' ? '' : `${state}${p.model ? `<p class="small soft">Modèle : ${esc(p.model)}. Les réglages ci-dessous lui sont adaptés.</p>` : ''}${p.detail && !S.actions.some(a => a.text === p.detail) ? `<p class="small soft">${esc(p.detail)}</p>` : ''}`;
  renderActions();
}

/* Étape en cours, et étapes de préparation avant la première couche. Voir stages.py. */
function stageHtml(t) {
  if (!t || !t.now) return '';
  const where = t.plan.length ? `étape ${t.at + 1} sur ${t.plan.length}` : t.layer ? `couche ${t.layer} sur ${t.layers}` : '';
  return `<p class="stage"><strong>${esc(t.now)}</strong>${where ? `<span class="small soft num">${where}</span>` : ''}</p>${t.plan.length
    ? `<ol class="stages">${t.plan.map((name, i) => `<li class="${i < t.at ? 'past' : i === t.at ? 'now' : ''}"${i === t.at ? ' aria-current="step"' : ''}>${esc(name)}</li>`).join('')}</ol>` : ''}`;
}

/* ------------------------------------------------------------ schéma : bobines, tracés et buses */
const machine = frame => `<svg class="machine-art" viewBox="0 0 80 80" aria-hidden="true">${frame === 'open'
  ? '<path d="M14 70h52M20 70v-7h40v7M18 57h44M40 57v6M24 57V14h32v43M24 30h32"/><rect class="head" x="34" y="25" width="12" height="13" rx="2"/><path d="m38 38 2 5 2-5"/>'
  : '<rect x="13" y="9" width="54" height="62" rx="5"/><rect x="20" y="22" width="40" height="42" rx="3"/><path d="M20 15h14M24 56h32M20 32h40"/><rect class="head" x="34" y="27" width="12" height="13" rx="2"/><path d="m38 40 2 5 2-5"/>'}</svg>`;

/* Bobine vue de côté : le filament enroulé diminue avec ce qu'il reste. */
function reel(hex, ratio, text) {
  if (ratio === null) return `<svg class="reel none" viewBox="0 0 64 76" aria-hidden="true"><rect x="8" y="4" width="48" height="68" rx="9"/></svg>`;
  const c = color(hex), n = parseInt(c.slice(1), 16), light = (n >> 16) * .3 + (n >> 8 & 255) * .59 + (n & 255) * .11 > 140;
  const h = 30 + 32 * Math.min(Math.max(ratio, 0), 1);
  return `<svg class="reel" viewBox="0 0 64 76" aria-hidden="true"><rect class="hub" x="14" y="25" width="36" height="26"/>
    <rect class="wound" x="13" y="${38 - h / 2}" width="38" height="${h}" rx="3" fill="${c}"/>
    <rect class="side" x="5" y="3" width="10" height="70" rx="5"/><rect class="side" x="49" y="3" width="10" height="70" rx="5"/>
    <text x="32" y="42" fill="${light ? '#14201c' : '#fff'}" ${text.length > 3 ? 'textLength="30" lengthAdjust="spacingAndGlyphs"' : ''}>${esc(text)}</text></svg>`;
}

const AMS_NAMES = { 1: 'AMS', 2: 'AMS lite', 3: 'AMS 2 Pro', 4: 'AMS HT', 5: 'AMS lite', 6: 'AMS 3H', 7: 'AMS 3P' };
const amsType = (u, p) => u.id >= 128 ? 4 : u.id === 33 ? 7 : u.id === 32 ? 6 : u.id === 16 ? 5 : u.type || (p.lite ? 2 : 1);

function diagram(p) {
  const live = p.status === 'online' ? p.active : [];
  const slot = (no, nozzle) => {
    const sl = p.slots.find(x => x.slot === no), s = byId(sl.spool_id), on = live.includes(no);
    let art, title, sub = '', line = '', full = '';
    if (s) {
      art = reel(s.color_hex, s.remaining_g / s.initial_g, s.material); title = spoolKind(s); line = s.color_name; full = spoolName(s);
      sub = `<span class="num ${s.remaining_g < S.low_g ? 'warn' : 'soft'}">${`${percent(s)},|${grams(s.remaining_g)}`.replace(/ /g, '\u00a0').replace('|', ' ')}</span>`;
    } else if (sl.present) {
      art = reel(sl.color, 1, sl.material || '?'); title = sl.variant || sl.material || 'Bobine inconnue';
      sub = `<span class="warn">${sl.tag ? 'Nouvelle bobine' : 'Quelle bobine ?'}</span>`;
    } else { art = reel('', null); title = no >= 247 ? 'Aucune' : 'Vide'; }
    const hex = s ? s.color_hex : sl.color;
    return `<button class="slot${on ? ' on' : ''}" data-act="slot" data-slot="${no}" data-nozzle="${nozzle ?? ''}" data-color="${s || sl.present ? color(hex) : ''}" title="${esc(`${slotName(no)}${full ? ` : ${full}` : ''}${on ? ', engagée dans la buse' : ''}`)}">
      <b class="code">${slotCode(no)}</b><strong>${esc(title)}</strong>${line ? `<span class="line">${esc(line)}</span>` : ''}${sub}${on ? '<span class="sr">Engagée dans la buse</span>' : ''}${art}</button>`;
  };
  const several = p.units.filter(u => u.id < 4).length > 1;
  const panels = p.units.map(u => {
    const type = amsType(u, p);
    return `<div class="unit ${type === 2 || type === 5 ? 'lite' : type === 4 ? 'single' : type > 5 ? 'many' : ''}"><h3>${AMS_NAMES[type] || 'AMS'}${several && u.id < 4 ? ` ${'ABCD'[u.id]}` : ''}${airHtml(u, p)}</h3><div class="reels">${u.slots.map(no => slot(no, u.nozzle)).join('')}</div></div>`;
  });
  const builtIn = p.units.some(u => u.id === 32 || u.id === 33), two = p.dual && !builtIn;
  const outside = p.slots.filter(sl => sl.slot >= 247).map(sl => sl.slot);
  if (outside.length) panels.push(`<div class="unit ${outside.length > 1 ? 'pairs' : 'single'}"><h3>${outside.length > 1 ? 'Bobines externes' : 'Bobine externe'}</h3><div class="reels">${outside.map(no => slot(no, two ? 255 - no : null)).join('')}</div></div>`);
  const nozzle = (id, name) => `<div class="nozzle" data-id="${id}"><svg viewBox="0 0 34 40" aria-hidden="true"><rect x="4" y="2" width="26" height="24" rx="5"/><path d="M11 26h12l-4 10h-4z"/><circle cx="17" cy="14" r="5"/></svg><span class="small soft">${name}</span></div>`;
  return `<div class="diagram"><svg class="paths" aria-hidden="true"></svg><div class="units">${panels.join('')}</div>
    <div class="nozzles">${two ? nozzle(1, `Buse ${esc(p.nozzles[254])}`) + nozzle(0, `Buse ${esc(p.nozzles[255])}`) : nozzle(0, 'Buse')}</div></div>`;
}

/* Les tracés suivent la position réelle des bobines : la mise en page change avec le modèle et la largeur de l'écran. */
function drawPaths() {
  const root = $('.diagram');
  if (!root || !root.offsetWidth) return;
  const origin = root.getBoundingClientRect(), svg = $('.paths', root);
  const at = el => { const r = el.getBoundingClientRect(); return { x: r.left - origin.left + r.width / 2, left: r.left - origin.left, right: r.right - origin.left, top: r.top - origin.top, bottom: r.bottom - origin.top }; };
  const units = [...root.querySelectorAll('.unit')], heads = [...root.querySelectorAll('.nozzle')];
  const floor = Math.max(...units.map(u => at(u).bottom)), first = at($('svg', heads[0]));
  const thin = [], thick = [];
  for (const h of heads) h.style.color = '';
  for (const unit of units) {
    const u = at(unit), slots = [...unit.querySelectorAll('.slot')];
    for (const el of slots) {
      const reelBox = at($('.reel', el)), id = el.dataset.nozzle, on = el.classList.contains('on');
      const head = heads.find(h => h.dataset.id === id);
      // Un AMS relié aux deux buses, ou dont on ignore la buse : le tracé s'arrête entre les deux.
      const end = head || heads.length === 1 ? at($('svg', head || heads[0])) : { x: (first.x + at($('svg', heads[1])).x) / 2, top: first.top - 2 };
      const bus = floor + (id === '0' && heads.length > 1 ? 20 : 12), trunk = slots.length > 1 ? u.right - 11 : reelBox.x;
      const points = [[reelBox.x, reelBox.bottom - 4]];
      if (slots.length > 1) points.push([reelBox.x, reelBox.bottom + 9], [trunk, reelBox.bottom + 9]);
      if (u.bottom < floor - 4) points.push([trunk, u.bottom + 9], [origin.width - 5, u.bottom + 9], [origin.width - 5, bus]);
      else points.push([trunk, bus]);
      points.push([end.x, bus], [end.x, end.top + (heads.length === 1 || head ? 3 : 0)]);
      const d = `M${points.map(p => p.map(v => v.toFixed(1)).join(' ')).join('L')}`;
      if (!on) { thin.push(`<path class="thin" d="${d}"/>`); continue; }
      thick.push(`<path class="edge" d="${d}"/><path class="full" d="${d}" stroke="${el.dataset.color || 'currentColor'}"/>`);
      if (head || heads.length === 1) (head || heads[0]).style.color = el.dataset.color;
    }
  }
  svg.innerHTML = thin.join('') + thick.join('');
}
new ResizeObserver(drawPaths).observe($('#printer'));

/* ------------------------------------------------------------ commandes, en mode LAN seulement */
function commands() {
  const c = S.control, can = a => c.can.includes(a);
  if (c.mode !== 'lan' || S.printer.status !== 'online') return '';
  if (c.accepted === false) return '<p class="notice">L\'imprimante refuse les commandes : son mode développeur n\'est pas activé. Voyez comment faire dans les réglages, derrière la roue dentée.</p>';
  if (c.busy) return '<p class="commands small soft">Changement de filament en cours…</p>';
  const b = (action, text, extra = '') => `<button data-act="control" data-do="${action}" ${extra}>${text}</button>`;
  const printing = can('stop');
  return `<div class="commands">${printing ? `${can('pause') ? b('pause', 'Pause') : ''}${can('resume') ? b('resume', 'Reprendre', 'class="main"') : ''}${b('stop', 'Arrêter l\'impression', 'class="danger"')}`
    : b('load', 'Charger', can('load') ? '' : 'disabled') + b('unload', 'Décharger', can('unload') ? '' : 'disabled')}
    ${c.refill === null ? '' : `<button data-act="control" data-do="refill" role="switch" aria-checked="${c.refill}" title="Continue avec une bobine identique quand la première est vide">Recharge automatique : ${c.refill ? 'oui' : 'non'}</button>`}</div>`;
}

const KEY = 'filaments-commandes';
const savedToken = () => { try { return localStorage.getItem(KEY) || ''; } catch { return savedToken.value || ''; } };
/* Exécute run(jeton). Si l'appareil n'est pas encore autorisé, demande d'abord le code d'accès. */
async function withToken(run) {
  try { return await run(savedToken()); } catch (x) { if (!(x instanceof Locked)) throw x; }
  open(`<h2>Code d'accès de l'imprimante</h2><form><p class="wide">Il protège votre imprimante : seul un appareil qui le connaît peut la commander et voir sa caméra. Il est demandé une fois sur cet appareil.</p>
    <label class="wide">Code d'accès<input name="code" type="password" autocomplete="off" required></label><div class="actions"><button class="main">Continuer</button>${cancel}</div></form>`, async f => {
    const { token } = await api('POST', '/api/control/unlock', { code: f.code });
    savedToken.value = token;
    try { localStorage.setItem(KEY, token); } catch { /* navigation privée : redemandé la prochaine fois */ }
    $('#dialog').close();
    await run(token);
  });
}
function send(action, more = {}) {
  return withToken(async token => {
    toast('Commande envoyée…');
    const r = await api('POST', '/api/control', { action, token, ...more });
    if ($('#dialog').open) $('#dialog').close();
    toast(r.message || 'L\'imprimante a accepté la commande');
    await refresh();
    return r;
  });
}
function control(action) {
  const c = S.control, heat = 'La buse va chauffer. Vérifiez que personne n\'a les mains dans l\'imprimante.';
  const name = no => { const sl = S.printer.slots.find(x => x.slot === no), s = byId(sl.spool_id); return s ? spoolName(s) : sl.variant || sl.material || 'bobine inconnue'; };
  if (action === 'pause') return send('pause');
  if (action === 'refill') return send('refill', { on: !c.refill });
  if (action === 'resume') return confirmBox('Reprendre l\'impression ?', 'L\'imprimante va chauffer et bouger. Vérifiez que personne n\'a les mains dedans.', 'Reprendre', () => send('resume'));
  if (action === 'stop') return confirmBox('Arrêter l\'impression ?', 'L\'impression est abandonnée et ne pourra pas être reprise.', 'Arrêter définitivement', () => send('stop'));
  const list = c[action], verb = action === 'load' ? 'Charger' : 'Décharger';
  if (action === 'unload' && list.length === 1) return confirmBox('Décharger le filament ?', `${slotName(list[0])}, ${name(list[0])}. ${heat}`, verb, () => send('unload', { slot: list[0] }));
  open(`<h2>${verb} quelle bobine ?</h2><form><p class="wide">${heat}${action === 'load' && c.unload.length ? ' Le filament engagé sera retiré avant.' : ''}</p>
    <div class="choices wide">${list.map((no, i) => `<label class="check"><input type="radio" name="slot" value="${no}" ${i ? '' : 'checked'}><span>${esc(slotName(no))}<small>${esc(name(no))}</small></span></label>`).join('')}</div>
    <div class="actions"><button class="main">${verb}</button>${cancel}</div></form>`, f => send(action, { slot: +f.slot }));
}
function showMode() {
  const box = $('#mode'), c = S.control;
  if (!box || box.dataset.view === JSON.stringify([c.mode, c.accepted, c.can.includes('check')])) return;
  box.dataset.view = JSON.stringify([c.mode, c.accepted, c.can.includes('check')]);
  const state = { true: '<span class="ok">L\'imprimante accepte les commandes.</span>', false: '<span class="warn">L\'imprimante refuse les commandes : son mode développeur n\'est pas activé.</span>', null: 'On ne sait pas encore si l\'imprimante accepte les commandes.' }[c.accepted];
  box.innerHTML = `<label class="check"><input type="radio" name="mode" value="cloud" ${c.mode === 'lan' ? '' : 'checked'}><span>Cloud<small>L'application suit les impressions et ne commande que la lumière. Bambu Handy et l'envoi par le cloud continuent de fonctionner.</small></span></label>
    <label class="check"><input type="radio" name="mode" value="lan" ${c.mode === 'lan' ? 'checked' : ''}><span>LAN, avec commandes<small>Pause, reprise, arrêt, chargement et déchargement depuis l'application. Bambu Handy et le cloud ne fonctionnent plus avec cette imprimante.</small></span></label>
    ${c.mode === 'lan' ? `<p id="accepted" role="status">${state}</p><p><button data-act="control-check" ${c.can.includes('check') ? '' : 'disabled'}>Vérifier les commandes</button></p>` : ''}
    <details ${c.mode === 'lan' && c.accepted !== true ? 'open' : ''}><summary>Activer le mode LAN sur l'imprimante</summary><p class="small">Ce choix ne change rien sur l'imprimante : il faut aussi le faire sur son écran.</p>
      <ol class="small"><li>Sur l'écran de l'imprimante, ouvrez les réglages, puis la page du réseau (WLAN).</li><li>Activez le <strong>mode LAN uniquement</strong>, puis redémarrez l'imprimante.</li><li>Revenez sur cette page et activez le <strong>mode développeur</strong>. S'il n'apparaît pas, mettez l'imprimante à jour.</li><li>Le code d'accès a pu changer : recopiez-le ci-dessus.</li></ol>
      <p class="small soft">En mode développeur, l'imprimante obéit à tout appareil de votre réseau qui connaît son code d'accès. Pour revenir en arrière, désactivez le mode LAN sur son écran.</p></details>`;
}
async function setMode(mode) {
  try {
    const save = async token => { await api('PUT', '/api/settings', { mode, token }); await refresh(); toast(mode === 'lan' ? 'Mode LAN : commandes activées' : 'Mode Cloud : seule la lumière se commande'); };
    await (mode === 'lan' ? withToken(save) : save(''));
  } finally { if ($('#mode')) { $('#mode').dataset.view = ''; showMode(); } }
}

/* ------------------------------------------------------------ onglets */
function setHtml(html) {
  const view = $('#view');
  if (view.dataset.html !== html) { view.innerHTML = html; view.dataset.html = html; }
}

/* Filtres de « Mes bobines ». scanned : ce que le dernier scan a reconnu, ou { code } seul s'il est inconnu. */
let stock = { color: '', kind: '', format: '' }, scanned = null;
const filtered = () => !!(stock.color || stock.kind || stock.format || scanned || filter);
function stockOptions(live) {
  const n = list => ` (${list.length})`, kinds = Stock.byKind(live).map(k => k.name).sort((a, b) => a.localeCompare(b, 'fr'));
  const several = [...new Set(live.map(s => s.material))].filter(m => new Set(live.filter(s => s.material === m).map(Stock.kind)).size > 1);
  const colors = [...new Set([...live.map(Stock.family), stock.color].filter(Boolean))].sort((a, b) => a.localeCompare(b, 'fr'));
  const options = (key, all, list) => `<option value="">${all}</option>${list.map(([v, name]) => `<option value="${esc(v)}" ${stock[key] === v ? 'selected' : ''}>${esc(name)}${n(live.filter(s => Stock.matches(s, { [key]: v })))}</option>`).join('')}`;
  const kindList = [...several.sort().map(m => [`all:${m}`, `${m}, tous`]), ...kinds.map(k => [k, k])];
  if (stock.kind && !kindList.some(k => k[0] === stock.kind)) kindList.push([stock.kind, stock.kind.replace('all:', '')]);
  return { color: options('color', 'Couleur', colors.map(c => [c, c])), kind: options('kind', 'Matière', kindList),
    format: options('format', 'Format', [...Object.entries(Stock.FORMATS), ['none', 'Non précisé']]) };
}
/* Réponse à un scan ou à un choix de couleur : tout le stock de cette couleur, matière par matière. */
function stockPanel(live) {
  const clear = '<button class="push" data-act="stock-clear">Tout afficher</button>';
  if (scanned && !scanned.ref) {
    return `<p><strong class="warn">Code ${esc(scanned.code)} inconnu.</strong> Enregistrez la bobine une première fois avec ce code : l'application le reconnaîtra ensuite.</p><div class="row"><button class="main" data-act="stock-add">Ajouter cette bobine</button>${clear}</div>`;
  }
  if (!stock.color) return filtered() ? `<div class="row">${clear}</div>` : '';
  const list = live.filter(s => Stock.matches(s, { color: stock.color })), ref = scanned && scanned.ref;
  const mine = ref ? live.filter(s => Stock.same(s, ref)) : [], how = Stock.split(mine);
  return `${ref ? `<p>Scanné : <strong>${esc(spoolName(ref))}</strong>, ${esc(ref.brand)}. ${mine.length ? `Vous en avez ${count(mine.length, 'bobine')}${how ? ` (${how})` : ''}, ${grams(Stock.weight(mine))}.` : '<span class="warn">Vous n\'en avez pas en stock.</span>'}</p>` : ''}
    <h2>Stock ${esc(stock.color.toLowerCase())} : ${list.length ? `${count(list.length, 'bobine')}, ${grams(Stock.weight(list))}` : 'aucune bobine'}</h2>
    ${list.length ? `<table class="num"><tbody>${Stock.byKind(list).map(k => `<tr><th><button class="link" data-act="stock-kind" data-kind="${esc(k.name)}">${esc(k.name)}</button></th><td>${count(k.spools.length, 'bobine')}${k.split ? `<span class="small soft">${k.split}</span>` : ''}</td><td>${grams(k.grams)}</td></tr>`).join('')}</tbody></table>` : ''}
    <div class="row">${scanned && scanned.spool ? '<button class="main" data-act="stock-open">Ouvrir la fiche de cette bobine</button>' : ref ? '<button class="main" data-act="stock-add">Ajouter cette bobine</button>' : ''}${clear}</div>`;
}
const spoolPlace = s => s.slot !== null ? slotName(s.slot) : s.location;
const spoolNotes = s => `${!s.archived && s.remaining_g < S.low_g ? ', <b class="warn">bientôt vide</b>' : ''}${dryDue(s) ? ', <b class="warn">à sécher</b>' : ''}`;
/* Plusieurs bobines du même filament : une seule carte, avec le total et une ligne par bobine. Chacune garde sa fiche. */
function groupCard(group) {
  const s = group[0], shown = group.length > 4 ? group.slice(0, 3) : group, rest = group.length - shown.length;
  const total = { remaining_g: Stock.weight(group), initial_g: group.reduce((t, x) => t + x.initial_g, 0) };
  const code = (group.find(x => x.color_code) || s).color_code, ratio = total.remaining_g / total.initial_g;
  return `<button class="spool ${s.archived ? 'archived' : ''}" data-act="spool-group" data-ids="${group.map(x => x.id).join(',')}"><i class="level ${level(total)}"></i>${photo(code, disc(s.color_hex, ratio), ratio)}<span>
      <strong>${esc(spoolKind(s))}</strong>${spoolColor(s) ? `<span class="small">${esc(spoolColor(s))}</span>` : ''}<span class="small soft">${esc([s.brand, count(group.length, 'bobine')].filter(Boolean).join(', '))}${s.archived ? ', archivées' : ''}</span>
      <span class="grams">${grams(total.remaining_g)}</span>
      <span class="each small soft num">${shown.map(x => `<span><b>${percent(x)}</b> ${esc([Stock.FORMATS[x.format], spoolPlace(x)].filter(Boolean).join(', '))}${spoolNotes(x)}</span>`).join('')}${rest ? `<span>et ${count(rest, 'autre')}</span>` : ''}</span></span></button>`;
}
function groupDialog(ids) {
  const group = ids.map(byId).filter(Boolean), how = Stock.split(group);
  if (!group.length) return;
  open(`<h2>${esc(spoolName(group[0]))}</h2><p class="soft num">${count(group.length, 'bobine')}${how ? ` (${how})` : ''}, ${grams(Stock.weight(group))} au total. Choisissez une bobine pour ouvrir sa fiche.</p>
    <div class="choices group">${group.map(s => `<button type="button" data-act="spool" data-id="${s.id}"><i class="level ${level(s)}"></i><span><strong>${esc(Stock.FORMATS[s.format] || 'Format non précisé')}</strong><span class="small soft">${esc(spoolPlace(s) || 'Sans emplacement')}${spoolNotes(s)}</span></span><span class="num"><strong>${percent(s)}</strong><span class="small soft">${grams(s.remaining_g)} sur ${grams(s.initial_g)}</span></span></button>`).join('')}</div>
    <div class="actions"><button type="button" class="push" data-act="close">Fermer</button></div>`);
}
function renderSpools() {
  const words = filter.toLowerCase().split(/\s+/).filter(Boolean);
  const list = S.spools.filter(s => (showArchived || !s.archived) && Stock.matches(s, stock) &&
    words.every(w => `${spoolName(s)} ${s.brand} ${s.location}`.toLowerCase().includes(w)));
  const live = S.spools.filter(s => !s.archived);
  const cards = Stock.groups(list).map(group => {
    if (group.length > 1) return groupCard(group);
    const s = group[0], where = spoolPlace(s);
    return `<button class="spool ${s.archived ? 'archived' : ''}" data-act="spool" data-id="${s.id}"><i class="level ${level(s)}"></i>${spoolArt(s)}<span>
      <strong>${esc(spoolKind(s))}</strong>${spoolColor(s) ? `<span class="small">${esc(spoolColor(s))}</span>` : ''}<span class="small soft">${esc([s.brand, Stock.FORMATS[s.format], where].filter(Boolean).join(', '))}</span>
      <span class="grams">${percent(s)}</span>
      <span class="small soft num">${grams(s.remaining_g)} sur ${grams(s.initial_g)}${s.archived ? ', archivée' : ''}${spoolNotes(s)}</span></span></button>`;
  }).join('');
  if (!$('#cards')) {
    setHtml(`<div class="bar"><input id="filter" class="grow" type="search" placeholder="Chercher une matière, une couleur, un code, une marque" aria-label="Chercher une bobine" value="${esc(filter)}"><button data-act="scan-stock">Scanner</button></div>
      <div id="stock-filters"><select data-stock="color" aria-label="Couleur"></select><select data-stock="kind" aria-label="Matière"></select><select data-stock="format" aria-label="Format"></select></div>
      <div id="stock-panel"></div><p id="summary" class="soft num"></p><div id="cards"></div><p id="arch" style="margin-top:16px"></p>`);
    document.querySelectorAll('[data-stock]').forEach(x => { x.onchange = () => {
      stock[x.dataset.stock] = x.value;
      if (x.dataset.stock === 'color') scanned = null;
      renderSpools();
    }; });
  }
  const put = (box, html) => { if (box.dataset.html !== html) { box.innerHTML = html; box.dataset.html = html; } };
  $('#stock-filters').hidden = !live.length;
  // Une liste ouverte par la personne n'est pas refaite sous ses doigts.
  for (const [key, html] of Object.entries(stockOptions(live))) { const box = $(`[data-stock=${key}]`); if (document.activeElement !== box || box.value !== stock[key] || !box.innerHTML) put(box, html); box.value = stock[key]; }
  put($('#stock-panel'), stockPanel(live));
  $('#stock-panel').className = stock.color || scanned ? 'panel' : '';
  const how = Stock.split(live);
  $('#summary').textContent = live.length
    ? `${count(live.length, 'bobine')}${how ? ` (${how})` : ''}, ${(Stock.weight(live) / 1000).toLocaleString('fr-FR', { maximumFractionDigits: 2 })} kg en stock. ${grams(S.month.grams)} utilisés ce mois-ci${S.month.cost ? `, soit ${euros(S.month.cost)}` : ''}.` : '';
  put($('#cards'), cards ? `<div class="spools">${cards}</div>`
    : `<div class="empty"><p>${S.spools.length ? 'Aucune bobine ne correspond.' : 'Aucune bobine enregistrée pour le moment.'}</p>${S.spools.length ? '' : '<p class="soft">Ajoutez celles que vous avez, avec le poids qu\'il leur reste.</p><p><button class="main" data-tab="add">Importer une bobine</button></p>'}</div>`);
  $('#arch').innerHTML = S.spools.some(s => s.archived) ? `<button class="link" data-act="archived">${showArchived ? 'Masquer' : 'Afficher'} les bobines archivées</button>` : '';
}
function clearStock() { stock = { color: '', kind: '', format: '' }; scanned = null; filter = ''; if ($('#filter')) $('#filter').value = ''; }
/* Scan dans « Mes bobines » : montre le stock de la couleur, sans rien ajouter ni ouvrir. */
async function lookStock(value) {
  const number = Labels.parse(value);
  let next;
  if (number) { const spool = labelSpool(number); next = { ref: spool, spool: spool.id }; }
  else {
    const r = await api('POST', '/api/barcode', { barcode: value });
    next = { code: r.barcode, ref: r.source ? r.fields : null };
  }
  clearStock();
  scanned = next;
  if (next.ref) stock.color = Stock.family(next.ref);
  if ($('#dialog').open) $('#dialog').close();
  if (tab === 'spools') renderSpools(); else await show('spools');
  $('#stock-panel').scrollIntoView({ block: 'nearest' });
}

function renderAdd() {
  if (intake) return renderIntake();
  setHtml(`<div class="ways"><section><h2>Scanner l'étiquette</h2><p class="soft">${Scan.phone ? 'Photographiez le code-barres de la boîte.' : 'Utilisez votre lecteur de codes-barres, une photo, ou tapez les chiffres.'} La bobine est reconnue et vous vérifiez avant d'enregistrer.</p>
    <p><button class="main" data-act="scan">Scanner</button></p></section>
    <section><h2>Ajouter à la main</h2><p class="soft">Choisissez la couleur dans le catalogue Bambu Lab, ou remplissez les champs pour une autre marque.</p>
    <p><button class="main" data-act="new-spool">Ajouter une bobine</button></p></section>
    <section><h2>Importer un tableau</h2><p class="soft">Ajoutez tout un stock depuis un fichier Excel ou CSV. Vos colonnes peuvent avoir d'autres noms, et vous vérifiez tout avant d'enregistrer.</p>
    <p class="small"><a href="${esc(link('/api/intake/modele.xlsx'))}">Télécharger le modèle Excel à remplir</a></p>
    <p><button class="main" data-act="pick-table">Choisir un fichier</button></p></section></div>`);
}

function renderImport() {
  setHtml(`<div class="empty drop"><p><strong>Importez un fichier 3MF${Scan.phone ? '' : ' ou déposez-le ici'}</strong></p>
    <p><button class="main" data-act="check-file">Choisir un fichier</button></p>
    <p class="soft">Vous voyez l'objet, les filaments nécessaires et ce qu'il vous manque.${Scan.phone ? '' : ' Vous pouvez ensuite l\'ouvrir dans Bambu Studio.'}</p>
    <p class="soft">Vous choisissez ensuite son dossier et son nom. L'original est relié à son impression dans l'historique.</p></div>`);
}

function renderHistory() {
  const rows = history.prints.map(p => {
    const when = new Date(p.started_at * 1000).toLocaleString('fr-FR', { day: 'numeric', month: 'long', hour: '2-digit', minute: '2-digit' });
    const partial = (p.status === 'failed' || p.status === 'unknown') ? ` à ${Math.round(p.progress)} %` : '';
    const missing = !p.usages.length && !p.has_data && p.progress > 0;
    return `<article class="print">${p.has_cover ? `<img src="${esc(link(`/covers/${p.id}.png`))}" alt="" loading="lazy">` : '<div class="nocover"></div>'}<div>
      <h3>${esc(p.name)}</h3><p class="small soft">${when}. ${PRINT_STATUS[p.status] || ''}${partial}.</p>
      ${p.usages.map(u => { const s = byId(u.spool_id); return `<button class="use" data-act="usage" data-id="${u.id}" data-print="${p.id}">
        <i class="dot" style="background:${color(s ? s.color_hex : u.color_hex)}"></i><span class="${s ? '' : 'warn'}">${s ? esc(spoolName(s)) : `${esc(u.material)} : choisir la bobine`}</span>
        <span class="num">${partial && !u.edited ? 'environ ' : ''}${grams1(u.used_g)}</span></button>`; }).join('')}
      ${missing ? `<p class="small warn">${esc(p.note || 'Poids inconnu.')}</p>` : p.note ? `<p class="small warn">${esc(p.note)}</p>` : ''}
      ${costLine(p)}
      ${p.has_file || p.project || p.status !== 'manual' ? `<div class="files">
        ${p.project ? `<button data-act="save-file" data-kind="original" data-print="${p.id}">Enregistrer l'original</button>` : ''}
        ${p.has_file ? `<button data-act="save-file" data-kind="sliced" data-print="${p.id}">Enregistrer le ${p.file_model ? 'fichier imprimé' : 'découpé'}</button>` : ''}
        <span class="small soft">${p.project ? `Original : ${esc(p.project.name)}, ${megas(p.project.size)}. ` : 'Pas d\'original. '}${p.has_file ? `${p.file_model ? 'Fichier imprimé' : 'Découpé'} : ${megas(p.file_size)}. ` : p.has_data ? 'Découpé non conservé. ' : ''}<button class="link" data-act="project" data-print="${p.id}">${p.project ? 'Changer l\'original' : 'Joindre l\'original'}</button></span></div>` : ''}
      <div class="row">${missing && !p.has_data && p.status !== 'manual' ? `<button class="link small" data-act="attach-sliced" data-print="${p.id}">Joindre le fichier découpé</button>` : ''}
      <button class="link small" data-act="add-usage" data-print="${p.id}">Ajouter un filament</button>
      <button class="link small danger" data-act="del-print" data-print="${p.id}">Supprimer</button></div></div></article>`;
  }).join('');
  setHtml(`<div class="bar"><p class="grow soft" style="margin:0">Touchez un filament pour corriger la bobine ou le poids.</p><button data-act="manual">Ajouter une consommation</button></div>
    ${rows || '<div class="empty"><p>Aucune impression enregistrée.</p><p class="soft">Elles apparaîtront ici dès que l\'imprimante sera connectée.</p></div>'}
    ${history.more ? '<p style="margin-top:16px"><button data-act="more">Afficher plus</button></p>' : ''}`);
}

/* Les volets sont tous dans la page : changer d'onglet ne perd pas une saisie en cours. */
const PANES = { printer: 'Imprimante', spools: 'Bobines et lecteur', costs: 'Coûts', files: 'Fichiers 3MF', base: 'Base de données', update: 'Mises à jour', machine: 'Ce PC' };
let pane = 'printer';
function setPane(name) {
  pane = name;
  document.querySelectorAll('[data-panel]').forEach(p => { p.hidden = p.dataset.panel !== name; });
  document.querySelectorAll('[data-pane]').forEach(b => b.setAttribute('aria-selected', b.dataset.pane === name));
  renderActions();
}
function renderActions() {
  if (!$('#actions')) return;
  document.querySelectorAll('[data-pane]').forEach(b => { $('.bang', b).hidden = !S.actions.some(a => a.pane === b.dataset.pane); });
  $('#actions').innerHTML = S.actions.filter(a => a.pane === pane).map(a => `<p class="notice"><b class="bang">!</b><span>${esc(a.text)}</span></p>`).join('');
}
/* La roue dentée ouvre l'onglet qui demande une action, sinon le dernier consulté. */
const openSettings = name => { pane = name || (S.actions[0] || { pane }).pane; return show('settings'); };
async function renderSettings() {
  const s = await api('GET', '/api/settings');
  if (tab !== 'settings') return;
  setHtml(`<p><button data-act="back">← Accueil</button></p>
    <nav class="panes" role="tablist" aria-label="Réglages">${Object.entries(PANES).filter(([k]) => k !== 'machine' || S.machine === 'PC').map(([k, name]) => `<button role="tab" data-act="pane" data-pane="${k}">${name}<b class="bang" hidden aria-label="action requise">!</b></button>`).join('')}</nav>
    <div id="actions"></div>
    <div class="settings"><div data-panel="printer"><h2>Imprimante</h2><div id="printer-state"></div>
    <p><button data-act="find-printer">Chercher l'imprimante sur le réseau</button></p><div id="found" role="status"></div>
    <p class="soft small">Ou remplissez les champs à la main.</p>
    <form data-form="settings">
      <label>Adresse IP<input name="host" value="${esc(s.host)}" placeholder="192.168.1.50" autocomplete="off"></label>
      <label>Numéro de série<input name="serial" value="${esc(s.serial)}" autocomplete="off"></label>
      <label>Code d'accès<input name="access_code" type="password" autocomplete="new-password" placeholder="${s.has_code ? 'Enregistré, laisser vide pour le garder' : ''}"></label>
      <label class="wide check"><input type="checkbox" name="verify_tls" ${s.verify_tls === '1' ? 'checked' : ''}><span>Vérifier le certificat de l'imprimante<small>À décocher seulement si l'application l'indique.</small></span></label>
      <div class="actions"><button class="main">Enregistrer</button><button type="button" data-act="test-files">Tester l'accès aux fichiers</button></div>
      <p id="test" class="wide" role="status"></p>
    </form>
    <p class="soft small">L'adresse IP et le code d'accès sont dans les réglages réseau de l'écran de l'imprimante. <span id="need"></span></p>
    <h3 style="margin:22px 0 10px">Mode de connexion</h3><div id="mode"></div>
    <h3 style="margin:22px 0 10px">${cap(S.printer.support)} de l'imprimante</h3>
    <p><button data-act="sd" ${s.host && s.has_code ? '' : 'disabled'}>Voir et libérer la ${esc(S.printer.support)}</button></p>
    <label class="check"><input type="checkbox" id="sd-auto" ${s.sd_auto === '1' ? 'checked' : ''} ${s.host && s.has_code ? '' : 'disabled'}><span>Supprimer le fichier de l'imprimante après chaque impression réussie<small>Seulement une fois son poids enregistré, dans les minutes qui suivent. Les fichiers présents au moment où vous cochez sont conservés. Un modèle copié ensuite à la main puis imprimé sera supprimé aussi. Pour relancer une impression supprimée, il faut la renvoyer depuis Bambu Studio.</small></span></label>
    <h3 style="margin:22px 0 10px">En cas de problème</h3><p><a href="${esc(link('/api/diagnostic'))}">Télécharger le diagnostic</a></p>
    <p class="soft small">Le diagnostic contient le dernier état reçu de l'imprimante, sans numéro de série, noms de fichiers ni adresses.</p></div>
    <div data-panel="spools"><h2>Alerte de bobine bientôt vide</h2>
    <label>Prévenir sous (g)<input id="low-g" inputmode="decimal" value="${esc(+s.low_g)}"></label>
    <h2 style="margin-top:34px">Lecteur de code-barres</h2>
    <label class="check"><input type="checkbox" id="scanner" ${s.scanner === '1' ? 'checked' : ''}><span>J'utilise un lecteur de code-barres<small>Scannez sans rien ouvrir. Dans Mes bobines, l'application montre le stock de cette couleur. Dans les autres onglets, elle prépare l'ajout, ou ouvre la fiche si c'est une étiquette à QR code.</small></span></label>
    <label style="margin-top:14px">Essayer le lecteur<input id="scan-test" autocomplete="off" autocapitalize="off" spellcheck="false" placeholder="Cliquez ici, puis scannez une étiquette"></label>
    <p id="scan-result" class="small" role="status" style="margin-top:8px"></p>
    <p class="soft small">Il faut un modèle USB ou Bluetooth qui écrit comme un clavier et lit les formats EAN-13 et Code 128. S'il n'envoie pas la touche Entrée après chaque code, activez-la avec son manuel.${onPC() ? '' : ' Avec un téléphone, il n\'y a rien à régler : le bouton Scanner ouvre l\'appareil photo.'}</p></div>
    <div data-panel="base"><h2>Base de données</h2><p>${count(s.counts.spools, 'bobine')} et ${count(s.counts.prints, 'impression')} enregistrées sur ce ${S.machine}.</p>
    <div class="row" style="margin-bottom:14px"><a class="button" href="${esc(link('/api/backup'))}">Sauvegarder la base</a><button data-act="restore">Importer une sauvegarde</button><button class="danger" data-act="purge">Purger la base</button></div>
    <p class="soft small">La sauvegarde contient les bobines, l'historique, les codes-barres et les réglages. Elle s'importe dans MakerDesk sur n'importe quel appareil. Elle ne contient ni le code d'accès de l'imprimante, ni les images, ni les fichiers 3MF.</p>
    ${s.safeties.length ? `<details><summary>Revenir en arrière</summary><p class="small">Une sauvegarde est gardée avant chaque purge et chaque import. Les 5 dernières restent ici.</p>
      <ul class="printers wraps">${s.safeties.map(f => `<li><span>${f.reason === 'purge' ? 'Avant une purge' : 'Avant un import'}<br><span class="small soft">${new Date(f.date + 'T12:00').toLocaleDateString('fr-FR')} à ${esc(f.time)}</span></span><span class="row"><a class="button" href="${esc(link(`/api/backup?name=${encodeURIComponent(f.name)}`))}" aria-label="Télécharger cette sauvegarde">Télécharger</a><button data-act="undo" data-name="${esc(f.name)}">Remettre</button></span></li>`).join('')}</ul></details>` : ''}
    ${s.backups ? `<h3 style="margin:22px 0 10px">Sauvegarde automatique</h3><p>Une sauvegarde est écrite chaque jour où la base change, dans <strong>${esc(s.backups.folder)}</strong>. ${s.backups.fixed ? 'Vous la trouvez dans File Station.' : '<button class="link" data-act="backup-folder">Changer</button>'}</p>
    ${s.backups.error ? `<p class="small warn">${esc(s.backups.error)}</p>` : `<p class="small soft">${s.backups.last ? `Dernière sauvegarde : ${new Date(s.backups.last + 'T12:00').toLocaleDateString('fr-FR')}.` : 'Aucune sauvegarde pour le moment : elle commence avec la première bobine.'} Les ${s.backups.keep} dernières sont gardées.</p>`}
    ${s.backups.files.length ? `<details><summary>Importer depuis ce dossier</summary><p class="small">Une sauvegarde que vous déposez dans ce dossier apparaît aussi ici.</p>
      <ul class="printers wraps">${s.backups.files.map(f => `<li><span>${esc(f.name)}<br><span class="small soft">${new Date(f.date * 1000).toLocaleString('fr-FR', { dateStyle: 'short', timeStyle: 'short' })}</span></span><button data-act="copy" data-name="${esc(f.name)}">Importer</button></li>`).join('')}</ul></details>` : ''}` : ''}
    <h3 style="margin:22px 0 10px">Exporter pour un tableur</h3>
    <div class="row"><a href="${esc(link('/api/export/bobines.csv'))}">Bobines (CSV)</a><a href="${esc(link('/api/export/impressions.csv'))}">Impressions (CSV)</a></div></div>
    ${costsPane(s.costs)}
    <div data-panel="files"><h2>Fichiers 3MF</h2><p>Le ${S.machine} garde le fichier découpé de chaque impression et l'original des fichiers que vous importez. Vous les enregistrez depuis l'historique.</p>
    <p id="files-dir"></p>
    <label>Place maximale sur le ${S.machine}<select id="files-gb">${s.files_choices.map(g => `<option value="${g}" ${g === +s.files_gb ? 'selected' : ''}>${g ? `${g} Go` : 'Ne rien garder'}</option>`).join('')}</select></label>
    <p class="small soft" style="margin-top:8px">${s.files.count ? `Utilisé : ${megas(s.files.size)} pour ${s.files.count} fichier${s.files.count > 1 ? 's' : ''}.` : 'Aucune copie pour le moment.'} Seules les copies de l'application comptent, ni vos autres fichiers, ni ceux que vous rangez dans un dossier. Quand la limite est atteinte, les copies les plus anciennes sont effacées. L'historique et les poids restent.</p></div>
    <div data-panel="update"><h2>Mises à jour</h2><div id="update"><p class="soft">Vérification…</p></div></div>
    ${S.machine === 'PC' ? `<div data-panel="machine"><h2>Sur ce ${S.machine}</h2>    <label class="check"><input type="checkbox" id="awake" ${s.awake === '1' ? 'checked' : ''}><span>Garder le PC éveillé pendant une impression<small>L'application ne voit que ce qui se passe quand le PC est allumé. L'écran peut s'éteindre. Fermer le capot d'un portable le met quand même en veille.</small></span></label>
    <p class="small soft" style="margin-top:12px">Fermer cette fenêtre n'arrête pas le suivi. Pour quitter, ou choisir le démarrage avec Windows, utilisez l'icône près de l'horloge.</p></div>` : ''}</div>`);
  setPane(pane);
  wireCosts();
  $('#low-g').onchange = guard(async e => { await api('PUT', '/api/settings', { low_g: e.target.value }); await refresh(); toast('Seuil enregistré'); });
  if ($('#awake')) $('#awake').onchange = guard(async e => { await api('PUT', '/api/settings', { awake: e.target.checked }); toast('Réglage enregistré'); });
  $('#mode').onchange = guard(e => setMode(e.target.value));
  $('#sd-auto').onchange = async e => {
    const box = e.target, on = box.checked;
    box.disabled = true;
    try { await api('PUT', '/api/settings', { sd_auto: on }); toast(on ? 'Suppression automatique activée' : 'Suppression automatique désactivée'); }
    catch (x) { box.checked = !on; toast(x.message); }
    finally { box.disabled = false; }
  };
  showFolder(s.files);
  $('#files-gb').onchange = guard(async e => {
    const gb = +e.target.value, set = async () => { await api('PUT', '/api/settings', { files_gb: gb }); await renderSettings(); toast('Limite enregistrée'); };
    if (s.files.size <= gb * 1024 ** 3) return set();
    e.target.value = +s.files_gb;                  // reste sur l'ancienne limite tant que ce n'est pas confirmé
    confirmBox('Effacer des copies ?', gb ? `Les copies occupent ${megas(s.files.size)}. Les plus anciennes seront effacées du ${S.machine} pour passer sous ${gb} Go.` : `Les ${s.files.count} copies de fichiers 3MF seront effacées du ${S.machine}.`, 'Effacer',
      async () => { $('#dialog').close(); await set(); });
  });
  $('#scanner').onchange = guard(async e => { await api('PUT', '/api/settings', { scanner: e.target.checked }); S.scanner = e.target.checked; toast(S.scanner ? 'Lecteur activé' : 'Lecteur désactivé'); });
  $('#scan-test').onkeydown = guard(async e => {
    if (e.key !== 'Enter') return;
    e.preventDefault();
    const typed = e.target.value; e.target.value = '';
    if (!typed.trim()) return;
    const label = Labels.parse(typed), mine = label && S.spools.find(s => Labels.number(s) === label);
    if (label) { $('#scan-result').textContent = `Le lecteur fonctionne. QR code lu : ${mine ? spoolName(mine) : 'aucune bobine enregistrée ne correspond'}.`; return; }
    const r = await api('POST', '/api/barcode', { barcode: typed });
    $('#scan-result').textContent = `Le lecteur fonctionne. Code lu : ${r.barcode}, ${r.source ? spoolName(r.fields) : 'pas encore associé à une bobine'}.`;
  });
  renderPrinter();
  await showUpdate();
}

/* Dossier des copies 3MF, avec l'avancement tant qu'elles changent de place. */
function showFolder(f) {
  const box = $('#files-dir');
  if (!box) return;
  box.innerHTML = `Dossier : <strong>${f.folder ? esc(f.folder) : 'dossier interne de l\'application'}</strong> <button class="link" data-act="folder">Changer</button>
    ${f.moving ? `<br><span class="small soft">Déplacement en cours, encore ${f.moving} fichier${f.moving > 1 ? 's' : ''}.</span>` : f.error ? `<br><span class="small warn">${esc(f.error)}</span>` : ''}
    ${f.ready ? '' : '<br><span class="small warn">L\'application n\'a plus accès à ce dossier. Aucune nouvelle copie n\'est gardée. Choisissez-le à nouveau pour voir quoi faire.</span>'}`;
  if (f.moving) setTimeout(guard(async () => { if ($('#files-dir')) showFolder(await api('GET', '/api/files')); }), 2000);
}
const rightsHelp = (name, account) => onPC() ? `<div class="help"><p><strong>Le ${S.machine} ne laisse pas l'application écrire dans ${esc(name)}.</strong> Choisissez un autre dossier.${onMac() ? '' : ' Si c\'est Documents ou le Bureau, la protection contre les ransomwares de Windows peut en être la cause.'}</p></div>` : `<div class="help"><p><strong>DSM ne laisse pas encore l'application écrire dans ${esc(name)}.</strong> Pour l'autoriser :</p>
  <ol><li>Dans DSM, ouvrez <strong>Panneau de configuration</strong>, puis <strong>Dossier partagé</strong>.</li><li>Sélectionnez <strong>${esc(name.split('/')[0])}</strong>, puis <strong>Modifier</strong>, onglet <strong>Permissions</strong>.</li>
  <li>Dans la liste déroulante en haut, choisissez <strong>Utilisateur du système interne</strong>.</li><li>Sur la ligne <strong>${esc(account)}</strong>, cochez <strong>Lecture/écriture</strong>, puis enregistrez.</li></ol>
  <p class="small soft">Revenez ensuite ici et réessayez. Si le refus continue, redémarrez l'application dans le Centre de paquets.</p></div>`;
/* kind : les copies 3MF, ou les sauvegardes automatiques de la version Windows. */
const FOLDERS = {
  files: { url: '/api/files-dir', title: 'Dossier des fichiers 3MF', inner: 'Garder dans l\'application', use: 'Les copies iront directement dans ce dossier, avec des noms lisibles. Celles qui existent déjà y seront déplacées.' },
  backups: { url: '/api/backup-dir', title: 'Dossier des sauvegardes', inner: 'Garder dans Documents', use: 'Les prochaines sauvegardes iront directement dans ce dossier. Les anciennes restent où elles sont.' },
};
async function folderDialog(path = '', kind = 'files') {
  const r = await api('POST', '/api/folders', { path });
  const use = async (to, button) => {
    button.disabled = true;
    try {
      const done = await api('PUT', FOLDERS[kind].url, { path: to });
      if (!done.ok) { $('#folder-help').innerHTML = rightsHelp(r.label, done.account); $('#folder-help').scrollIntoView({ block: 'nearest' }); return; }
      $('#dialog').close(); await renderSettings(); toast('Dossier enregistré');
    } finally { button.disabled = false; }
  };
  open(`<h2>${r.path ? esc(r.label) : FOLDERS[kind].title}</h2>
    <p class="soft">${r.path ? FOLDERS[kind].use : onPC() ? 'Choisissez un point de départ. Vous pourrez ensuite ouvrir un de ses sous-dossiers.' : 'Choisissez un dossier partagé du NAS. Vous pourrez ensuite ouvrir un de ses sous-dossiers.'}</p>
    <div id="folder-help" role="status">${r.denied ? rightsHelp(r.label, r.account) : ''}</div>
    <div class="folders">${r.parent !== null ? `<button type="button" data-path="${esc(r.parent)}">← ${r.parent ? 'Dossier parent' : onPC() ? 'Tous les disques' : 'Tous les dossiers partagés'}</button>` : ''}
      ${r.folders.map(f => `<button type="button" data-path="${esc(f.path)}">${esc(f.name)}</button>`).join('')}
      ${r.folders.length || r.denied ? '' : `<p class="small soft">${r.path ? 'Aucun sous-dossier. Vous pouvez en créer dans ' + (onMac() ? 'le Finder.' : onPC() ? 'l\'Explorateur de fichiers.' : 'File Station.') : 'Aucun dossier partagé trouvé sur ce NAS.'}</p>`}</div>
    <div class="actions">${r.path ? '<button type="button" class="main" id="folder-use">' + (r.denied ? 'Réessayer' : 'Utiliser ce dossier') + '</button>' : '<button type="button" id="folder-inner">' + FOLDERS[kind].inner + '</button>'}${cancel}</div>`);
  $('#dialog').scrollTop = 0;
  document.querySelectorAll('#dialog [data-path]').forEach(b => { b.onclick = guard(() => folderDialog(b.dataset.path, kind)); });
  if ($('#folder-use')) $('#folder-use').onclick = guard(e => r.denied ? folderDialog(r.path, kind) : use(r.path, e.target));
  if ($('#folder-inner')) $('#folder-inner').onclick = guard(e => use('', e.target));
}

/* Recherche sur le réseau : remplit l'adresse et le numéro de série. Le code d'accès n'est jamais annoncé. */
async function findPrinter(button) {
  const box = $('#found'), form = $('[data-form=settings]');
  button.disabled = true; box.innerHTML = '<p class="soft">Recherche en cours, une quinzaine de secondes…</p>';
  try {
    const { printers } = await api('POST', '/api/discover');
    if (!box.isConnected) return;
    const known = form.elements.serial.defaultValue, host = form.elements.host.defaultValue;
    box.innerHTML = printers.length ? `<ul class="printers">${printers.map((p, i) => `<li><span><strong>${esc(p.name || p.model || 'Imprimante Bambu Lab')}</strong><br><span class="small soft">${esc([p.name && p.model, p.ip, `n° ${p.serial}`].filter(Boolean).join(', '))}</span></span>
        ${p.serial === known && p.ip === host ? '<span class="small ok">Déjà enregistrée</span>' : `<button type="button" data-found="${i}">${p.serial === known ? 'Mettre à jour l\'adresse' : 'Choisir'}</button>`}</li>`).join('')}</ul>`
      : `<div class="help"><p><strong>Aucune imprimante trouvée.</strong> Vérifiez que :</p><ol><li>l'imprimante est allumée et connectée au Wi-Fi ;</li><li>elle est sur le même réseau que le ${S.machine}, pas sur un réseau invité ;</li>
        ${onPC() ? `<li>aucun VPN n'est actif sur ce ${S.machine}${onMac() ? ' ;</li><li>MakerDesk est autorisé dans <strong>Réglages Système</strong>, <strong>Confidentialité et sécurité</strong>, <strong>Réseau local</strong>' : ''}.</li>` : '<li>le pare-feu de DSM, s\'il est activé, laisse entrer le port UDP 2021.</li>'}</ol><p>Vous pouvez aussi remplir les champs à la main.</p></div>`;
    box.querySelectorAll('[data-found]').forEach(b => { b.onclick = () => {
      const p = printers[+b.dataset.found], code = form.elements.access_code;
      form.elements.host.value = p.ip; form.elements.serial.value = p.serial;
      const same = p.serial === known;
      if (!same) { code.required = true; code.placeholder = 'À lire sur l\'écran de l\'imprimante'; }
      box.innerHTML = `<p class="ok">${same ? 'Nouvelle adresse remplie. Il reste à enregistrer.' : 'Adresse et numéro de série remplis. Saisissez le code d\'accès affiché dans les réglages réseau de l\'imprimante, puis enregistrez.'}</p>`;
      (same ? $('button.main', form) : code).focus();
    }; });
  } catch (e) { box.innerHTML = ''; throw e; }
  finally { button.disabled = false; }
}

async function showUpdate(force) {
  if (onMac()) { $('#update').innerHTML = '<p>Version d\'essai pour Mac, sans mise à jour intégrée.</p>'; return; }
  const u = await api('GET', `/api/update${force ? '?force=1' : ''}`), box = $('#update');
  if (!box) return;
  if (onPC()) {
    box.innerHTML = `<p>${u.installed ? `Version installée : ${esc(u.installed)}. ` : ''}${u.available ? `<strong class="warn">La version ${esc(u.latest)} est disponible.</strong>` : u.error ? esc(u.error) : 'Vous avez la dernière version.'}</p>
      ${u.available ? `${u.changelog ? `<p class="soft" style="white-space:pre-line">${esc(u.changelog)}</p>` : ''}<p><button class="main" data-act="install-update">Installer la mise à jour</button></p><p class="small soft">L'application se ferme une minute puis revient toute seule. Vos données restent en place.</p>` : ''}
      <p id="offer" class="soft" role="status"></p><p style="margin-top:12px"><button data-act="check-update">Vérifier maintenant</button></p>`;
    return;
  }
  box.innerHTML = `<p>${u.installed ? `Version installée : ${esc(u.installed)}. ` : ''}${u.available ? `<strong class="warn">La version ${esc(u.latest)} est disponible.</strong>` : u.latest ? 'Vous avez la dernière version.' : esc(u.error)}</p>
    ${u.available ? `${u.changelog ? `<p class="soft">${esc(u.changelog)}</p>` : ''}${DSM ? '<p><button class="main" data-act="offer-update">Proposer la mise à jour dans le Centre de paquets</button></p><p id="offer" class="soft" role="status"></p>' + `<p class="small">Sinon, <a href="${esc(u.link)}" target="_blank" rel="noopener noreferrer">téléchargez le paquet</a> et passez par Installation manuelle, par-dessus la version actuelle.</p>`
      : '<p>Pour l\'installer, ouvrez cette application depuis DSM, puis revenez dans les réglages.</p>'}` : ''}
    <details><summary>Recevoir les mises à jour dans le Centre de paquets</summary><p class="small">À faire une seule fois : dans <strong>Centre de paquets</strong>, <strong>Paramètres</strong>, <strong>Sources de paquets</strong>, choisissez <strong>Ajouter</strong>. Nom : <strong>MakerDesk</strong>. Emplacement :</p>
    <p><code>http://127.0.0.1:8484/paquets</code></p>
    <p class="small soft">${u.asked ? `Dernière demande du Centre de paquets : ${new Date(u.asked.at * 1000).toLocaleString('fr-FR')}, réponse en ${u.asked.seconds.toLocaleString('fr-FR')} s${u.asked.version ? '' : ', sans version à proposer'}.` : 'Le Centre de paquets n\'a rien demandé depuis le démarrage de l\'application.'}</p></details>
    <p style="margin-top:12px"><button data-act="check-update">Vérifier maintenant</button></p>`;
}

/* Version Windows : l'installateur ferme l'application puis la relance ; on attend que la nouvelle version réponde. */
async function installUpdate(button) {
  const say = text => { if ($('#offer')) $('#offer').textContent = text; };
  button.disabled = true;
  say('Téléchargement de la mise à jour…');
  try {
    const { version } = await api('POST', '/api/update/install');
    say('Installation en cours. Cette page se recharge toute seule.');
    for (let i = 0; i < 90; i++) {
      await new Promise(done => setTimeout(done, 2000));
      try { if ((await api('GET', '/api/version')).version === version) return location.reload(); } catch { /* l'application redémarre */ }
    }
    say('L\'application n\'a pas redémarré. Rouvrez-la depuis le menu Démarrer, puis réessayez.');
  } catch (e) { say(e.message); }
  button.disabled = false;
}

/* Le Centre de paquets garde longtemps ce que ses sources ont répondu. Ces appels, faits avec la session DSM
   de la personne, ajoutent la source si elle manque et la font relire. L'installation reste à valider dans DSM. */
const FEED = 'http://127.0.0.1:8484/paquets';
async function dsm(name, method, version, params = {}) {
  const body = new URLSearchParams({ api: name, method, version });
  for (const [k, v] of Object.entries(params)) body.set(k, JSON.stringify(v));
  const res = await (await fetch('/webapi/entry.cgi', { method: 'POST', body, headers: { 'X-SYNO-TOKEN': synoToken } })).json();
  if (!res.success) throw new Error(`DSM a refusé la demande (${name}, code ${res.error && res.error.code}). Il faut un compte administrateur.`);
  return res.data || {};
}

async function offerUpdate(button) {
  const say = text => { if ($('#offer')) $('#offer').textContent = text; };
  button.disabled = true;
  say('Le Centre de paquets relit ses sources…');
  try {
    await findToken();
    const { latest } = await api('GET', '/api/update?force=1');
    const feeds = (await dsm('SYNO.Core.Package.Feed', 'list', 1)).items || [];
    if (!feeds.some(f => f.feed.replace(/\/+$/, '') === FEED))
      await dsm('SYNO.Core.Package.Feed', 'add', 1, { list: JSON.stringify({ name: 'MakerDesk', feed: FEED }) });
    const answer = await dsm('SYNO.Core.Package.Server', 'list', 2, { blforcereload: true, blloadothers: true });
    const mine = (answer.packages || []).find(p => (p.id || p.package) === 'SuiviFilament');
    say(mine && mine.version === latest ? `DSM a bien reçu la version ${latest}. Fermez puis rouvrez le Centre de paquets, et cliquez sur Mettre à jour.`
      : mine ? `DSM en est resté à la version ${mine.version}. Réessayez dans quelques minutes.`
        : 'DSM a relu ses sources. Fermez puis rouvrez le Centre de paquets pour voir si la mise à jour est proposée.');
  } catch (e) { say(e.message); }
  finally { button.disabled = false; }
}

async function refresh() {
  try { S = await api('GET', '/api/state'); }
  catch (e) {
    const out = e instanceof NoSession;
    if (out || (DSM && !S)) {
      S = null; $('nav').hidden = $('#subtabs').hidden = true; $('#view').innerHTML = ''; delete $('#view').dataset.html; delete $('#printer').dataset.html;
      $('#gear').hidden = true; $('#printer').hidden = false;
      $('#printer').innerHTML = out ? `<p>Connectez-vous à DSM, puis rouvrez cette page.</p><p><a href="/" target="_top">Ouvrir DSM</a></p><p class="small soft">${esc(e.message)}</p>`
        : `<p>${esc(e.message)}</p>`;
    } else toast('Application injoignable. Nouvel essai en cours.');
    return;
  }
  $('#gear').hidden = false; renderTabs();
  renderPrinter();
  if (tab === 'files' && library) renderFiles();
  if (tab === 'spools') renderSpools();
  if (tab === 'catalog') renderCatalog();
  if (tab === 'shopping') renderShopping();
  if (tab === 'drying' && document.activeElement !== $('#dry-days')) renderDrying();
  if (tab === 'import') renderImport();
  if (tab === 'history') renderHistory();
}
async function loadHistory(more) {
  const page = await api('GET', `/api/prints?offset=${more ? history.prints.length : 0}`);
  history = { prints: more ? history.prints.concat(page.prints) : page.prints, more: page.more };
}
/* Sous-onglets : [nom, nom court pour un téléphone]. Chaque groupe rouvre le dernier consulté. */
const GROUPS = {
  filaments: { spools: ['Mes bobines'], others: ['Autres marques'], catalog: ['Catalogue Bambu Lab'], shopping: ['Liste de courses'], drying: ['Séchage'], add: ['Importer une bobine'], qr: ['Générer un QR code'] },
  models: { import: ['Importer un fichier', 'Importer'], files: ['Catalogue de fichiers 3D', 'Fichiers 3D'] },
  machine: { care: ['Carnet d\'entretien', 'Entretien'], parts: ['Pièces et consommables', 'Pièces'], alerts: ['Journal des messages', 'Messages'] },
};
const lastTab = { filaments: 'spools', models: 'import', machine: 'care' };
function renderTabs() {
  const group = Object.keys(GROUPS).find(g => tab in GROUPS[g]), box = $('#subtabs');
  if (group) lastTab[group] = tab;
  $('nav').hidden = tab === 'settings'; box.hidden = !group;
  if (group && box.dataset.group !== group) {
    box.dataset.group = group; box.setAttribute('aria-label', $(`[data-group=${group}]`).textContent);
    box.innerHTML = Object.entries(GROUPS[group]).map(([k, [name, short]]) => `<button role="tab" data-tab="${k}">${short ? `<span class="long">${name}</span><span class="short">${short}</span>` : name}</button>`).join('');
  }
  document.querySelectorAll('nav [data-group]').forEach(b => b.setAttribute('aria-selected', b.dataset.group === group));
  document.querySelectorAll('[data-tab]').forEach(b => b.setAttribute('aria-selected', b.dataset.tab === tab));
}
async function show(name) {
  tab = name;
  renderPrinter();
  renderTabs();
  if (name === 'history') { await loadHistory(); renderHistory(); }
  else if (name === 'settings') await renderSettings();
  else if (name === 'import') renderImport();
  else if (name === 'add') renderAdd();
  else if (name === 'qr') await renderLabels();
  else if (name === 'files') await loadLibrary();
  else if (name === 'others') await loadProducts();
  else if (name === 'drying') renderDrying();
  else if (name === 'shopping') { renderShopping.failed = false; renderShopping(); }
  else if (name === 'stats') await loadStats();
  else if (name === 'care') await loadCare();
  else if (name === 'parts') await loadParts();
  else if (name === 'alerts') await loadAlerts();
  else if (name === 'catalog') { await loadCatalog(); if (tab === 'catalog') renderCatalog(); }
  else renderSpools();
}
async function changed(text) {
  $('#dialog').close();
  if (tab === 'history') await loadHistory();
  if (tab === 'files') await loadLibrary();
  if (tab === 'others') await loadProducts();
  if (tab === 'care') await loadCare();
  await refresh();
  if (tab === 'qr') await renderLabels();
  if (text) toast(text);
}

/* ------------------------------------------------------------ fenêtres */
let onSubmit = null;
/* Croix de fermeture. Ajoutée après l'ouverture, pour que le premier champ garde le curseur. */
function addCross(d) {
  d.insertAdjacentHTML('afterbegin', '<div class="crossbar"><button type="button" class="cross" aria-label="Fermer" title="Fermer"><svg viewBox="0 0 24 24" aria-hidden="true"><path d="M6 6l12 12M18 6L6 18"/></svg></button></div>');
  d.querySelector('.cross').onclick = () => d.close();
}
function open(html, submit) {
  onSubmit = submit;
  const d = $('#dialog'); d.innerHTML = html;
  if (!d.open) d.showModal();
  addCross(d);
}
const cancel = '<button type="button" data-act="close">Annuler</button>';

/* Catalogue officiel Bambu Lab, chargé à la première ouverture de la fiche. */
let catalog = null;
const loadCatalog = async () => catalog || (catalog = await api('GET', '/api/catalog'));
const plain = t => String(t).normalize('NFD').replace(/[\u0300-\u036f]/g, '').toLowerCase();
const swatch = c => c.length > 1 ? `conic-gradient(${c.map((x, i) => `${color(x)} ${i / c.length * 360}deg ${(i + 1) / c.length * 360}deg`).join(',')})` : color(c[0]);

function catalogPicker(start) {
  const box = $('#catalog');
  let range = start && catalog.items.some(i => i.range === start) ? start : 'PLA Basic', words = '';
  const ranges = [...new Set(catalog.items.map(i => i.range))].sort((a, b) => a.localeCompare(b, 'fr'));
  box.innerHTML = `<div class="pair"><label>Gamme<select id="cat-range">${ranges.map(r => `<option ${r === range ? 'selected' : ''}>${esc(r)}</option>`).join('')}</select></label>
    <label>Ou chercher<input id="cat-find" type="search" placeholder="Couleur ou code à 5 chiffres"></label></div>
    <div id="cat-colors" class="colors"></div>
    <p class="small soft">${catalog.items.length} couleurs publiées par Bambu Lab, version du ${new Date(catalog.date * 1000).toLocaleDateString('fr-FR')}. <button type="button" class="link small" id="cat-refresh">Actualiser</button></p>`;
  const draw = () => {
    const want = plain(words).split(/\s+/).filter(Boolean);
    const found = catalog.items.filter(i => want.length ? want.every(w => plain(`${i.range} ${i.name} ${i.code}`).includes(w)) : i.range === range);
    $('#cat-colors').innerHTML = found.slice(0, 60).map(i => `<button type="button" data-code="${esc(i.code)}" title="${esc(`${i.range}, ${i.name}, ${i.code}`)}">${photo(i.code, `<i class="dot" style="background:${swatch(i.colors)}"></i>`)}<span>${esc([i.name, `(${i.code})`].filter(Boolean).join(' '))}${want.length ? `<small class="soft">${esc(i.range)}</small>` : ''}</span></button>`).join('')
      || '<p class="small soft">Aucune couleur trouvée.</p>';
  };
  $('#cat-range').onchange = e => { range = e.target.value; words = $('#cat-find').value = ''; draw(); };
  $('#cat-find').oninput = e => { words = e.target.value; draw(); };
  $('#cat-find').onkeydown = e => { if (e.key === 'Enter') e.preventDefault(); };
  $('#cat-colors').onclick = e => {
    const b = e.target.closest('[data-code]'), i = b && catalog.items.find(x => x.code === b.dataset.code);
    if (!i) return;
    const f = $('#dialog form').elements;
    f.material.value = i.material; f.variant.value = i.variant; f.color_name.value = i.name;
    f.color_hex.value = color(i.colors[0]); f.brand.value = 'Bambu Lab';
    box.querySelectorAll('[data-code]').forEach(x => x.setAttribute('aria-pressed', x === b));
    f.material.dispatchEvent(new Event('change', { bubbles: true }));
  };
  $('#cat-refresh').onclick = guard(async e => {
    e.target.disabled = true;
    try { catalog = await api('POST', '/api/catalog/refresh'); catalogPicker(range); toast('Catalogue à jour'); }
    finally { e.target.disabled = false; }
  });
  draw();
}

/* Poids d'une bobine vide proposé d'office, comme default_core dans products.py. */
const coreOf = brand => /bambu/i.test(brand || '') ? 211 : 250;

/* Filament seul, d'après le poids total et celui de la bobine vide. */
const netOf = (total, core) => { const [a, b] = [total, core].map(x => parseFloat(String(x).replace(',', '.'))); return Math.round((a - b) * 10) / 10; };

function spoolForm(s, preset = {}) {
  const v = s || { brand: 'Bambu Lab', material: 'PLA', color_hex: '1F8A70', initial_g: 1000, ...preset };
  if (v.core_g == null) v.core_g = coreOf(v.brand);
  const scan = preset.scan, known = scan && scan.source;
  const buttons = `<div class="actions"><button class="main">Enregistrer</button>${scan ? '<button value="next">Enregistrer et scanner la suivante</button>' : ''}${cancel}</div>`;
  open(`<h2>${s ? 'Modifier la bobine' : 'Ajouter une bobine'}</h2>${scan ? scanNote(scan) : ''}<form>
    ${known ? `${buttons}<p class="wide small soft">Si besoin, corrigez les détails ci-dessous avant d'enregistrer.</p>` : ''}
    <details class="wide" id="catalog-box" ${s || preset.tag || known || preset.chosen ? '' : 'open'}><summary>Choisir dans le catalogue Bambu Lab</summary><div id="catalog"><p class="small soft">Chargement…</p></div></details>
    <label>Matière<input name="material" list="mats" required value="${esc(v.material)}"><datalist id="mats">${MATERIALS.map(m => `<option value="${m}">`).join('')}</datalist></label>
    <label>Variante<input name="variant" placeholder="Basic, Matte, Silk" value="${esc(v.variant)}"></label>
    <label>Nom de la couleur<input name="color_name" value="${esc(v.color_name)}"></label>
    <label>Couleur<input name="color_hex" type="color" value="${color(v.color_hex)}"></label>
    <label>Marque<input name="brand" value="${esc(v.brand)}"></label>
    <label>Rangement<input name="location" placeholder="Étagère, boîte" value="${esc(v.location)}"></label>
    <label>Filament au départ (g)<input name="initial_g" inputmode="decimal" required value="${v.initial_g}"></label>
    <label>Format<select name="format"><option value="">Non précisé</option>${Object.entries(Stock.FORMATS).map(([k, name]) => `<option value="${k}" ${v.format === k ? 'selected' : ''}>${name}</option>`).join('')}</select><small>Tel que vous l'avez acheté.</small></label>
    <label>Bobine vide (g)<input name="core_g" inputmode="decimal" required value="${v.core_g}"><small>Sert à calculer le restant par pesée.</small></label>
    ${s ? '' : `<label><span id="left-label"></span><input name="remaining_g" inputmode="decimal" placeholder="Vide si elle est neuve"><small id="left-net" role="status"></small></label>
    <label class="wide check"><input type="checkbox" name="gross"><span>Poids lu sur la balance, bobine comprise<small>Le poids de la bobine vide est retiré tout seul. Coché d'office pour une bobine Bambu Lab avec bobine.</small></span></label>`}
    ${s || preset.tag ? '' : `<label>Nombre de bobines<input name="count" type="number" min="1" max="50" step="1" required value="${preset.count || 1}"><small>Identiques et neuves si vous en ajoutez plusieurs.</small></label>`}
    <label><span id="price-label">Prix (€)</span><input name="price" inputmode="decimal" value="${esc(v.price)}"><small id="price-each"></small></label>
    ${known ? '' : buttons}</form>`,
  async (f, button) => {
    if (f.gross && f.remaining_g && f.remaining_g.trim()) {
      f.remaining_g = netOf(f.remaining_g, f.core_g);
      if (!(f.remaining_g >= 0)) throw new Error('Ce poids est inférieur à celui de la bobine vide.');
    }
    delete f.gross;
    if (s) await api('PATCH', `/api/spools/${s.id}`, f);
    else await api('POST', '/api/spools', { ...f, tag: preset.tag, slot: preset.slot, barcode: scan && scan.barcode });
    await changed(f.count > 1 ? `${f.count} bobines enregistrées` : 'Bobine enregistrée');
    if (button && button.value === 'next') scanDialog(useBarcode);
    else if (tab === 'add') await show('spools');
  });
  const lot = $('#dialog form').elements;
  if (!s) {       // suit la marque tant que la personne n'a pas donné son propre poids
    let weighed = preset.core_g != null;
    const follow = () => { if (!weighed) lot.core_g.value = coreOf(lot.brand.value); };
    lot.core_g.addEventListener('input', () => { weighed = true; });
    let chosen = false;      // case cochée ou décochée par la personne
    const weigh = () => {
      follow();
      if (!chosen) lot.gross.checked = lot.format.value === 'spool' && /bambu/i.test(lot.brand.value);
      const net = netOf(lot.remaining_g.value, lot.core_g.value);
      $('#left-label').textContent = lot.gross.checked ? 'Poids sur la balance (g)' : 'Filament restant (g)';
      $('#left-net').textContent = !lot.gross.checked || Number.isNaN(net) ? '' : net >= 0 ? `Soit ${grams1(net)} de filament, sans la bobine.` : 'Moins que la bobine vide.';
    };
    lot.gross.addEventListener('change', () => { chosen = true; weigh(); });
    for (const field of [lot.brand, lot.format, lot.material]) field.addEventListener('change', weigh);      // une couleur choisie dans le catalogue remplit aussi la marque
    for (const field of [lot.remaining_g, lot.core_g]) field.addEventListener('input', weigh);
    weigh();
  }
  if (lot.count) {
    const each = () => {
      const n = +lot.count.value, paid = parseFloat(lot.price.value.replace(',', '.'));
      $('#price-label').textContent = n > 1 ? `Prix payé pour les ${n} bobines (€)` : 'Prix (€)';
      $('#price-each').textContent = n > 1 && paid > 0 ? `Soit ${euros(paid / n)} par bobine.` : '';
      lot.remaining_g.disabled = n > 1;
    };
    const unit = parseFloat(v.price);       // prix repris de la référence : celui d'une bobine, tant qu'il n'est pas corrigé
    let typed = false;
    lot.price.oninput = () => { typed = true; each(); };
    lot.count.oninput = () => { if (!typed && unit > 0 && +lot.count.value > 0) lot.price.value = +(unit * lot.count.value).toFixed(2); each(); };
    lot.count.oninput();
    fillPrice(lot, () => typed || unit > 0, each);
  }
  // Un second scan ne doit pas écrire dans la fiche.
  if (known) $('#dialog button.main').focus({ preventScroll: true });
  loadCatalog().then(() => $('#catalog') && catalogPicker([v.material, v.variant].filter(Boolean).join(' ')))
    .catch(e => { if ($('#catalog')) $('#catalog').textContent = `Catalogue indisponible : ${e.message}`; });
}

function spoolDetail(s, scanned) {
  open(`<h2 ${scanned ? 'data-scanned' : ''}>${esc(spoolName(s))}</h2><div class="row" style="align-items:center;margin-bottom:16px"><span class="big">${spoolArt(s)}</span>
    <div><div class="grams">${percent(s)}</div><div class="small soft">${grams1(s.remaining_g)} sur ${grams(s.initial_g)}${s.tag ? ', reconnue par sa puce' : ''}</div><div class="small soft">Format : ${s.format ? Stock.FORMATS[s.format].toLowerCase() : 'non précisé, à indiquer dans Modifier'}</div><div class="small ${dryDue(s) ? 'warn' : 'soft'}">${dryText(s)}. <button type="button" class="link small" data-act="dry-date" data-id="${s.id}">${s.dried_at ? 'Changer' : 'Noter un séchage'}</button></div></div></div>
    <form><label>Filament restant (g)<input name="remaining_g" inputmode="decimal" value="${Math.round(s.remaining_g)}"></label>
    <label>Ou poids sur la balance (g)<input name="gross" inputmode="decimal"><small>Bobine comprise. ${grams(s.core_g)} seront déduits.</small></label>
    <div class="actions"><button class="main">Corriger le restant</button><button type="button" data-act="edit-spool" data-id="${s.id}">Modifier</button><button type="button" data-act="labels" data-id="${s.id}">Étiquette</button><button type="button" data-act="minimum" data-id="${s.id}">${minimumText(s)}</button>
    ${s.usage_count ? `<button type="button" data-act="archive" data-id="${s.id}">${s.archived ? 'Désarchiver' : 'Archiver'}</button>` : `<button type="button" class="danger" data-act="del-spool" data-id="${s.id}">Supprimer</button>`}
    <button type="button" class="push" data-act="close">Fermer</button></div></form>`,
  async f => {
    let left = f.remaining_g;
    if (f.gross) {
      left = parseFloat(f.gross.replace(',', '.')) - s.core_g;
      if (!(left >= 0)) throw new Error('Ce poids est inférieur à celui de la bobine vide.');
    }
    await api('POST', `/api/spools/${s.id}/adjust`, { remaining_g: left });
    await changed('Poids corrigé');
  });
  // Le lecteur tape comme un clavier : rien ne doit s'écrire dans la fiche au scan suivant.
  if (scanned) $('#dialog [data-act=close]').focus({ preventScroll: true });
}

/* ------------------------------------------------------------ étiquettes à QR code */
function labelSpool(number) {
  const s = S.spools.find(x => Labels.number(x) === number);
  if (!s) throw new Error('Cette étiquette ne correspond à aucune bobine enregistrée. Elle a peut-être été supprimée.');
  return s;
}
const openLabel = number => spoolDetail(labelSpool(number), true);
let labelChoice = { format: 'cut', w: 50, h: 30 };
try { labelChoice = { ...labelChoice, ...JSON.parse(localStorage.getItem('suivi-etiquettes') || '{}') }; } catch { /* navigation privée */ }
async function labelForm(only) {
  const [set] = await Promise.all([api('GET', '/api/settings'), Labels.load()]);
  const list = S.spools.filter(s => only ? s.id === only : !s.archived);
  const c = labelChoice, base = onPC() ? location.origin : set.label_base || set.label_hint;
  const html = `<form data-form="labels" class="labels">
    ${only ? '' : `<div class="wide row"><button type="button" class="link small" data-all="1">Tout cocher</button><button type="button" class="link small" data-all="">Tout décocher</button></div>
    <div class="wide choices" id="label-list">${list.map(s => `<label class="check"><input type="checkbox" data-label="${s.id}" checked><span>${esc(spoolName(s))}<small>${esc(s.brand)}, ${grams(s.remaining_g)}</small></span></label>`).join('')}</div>`}
    <label class="wide">Papier<select name="format">${Object.entries(Labels.FORMATS).map(([k, f]) => `<option value="${k}" ${k === c.format ? 'selected' : ''}>${f.name}</option>`).join('')}</select></label>
    <label class="own">Largeur (mm)<input name="w" inputmode="decimal" value="${esc(c.w)}"></label><label class="own">Hauteur (mm)<input name="h" inputmode="decimal" value="${esc(c.h)}"></label>
    <label class="wide a4">Commencer à la case<input name="first" inputmode="numeric" value="1"><small>Pour une feuille déjà entamée, comptez de gauche à droite, puis ligne par ligne.</small></label>
    ${onPC() ? '' : `<label class="wide">Adresse ouverte par le QR code<input name="base" autocapitalize="off" autocorrect="off" spellcheck="false" value="${esc(base)}"><small>Celle du NAS sur votre Wi-Fi. Si elle change, les étiquettes déjà collées ne s'ouvrent plus sur le téléphone : réservez-la au NAS dans votre box. Le lecteur USB, lui, les reconnaîtra toujours.</small></label>`}
    <div class="wide"><div id="label-view"></div><p id="label-note" class="small soft" role="status"></p></div>
    <div class="actions"><button class="main roll" value="image">Créer l'image</button><button id="label-print" value="print">Imprimer</button>${only ? '<button type="button" class="push" data-act="close">Fermer</button>' : ''}</div></form>`;
  return { html, wire: form => wireLabels(form, { list, only, base, set }) };
}
async function labelDialog(only) {
  const { html, wire } = await labelForm(only);
  open(`<h2>Étiquette de la bobine</h2>${html}`);
  wire($('#dialog form'));
}
async function renderLabels() {
  if (!S.spools.some(s => !s.archived)) {
    return setHtml('<div class="empty"><p>Aucune bobine à étiqueter pour le moment.</p><p class="soft">Chaque QR code ouvre la fiche d\'une bobine de votre stock. Enregistrez d\'abord une bobine.</p><p><button class="main" data-tab="add">Importer une bobine</button></p></div>');
  }
  const { html, wire } = await labelForm(0);
  if (tab !== 'qr') return;
  delete $('#view').dataset.html;
  setHtml(`<p class="soft">Une étiquette par bobine. Le QR code ouvre sa fiche avec l'appareil photo du téléphone ou votre lecteur.</p>${html}`);
  wire($('#view form'));
}
let labelSubmit = null;
function wireLabels(form, { list, only, base, set }) {
  const c = labelChoice, find = q => form.querySelector(q);
  const read = () => {
    const f = Object.fromEntries(new FormData(form)), format = Labels.FORMATS[f.format], mm = (v, name, low, high) => {
      const n = parseFloat(String(v).replace(',', '.'));
      if (!(n >= low && n <= high)) throw new Error(`${name} : entre ${low} et ${high} mm.`);
      return n;
    };
    const size = format.w ? format : { w: mm(f.w, 'Largeur', 20, 200), h: mm(f.h, 'Hauteur', 18, 280) };
    const first = format.cols ? parseInt(f.first, 10) - 1 : 0;
    if (!(first >= 0 && first < (format.cols ? format.cols * format.rows : 1))) throw new Error(`Commencer à la case : entre 1 et ${format.cols * format.rows}.`);
    const root = onPC() ? base : f.base.trim().replace(/\/+$/, '');
    // Une étiqueteuse n'imprime qu'en noir : la pastille de couleur n'y servirait à rien.
    const items = (only ? list : list.filter(s => find(`[data-label="${s.id}"]`).checked)).map(s => ({
      url: `${root}/b/${Labels.number(s)}`, lines: [spoolKind(s), spoolColor(s) || 'Couleur non nommée', s.brand], title: esc(spoolKind(s)), brand: esc(s.brand),
      color: `${format.cols ? `<i style="background:${color(s.color_hex)}"></i>` : ''}${esc(spoolColor(s) || 'Couleur non nommée')}` }));
    return { key: f.format, f: size, first, items };
  };
  const withQr = items => items.map(i => ({ ...i, qr: Labels.qr(i.url) }));
  const draw = () => {
    const format = Labels.FORMATS[form.elements.format.value], a4 = !!format.cols, note = find('#label-note');
    form.querySelectorAll('.own').forEach(x => { x.hidden = !!format.w; }); find('.a4').hidden = !a4; find('.roll').hidden = a4;
    find('#label-print').classList.toggle('main', a4);
    try {
      const { f, items, first } = read(), pages = a4 ? Math.ceil((first + items.length) / (f.cols * f.rows)) : items.length;
      find('#label-view').innerHTML = items.length ? Labels.one(withQr(items.slice(0, 1))[0], f.w, f.h) : '';
      note.className = 'small soft';
      note.textContent = `${a4 ? `${count(items.length, 'étiquette')}, ${count(pages, 'page')}. Dans la fenêtre d'impression, choisissez l'échelle 100 % et aucune marge.`
        : `${count(items.length, 'étiquette')}. Si votre étiqueteuse a sa propre application, comme NIIMBOT, créez l'image puis ouvrez-la dans cette application. Le bouton Imprimer convient à une étiqueteuse installée comme imprimante sur cet appareil.`}${onPC() ? ' Le QR code se lit avec un lecteur branché à cet ordinateur, pas avec un téléphone.' : ''}`;
    } catch (e) { find('#label-view').innerHTML = ''; note.className = 'small warn'; note.textContent = e.message; }
  };
  labelSubmit = async (f, button) => {
    const plan = read();
    if (!plan.items.length) throw new Error('Cochez au moins une bobine.');
    if (!onPC() && f.base.trim() !== set.label_base) { await api('PUT', '/api/settings', { label_base: f.base }); set.label_base = f.base.trim(); }
    labelChoice = { format: plan.key, w: c.w, h: c.h, ...(plan.key === 'single' ? { w: plan.f.w, h: plan.f.h } : {}) };
    try { localStorage.setItem('suivi-etiquettes', JSON.stringify(labelChoice)); } catch { /* navigation privée */ }
    if (button && button.value === 'image' && !button.hidden) return showImages(plan);
    const { css, html } = Labels.pages(withQr(plan.items), plan.f, plan.first);
    $('#labels').innerHTML = `<style>${css}</style>${html}`;
    if ($('#dialog').open) $('#dialog').close();
    window.print();
  };
  form.oninput = draw;
  form.querySelectorAll('[data-all]').forEach(b => { b.onclick = () => { form.querySelectorAll('[data-label]').forEach(x => { x.checked = !!b.dataset.all; }); draw(); }; });
  draw();
}
let labelUrls = [];
async function showImages({ items, f }) {
  labelUrls.forEach(u => URL.revokeObjectURL(u)); labelUrls = [];
  for (const i of items) labelUrls.push(URL.createObjectURL(await Labels.image(i.url, i.lines, f.w, f.h)));
  const name = i => `etiquette-${i.lines.join('-').normalize('NFD').replace(/[\u0300-\u036f]/g, '').replace(/[^\w]+/g, '-').slice(0, 60)}.png`.toLowerCase();
  open(`<h2>${items.length > 1 ? 'Images des étiquettes' : 'Image de l\'étiquette'}</h2><p class="soft">${Scan.phone ? 'Gardez le doigt appuyé sur l\'image, puis enregistrez-la dans Photos.' : 'Téléchargez l\'image.'} Dans l'application de l'étiqueteuse, créez une étiquette de ${f.w.toLocaleString('fr-FR')} × ${f.h.toLocaleString('fr-FR')} mm, ajoutez l'image et étirez-la sur toute l'étiquette.</p>
    <div class="images">${items.map((i, n) => `<figure><img src="${labelUrls[n]}" alt="${esc(i.lines.filter(Boolean).join(', '))}"><figcaption><a class="button" href="${labelUrls[n]}" download="${esc(name(i))}">Télécharger</a></figcaption></figure>`).join('')}</div>
    <div class="actions"><button type="button" class="push" data-act="close">Fermer</button></div>`);
}

function choices(selected, hint) {
  const list = S.spools.filter(s => !s.archived || s.id === selected);
  const score = s => (hint && s.material === hint.material ? 2 : 0) + (hint && s.color_hex === (hint.color || '').toUpperCase() ? 1 : 0);
  return list.sort((a, b) => score(b) - score(a)).map(s => `<button type="button" data-pick="${s.id}" ${s.id === selected ? 'aria-current="true"' : ''}>
    ${photo(s.color_code, `<i class="dot" style="background:${color(s.color_hex)}"></i>`)}<span>${esc(spoolName(s))} <small class="soft">${esc(s.brand)}</small></span><span class="num">${grams(s.remaining_g)}</span></button>`).join('')
    || '<p class="soft">Aucune bobine enregistrée.</p>';
}

let onPick = null;
async function slotDialog(slot) {
  const sl = S.printer.slots.find(x => x.slot === slot);
  const preset = { slot };
  if (sl.present && sl.material) {
    Object.assign(preset, { material: sl.material, color_hex: sl.color, tag: sl.tag, initial_g: sl.weight || 1000,
      brand: sl.tag ? 'Bambu Lab' : '', variant: sl.variant.replace(sl.material, '').trim() });
    // La puce donne la gamme et la couleur ; le catalogue en donne le nom.
    const list = sl.variant ? (await loadCatalog().catch(() => ({ items: [] }))).items : [];
    const known = list.find(i => i.range === sl.variant && i.colors[0] === sl.color.toUpperCase());
    if (known) Object.assign(preset, { color_name: known.name, material: known.material, variant: known.variant });
  }
  onPick = async id => {
    // Une bobine Bambu déjà saisie à la main est reliée à sa puce, pour être reconnue ensuite.
    if (sl.tag && !byId(id).tag) await api('PATCH', `/api/spools/${id}`, { tag: sl.tag });
    await api('PUT', `/api/slots/${slot}`, { spool_id: id });
    await changed('Bobine en place');
  };
  open(`<h2>${slotName(slot)}</h2><p class="soft">Quelle bobine est à cet emplacement ?</p>
    <div class="choices">${choices(sl.spool_id, { material: sl.material, color: sl.color })}</div>
    <div class="actions"><button type="button" class="main" id="new-here">Nouvelle bobine</button>
    ${sl.spool_id ? '<button type="button" id="clear">Retirer</button>' : ''}<button type="button" class="push" data-act="close">Fermer</button></div>`);
  $('#new-here').onclick = () => spoolForm(null, preset);
  if ($('#clear')) $('#clear').onclick = guard(async () => { await api('PUT', `/api/slots/${slot}`, { spool_id: null }); await changed('Emplacement libéré'); });
}

const spoolSelect = selected => `<label class="wide">Bobine<select name="spool_id"><option value="">À choisir</option>${S.spools.filter(s => !s.archived || s.id === selected)
  .map(s => `<option value="${s.id}" ${s.id === selected ? 'selected' : ''}>${esc([spoolName(s), s.brand].filter(Boolean).join(', '))} (${grams(s.remaining_g)})</option>`).join('')}</select></label>`;

function usageForm(title, usage, extra, submit) {
  open(`<h2>${esc(title)}</h2><form>${extra}${spoolSelect(usage.spool_id)}
    <label class="wide">Poids utilisé (g)<input name="used_g" inputmode="decimal" required value="${usage.used_g ?? ''}">${usage.planned_g ? `<small>Prévu à la découpe : ${grams1(usage.planned_g)}</small>` : ''}</label>
    <div class="actions"><button class="main">Enregistrer</button>${cancel}</div></form>`, submit);
}

function confirmBox(title, text, action, run) {
  open(`<h2>${esc(title)}</h2><form><p class="wide">${esc(text)}</p><div class="actions"><button class="main">${esc(action)}</button>${cancel}</div></form>`, run);
}

/* ------------------------------------------------------------ carte SD */
const megas = n => `${(n / 1e6).toLocaleString('fr-FR', { maximumFractionDigits: n < 1e7 ? 1 : 0 })} Mo`;
/* ------------------------------------------------------------ fichier 3MF d'une impression */
const fileName = (name, model) => `${name.replace(/(\.gcode)?\.3mf$/i, '').replace(/[\x00-\x1f/\\:*?"<>|]+/g, ' ').trim().slice(0, 120) || 'impression'}${model ? '' : '.gcode'}.3mf`;
function saveFile(p, kind) {
  const original = kind === 'original', model = original || p.file_model;
  return saveAs(name => `/api/prints/${p.id}/file?kind=${kind}&name=${encodeURIComponent(name)}`, fileName(original ? p.project.name : p.name, model),
    original ? p.project.size : p.file_size, `Enregistrer ${original ? 'l\'original' : model ? 'le fichier imprimé' : 'le fichier découpé'}`);
}
async function saveAs(url, name, size, title) {
  // Chrome et Edge, en https : la fenêtre « Enregistrer sous » de l'ordinateur, avec le nom et le dossier.
  if (window.showSaveFilePicker) {
    let target;
    try { target = await showSaveFilePicker({ suggestedName: name, types: [{ description: 'Fichier 3MF', accept: { 'model/3mf': ['.3mf'] } }] }); }
    catch (e) { if (e.name === 'AbortError') return; }      // refusée par le navigateur : téléchargement classique
    if (target) {
      try {
        toast('Enregistrement en cours…');
        const res = await fetchFile(url(name));
        await res.body.pipeTo(await target.createWritable());
        const sent = +res.headers.get('Content-Length');
        if (sent && (await target.getFile()).size !== sent) throw new Error('Le fichier est arrivé incomplet. Recommencez.');
      } catch (e) {
        try { await target.remove(); } catch { /* le navigateur ne sait pas retirer le fichier vide */ }
        throw e instanceof NoSession || !(e instanceof TypeError) ? e : new Error('Le transfert a été interrompu. Recommencez.');
      }
      return toast(`Fichier enregistré : ${target.name}`);
    }
  }
  open(`<h2>${title}</h2><form><label class="wide">Nom du fichier<input name="name" value="${esc(name)}" maxlength="140" autocomplete="off" required></label>
    <p class="wide small soft">${Scan.phone ? 'Le fichier va dans les téléchargements. Sur iPhone, vous le retrouvez dans l\'app Fichiers.' : 'Le fichier va dans le dossier de téléchargement du navigateur. Pour choisir le dossier à chaque fois, activez l\'option qui demande où enregistrer les fichiers dans ses réglages.' + (onPC() ? '' : ' Avec Chrome ou Edge, ouvrez l\'application par QuickConnect pour avoir directement la fenêtre « Enregistrer sous ».')}</p>
    <div class="actions"><button class="main">Télécharger (${megas(size)})</button>${cancel}</div></form>`, async f => {
    await api('GET', '/api/state');                 // une session terminée se voit ici, pas dans le fichier
    const a = document.createElement('a');
    a.href = link(url(/\.3mf$/i.test(f.name.trim()) ? f.name.trim() : fileName(f.name, !/\.gcode\.3mf$/i.test(name)))); a.download = '';
    document.body.append(a); a.click(); a.remove();
    $('#dialog').close(); toast('Téléchargement lancé');
  });
}

/* Fichier découpé donné par la personne : certains modèles le gardent dans une mémoire que l'application ne lit pas. */
function attachSliced(id) {
  const input = Object.assign(document.createElement('input'), { type: 'file', accept: '.3mf' });
  input.onchange = guard(async () => {
    const file = input.files[0];
    if (!file) return;
    if (!/\.3mf$/i.test(file.name)) throw new Error('Choisissez un fichier .gcode.3mf.');
    const r = await upload(file, false, n => toast(`Lecture du fichier… ${n} %`));
    await api('POST', `/api/prints/${id}/sliced`, { token: r.path.split('/')[2] });
    if (tab === 'history') await loadHistory();
    await refresh(); toast('Poids ajouté à l\'impression');
  });
  input.click();
}
/* Original d'une impression : reconnu par son nom, ou choisi ici. */
async function projectDialog(p) {
  const list = await api('GET', '/api/projects');
  const set = async id => { await api('PUT', `/api/prints/${p.id}/project`, { project_id: id }); await changed(id === null ? 'Original détaché' : 'Original joint'); };
  open(`<h2>Original de « ${esc(p.name)} »</h2><form>
    ${list.length ? `<label class="wide">Originaux déjà sur le ${S.machine}<select name="id"><option value="">Aucun</option>${list.map(x => `<option value="${x.id}" ${p.project && p.project.id === x.id ? 'selected' : ''}>${esc(x.name)}, ${new Date(x.created_at * 1000).toLocaleString('fr-FR', { day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit' })}</option>`).join('')}</select></label>` : '<p class="wide">Aucun original sur le ' + S.machine + ' pour le moment.</p>'}
    <p class="wide small soft">L'original est le projet .3mf que vous enregistrez dans Bambu Studio. Ceux que vous importez sont reliés tout seuls à l\'impression du même nom.</p>
    <p id="project-state" class="wide small" role="status"></p>
    <div class="actions">${list.length ? '<button class="main">Enregistrer</button>' : ''}<button type="button" id="project-file" class="${list.length ? '' : 'main'}">Choisir un fichier</button>${cancel}</div></form>`,
  f => set(f.id ? +f.id : null));
  $('#project-file').onclick = () => {
    const input = Object.assign(document.createElement('input'), { type: 'file', accept: '.3mf' });
    input.onchange = async () => {
      const file = input.files[0], state = $('#project-state'), button = $('#project-file');
      if (!file || !state) return;
      button.disabled = true;
      try {
        const r = await upload(file, true, n => { state.textContent = `Copie sur le ${S.machine}… ${n} %`; });
        if (!r.project_id) throw new Error(r.refused);
        if (state.isConnected) await set(r.project_id);
      } catch (e) { uploads.delete(file); state.textContent = e.message; button.disabled = false; }
    };
    input.click();
  };
}

async function sdDialog() {
  open(`<h2>${cap(S.printer.support)} de l'imprimante</h2><p>Lecture des fichiers…</p>`);
  let card;
  try { card = await api('GET', '/api/sd'); } catch (e) { $('#dialog').close(); throw e; }
  const why = { saved: 'Poids enregistré', waiting: 'Imprimé, poids pas encore enregistré', unknown: 'Jamais imprimé avec l\'application, peut-être un modèle à vous' };
  const files = card.files;
  if (!files.length) return open(`<h2>${cap(S.printer.support)} de l'imprimante</h2><p>Aucun fichier d'impression.</p><div class="actions"><button type="button" data-act="close">Fermer</button></div>`);
  open(`<h2>${cap(S.printer.support)} de l'imprimante</h2><p class="soft">${files.length} fichier${files.length > 1 ? 's' : ''} d'impression, ${megas(files.reduce((t, f) => t + f.size, 0))}. Les vidéos et les autres dossiers ne sont pas concernés.</p>
    ${card.busy ? '<p class="notice">Une impression est en cours, ou l\'imprimante n\'a pas encore donné son état. La suppression est bloquée pour le moment.</p>' : ''}
    <form>${card.busy ? '' : `<div class="wide row"><button type="button" class="link small" data-pick-files="all">Tout sélectionner</button>${files.some(f => f.state !== 'saved') && files.some(f => f.state === 'saved') ? '<button type="button" class="link small" data-pick-files="saved">Seulement ceux dont le poids est enregistré</button>' : ''}<button type="button" class="link small" data-pick-files="none">Tout désélectionner</button></div>`}
    <div class="wide choices">${files.map((f, i) => `<label class="check file"><input type="checkbox" data-file="${i}" ${card.busy ? 'disabled' : ''}><span>${esc(f.name)}<small class="${f.state === 'saved' ? '' : 'warn'}">${why[f.state]}, ${megas(f.size)}</small></span></label>`).join('')}</div>
    <div class="actions"><button class="main" id="sd-go"></button><button type="button" class="push" data-act="close">Fermer</button></div></form>`,
  async () => {
    const list = picked();
    confirmBox(`Supprimer ${list.length} fichier${list.length > 1 ? 's' : ''} ?`, `${list.slice(0, 8).map(f => f.name).join(', ')}${list.length > 8 ? ` et ${list.length - 8} autre(s)` : ''}. C'est définitif : l'imprimante ne pourra plus les relancer. L'historique et les poids enregistrés sont conservés.`, 'Supprimer définitivement',
      async (_, button) => {
        if (button) { button.disabled = true; button.textContent = 'Suppression…'; }
        try {
          const r = await api('POST', '/api/sd/delete', { paths: list.map(f => f.path) });
          $('#dialog').close();
          toast(`${r.deleted} fichier(s) supprimé(s), ${megas(r.size)} libérés${r.failed ? `. ${r.failed} non supprimé(s)` : ''}`);
        } catch (e) { $('#dialog').close(); throw e; }
      });
  });
  const picked = () => [...document.querySelectorAll('[data-file]:checked')].map(x => files[x.dataset.file]);
  const count = () => { const list = picked(); $('#sd-go').disabled = !list.length; $('#sd-go').textContent = list.length ? `Supprimer ${list.length} fichier${list.length > 1 ? 's' : ''} (${megas(list.reduce((t, f) => t + f.size, 0))})` : 'Supprimer'; };
  $('#dialog form').onchange = count; count();
  document.querySelectorAll('[data-pick-files]').forEach(b => { b.onclick = () => {
    const what = b.dataset.pickFiles;
    document.querySelectorAll('[data-file]').forEach(x => { x.checked = what === 'all' || (what === 'saved' && files[x.dataset.file].state === 'saved'); });
    count();
  }; });
}

/* ------------------------------------------------------------ codes-barres */
const scanNote = r => {
  const same = r.source ? S.spools.filter(s => !s.archived && ['brand', 'material', 'variant', 'color_name'].every(k => s[k] === r.fields[k])).length : 0;
  return r.source ? `<p><strong class="ok">Étiquette reconnue : ${esc(spoolName(r.fields))}.</strong> <span class="small soft">Code ${esc(r.barcode)}. ${same ? `Vous en avez déjà ${same} en stock.` : 'Vous n\'en avez pas encore.'}</span></p>`
    : `<p><strong class="warn">Code ${esc(r.barcode)} inconnu.</strong> Choisissez la bobine cette fois-ci : l'application la reconnaîtra aux prochains scans.</p>`;
};
async function useBarcode(value) {
  const label = Labels.parse(value);
  if (label) return openLabel(label);
  const r = await api('POST', '/api/barcode', { barcode: value });
  spoolForm(null, { ...r.fields, scan: r });
}
function scanDialog(use) {
  open(`<h2>${use === lookStock ? 'Voir le stock d\'une couleur' : 'Scanner une étiquette'}</h2><p class="soft">Photographiez le code-barres ou votre étiquette à QR code, de près et bien net. La photo reste sur votre appareil.</p>
    <p><button type="button" class="main" id="scan-photo">${Scan.phone ? 'Prendre une photo' : 'Choisir une photo'}</button></p>
    <p id="scan-state" role="status"></p>
    <form><label class="wide">Ou scannez ici, ou tapez les chiffres<input name="barcode" autocomplete="off" autocapitalize="off" spellcheck="false" required placeholder="Code-barres, ou code couleur à 5 chiffres"></label>
    <div class="actions"><button>Chercher</button><button type="button" class="push" data-act="close">Fermer</button></div></form>`,
  f => use(f.barcode));
  $('#scan-photo').onclick = () => scanPhoto(use);
  $(Scan.phone ? '#scan-photo' : '#dialog [name=barcode]').focus();
}
function scanPhoto(use) {
  // Aucune attente avant click() : l'iPhone n'ouvre l'appareil photo que dans la foulée d'un appui.
  const input = Object.assign(document.createElement('input'), { type: 'file', accept: 'image/*' });
  if (Scan.phone) input.setAttribute('capture', 'environment');
  input.onchange = guard(async () => {
    const file = input.files[0], state = $('#scan-state');
    if (!file || !state) return;
    state.className = ''; state.textContent = 'Lecture de la photo…'; $('#scan-photo').disabled = true;
    try {
      const code = await Scan.read(file);
      if (!state.isConnected) return;       // fenêtre fermée ou remplacée pendant la lecture
      if (code) return await use(code);
      state.className = 'warn'; state.textContent = 'Aucun code lisible sur cette photo. Rapprochez-vous, évitez les reflets, ou tapez les chiffres ci-dessous.';
    } catch (e) { state.className = 'warn'; state.textContent = e.message; }
    finally { if ($('#scan-photo')) $('#scan-photo').disabled = false; }
  });
  input.click();
}
/* Un lecteur « tape » le code très vite puis la touche Entrée. On ne l'écoute que s'il est déclaré dans les réglages. */
Scan.listen(code => {
  if (!S || !S.scanner || tab === 'settings') return false;
  if ($('#dialog').open && !$('#dialog [data-scanned]')) toast('Terminez d\'abord avec cette fenêtre, puis scannez à nouveau.');
  else guard(tab === 'spools' ? lookStock : useBarcode)(code);
  return true;
});

/* ------------------------------------------------------------ catalogue Bambu et stock */
const browse = { range: 'PLA Basic', words: '', stock: '', form: '' };
/* Format d'une offre, comme l'écrit la boutique. Elle ne le précise pas pour toutes les gammes. */
const FORMS = [[true, 'Recharge'], [false, 'Avec bobine'], [null, 'Format non précisé']];
const formName = refill => FORMS.find(f => f[0] === refill)[1];
const FORM_FILTER = { refill: true, spool: false };

/* Stock en ligne d'une couleur, séparé entre la recharge et la version avec bobine. */
function storeLink(code) {
  const shop = shopOffers[code];
  if (!shop) return '<span class="small soft">Boutique…</span>';
  const out = (url, text) => `<a class="button" href="${esc(url)}" target="_blank" rel="noopener noreferrer">${text}</a>`;
  if (!shop.offers.length) return `<div class="offer"><span class="small soft">${shop.read ? 'Plus en vente' : 'Stock en ligne inconnu'}</span>${out(shop.url, shop.read ? 'Voir la gamme' : 'Boutique')}</div>`;
  const unsaid = shop.offers.some(o => o.refill === null);
  return FORMS.filter(([refill]) => browse.form ? refill === FORM_FILTER[browse.form] : refill !== null || unsaid).map(([refill, label]) => {
    const list = shop.offers.filter(o => o.refill === refill);
    if (!list.length) return unsaid ? '' : `<div class="offer"><span class="small soft">${label} : non proposé</span></div>`;
    return list.map(o => `<div class="offer"><span class="small"><strong>${label}</strong>${/^1\s*kg$/i.test(o.weight) ? '' : ` ${esc(o.weight)}`}${o.price && o.currency === 'EUR' ? `, ${euros(o.price)}` : ''}<br>
      <span class="${o.stock ? 'ok' : 'warn'}">${o.stock ? 'En stock en ligne' : `En rupture${o.back ? `, retour prévu le ${new Date(o.back * 1000).toLocaleDateString('fr-FR')}` : ''}`}</span></span>${out(o.url, 'Boutique')}</div>`).join('');
  }).join('');
}

function renderCatalog() {
  if (!catalog) return;
  const stock = new Map();
  for (const s of S.spools.filter(s => !s.archived && s.color_code)) {
    const x = stock.get(s.color_code) || { n: 0, g: 0 };
    x.n++; x.g += Math.max(s.remaining_g, 0); stock.set(s.color_code, x);
  }
  if (!$('#cat-list')) {
    const ranges = [...new Set(catalog.items.map(i => i.range))].sort((a, b) => a.localeCompare(b, 'fr'));
    setHtml(`<div class="bar"><input id="browse-words" class="grow" type="search" placeholder="Chercher une couleur ou un code dans tout le catalogue" aria-label="Chercher dans le catalogue" value="${esc(browse.words)}">
      <select id="browse-range" aria-label="Gamme"><option value="">Toutes les gammes</option>${ranges.map(r => `<option ${r === browse.range ? 'selected' : ''}>${esc(r)}</option>`).join('')}</select>
      <select id="browse-stock" aria-label="Stock"><option value="">Tout afficher</option><option value="yes" ${browse.stock === 'yes' ? 'selected' : ''}>Chez moi</option><option value="no" ${browse.stock === 'no' ? 'selected' : ''}>Pas chez moi</option></select></div>
      <div id="browse-form" class="pills" role="group" aria-label="Format">${[['', 'Tous'], ['refill', 'Recharge'], ['spool', 'Avec bobine']].map(([k, name]) => `<button type="button" data-form-filter="${k}">${name}</button>`).join('')}</div>
      <div class="bar"><p id="browse-sum" class="soft num grow"></p><button id="browse-check">Vérifier le stock en ligne</button></div><div id="cat-list"></div>`);
    $('#browse-words').oninput = e => { browse.words = e.target.value; renderCatalog(); };
    $('#browse-range').onchange = e => { browse.range = e.target.value; browse.words = $('#browse-words').value = ''; renderCatalog(); };
    $('#browse-check').onclick = guard(async e => {
      e.target.disabled = true; e.target.textContent = 'Vérification…';
      try {
        // Les prix se relisent gamme par gamme, celles à l'écran d'abord.
        checkedAt = Date.now(); formAsked.clear();
        Object.keys(shopOffers).forEach(c => delete shopOffers[c]);
        const colors = api('POST', '/api/catalog/refresh').then(c => { catalog = c; }, () => toast('Liste des couleurs non actualisée. Le stock est vérifié quand même.'));
        const first = [...document.querySelectorAll('.range')].find(x => x.getBoundingClientRect().bottom > 0);
        await Promise.all([colors, first && askOffers(first.dataset.codes.split(','))]);
        if (tab !== 'catalog') return;
        delete $('#cat-list').dataset.html; renderCatalog();
        const known = first && shopOffers[first.dataset.codes.split(',')[0]];
        toast(known && known.read && known.at * 1000 > checkedAt - 65000 ? 'Stock en ligne vérifié' : 'La boutique n\'a pas répondu. Réessayez plus tard.');
      } finally { e.target.disabled = false; e.target.textContent = 'Vérifier le stock en ligne'; }
    });
    $('#browse-form').onclick = e => { const b = e.target.closest('button'); if (b) { browse.form = b.dataset.formFilter; formAsked.clear(); renderCatalog(); } };
    $('#browse-stock').onchange = e => { browse.stock = e.target.value; renderCatalog(); };
  }
  const want = plain(browse.words).split(/\s+/).filter(Boolean);
  const base = catalog.items.filter(i => want.length ? want.every(w => plain(`${i.range} ${i.name} ${i.code}`).includes(w)) : !browse.range || i.range === browse.range);
  document.querySelectorAll('[data-form-filter]').forEach(b => b.setAttribute('aria-pressed', b.dataset.formFilter === browse.form));
  const mine = base.filter(i => !browse.stock || stock.has(i.code) === (browse.stock === 'yes'));
  const offersOf = i => (shopOffers[i.code] || { offers: [] }).offers;
  const found = browse.form ? mine.filter(i => offersOf(i).some(o => o.refill === FORM_FILTER[browse.form])) : mine;
  const waiting = browse.form ? askForms(mine) : false;
  $('#browse-sum').textContent = `${base.filter(i => stock.has(i.code)).length} couleur(s) chez moi sur ${base.length}.`;
  if (browse.form) {
    const unsaid = mine.filter(i => offersOf(i).some(o => o.refill === null)).length;
    const unread = mine.filter(i => !(shopOffers[i.code] || {}).read).length;
    $('#browse-sum').textContent = waiting ? 'Lecture de la boutique Bambu Lab…'
      : `${count(found.length, 'couleur')} ${browse.form === 'refill' ? 'en recharge' : 'avec bobine'} sur ${mine.length}.${unsaid ? ` Format non précisé par la boutique pour ${unsaid}.` : ''}${unread ? ` Pas d\'information dans la boutique pour ${unread}.` : ''}`;
  }
  const groups = new Map();
  for (const i of found) groups.set(i.range, [...(groups.get(i.range) || []), i]);
  const html = [...groups].map(([range, items]) => `<section class="range" data-codes="${items.map(i => esc(i.code)).join(',')}"><h2>${esc(range)}</h2><p class="small soft" data-at="${esc(items[0].code)}">${readAt(items[0].code)}</p><div class="spools">${items.map(i => {
    const have = stock.get(i.code);
    return `<div class="color ${have ? 'have' : ''}">${photo(i.code, `<i class="dot" style="background:${swatch(i.colors)}"></i>`, null, false)}<div><strong>${esc(i.name || i.code)}</strong> <span class="small soft">(${esc(i.code)})</span>
      <div class="small ${have ? 'ok' : 'soft'}">${have ? `Chez moi : ${have.n} bobine${have.n > 1 ? 's' : ''}, ${grams(have.g)}` : 'Pas chez moi'}</div></div><div class="shop" data-shop="${esc(i.code)}">${storeLink(i.code)}</div><button class="link small follow" data-act="minimum" data-code="${esc(i.code)}">${minimumText(i)}</button></div>`;
  }).join('')}</div></section>`).join('') || (waiting ? '' : '<div class="empty"><p>Aucune couleur ne correspond.</p></div>');
  const list = $('#cat-list');
  if (list.dataset.html === html) return;
  list.innerHTML = html; list.dataset.html = html;
  // Les prix et photos d'une gamme ne sont demandés que lorsqu'elle apparaît à l'écran.
  if (rangeWatch) rangeWatch.disconnect();
  rangeWatch = new IntersectionObserver(seen => seen.filter(x => x.isIntersecting).forEach(x => { rangeWatch.unobserve(x.target); const codes = x.target.dataset.codes.split(','); askPhotos(codes); askOffers(codes); }), { rootMargin: '200px' });
  list.querySelectorAll('.range').forEach(x => rangeWatch.observe(x));
}
/* ------------------------------------------------------------ Autres marques : références de la personne */
let products = [], otherWords = '';
async function loadProducts() {
  products = await api('GET', '/api/products');
  if (tab === 'others') renderProducts();
}
function renderProducts() {
  if (!$('#ref-list')) {
    setHtml(`<div class="bar"><input id="ref-words" class="grow" type="search" placeholder="Chercher une marque, une matière, une couleur" aria-label="Chercher dans les autres marques" value="${esc(otherWords)}">
      <button class="main" data-act="new-ref">Ajouter<span class="long"> une référence</span></button></div><div id="ref-list"></div>`);
    $('#ref-words').oninput = e => { otherWords = e.target.value; renderProducts(); };
  }
  const want = plain(otherWords).split(/\s+/).filter(Boolean), groups = new Map();
  for (const p of products.filter(p => want.every(w => plain(`${p.brand} ${spoolName(p)}`).includes(w)))) groups.set(p.brand, [...(groups.get(p.brand) || []), p]);
  $('#ref-list').innerHTML = [...groups].map(([brand, items]) => `<section class="range"><h2>${esc(brand || 'Marque non précisée')}</h2><div class="spools">${items.map(p => `<div class="color ${p.count ? 'have' : ''}"><i class="dot" style="background:${color(p.color_hex)}"></i><div>
      <strong>${esc(p.color_name || spoolKind(p))}</strong>${p.color_name ? ` <span class="small soft">${esc(spoolKind(p))}</span>` : ''}
      <div class="small ${p.count ? 'ok' : 'soft'}">${p.count ? `Chez moi : ${count(p.count, 'bobine')}, ${grams(p.grams)}` : 'Pas chez moi'}</div></div>
      <div class="shop"><button data-act="stock-ref" data-id="${p.id}" aria-label="Ajouter au stock une bobine ${esc(`${p.brand} ${spoolName(p)}`)}">Ajouter au stock</button><button data-act="edit-ref" data-id="${p.id}" aria-label="Modifier ${esc(`${p.brand} ${spoolName(p)}`)}">Modifier</button><button class="link small" data-act="minimum" data-ref="${p.id}">${minimumText(p)}</button></div></div>`).join('')}</div></section>`).join('')
    || (products.length ? '<div class="empty"><p>Aucune référence ne correspond.</p></div>' : '<div class="empty"><p>Aucun filament d\'une autre marque pour le moment.</p><p class="soft">Enregistrez ici vos références, par exemple R3D ou eSUN. Une bobine d\'une autre marque ajoutée à votre stock y apparaît aussi.</p></div>');
}
function refForm(p) {
  const v = p || { material: 'PLA', color_hex: '1F8A70', initial_g: 1000, core_g: 250 }, brands = [...new Set(products.map(x => x.brand).filter(Boolean))];
  open(`<h2>${p ? 'Modifier la référence' : 'Ajouter une référence'}</h2><form>
    <label>Marque<input name="brand" list="brands" required placeholder="R3D, eSUN" value="${esc(v.brand)}"><datalist id="brands">${brands.map(b => `<option value="${esc(b)}">`).join('')}</datalist></label>
    <label>Matière<input name="material" list="mats" required value="${esc(v.material)}"><datalist id="mats">${MATERIALS.map(m => `<option value="${m}">`).join('')}</datalist></label>
    <label>Variante<input name="variant" placeholder="Mat, Silk" value="${esc(v.variant)}"></label>
    <label>Nom de la couleur<input name="color_name" value="${esc(v.color_name)}"></label>
    <label>Couleur<input name="color_hex" type="color" value="${color(v.color_hex)}"></label>
    <label>Prix (€)<input name="price" inputmode="decimal" value="${esc(v.price)}"></label>
    <label>Filament par bobine (g)<input name="initial_g" inputmode="decimal" required value="${v.initial_g}"></label>
    <label>Bobine vide (g)<input name="core_g" inputmode="decimal" required value="${v.core_g}"></label>
    ${p && p.count ? '<p class="wide small soft">La marque, la matière et la couleur seront aussi corrigées sur vos bobines de cette référence.</p>' : ''}
    <div class="actions"><button class="main">Enregistrer</button>${p ? `<button type="button" class="danger" data-act="del-ref" data-id="${p.id}">Supprimer</button>` : ''}${cancel}</div></form>`,
  async f => { await api(p ? 'PATCH' : 'POST', p ? `/api/products/${p.id}` : '/api/products', f); await changed('Référence enregistrée'); });
}
const refById = b => products.find(p => p.id === +b.dataset.id);
const readAt = code => { const s = shopOffers[code]; return s && s.read ? `Stock en ligne lu le ${new Date(s.at * 1000).toLocaleString('fr-FR', { dateStyle: 'short', timeStyle: 'short' })}` : ''; };
let checkedAt = 0;
/* Le filtre Recharge ou Avec bobine a besoin des fiches de toutes les gammes affichées. Chaque couleur n'est demandée
   qu'une fois par choix de filtre, par petits groupes, et la liste se complète au fur et à mesure. */
const formAsked = new Set();
let formBusy = false;
function askForms(items) {
  const next = items.filter(i => !shopOffers[i.code] && !formAsked.has(i.code)).slice(0, 60).map(i => i.code);
  if (next.length && !formBusy) {
    formBusy = true; next.forEach(c => formAsked.add(c));
    askOffers(next).finally(() => { formBusy = false; if (tab === 'catalog') renderCatalog(); });
  }
  return formBusy || items.some(i => asked.has(i.code));
}
let rangeWatch = null;
const asked = new Set();
async function askOffers(codes) {
  codes = codes.filter(c => !shopOffers[c] && !asked.has(c));
  if (!codes.length) return;
  codes.forEach(c => asked.add(c));
  const age = checkedAt ? `&max_age=${Math.round((Date.now() - checkedAt) / 1000)}` : '';
  try { Object.assign(shopOffers, await api('GET', `/api/shop?codes=${codes.join(',')}${age}`)); }
  catch { document.querySelectorAll('[data-shop]').forEach(x => { if (codes.includes(x.dataset.shop)) x.innerHTML = '<span class="small soft">Boutique injoignable</span>'; }); return; }
  finally { codes.forEach(c => asked.delete(c)); }
  document.querySelectorAll('[data-shop]').forEach(x => { if (codes.includes(x.dataset.shop)) x.innerHTML = storeLink(x.dataset.shop); });
  document.querySelectorAll('[data-at]').forEach(x => { x.textContent = readAt(x.dataset.at); });
  if (browse.form && tab === 'catalog') renderCatalog();
}

/* ------------------------------------------------------------ onglet Fichiers : rangement par dossier */
let library = null, inFolder = null;          // null : la liste des dossiers ; '' : les fichiers sans dossier
async function loadLibrary() {
  library = await api('GET', '/api/library');
  if (inFolder && ![...library.folders, ...library.deep].includes(inFolder)) inFolder = null;
  if (tab === 'files') renderFiles();
}
async function scanFiles(button) {
  button.disabled = true; button.textContent = 'Recherche…';
  try {
    const r = library = await api('POST', '/api/library/scan');
    if (tab === 'files') renderFiles();
    const where = r.inner ? 'le dossier de l\'application' : `« ${r.where} »`;
    open(`<h2>${r.found ? `${count(r.found, 'fichier')} 3MF` : 'Aucun fichier 3MF'} dans ${esc(where)}</h2>
      ${r.found ? `<p>${r.below ? `Dont ${r.below} dans des sous-dossiers. ` : ''}Vous les retrouvez dans cet onglet, chacun dans son dossier.</p>` : '<p>Déposez vos fichiers dans ce dossier, puis relancez la recherche.</p>'}
      ${r.complete ? '' : '<p class="warn">Ce dossier est très grand : la recherche s\'est arrêtée avant la fin. Il peut rester des fichiers non trouvés.</p>'}
      ${r.denied ? `<p class="warn">${count(r.denied, 'dossier')} non lu${r.denied > 1 ? 's' : ''} : l'application n'en a pas le droit.</p>` : ''}
      <p class="small soft">La recherche ne déplace et ne modifie aucun fichier.</p><div class="actions"><button class="main" data-act="close">Fermer</button></div>`);
  } finally { button.disabled = false; button.textContent = 'Scanner le dossier'; }
}
/* Filaments demandés par les fichiers affichés, lus par le serveur ; la comparaison suit le stock à chaque affichage. */
const fileNeeds = new Map(), needsKey = f => [f.folder, f.name, f.date, f.size].join('\n');
async function askNeeds(f) {
  const r = await api('POST', '/api/library/needs', { folder: f.folder, name: f.name });
  fileNeeds.set(needsKey(f), r.files[f.name]);
  return r.files[f.name];
}
let readingNeeds = '';
async function loadNeeds() {
  const folder = inFolder, files = folderFiles(folder);
  if (readingNeeds === `\n${folder}` || files.every(f => fileNeeds.has(needsKey(f)))) return;
  readingNeeds = `\n${folder}`;
  try {
    for (let more = true; more && tab === 'files' && inFolder === folder;) {
      const r = await api('POST', '/api/library/needs', { folder });
      files.forEach(f => { if (f.name in r.files) fileNeeds.set(needsKey(f), r.files[f.name]); });
      more = r.more;
      if (tab === 'files' && inFolder === folder) renderFiles();
    }
  } catch { /* sans réponse, les fiches restent sans pastille */ }
  finally { if (readingNeeds === `\n${folder}`) readingNeeds = ''; }
}
/* Une seule règle pour la pastille et le bouton Imprimer. state : ok (tout est là, poids compris), unsure (rien ne manque,
   mais le poids est inconnu ou une couleur seulement proche), lack (il manque quelque chose), '' (le fichier ne dit rien). */
function stockFor(plates) {
  if (!plates) return { state: '', missing: [] };
  const needs = ThreeMF.merge(plates), res = ThreeMF.compare(needs, S.spools.filter(s => !s.archived), {}, new Set(loadedSlots().keys())), missing = lacking(needs, res);
  if (missing.length) return { state: 'lack', needs, res, missing, text: missing.length > 1 ? `Il manque ${missing.length} filaments` : 'Il manque 1 filament' };
  const close = needs.some((n, i) => !n.maybe && res[i].close);
  if (needs.some(n => n.grams === null)) return { state: 'unsure', needs, res, missing, text: `${close ? 'Une couleur seulement proche' : 'Couleurs en stock'}, poids inconnu` };
  return close ? { state: 'unsure', needs, res, missing, text: 'Une couleur seulement proche en stock' } : { state: 'ok', needs, res, missing, text: 'Tous les filaments en stock' };
}
async function lackFile(f) {
  await loadCatalog().catch(() => {});          // pour nommer les couleurs
  const { state, needs, res, missing, text } = stockFor(fileNeeds.get(needsKey(f)));
  if (state !== 'lack') return renderFiles();      // le stock vient de changer
  open(`<h2>${text}</h2><p>${esc(f.name)}</p>${lackList(missing)}
    ${needs.some(n => n.grams === null) ? '<p class="small soft">Ce fichier n\'est pas découpé : il ne donne pas le poids nécessaire.</p>' : ''}
    <div id="buy"></div><div class="actions"><button type="button" class="main" id="lack-buy">Voir où les acheter</button><button type="button" data-act="close">Fermer</button></div>`);
  $('#lack-buy').onclick = guard(async e => { e.target.remove(); await showShopping(needs, res); });
}
const folderFiles = name => library.files.filter(f => f.folder === name);
function renderFiles() {
  if (!library.ready) return setHtml(`<div class="empty"><p>Le dossier des fichiers 3MF n'est pas accessible.</p><p class="soft">Vérifiez-le dans les réglages, onglet Fichiers 3MF.</p></div>`);
  if (inFolder === null) {
    const loose = folderFiles('').length;
    return setHtml(`<div class="bar"><p class="grow soft" style="margin:0">Rangez vos fichiers 3MF par type d'impression. Le dossier se choisit aussi pendant l'import.</p><button data-act="scan-files">Scanner le dossier</button><button class="main" data-act="new-folder">Nouveau dossier</button></div>
      ${library.folders.length ? '' : '<div class="empty"><p>Aucun dossier pour le moment.</p><p class="soft">Par exemple Figurines, Bureau ou Garage.</p></div>'}
      <div class="shelf">${[...library.folders, ...library.deep].map(f => `<button data-act="open-folder" data-name="${esc(f)}"><strong>${esc(f.replaceAll('/', ' / '))}</strong><span class="small soft">${count(folderFiles(f).length, 'fichier')}</span></button>`).join('')}
      ${loose ? `<button data-act="open-folder" data-name=""><strong>Sans dossier</strong><span class="small soft">${count(loose, 'fichier')}</span></button>` : ''}</div>
      <p class="small soft" style="margin-top:16px">${library.inner ? `Ces dossiers sont dans le dossier interne de l'application. Pour les voir ${onMac() ? 'dans le Finder' : onPC() ? 'dans l\'Explorateur' : 'dans File Station'}, choisissez un autre dossier dans les réglages, onglet Fichiers 3MF.` : `Ce sont de vrais dossiers : vous les retrouvez ${onMac() ? 'dans le Finder' : onPC() ? 'dans l\'Explorateur' : 'dans File Station'}, et ceux que vous y créez apparaissent ici.`}</p>`);
  }
  const files = folderFiles(inFolder);
  setHtml(`<div class="bar"><button data-act="open-folder">← Dossiers</button><span class="grow"></span>${library.folders.includes(inFolder) ? '<button data-act="rename-folder">Renommer</button><button class="danger" data-act="remove-folder">Supprimer</button>' : ''}</div>
    <h2>${inFolder ? esc(inFolder.replaceAll('/', ' / ')) : 'Sans dossier'}</h2>
    ${inFolder ? '' : '<p class="small soft">Les copies faites par l\'application arrivent ici. Les plus anciennes sont effacées quand la place prévue est atteinte. Un fichier que vous importez ou rangez est gardé.</p>'}
    <div class="shelf list">${files.map(f => { const at = `data-file="${library.files.indexOf(f)}"`, label = esc(f.name.replace(/\.3mf$/i, '')), stock = stockFor(fileNeeds.get(needsKey(f))), change = stock.needs ? swaps(launchPlan(stock.needs, stock.res)) : 0; return `<div class="filecard">${stock.state ? `<i class="badge ${stock.state}" title="${stock.text}"></i>` : ''}<div class="about"><button class="whole" data-act="open-file" ${at}><strong>${label}</strong></button><span class="small soft">${megas(f.size)}, ${new Date(f.date * 1000).toLocaleDateString('fr-FR')}</span>${stock.state === 'lack' ? `<button class="link small" data-act="lack-file" ${at} title="Voir les filaments manquants">${stock.text}</button>` : stock.text ? `<span class="small ${stock.state === 'ok' ? 'ok' : 'soft'}">${stock.text}</span>` : ''}${change && stock.state !== 'lack' ? `<button class="link small" data-act="swap-file" ${at}>${swapText(change)}</button>` : ''}</div>
      ${Scan.phone ? '' : `<button data-act="print-file" ${at} aria-label="Imprimer ${label}">Imprimer</button>`}
      <button class="danger icon" data-act="drop-file" ${at} aria-label="Supprimer ${label}" title="Supprimer"><svg viewBox="0 0 24 24" aria-hidden="true"><path d="M4 7h16M9 7V4h6v3M6 7l1 13h10l1-13M10 11v5M14 11v5"/></svg></button>
      <button class="zoomer" data-act="zoom-file" ${at} aria-label="Agrandir la photo de ${label}" title="Agrandir"><img class="thumb" src="${esc(pictureUrl(f))}" alt="" loading="lazy"></button></div>`; }).join('')}</div>
    ${files.length ? '' : '<div class="empty"><p>Ce dossier est vide.</p><p class="soft">Choisissez-le pendant l\'import d\'un fichier, ou déplacez-y un fichier existant.</p></div>'}`);
  loadNeeds();
}
const folderForm = (title, value, action, run) => open(`<h2>${title}</h2><form><label class="wide">Nom du dossier<input name="name" maxlength="50" autocomplete="off" required placeholder="Figurines, Bureau, Garage" value="${esc(value)}"></label><div class="actions"><button class="main">${action}</button>${cancel}</div></form>`, run);
const fileUrl = (f, as) => `/api/library/file?folder=${encodeURIComponent(f.folder)}&name=${encodeURIComponent(f.name)}&as=${encodeURIComponent(as)}`;
const dropFile = f => confirmBox('Supprimer ce fichier ?', `« ${f.name} » sera effacé du ${S.machine}, sans retour possible.`, 'Supprimer', async () => { await api('DELETE', '/api/library/file', { folder: f.folder, name: f.name }); await changed('Fichier supprimé'); });
/* Ouvre un fichier rangé dans Bambu Studio, d'où l'impression se lance, en prévenant s'il manque du filament. */
async function printFile(f) {
  open(`<h2>Imprimer</h2><p>${esc(f.name)}</p><div id="lack" role="status"><p class="small soft">Vérification des filaments…</p></div><div id="studio" role="status"></div><div class="actions"><button type="button" data-act="close">Fermer</button></div>`);
  const lack = $('#lack'), studio = $('#studio');
  let file, plates;
  try { [file, plates] = await Promise.all([api('POST', '/api/library/open', { folder: f.folder, name: f.name }), askNeeds(f), refresh(), loadCatalog().catch(() => {})]); }      // catalogue : pour nommer les couleurs
  catch (e) { if (lack.isConnected) lack.innerHTML = `<p class="warn">${esc(e.message)}</p>`; return; }
  if (!lack.isConnected || !S) return;
  const { state, needs, res, missing, text } = stockFor(plates), plan = needs ? launchPlan(needs, res) : [], change = swaps(plan);
  lack.innerHTML = state === 'lack' ? `<p class="warn"><strong>Il vous manque du filament pour ce fichier :</strong></p>${lackList(missing)}` : change ? `<p class="warn"><strong>${swapText(change)} :</strong></p>` : state ? `<p class="${state === 'ok' ? 'ok' : 'soft'}">${text}.</p>`
    : '<p class="small warn">Ce fichier n\'indique pas les filaments nécessaires.</p>';
  if (plan.some(p => p.text)) lack.insertAdjacentHTML('beforeend', launchList(needs, plan));
  studio.innerHTML = studioButton(file, state === 'lack' ? 'Ouvrir quand même Bambu Studio' : 'Ouvrir Bambu Studio');
  if (['ok', 'unsure'].includes(state) && !change && navigator.userActivation?.isActive) $('#studio-open').click();
}
const pictureUrl = (f, more = '') => link(`/api/library/picture?folder=${encodeURIComponent(f.folder)}&name=${encodeURIComponent(f.name)}&v=${f.date}-${f.size}${more}`);
/* Photo en grand. Le fichier contient une miniature et les photos de l'auteur, sans dire laquelle a servi : si l'une
   d'elles montre la même image, en plus fin, elle prend sa place. */
async function zoomFile(f) {
  open(`<figure class="zoom"><img src="${esc(pictureUrl(f, '&large=1'))}" alt="Photo de ${esc(f.name)}"><figcaption>${esc(f.name.replace(/(\.gcode)?\.3mf$/i, ''))}</figcaption></figure>`);
  const d = $('#dialog'), img = $('.zoom img');
  d.onclick = e => { if (e.target === d && $('.zoom')) d.close(); };      // clic à côté de la photo
  img.onclick = () => d.close();
  try {
    await img.decode();
    const sketch = i => { const c = document.createElement('canvas'), x = c.getContext('2d'); c.width = 24; c.height = 18; x.imageSmoothingQuality = 'high'; x.drawImage(i, 0, 0, 24, 18); return x.getImageData(0, 0, 24, 18).data; };
    const mine = sketch(img), shape = img.naturalWidth / img.naturalHeight;
    const { count: n } = await api('GET', `/api/library/photos?folder=${encodeURIComponent(f.folder)}&name=${encodeURIComponent(f.name)}`);
    let best = img.naturalWidth;
    for (let i = 0; i < n && img.isConnected; i++) {
      const other = new Image(); other.src = pictureUrl(f, `&photo=${i}`);
      try { await other.decode(); } catch { continue; }
      if (other.naturalWidth <= best || Math.abs(other.naturalWidth / other.naturalHeight / shape - 1) > .02) continue;
      const its = sketch(other), gap = its.reduce((t, v, k) => t + Math.abs(v - mine[k]), 0) / its.length;
      if (gap < 6) { best = other.naturalWidth; img.src = other.src; }
    }
  } catch { /* la miniature reste affichée */ }
}
function fileSheet(f) {
  const at = { folder: f.folder, name: f.name }, url = as => fileUrl(f, as);
  open(`<h2>${esc(f.name)}</h2><p class="small soft">${megas(f.size)}, ${new Date(f.date * 1000).toLocaleDateString('fr-FR')}</p>
    <form><label class="wide">Dossier<select name="to"><option value="">Sans dossier</option>${[...library.folders, ...(library.deep.includes(f.folder) ? [f.folder] : [])].map(n => `<option ${n === f.folder ? 'selected' : ''}>${esc(n)}</option>`).join('')}</select></label>
    <label class="wide">Nom du fichier<input name="title" maxlength="120" autocomplete="off" required value="${esc(f.name.replace(/(\.gcode)?\.3mf$/i, ''))}"></label>
    <div class="actions"><button type="button" class="main" id="file-open">Voir l'objet et les filaments</button><button>Enregistrer les changements</button><button type="button" id="file-save">Enregistrer une copie</button><button type="button" class="danger" id="file-delete">Supprimer</button></div></form>`,
  async v => {
    const renamed = v.title.trim() !== f.name.replace(/(\.gcode)?\.3mf$/i, '');
    if (v.to === f.folder && !renamed) return $('#dialog').close();
    const r = await api('PATCH', '/api/library/file', { ...at, to: v.to, ...(renamed && { as: v.title }) });
    await changed(`${r.folder || 'Sans dossier'} : ${r.name}`);
  });
  $('#file-open').onclick = guard(async e => {
    e.target.disabled = true; e.target.textContent = 'Ouverture…';
    try { await checkFile(new File([await (await fetchFile(url(f.name))).blob()], f.name), at); }
    catch (x) { e.target.disabled = false; e.target.textContent = 'Voir l\'objet et les filaments'; throw x; }
  });
  $('#file-save').onclick = guard(() => saveAs(url, f.name, f.size, 'Enregistrer une copie'));
  $('#file-delete').onclick = () => dropFile(f);
}

/* ------------------------------------------------------------ fichier 3MF */
function pickFile() {
  const input = Object.assign(document.createElement('input'), { type: 'file', accept: '.3mf' });
  input.onchange = () => input.files[0] && checkFile(input.files[0]);
  input.click();
}
const checkFile = (file, placed) => guard(async () => {
  if (!/\.3mf$/i.test(file.name)) throw new Error('Choisissez un fichier .3mf.');
  open('<p>Lecture du fichier…</p>');
  try {
    const data = await ThreeMF.read(file);
    await refresh();
    if (!S) return $('#dialog').close();
    fileDialog(file, data, placed);
  } catch (e) { $('#dialog').close(); throw e; }
})();

/* Bobines à acheter. La boutique Bambu n'accepte pas de panier préparé : un lien par couleur, l'achat reste manuel. */
const shopOffers = {};
async function showShopping(needs, res) {
  const turn = showShopping.turn = (showShopping.turn || 0) + 1;
  if (!res.some((r, i) => !needs[i].maybe && ['none', 'short'].includes(r.status))) { $('#buy').innerHTML = ''; return; }
  const items = (await loadCatalog().catch(() => ({ items: [] }))).items;
  if (turn !== showShopping.turn) return;
  const { list, unknown } = ThreeMF.shopping(needs, res, items);
  const draw = () => {
    const box = $('#buy');
    if (!box) return;
    box.innerHTML = `<h3>À acheter chez Bambu Lab</h3>${list.map(p => {
      const shop = shopOffers[p.item.code], best = shop && shop.offers;
      const buttons = !shop ? '<span class="small soft">Recherche dans la boutique…</span>'
        : best.length ? best.map(o => `<a class="button ${o.stock ? 'main' : ''}" href="${esc(o.url)}" target="_blank" rel="noopener noreferrer">${formName(o.refill)}${o.weight ? ` ${esc(o.weight)}` : ''}${o.price && o.currency === 'EUR' ? `, ${euros(o.price)}` : ''}${o.stock ? '' : ', en rupture'}</a>`).join('')
          : `${shop.read ? '<span class="small warn">Cette couleur n\'est pas en vente sur la boutique européenne en ce moment.</span>' : ''}<a class="button ${shop.read ? '' : 'main'}" href="${esc(shop.url)}" target="_blank" rel="noopener noreferrer">${shop.read ? 'Voir la gamme' : 'Acheter sur Bambu'}</a>`;
      return `<div class="need">${photo(p.item.code, `<i class="dot" style="background:${swatch(p.item.colors)}"></i>`)}<div>
        <div class="needhead"><strong>${esc(`${p.item.range} ${p.item.name} (${p.item.code})`)}</strong><span class="num">${p.count} bobine${p.count > 1 ? 's' : ''}</span></div>
        ${p.exact ? '' : '<span class="small warn">Couleur Bambu la plus proche de celle du fichier.</span>'}<div class="row">${buttons}</div></div></div>`;
    }).join('')}${unknown.length ? `<p class="small soft">Pas d'équivalent Bambu trouvé pour : ${esc(unknown.map(n => n.label || n.material).join(', '))}.</p>` : ''}
    ${list.length ? '<p class="small soft">Chaque bouton ouvre la page de la couleur dans la boutique. Vous l\'ajoutez vous-même au panier.</p>' : ''}`;
  };
  draw();
  const missing = list.map(p => p.item.code).filter(c => !shopOffers[c]);
  if (!missing.length) return;
  try { Object.assign(shopOffers, await api('GET', `/api/shop?codes=${missing.join(',')}`)); }
  catch (e) { if (turn === showShopping.turn && $('#buy')) $('#buy').innerHTML = `<p class="small warn">${esc(e.message)}</p>`; return; }
  if (turn === showShopping.turn) draw();      // la liste a pu changer pendant l'attente
}

/* ------------------------------------------------------------ envoi vers Bambu Studio */
const CHUNK = 4 * 1024 * 1024;
const base64 = blob => new Promise((done, fail) => {
  const r = new FileReader();
  r.onload = () => done(r.result.slice(r.result.indexOf(',') + 1)); r.onerror = () => fail(new Error('Le fichier ne peut plus être lu. Choisissez-le à nouveau.'));
  r.readAsDataURL(blob);
});
/* Le logiciel lit le fichier directement sur le NAS : par QuickConnect, il faut donc l'adresse locale du NAS. */
function studioLink(file) {
  const here = location.hostname, local = /^(10\.|192\.168\.|172\.(1[6-9]|2\d|3[01])\.)|\.local$|^[^.:]+$/.test(here);
  const base = !DSM ? location.origin : local ? `http://${here}:${file.port}` : file.host && `http://${file.host}:${file.port}`;
  if (!base) throw new Error('L\'adresse du ' + S.machine + ' sur votre réseau est introuvable. Ouvrez le fichier directement dans Bambu Studio.');
  const url = encodeURIComponent(base + file.path);
  return /mac/i.test(navigator.userAgentData?.platform || navigator.platform) ? `bambustudioopen://${url}` : `bambustudio://open?file=${url}`;
}
/* Dépose un fichier sur le NAS, une seule fois même s'il sert à la fois à l'historique et à Bambu Studio.
   keep : le garder comme original, dans le dossier folder s'il est donné. Renvoie { path, host, port, project_id, file, refused }. */
const uploads = new WeakMap();
function upload(file, keep, progress = () => {}, folder) {
  let u = uploads.get(file);
  if (!u || Date.now() - u.at > 10 * 60e3 || (keep && !u.keep)) {
    u = { at: Date.now(), keep, watch: new Set(), done: 0 };
    u.result = (async () => {
      const { id } = await api('POST', '/api/envoi', { name: file.name, size: file.size });
      let r;
      for (let at = 0; at < file.size; at += CHUNK) {
        r = await api('POST', `/api/envoi/${id}`, { at, data: await base64(file.slice(at, at + CHUNK)), ...(keep && { keep, name: file.name, folder }) });      // folder absent : copie faite d'office
        u.at = Date.now(); u.done = Math.min(100, Math.round((at + CHUNK) / file.size * 100));
        u.watch.forEach(w => w(u.done));
      }
      return r;
    })();
    u.result.catch(() => uploads.delete(file));
    uploads.set(file, u);
  }
  progress(u.done); u.watch.add(progress);
  return u.result;
}
/* Dossier et nom demandés juste avant d'enregistrer. go reçoit { folder, name } ; folder vaut null pour ne pas garder de copie. */
let lastFolder = '';
async function destination(file, sending, go) {
  let folders;
  try { folders = (await api('GET', '/api/library')).folders; } catch (e) { return toast(e.message); }
  const d = $('#warning'), NEW = '\n', NONE = '\t', end = /(\.gcode)?\.3mf$/i, tail = file.name.match(end)[0];
  d.innerHTML = `<h2>${sending ? 'Envoyer vers Bambu Studio' : 'Importer le fichier'}</h2><form>
    <label class="wide">Dossier de destination<select name="folder"><option value="">Sans dossier</option>${folders.map(f => `<option ${f === lastFolder ? 'selected' : ''}>${esc(f)}</option>`).join('')}<option value="${NEW}">Nouveau dossier…</option>${sending ? `<option value="${NONE}">Ne pas garder de copie</option>` : ''}</select></label>
    <label class="wide" id="dest-new" hidden>Nom du nouveau dossier<input name="fresh" maxlength="50" autocomplete="off" placeholder="Figurines, Bureau, Garage"></label>
    <label class="wide">Nom du fichier<input name="name" maxlength="120" autocomplete="off" required value="${esc(file.name.replace(end, ''))}"></label>
    <p class="wide small warn" id="dest-error" role="alert"></p>
    <div class="actions"><button class="main">${sending ? 'Envoyer' : 'Importer'}</button><button type="button" id="dest-cancel">Annuler</button></div></form>`;
  const form = $('form', d), f = form.elements;
  f.folder.onchange = () => { const fresh = f.folder.value === NEW; $('#dest-new').hidden = !fresh; f.fresh.required = fresh; if (fresh) f.fresh.focus(); };
  $('#dest-cancel').onclick = () => d.close();
  form.onsubmit = async e => {
    e.preventDefault(); e.stopPropagation();
    const button = $('button.main', form); button.disabled = true;
    try {
      if (!f.name.value.trim()) throw new Error('Donnez un nom au fichier.');
      let folder = f.folder.value;
      if (folder === NEW) folder = (await api('POST', '/api/library/folder', { name: f.fresh.value })).name;
      if (folder !== NONE) lastFolder = folder;
      d.close();
      go({ folder: folder === NONE ? null : folder, name: f.name.value.trim().replace(end, '') + tail });
    } catch (x) { $('#dest-error').textContent = x.message; button.disabled = false; }
  };
  d.showModal(); addCross(d); f.folder.focus();
}
const studioButton = (file, label) => `<p><a class="button main" id="studio-open" href="${esc(studioLink(file))}" target="_blank" rel="noopener">${label}</a></p>
      <p class="small soft">Acceptez l'ouverture dans le navigateur. Bambu Studio demande ensuite si vous voulez ouvrir un fichier d'un site non reconnu : ${onPC() ? 'c\'est cette application' : 'c\'est votre NAS'}, répondez Oui. ${onPC() ? '' : 'L\'ordinateur doit être sur le même réseau que le NAS. '}Sinon, ouvrez le fichier d'origine par un double-clic.</p>`;
const placeText = at => `Importé dans ${at.folder ? `le dossier ${at.folder}` : '« Sans dossier »'} sous le nom ${at.name}.`;
/* Dépose le fichier, le range si un dossier est donné, et prépare l'ouverture dans Bambu Studio si open est vrai. Renvoie sa place. */
async function deliver(file, to, openStudio) {
  const box = $('#studio'), say = (text, tone = 'soft') => { box.innerHTML = `<p class="small ${tone}">${esc(text)}</p>`; };
  const buttons = document.querySelectorAll('#send, #import');
  buttons.forEach(b => { b.disabled = true; });
  try {
    const keep = to.folder !== null, r = await upload(new File([file], to.name), keep, p => box.isConnected && !box.querySelector('a') && say(`${openStudio ? 'Préparation du fichier' : 'Import en cours'}… ${p} %`), keep ? to.folder : undefined);
    if (keep && !r.file && !openStudio) throw new Error(r.refused);
    if (!box.isConnected) return r.file;
    const kept = !keep ? '' : r.file ? `<p class="ok">${esc(placeText(r.file))}</p>` : `<p class="small warn">Copie non gardée. ${esc(r.refused)}</p>`;
    if (!openStudio) { box.innerHTML = kept; return r.file; }
    box.innerHTML = kept + studioButton(r, 'Ouvrir Bambu Studio');
    // Un appui récent suffit au navigateur pour ouvrir le logiciel tout de suite ; sinon la personne clique.
    if (navigator.userActivation?.isActive) $('#studio-open').click();
    return r.file;
  } catch (e) { if (box.isConnected) say(e.message, 'warn'); }
  finally { buttons.forEach(b => { b.disabled = false; }); }
}

// Deux filaments de la même gamme ne se distinguent que par leur couleur : on donne son nom Bambu quand il est sûr.
// Les réglages de certains auteurs ont un nom en partie chinois, « 运动 - R3D - PETG » : on n'en garde que la partie lisible.
const needName = n => { const p = catalog && /^(bambu|$)/i.test(n.label || '') && ThreeMF.product(n, catalog.items); return (String(n.label || '').replace(/[^\x00-\u024f]+/g, ' ').replace(/^[\s-]+|[\s-]+$/g, '') || n.material) + (p && p.exact ? ` ${p.item.name} (${p.item.code})` : ''); };
const lacking = (needs, res) => needs.flatMap((n, i) => n.maybe || !['none', 'short'].includes(res[i].status) ? [] : [{ need: n, text: res[i].status === 'none'
  ? `Aucune bobine de cette couleur${n.grams ? `, il en faut ${grams1(n.grams)}` : ''}.` : `Il manque ${grams1(Math.ceil(res[i].missing))} sur ${grams1(n.grams)}.` }]);
const lackList = lines => `<ul class="lack">${lines.map(l => `<li><i class="dot" style="background:${color(l.need.color)}"></i><span><strong>${esc(needName(l.need))}</strong><br><span class="small warn">${esc(l.text)}</span></span></li>`).join('')}</ul>`;
/* Fenêtre par-dessus la vérification, pour ne pas perdre les choix déjà faits. */
function warnMissing(lines, go) {
  const d = $('#warning');
  d.innerHTML = `<h2>Il vous manque du filament</h2><p>Vous n'avez pas tout ce que ce fichier demande :</p>
    ${lackList(lines)}
    <div class="actions"><button type="button" class="main" id="send-anyway">Envoyer quand même</button><button type="button" id="send-not">Annuler</button></div>`;
  $('#send-anyway').onclick = () => { d.close(); go(); };
  $('#send-not').onclick = () => d.close();
  d.showModal(); addCross(d); $('#send-not').focus();
}

function fileDialog(file, data, placed) {
  const pictures = data.covers.map(c => ({ no: c.no, url: URL.createObjectURL(c.blob) }));
  let plate = 'all', picks = {}, needs = [], missing = [], typed = {};
  const stock = S.spools.filter(s => !s.archived);
  // Bobine choisie pour chaque filament du projet : le choix reste valable d'un plateau à l'autre.
  const chosen = new Map(), before = new Map(data.plates.flatMap(p => p.needs).map(n => [n.slot, n]));
  const load = () => {
    typed = {}; needs = ThreeMF.merge(plate === 'all' ? data.plates : data.plates.filter(p => p.no === plate));
    picks = Object.fromEntries(needs.map((n, i) => [i, chosen.get(n.slot)]));
  };
  /* Couleurs à changer dans le fichier : celles des bobines choisies qui ne sont pas déjà les siennes. */
  const repaint = () => [...chosen].map(([slot, id]) => ({ slot, need: before.get(slot), spool: stock.find(s => s.id === id) }))
    .filter(c => /^[0-9a-f]{6}$/i.test(c.spool?.color_hex || '') && !ThreeMF.sameColor(c.spool.color_hex, c.need.color));
  const drawColors = () => {
    const list = repaint(), box = $('#recolor'), family = m => String(m || '').trim().toUpperCase().split(/\s+/)[0];
    box.hidden = !list.length;
    if (!list.length) return;
    if (!data.colored) { $('#recolor-list').innerHTML = '<p class="small warn">Les couleurs de ce fichier ne peuvent pas être changées : il est prêt à imprimer et ne contient plus l\'objet. Importez plutôt le projet .3mf d\'origine.</p>'; return; }
    const seen = new Set(), other = list.filter(c => family(c.spool.material) !== family(c.need.material));
    $('#recolor-list').innerHTML = `<ul>${list.filter(c => { const key = `${c.need.color}|${c.need.label}|${c.spool.id}`; return !seen.has(key) && seen.add(key); })
      .map(c => `<li><i class="dot" style="background:${color(c.need.color)}"></i><span aria-hidden="true">→</span><i class="dot" style="background:${color(c.spool.color_hex)}"></i><span>${esc(needName(c.need))} devient ${esc(spoolName(c.spool))}</span></li>`).join('')}</ul>
      ${other.length ? `<p class="small warn">Seule la couleur change, pas la matière. Dans Bambu Studio, choisissez aussi ${esc([...new Set(other.map(c => `un filament ${c.spool.material} à la place du ${c.need.material}`))].join(', '))} avant de découper.</p>` : ''}
      <p class="small soft">${data.plates.length > 1 ? 'Le changement vaut pour tous les plateaux. ' : ''}Votre fichier d'origine n'est pas modifié. Découpez la copie dans Bambu Studio avant d'imprimer. L'image de l'objet garde les anciennes couleurs.</p>`;
  };
  /* Fichier à envoyer ou à importer : l'original, ou sa copie avec les nouvelles couleurs. */
  const outgoing = async () => {
    const list = data.colored && $('#recolor-on').checked ? repaint() : [];
    return list.length ? Recolor.apply(file, new Map(list.map(c => [c.slot, c.spool.color_hex.toUpperCase()]))) : file;
  };
  const line = (n, r) => {
    const names = r.use.map(s => spoolName(s)).join(' + ');
    const close = r.close ? ' La couleur est proche, pas identique.' : '';
    const other = [...new Set(r.others.map(spoolName))].slice(0, 4).join(', ');
    if (r.status === 'none') return ['warn', 'Pas en stock', other ? `Même matière dans une autre couleur : ${other}.` : `Aucune bobine de ${n.material}.`];
    if (n.grams === null) return [r.close ? 'warn' : 'ok', r.close ? 'Couleur proche en stock' : 'En stock', `${names}, ${grams(r.have)} disponibles.${close}`];
    if (r.status === 'short') return ['warn', `Il manque ${grams1(Math.ceil(r.missing))}`, `${names}, ${grams(r.have)} disponibles.${close}`];
    if (r.status === 'several') return ['warn', 'Assez avec plusieurs bobines', `${names}, ${grams(r.have)} en tout. Il faudra changer de bobine pendant l'impression.${close}`];
    return [r.close ? 'warn' : 'ok', r.close ? 'Couleur proche en stock' : 'En stock', `${names}, ${grams(r.have)} disponibles.${close}`];
  };
  const render = () => {
    const full = needs.map((n, i) => data.sliced ? n : { ...n, grams: typed[i] ?? null });
    const res = ThreeMF.compare(full, stock, picks, new Set(loadedSlots().keys())), plan = launchPlan(full, res);
    const sure = res.filter((r, i) => !full[i].maybe);
    missing = lacking(full, res);
    const bad = sure.some(r => r.status === 'none' || r.status === 'short'), soft = sure.some(r => r.close || r.status === 'several'), change = swaps(plan);
    const unknown = full.some(n => n.grams === null && !n.maybe);
    $('#verdict').className = `verdict ${bad || soft || change ? 'warn' : 'ok'}`;
    $('#verdict').textContent = bad ? 'Il manque du filament pour cette impression.' : change ? `${swapText(change)}.` : soft ? 'C\'est possible, avec une réserve à vérifier.'
      : unknown ? 'Les filaments sont en stock, mais le poids nécessaire est inconnu.' : 'Vous avez tout ce qu\'il faut.';
    full.forEach((n, i) => {
      const [tone, title, text] = line(n, res[i]);
      $(`#need-${i}`).innerHTML = `<strong class="${tone}">${esc(title)}</strong><span class="small soft">${esc(text)}</span>${launchHtml(plan[i])}`;
    });
    showShopping(full, res);
    drawColors();
  };
  const build = () => {
    const project = pictures.filter(p => !p.no), plates = pictures.filter(p => p.no && (plate === 'all' ? data.plates.some(x => x.no === p.no) : p.no === plate));
    // Un seul plateau : son image suffit. Plusieurs : l'objet terminé, puis les plateaux.
    const shown = plates.length ? plates : project, whole = plates.length > 1 ? project : [];
    $('#pictures').innerHTML = whole.map(p => `<img class="whole" src="${p.url}" alt="Aperçu du projet">`).join('') + '<div>' + (shown.map(p => `<figure><img src="${p.url}" alt="${p.no ? `Aperçu du plateau ${esc(p.no)}` : 'Aperçu du projet'}">${shown.length > 1 ? `<figcaption class="small soft">Plateau ${esc(p.no)}</figcaption>` : ''}</figure>`).join('')
      || '<p class="small soft">Ce fichier ne contient pas d\'image de l\'objet.</p>') + '</div>';
    $('#pictures').className = shown.length > 1 ? 'many' : '';
    $('#needs').innerHTML = needs.map((n, i) => `<div class="need"><i class="dot" style="background:${color(n.color)}"></i><div>
      <div class="needhead"><strong>${esc(n.label || n.material)}</strong>${data.sliced ? `<span class="num">${grams1(n.grams)}</span>` : ''}</div>
      ${n.maybe ? '<span class="small soft">Prévu dans le projet, peut-être inutilisé.</span>' : ''}
      <div id="need-${i}" class="result"></div>
      <div class="needrow">${data.sliced ? '' : `<label class="small">Poids nécessaire (g)<input data-grams="${i}" inputmode="decimal" placeholder="Inconnu" value="${esc(typed[i] ?? '')}"></label>`}
      <label class="small">Bobine<select data-need="${i}"><option value="">Choix automatique</option>${[...stock].sort((a, b) => (b.material === n.material) - (a.material === n.material))
        .map(s => `<option value="${s.id}" ${picks[i] === s.id ? 'selected' : ''}>${esc(spoolName(s))} (${grams(s.remaining_g)})</option>`).join('')}</select></label></div></div></div>`).join('');
    render();
  };
  load();
  open(`<h2>${esc(file.name)}</h2><div id="pictures"></div>${data.plates.length > 1 ? `<label style="margin-bottom:14px">Plateau<select id="plate"><option value="all">Tous les plateaux</option>${data.plates.map(p => `<option value="${esc(p.no)}">Plateau ${esc(p.no)}${p.name ? `, ${esc(p.name)}` : ''}</option>`).join('')}</select></label>` : ''}
    <p id="verdict" role="status"></p>
    ${data.sliced ? '' : '<p class="small soft">Ce fichier n\'est pas découpé, il n\'indique donc aucun poids. Découpez-le dans Bambu Studio et exportez le plateau découpé pour l\'avoir, ou saisissez le poids ci-dessous.</p>'}
    ${data.sliced && data.total > data.plates.length ? `<p class="small warn">Seulement ${data.plates.length} plateau(x) sur ${data.total} sont découpés dans ce fichier. Les autres ne sont pas comptés.</p>` : ''}
    ${data.colored && stock.length ? '<p class="small soft">Pour changer une couleur du fichier, choisissez une autre bobine.</p>' : ''}
    <div id="needs"></div><div id="recolor" hidden>${data.colored ? '<label class="check"><input type="checkbox" id="recolor-on" checked><span>Mettre ces couleurs dans le fichier</span></label>' : ''}<div id="recolor-list"></div></div><div id="buy"></div><div id="studio" role="status">${placed ? `<p class="small soft">${esc(placed.folder ? `Rangé dans ${placed.folder}.` : 'Sans dossier.')}</p>` : ''}</div>
    ${Scan.phone ? '<p class="small soft">Vous pouvez importer ce fichier ici, puis l\'envoyer vers Bambu Studio depuis l\'ordinateur, dans Impression 3D, Catalogue de fichiers 3D.</p>' : ''}
    <div class="actions">${Scan.phone ? '' : '<button type="button" class="main" id="send">Envoyer vers Bambu Studio</button>'}${placed ? '' : `<button type="button" class="${Scan.phone ? 'main' : ''}" id="import">Importer</button>`}<button type="button" data-act="check-file">Autre fichier</button><button type="button" class="push" data-act="close">Fermer</button></div>`);
  $('#dialog').addEventListener('close', () => pictures.forEach(p => URL.revokeObjectURL(p.url)), { once: true });
  // Un fichier déjà rangé garde sa place : l'envoi ne redemande rien.
  const done = at => { if (at) { placed = at; if ($('#import')) $('#import').remove(); if (tab === 'files') guard(loadLibrary)(); } };
  const send = guard(async () => {
    const out = await outgoing();
    if (placed && out === file) return deliver(file, { folder: null, name: placed.name }, true);
    // La copie recolorée d'un fichier déjà rangé reçoit un autre nom, pour ne pas les confondre.
    await destination(placed ? new File([out], out.name.replace(/\.3mf$/i, ' - couleurs.3mf')) : out, true, async to => { const at = await deliver(out, to, true); if (out === file) done(at); else if (at && tab === 'files') guard(loadLibrary)(); });
  });
  if ($('#send')) $('#send').onclick = () => missing.length ? warnMissing(missing, send) : send();
  if ($('#import')) $('#import').onclick = guard(async () => { const out = await outgoing();
    await destination(out, false, async to => {
      const at = await deliver(out, to, false);
      if (!at || out === file) return done(at);
      if (tab === 'files') guard(loadLibrary)();
      toast(placeText(at)); await checkFile(new File([out], at.name), at);      // la vérification reprend avec les nouvelles couleurs
    });
  });
  if ($('#plate')) $('#plate').onchange = e => { plate = e.target.value; load(); build(); };
  $('#needs').oninput = e => {
    const { need, grams: g } = e.target.dataset;
    if (need) {
      picks[need] = +e.target.value || undefined;
      needs[need].slots.forEach(slot => picks[need] ? chosen.set(slot, picks[need]) : chosen.delete(slot));
    }
    if (g) { const v = parseFloat(e.target.value.replace(',', '.')); typed[g] = v > 0 ? v : null; }
    render();
  };
  build();
}
/* Un fichier sans image : la fiche reste sans miniature. */
document.addEventListener('error', e => { if (e.target.classList?.contains('thumb')) (e.target.closest('.zoomer') || e.target).remove(); }, true);
document.addEventListener('dragover', e => e.preventDefault());
document.addEventListener('drop', e => { e.preventDefault(); const f = e.dataTransfer.files[0]; if (S && f) /\.(xlsx?|csv)$/i.test(f.name) ? guard(readTable)(f) : checkFile(f); });

const count = (n, word) => `${n.toLocaleString('fr-FR')} ${word}${n > 1 ? 's' : ''}`;
function confirmRestore(data, from) {
  confirmBox('Importer cette sauvegarde ?', `${from} Tout ce qui est enregistré maintenant sera remplacé, sans mélange. Une sauvegarde de l'état actuel est gardée avant. Les fichiers 3MF des impressions absentes de cette sauvegarde seront effacés du ${S.machine}, sans retour possible.`, 'Importer',
    async () => { const r = await api('POST', '/api/restore', data); await changed(`${count(r.spools, 'bobine')} importée${r.spools > 1 ? 's' : ''}`); await renderSettings(); });
}
function restoreBackup() {
  const input = Object.assign(document.createElement('input'), { type: 'file', accept: '.json' });
  input.onchange = guard(async () => {
    if (!input.files[0]) return;
    let data;
    try { data = JSON.parse(await input.files[0].text()); } catch { throw new Error('Ce fichier n\'est pas une sauvegarde.'); }
    if (!data || data.application !== 'suivi-filament' || !data.data) throw new Error('Ce fichier n\'est pas une sauvegarde de MakerDesk.');
    const d = data.data;
    confirmRestore(data, `Elle date du ${new Date(data.date * 1000).toLocaleDateString('fr-FR')} et contient ${count((d.spools || []).length, 'bobine')} et ${count((d.prints || []).length, 'impression')}.`);
  });
  input.click();
}
async function purgeDialog() {
  const { counts } = await api('GET', '/api/settings');
  const choice = (value, title, text) => `<label class="wide check"><input type="radio" name="what" value="${value}" required><span>${title}<small>${text}</small></span></label>`;
  open(`<h2>Purger la base</h2><form>
    ${choice('history', 'L\'historique seulement', `${cap(count(counts.prints, 'impression'))} leurs fichiers découpés et les anciens messages de l\'imprimante. Vos bobines gardent leur poids restant et le carnet d\'entretien ne change pas.`)}
    ${choice('spools', 'Les bobines seulement', `${cap(count(counts.spools, 'bobine'))}. L'historique reste, sans dire quelle bobine a servi.`)}
    ${choice('all', 'Tout', `Bobines, historique, messages de l\'imprimante, carnet d\'entretien, liste de courses, catalogue Autres marques, codes-barres associés et copies 3MF. Les fichiers rangés dans un dossier restent.`)}
    <p class="wide small">Les réglages et la connexion à l'imprimante sont conservés, ainsi que l'impression en cours. Une sauvegarde est gardée juste avant, pour revenir en arrière. <strong>Elle ne contient ni les fichiers 3MF ni les images : ceux des impressions effacées sont perdus.</strong></p>
    <label class="wide">Écrivez EFFACER pour confirmer<input name="confirm" autocomplete="off" autocapitalize="characters" spellcheck="false" required></label>
    <div class="actions"><button class="main">Purger</button>${cancel}</div></form>`, async f => {
    const { saved } = await api('POST', '/api/purge', f);
    await changed(saved ? 'Base purgée. La sauvegarde est dans Revenir en arrière.' : 'Base purgée'); await renderSettings();
  });
}

const ACTIONS = {
  ...CARE_ACTIONS, ...SHOPPING_ACTIONS, ...DRYING_ACTIONS, ...STATS_ACTIONS, ...INTAKE_ACTIONS, ...PARTS_ACTIONS,
  labels: b => labelDialog(+b.dataset.id),
  restore: () => restoreBackup(),
  'open-folder': b => { inFolder = b.dataset.name ?? null; return loadLibrary(); },
  'zoom-file': b => zoomFile(library.files[+b.dataset.file]),
  'open-file': b => fileSheet(library.files[+b.dataset.file]),
  'lack-file': b => lackFile(library.files[+b.dataset.file]),
  'swap-file': b => swapFile(library.files[+b.dataset.file]),
  'attach-sliced': b => attachSliced(+b.dataset.print),
  'print-file': b => printFile(library.files[+b.dataset.file]),
  'drop-file': b => dropFile(library.files[+b.dataset.file]),
  'scan-files': b => scanFiles(b),
  'new-folder': () => folderForm('Nouveau dossier', '', 'Créer', async f => { await api('POST', '/api/library/folder', f); await changed('Dossier créé'); }),
  'rename-folder': () => folderForm('Renommer le dossier', inFolder, 'Renommer', async f => { inFolder = (await api('PATCH', '/api/library/folder', { name: inFolder, to: f.name })).name; await changed('Dossier renommé'); }),
  'remove-folder': () => confirmBox(`Supprimer le dossier « ${inFolder} » ?`, 'Aucun fichier 3MF n\'est effacé : ceux de ce dossier passent dans « Sans dossier ».', 'Supprimer', async () => { await api('DELETE', '/api/library/folder', { name: inFolder }); await changed('Dossier supprimé'); }),
  purge: () => purgeDialog(),
  copy: b => confirmRestore({ copy: b.dataset.name }, `Fichier : ${b.dataset.name}.`),
  undo: b => confirmRestore({ safety: b.dataset.name }, 'La base redevient comme avant.'),
  'offer-update': b => offerUpdate(b),
  'check-update': () => showUpdate(true),
  sd: () => sdDialog(),
  folder: () => folderDialog(),
  'backup-folder': () => folderDialog('', 'backups'),
  'install-update': b => installUpdate(b),
  settings: () => openSettings('printer'),
  pane: b => setPane(b.dataset.pane),
  reread: async b => {
    b.disabled = true; b.classList.add('turning');
    try { toast((await api('POST', '/api/refresh')).message); await refresh(); }
    finally { for (const x of document.querySelectorAll('[data-act=reread]')) { x.disabled = false; x.classList.remove('turning'); } }
  },
  control: b => control(b.dataset.do),
  light: b => setLight(b),
  camera: b => Cam.on ? closeCamera() : openCamera(b),
  'control-check': () => send('check'),
  'find-printer': b => findPrinter(b),
  'save-file': b => saveFile(history.prints.find(p => p.id === +b.dataset.print), b.dataset.kind),
  project: b => projectDialog(history.prints.find(p => p.id === +b.dataset.print)),
  scan: () => { scanDialog(useBarcode); if (Scan.phone) scanPhoto(useBarcode); },
  'scan-stock': () => { scanDialog(lookStock); if (Scan.phone) scanPhoto(lookStock); },
  'stock-clear': () => { clearStock(); renderSpools(); },
  'stock-kind': b => { stock.kind = b.dataset.kind; renderSpools(); },
  'stock-open': () => spoolDetail(byId(scanned.spool)),
  'stock-add': () => { const { code, ref } = scanned; if (!ref) { clearStock(); renderSpools(); } return useBarcode(code); },
  'check-file': () => pickFile(),
  close: () => $('#dialog').close(),
  back: () => show('spools'),
  slot: async b => slotDialog(+b.dataset.slot),
  spool: b => spoolDetail(byId(+b.dataset.id)),
  'spool-group': b => groupDialog(b.dataset.ids.split(',').map(Number)),
  'new-spool': () => spoolForm(null),
  'new-ref': () => refForm(null),
  'edit-ref': b => refForm(refById(b)),
  'del-ref': b => { const p = refById(b); confirmBox('Supprimer cette référence ?', `${p.brand} ${spoolName(p)} quittera ce catalogue. ${p.count ? 'Vos bobines restent dans votre stock.' : ''}`, 'Supprimer', async () => { await api('DELETE', `/api/products/${p.id}`); await changed('Référence supprimée'); }); },
  'stock-ref': async b => { const p = refById(b); b.disabled = true; try { await api('POST', `/api/products/${p.id}/stock`); await changed(`Bobine neuve ajoutée au stock, ${grams(p.initial_g)}`); } finally { b.disabled = false; } },
  'fill-prices': b => fillPrices(b),
  'edit-spool': b => spoolForm(byId(+b.dataset.id)),
  archived: () => { showArchived = !showArchived; renderSpools(); },
  archive: async b => { const s = byId(+b.dataset.id); await api('PATCH', `/api/spools/${s.id}`, { archived: !s.archived }); await changed(s.archived ? 'Bobine désarchivée' : 'Bobine archivée'); },
  'del-spool': b => { const s = byId(+b.dataset.id); confirmBox('Supprimer cette bobine ?', spoolName(s), 'Supprimer', async () => { await api('DELETE', `/api/spools/${s.id}`); await changed('Bobine supprimée'); }); },
  more: async () => { await loadHistory(true); renderHistory(); },
  manual: () => usageForm('Ajouter une consommation', {}, '<label class="wide">Nom<input name="name" placeholder="Ajout manuel"></label>',
    async f => { await api('POST', '/api/prints', f); await changed('Consommation ajoutée'); }),
  usage: b => {
    const u = history.prints.find(p => p.id === +b.dataset.print).usages.find(x => x.id === +b.dataset.id);
    usageForm('Corriger la consommation', u, '', async f => {
      if (parseFloat(f.used_g.replace(',', '.')) === u.used_g) delete f.used_g;
      await api('PATCH', `/api/usages/${u.id}`, f); await changed('Consommation corrigée');
    });
  },
  'add-usage': b => usageForm('Ajouter un filament', {}, '', async f => { await api('POST', `/api/prints/${b.dataset.print}/usages`, f); await changed('Filament ajouté'); }),
  'del-print': b => confirmBox('Supprimer cette impression ?', 'Le poids utilisé sera rendu aux bobines, et la copie de son fichier découpé sera effacée du ' + S.machine + '.', 'Supprimer',
    async () => { await api('DELETE', `/api/prints/${b.dataset.print}`); await changed('Impression supprimée'); }),
  'test-files': async b => {
    b.disabled = true; $('#test').textContent = 'Test en cours…';
    try { const r = await api('POST', '/api/test-files'); $('#test').textContent = r.message; $('#test').className = `wide ${r.ok ? '' : 'warn'}`; }
    finally { b.disabled = false; }
  },
};

const guard = fn => async (...args) => { try { await fn(...args); } catch (e) { toast(e.message); } };
document.addEventListener('click', guard(async e => {
  const b = e.target.closest('button');
  if (!b) return;
  if (b.dataset.tab) await show(b.dataset.tab);
  else if (b.dataset.group) await show(lastTab[b.dataset.group]);
  else if (b.dataset.pick) await onPick(+b.dataset.pick);
  else if (b.dataset.act) await ACTIONS[b.dataset.act](b);
}));
$('#gear').onclick = guard(() => tab === 'settings' ? show('spools') : openSettings());
document.addEventListener('submit', guard(async e => {
  e.preventDefault();
  const f = Object.fromEntries(new FormData(e.target));
  if (e.target.dataset.form === 'settings') {
    f.verify_tls = 'verify_tls' in f;
    const before = e.target.elements.serial.defaultValue.trim().toUpperCase();
    const save = async () => { await api('PUT', '/api/settings', f); if ($('#dialog').open) $('#dialog').close(); toast('Réglages enregistrés'); await renderSettings(); await refresh(); };
    if (!before || before === f.serial.trim().toUpperCase()) return save();
    confirmBox('Remplacer l\'imprimante ?', 'Vos bobines, l\'historique et les fichiers 3MF sont conservés. Les emplacements repartent de zéro : vous indiquerez quelle bobine est où. La suppression automatique des fichiers de l\'imprimante est désactivée.', 'Remplacer', save);
  } else if (e.target.dataset.form === 'labels') await labelSubmit(f, e.submitter);
  else if (onSubmit) await onSubmit(f, e.submitter);
}));
document.addEventListener('input', e => { if (e.target.id === 'filter') { filter = e.target.value; renderSpools(); } });

(async () => { if (DSM) await findToken(); await refresh(); if (outdated()) return; if (S) await show('spools');
  const label = new URLSearchParams(location.search).get('b');      // étiquette ouverte avec l'appareil photo
  if (S && label) { window.history.replaceState(null, '', location.pathname); await guard(openLabel)(+label); }
  setInterval(async () => {
  if (document.hidden || $('#dialog').open) return;
  if (!S) { await refresh(); if (S) await show('spools'); return; }
  const was = S.active && S.active.id;
  await refresh();
  if (!['settings', 'import', 'qr'].includes(tab) && !intake && !$('#dialog').open && outdated()) return;     // rien à perdre : ni réglages ni import en cours
  if (tab === 'alerts' && journal.shown <= 50 && journal.live !== liveCodes()) await loadAlerts();
  if (tab === 'history' && was !== (S.active && S.active.id)) { await loadHistory(); renderHistory(); }
}, 5000); })();
