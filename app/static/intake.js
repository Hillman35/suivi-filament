'use strict';
/* Ajout de bobines depuis un tableau Excel ou CSV (intake.py). Utilise les outils de app.js, chargé juste après. */
let intake = null;      // { name, sheet, columns, map, rows: [{ line, cells, skip, open }], checked }
const intakeUnits = { initial_g: 'g', remaining_g: 'g ou %', core_g: 'g', price: '€' };
const HANDY = ['brand', 'material', 'variant', 'color_name', 'color_code', 'initial_g', 'remaining_g', 'count', 'price', 'location'];

function pickTable() {
  const input = Object.assign(document.createElement('input'), { type: 'file', accept: '.xlsx,.csv' });
  input.onchange = () => input.files[0] && guard(readTable)(input.files[0]);
  input.click();
}
async function readTable(file) {
  if (/\.xls$/i.test(file.name)) throw new Error('Ce fichier est un ancien .xls. Dans Excel, enregistrez-le au format .xlsx.');
  if (!/\.(xlsx|csv)$/i.test(file.name)) throw new Error('Choisissez un fichier .xlsx ou .csv.');
  if (file.size > 10e6) throw new Error('Ce fichier dépasse 10 Mo.');
  toast('Lecture du tableau…');
  const t = await api('POST', '/api/intake/read', { name: file.name, data: await base64(file) });
  intake = { ...t, fields: Object.fromEntries(t.fields), name: file.name, raw: t.rows };
  intake.adjust = !('material' in t.map || 'label' in t.map || 'color_code' in t.map);      // rien n'est sûr : la personne choisit les colonnes
  mapTable();
  intake.gross = /balance|brut|gross|pes[ée]/i.test(intake.heads.remaining_g || '');
  await checkTable();
  if (tab !== 'add') await show('add'); else renderAdd();
}
/* Les textes de chaque ligne, rangés par champ. */
function mapTable() {
  intake.heads = Object.fromEntries(Object.entries(intake.map).map(([f, c]) => [f, intake.columns[c]]));
  intake.rows = intake.raw.map(r => ({ line: r.line, cells: Object.fromEntries(Object.entries(intake.map).map(([f, c]) => [f, r.cells[c] || ''])) }));
}
async function checkTable() {
  const now = intake, r = await api('POST', '/api/intake/check', { heads: now.heads, gross: now.gross, rows: now.rows.map(({ line, cells }) => ({ line, cells })) });
  if (intake === now) now.checked = r.rows;
}
const intakeReady = () => intake.rows.flatMap((r, i) => r.skip || intake.checked[i].errors.length || !intake.checked[i].count ? [] : [i]);
const intakeCount = list => list.reduce((t, i) => t + intake.checked[i].count, 0);

function renderIntake() {
  const { rows, checked, fields, columns, map } = intake, ready = intakeReady(), total = intakeCount(ready);
  const wrong = rows.flatMap((r, i) => !r.skip && checked[i].errors.length ? [i] : []), twice = ready.filter(i => checked[i].have), gray = ready.filter(i => checked[i].notes.length);
  const inputs = i => `<div class="cells">${HANDY.map(f => { const bad = checked[i].errors.some(e => e.field === f); return `<label class="small">${esc(fields[f])}${intakeUnits[f] ? ` (${intakeUnits[f]})` : ''}<input data-row="${i}" data-field="${f}" autocomplete="off" value="${esc(rows[i].cells[f] || '')}" ${bad ? 'aria-invalid="true"' : ''}></label>`; }).join('')}</div>`;
  const text = i => {
    const c = checked[i], s = c.spool, full = c.remaining_g === null || c.remaining_g >= s.initial_g;
    return `<i class="dot" style="background:${color(s.color_hex)}"></i><div><strong>${esc(spoolName(s)) || 'Filament'}</strong> <span class="small soft">${esc([s.brand || 'Marque non précisée', Stock.FORMATS[s.format], s.location].filter(Boolean).join(', '))}</span><br>
      <span class="small soft num">${full ? grams(s.initial_g) : `${grams(c.remaining_g)} sur ${grams(s.initial_g)}`}${s.price !== null ? `, ${euros(s.price)}${c.count > 1 ? ' chacune' : ''}` : ''}${s.archived ? ', archivée' : ''}</span>
      ${c.notes.map(n => `<br><span class="small warn">${esc(n)}</span>`).join('')}${c.have && !c.errors.length ? `<br><span class="small warn">${c.have > 1 ? `${c.have} bobines identiques sont déjà` : 'Une bobine identique est déjà'} dans l'application.</span>` : ''}</div>`;
  };
  const line = i => `<article class="take ${rows[i].skip ? 'skipped' : ''}"><span class="small soft num">Ligne ${rows[i].line}</span>${text(i)}<span class="num">${checked[i].count === 1 ? '' : `× ${checked[i].count}`}</span>
    <button class="link small" data-act="take-edit" data-row="${i}">${rows[i].open ? 'Fermer' : 'Modifier'}</button><button class="link small" data-act="take-skip" data-row="${i}">${rows[i].skip ? 'Reprendre' : 'Ignorer'}</button>${rows[i].open ? inputs(i) : ''}</article>`;
  const rest = rows.map((_, i) => i).filter(i => !wrong.includes(i));
  setHtml(`<div class="bar"><div class="grow"><h2 style="margin:0">Vérifiez avant d'enregistrer</h2><span class="small soft">${esc(intake.name)}${intake.sheet ? `, feuille « ${esc(intake.sheet)} »` : ''}. Rien n'est encore enregistré.</span></div>
      <button data-act="take-cancel">Annuler</button><button class="main" data-act="take-save" ${total && !wrong.length ? '' : 'disabled'}>Enregistrer ${count(total, 'bobine')}</button></div>
    <p role="status" class="${wrong.length ? 'warn' : total ? 'ok' : 'warn'}"><strong>${wrong.length ? `${count(wrong.length, 'ligne')} à corriger ou à ignorer.` : total ? 'Tout est prêt.' : 'Aucune bobine à enregistrer.'}</strong></p>
    ${rows.some(r => r.cells.remaining_g) ? `<label class="check" style="margin:12px 0"><input type="checkbox" id="take-gross" ${intake.gross ? 'checked' : ''}><span>Les poids restants ont été lus sur la balance, bobine comprise<small class="soft">Le poids de la bobine vide est retiré : 211 g pour Bambu Lab, 250 g pour les autres marques, ou celui de votre tableau. Les recharges et les pourcentages ne changent pas.</small></span></label>` : ''}
    ${twice.length ? `<p class="notice">${count(twice.length, 'ligne')} ressemble${twice.length > 1 ? 'nt' : ''} à des bobines déjà enregistrées. Vérifiez que ce tableau n'a pas déjà été importé. <button class="link" data-act="take-twice">Ignorer ces lignes</button></p>` : ''}
    ${gray.length ? `<p class="small warn">${count(gray.length, 'ligne')} avec une remarque, sans gravité.</p>` : ''}
    <details id="take-map" ${intake.adjust ? 'open' : ''}><summary>Colonnes reconnues : ${Object.keys(map).length} sur ${columns.length}</summary><p class="small soft">Si une colonne est mal reconnue, choisissez la bonne. Vos corrections de lignes seront alors perdues.</p>
      <div class="cells">${Object.entries(fields).map(([f, name]) => `<label class="small">${esc(name)}<select data-map="${f}"><option value="">Aucune</option>${columns.map((c, k) => `<option value="${k}" ${map[f] === k ? 'selected' : ''}>${esc(c)}</option>`).join('')}</select></label>`).join('')}</div></details>
    ${wrong.length ? `<h2 class="part">À corriger</h2>${wrong.map(i => `<article class="take wrong"><span class="small soft num">Ligne ${rows[i].line}</span><div>${checked[i].errors.map(e => `<p class="warn">${esc(e.text)}</p>`).join('')}</div><button class="link small" data-act="take-skip" data-row="${i}">Ignorer cette ligne</button>${inputs(i)}</article>`).join('')}` : ''}
    ${rest.length ? `<h2 class="part">${count(rest.length, 'ligne')} lue${rest.length > 1 ? 's' : ''}</h2>${rest.map(line).join('')}` : ''}`);
}
/* Redessine sans perdre le champ où se trouve le curseur. */
function redrawIntake() {
  const at = document.activeElement, key = at && at.dataset.field && `[data-row="${at.dataset.row}"][data-field="${at.dataset.field}"]`, wide = $('#take-map') && $('#take-map').open;
  intake.adjust = wide; renderIntake();
  if (key && $(key)) { $(key).focus(); }
}
document.addEventListener('change', guardLate(async e => {
  if (!intake || tab !== 'add') return;
  const { field, row, map } = e.target.dataset;
  if (e.target.id === 'take-gross') { intake.gross = e.target.checked; await checkTable(); redrawIntake(); $('#take-gross').focus(); }
  if (field) { intake.rows[row].cells[field] = e.target.value; intake.rows[row].open = true; await checkTable(); redrawIntake(); }
  if (map) {
    for (const f of Object.keys(intake.map)) if (f !== map && e.target.value !== '' && intake.map[f] === +e.target.value) delete intake.map[f];
    if (e.target.value === '') delete intake.map[map]; else intake.map[map] = +e.target.value;
    mapTable(); await checkTable(); redrawIntake();
  }
}));
function guardLate(fn) { return (...a) => guard(fn)(...a); }        // guard est défini plus loin, dans app.js

const INTAKE_ACTIONS = {
  'pick-table': () => pickTable(),
  'take-cancel': () => confirmBox('Abandonner cet import ?', 'Aucune bobine ne sera ajoutée.', 'Abandonner', () => { intake = null; $('#dialog').close(); renderAdd(); }),
  'take-edit': b => { const r = intake.rows[b.dataset.row]; r.open = !r.open; redrawIntake(); },
  'take-skip': b => { const r = intake.rows[b.dataset.row]; r.skip = !r.skip; redrawIntake(); },
  'take-twice': () => { for (const i of intakeReady()) if (intake.checked[i].have) intake.rows[i].skip = true; redrawIntake(); },
  'take-save': async b => {
    b.disabled = true;
    try {
      const r = await api('POST', '/api/intake/save', { heads: intake.heads, gross: intake.gross, rows: intakeReady().map(i => ({ line: intake.rows[i].line, cells: intake.rows[i].cells })) });
      intake = null; await refresh(); await show('spools'); toast(`${count(r.count, 'bobine')} ${r.count > 1 ? 'enregistrées' : 'enregistrée'}`);
    } catch (e) { b.disabled = false; throw e; }
  },
};
