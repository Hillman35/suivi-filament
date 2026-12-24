'use strict';
/* Liste de courses (shopping.py). Utilise les outils de app.js, chargé juste après. */
const sameCode = (m, x) => m.code ? m.code === (x.color_code || x.code) : !(x.color_code || x.code) && Stock.same(m, x);
const minimumOf = x => S.shopping.find(m => sameCode(m, x));
const catalogRow = i => ({ brand: 'Bambu Lab', material: i.material, variant: i.variant, color_name: i.name, color_hex: i.colors[0], code: i.code });
const minimumText = x => { const m = minimumOf(x); return m ? `Minimum : ${count(m.minimum, 'bobine')}` : 'Fixer un minimum'; };
let minimumFor = null;       // filament de la fenêtre ouverte

function minimumDialog(x) {
  const m = minimumOf(x), v = m || x;
  open(`<h2>Minimum en stock</h2><p><strong>${esc(spoolName(x))}</strong>, ${esc(x.brand || 'marque non précisée')}</p><form>
    <label>Bobines à garder d'avance<input name="minimum" type="number" min="0" max="50" step="1" required value="${m ? m.minimum : 1}"><small>0 pour ne plus suivre ce filament.</small></label>
    <label>Format à racheter<select name="format"><option value="">Peu importe</option>${Object.entries(Stock.FORMATS).map(([k, name]) => `<option value="${k}" ${m && m.format === k ? 'selected' : ''}>${name}</option>`).join('')}</select></label>
    <p class="wide small soft">En dessous de ce nombre, le filament s'ajoute à la liste de courses. Une bobine à moins de ${grams(S.low_g)} ne compte pas.</p>
    <div class="actions"><button class="main">Enregistrer</button>${cancel}</div></form>`, async f => {
    await api('POST', '/api/minimums', { brand: v.brand, material: v.material, variant: v.variant, color_name: v.color_name, color_hex: v.color_hex, ...f });
    await changed(+f.minimum ? 'Minimum enregistré' : 'Filament retiré de la liste');
    if (tab === 'catalog') renderCatalog();
  });
  $('#dialog [name=minimum]').select();
}

/* Offres au format voulu ; toutes si la boutique ne précise pas le format ou ne le propose pas. */
function wantedOffers(m) {
  const all = (shopOffers[m.code] || { offers: [] }).offers, list = m.format ? all.filter(o => o.refill === (m.format === 'refill')) : all;
  return { list: list.length ? list : all, other: !!m.format && !list.length && all.length > 0 };
}
/* Prix d'une bobine de 1 kg en stock, la moins chère au format voulu. */
function unitPrice(m) {
  if (!m.code) return m.price || null;
  const prices = wantedOffers(m).list.filter(o => o.stock && o.price && o.currency === 'EUR' && /^1\s*kg$/i.test(o.weight)).map(o => o.price);
  return prices.length ? Math.min(...prices) : null;
}
function buyButtons(m) {
  if (!m.code) return `<span class="small soft">${m.price ? `Dernier prix noté : ${euros(m.price)}.` : 'Pas de prix noté.'}</span>`;
  const shop = shopOffers[m.code];
  if (!shop) return '<span class="small soft">Recherche dans la boutique…</span>';
  const { list, other } = wantedOffers(m);
  const note = other ? `<span class="small warn">Format ${Stock.FORMATS[m.format].toLowerCase()} non proposé ou non précisé par la boutique.</span>` : '';
  if (!list.length) return `<a class="button" href="${esc(shop.url)}" target="_blank" rel="noopener noreferrer">${shop.read ? 'Plus en vente, voir la gamme' : 'Ouvrir la boutique'}</a>`;
  return note + list.map(o => `<a class="button ${o.stock ? 'main' : ''}" href="${esc(o.url)}" target="_blank" rel="noopener noreferrer">${formName(o.refill)}${/^1\s*kg$/i.test(o.weight) ? '' : ` ${esc(o.weight)}`}${o.price && o.currency === 'EUR' ? `, ${euros(o.price)}` : ''}${o.stock ? '' : ', en rupture'}</a>`).join('');
}
function renderShopping() {
  const buy = S.shopping.filter(m => m.missing), fine = S.shopping.filter(m => !m.missing);
  const row = m => `<article class="need">${photo(m.code, `<i class="dot" style="background:${color(m.color_hex)}"></i>`)}<div>
    <div class="needhead"><strong>${esc(`${spoolKind(m)} ${m.color_name}`.trim())}${m.code ? ` <span class="small soft">(${esc(m.code)})</span>` : ''}</strong>${m.missing ? `<span class="num warn">${count(m.missing, 'bobine')}</span>` : ''}</div>
    <p class="small soft">${esc(m.brand || 'Marque non précisée')}. ${m.have} en stock sur ${m.minimum} voulue${m.minimum > 1 ? 's' : ''}${m.nearly ? `, plus ${m.nearly} bientôt vide${m.nearly > 1 ? 's' : ''}` : ''}${m.format ? `. ${Stock.FORMATS[m.format]}` : ''}.</p>
    <div class="row">${m.missing ? buyButtons(m) : ''}${m.missing ? `<button data-act="bought" data-id="${m.id}">Reçu, ajouter au stock</button>` : ''}<button class="link small" data-act="minimum" data-min="${m.id}">Changer le minimum</button></div></div></article>`;
  const priced = buy.map(m => [m, unitPrice(m)]), total = priced.reduce((t, [m, p]) => t + (p || 0) * m.missing, 0), unknown = priced.filter(([, p]) => !p).length;
  const waiting = buy.some(m => m.code && !shopOffers[m.code]);
  setHtml(`<div class="bar"><p class="grow soft" style="margin:0">Fixez un minimum par filament. Ceux qui passent en dessous arrivent ici tout seuls.</p><button class="main" data-act="follow">Suivre un filament</button></div>
    ${S.shopping.length ? '' : '<div class="empty"><p>Aucun filament suivi pour le moment.</p><p class="soft">Vous pouvez aussi fixer un minimum depuis la fiche d\'une bobine, le Catalogue Bambu Lab ou Autres marques.</p></div>'}
    ${buy.length ? `<h2>À acheter</h2>${buy.map(row).join('')}
      ${waiting ? '' : `<p class="after">${total ? `<strong>Environ ${euros(total)}</strong>, sans la livraison ni les remises par lot.` : ''}${unknown ? ` ${total ? 'Prix inconnu ou rupture' : 'Prix inconnus ou ruptures'} pour ${count(unknown, 'filament')}.` : ''}</p>`}
      ${buy.some(m => m.code) ? '<p class="small soft">Chaque bouton ouvre la page de la couleur dans la boutique Bambu Lab. Vous l\'ajoutez vous-même au panier.</p>' : ''}`
      : S.shopping.length ? '<p class="ok"><strong>Rien à acheter.</strong> Tous les minimums sont atteints.</p>' : ''}
    ${fine.length ? `<h2 class="after">Minimum atteint</h2>${fine.map(row).join('')}` : ''}`);
  const codes = buy.map(m => m.code).filter(c => c && !shopOffers[c] && !asked.has(c));
  if (codes.length && !renderShopping.failed) askOffers(codes.slice(0, 60)).finally(() => { renderShopping.failed = codes.some(c => !shopOffers[c]); if (tab === 'shopping') renderShopping(); });
}
/* Choix d'un filament à suivre : ceux du stock et des autres marques d'abord, puis tout le catalogue Bambu Lab. */
async function followDialog() {
  const [cat, refs] = await Promise.all([loadCatalog(), api('GET', '/api/products')]), seen = new Set(), items = [];
  for (const x of [...S.spools.filter(s => !s.archived), ...refs, ...cat.items.map(catalogRow)]) {
    const key = x.color_code || x.code || JSON.stringify([x.brand, x.material, x.variant, x.color_name]);
    if (!seen.has(key)) { seen.add(key); items.push(x); }
  }
  open(`<h2>Suivre un filament</h2><input id="follow-words" type="search" placeholder="Noir, PLA Basic, 10101, R3D" aria-label="Chercher un filament"><div id="follow-list" class="choices after"></div>`);
  const draw = () => {
    const want = plain($('#follow-words').value).split(/\s+/).filter(Boolean);
    const found = items.map((x, i) => [x, i]).filter(([x]) => want.every(w => plain(`${x.brand} ${spoolName(x)} ${x.color_code || x.code || ''}`).includes(w)));
    $('#follow-list').innerHTML = found.slice(0, 40).map(([x, i]) => `<button type="button" data-follow="${i}"><i class="dot" style="background:${color(x.color_hex)}"></i><span>${esc(`${spoolKind(x)} ${x.color_name}`)}${x.color_code || x.code ? ` (${esc(x.color_code || x.code)})` : ''}<br><span class="small soft">${esc(x.brand)}</span></span></button>`).join('')
      + (found.length > 40 ? `<p class="small soft">${found.length - 40} autres. Précisez la recherche.</p>` : '') || '<p class="soft">Aucun filament trouvé.</p>';
  };
  $('#follow-words').oninput = draw;
  $('#follow-list').onclick = e => { const b = e.target.closest('[data-follow]'); if (b) minimumDialog(items[+b.dataset.follow]); };
  draw(); $('#follow-words').focus();
}
const SHOPPING_ACTIONS = {
  follow: () => followDialog(),
  minimum: async b => {
    const d = b.dataset;
    minimumDialog(d.min ? S.shopping.find(m => m.id === +d.min) : d.code ? catalogRow(catalog.items.find(i => i.code === d.code)) : d.ref ? products.find(p => p.id === +d.ref) : byId(+d.id));
  },
  bought: b => {
    const m = S.shopping.find(x => x.id === +b.dataset.id);
    spoolForm(null, { brand: m.brand, material: m.material, variant: m.variant, color_name: m.color_name, color_hex: m.color_hex, format: m.format, price: unitPrice(m), count: m.missing, chosen: true });
  },
};
