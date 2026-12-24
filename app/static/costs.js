'use strict';
/* Coût des impressions (costs.py). Utilise les outils de app.js, chargé juste après. */
function costLine(p, live) {
  const c = p.cost;
  if (!c || !p.usages.length && !c.power) return '';
  if (!c.total) return c.unpriced_g && !live ? '<p class="small soft">Coût inconnu : indiquez le prix de la bobine dans sa fiche.</p>' : '';
  const parts = [c.filament && `filament ${euros(c.filament)}`, c.power && `électricité ${c.power < .005 ? 'moins de 0,01 €' : `environ ${euros(c.power)}`}`].filter(Boolean).join(', ');
  return `<p class="small cost">${live ? 'Coût prévu' : 'Coût'} : <strong>${euros(c.total)}</strong> <span class="soft">(${parts})</span>${c.unpriced_g ? ` <span class="warn">Sans ${grams1(c.unpriced_g)} de filament dont le prix manque.</span>` : ''}</p>`;
}

/* ------------------------------------------------------------ réglages */
function costsPane(c) {
  const how = Object.entries(c.measured).map(([m, w]) => `${w} W en ${m}`).join(', ');
  return `<div data-panel="costs"><h2>Coût des impressions</h2>
    <p>Le coût s'affiche dans l'historique : le filament au prix de chaque bobine, plus une estimation de l'électricité.</p>
    <label>Prix de l'électricité (€ par kWh)<input id="kwh" inputmode="decimal" value="${esc(String(c.kwh).replace('.', ','))}"><small>Au départ : ${String(c.kwh_default).replace('.', ',')} €, le Tarif Bleu d'EDF en option Base au 1er août 2026. Reprenez le prix TTC de votre facture.</small></label>
    <label style="margin-top:14px">Puissance moyenne de l'imprimante (W)<input id="watts" inputmode="decimal" value="${c.watts || ''}" placeholder="Automatique"><small>Laissez vide pour les <a href="${esc(c.source)}" target="_blank" rel="noopener noreferrer">mesures de Bambu Lab</a>${c.like ? `, ici celles de la ${esc(c.like)}${c.model ? `, le modèle mesuré le plus proche de la ${esc(c.model)}` : ''}` : ` pour la ${esc(c.model)}`} : ${how}. Avec une prise qui mesure la consommation, mettez votre propre valeur.</small></label>
    <h3 style="margin:22px 0 10px">Prix des bobines</h3>
    <p>${c.unpriced ? `${count(c.unpriced, 'bobine')} Bambu Lab de votre stock n'${c.unpriced > 1 ? 'ont' : 'a'} pas de prix.` : 'Toutes vos bobines Bambu Lab ont un prix.'}</p>
    ${c.unpriced ? '<p><button data-act="fill-prices">Reprendre les prix de la boutique</button></p><p class="small soft">C\'est le prix d\'aujourd\'hui, pas forcément celui que vous avez payé. Vous pouvez le corriger dans la fiche de chaque bobine. Un prix déjà saisi ne change pas.</p>' : ''}</div>`;
}
function wireCosts() {
  for (const id of ['kwh', 'watts']) $(`#${id}`).onchange = guard(async e => { await api('PUT', '/api/settings', { [id]: e.target.value }); toast('Réglage enregistré'); });
}
async function fillPrices(b) {
  b.disabled = true; b.textContent = 'Lecture de la boutique…';
  const r = await api('POST', '/api/prices').catch(e => ({ error: e }));
  await renderSettings();
  if (r.error) throw r.error;
  toast(r.done ? `Prix ajouté à ${count(r.done, 'bobine')}${r.left ? `, introuvable pour ${r.left}` : ''}` : 'Aucun prix trouvé dans la boutique');
  await refresh();
}

/* ------------------------------------------------------------ ajout d'une bobine : prix de la boutique, si rien n'est saisi */
async function fillPrice(f, typed, redraw) {
  let turn = 0, mine = '';
  const look = async () => {
    if (typed() || (f.price.value && f.price.value !== mine)) return;
    const now = ++turn, items = (await loadCatalog()).items, same = t => plain(t).trim();
    const item = /bambu/i.test(f.brand.value) && items.find(i => i.material === f.material.value.trim() && i.variant === f.variant.value.trim() && same(i.name) === same(f.color_name.value));
    let price = null;
    if (item) {
      if (!shopOffers[item.code]) await askOffers([item.code]);
      const sold = (shopOffers[item.code] || { offers: [] }).offers.filter(o => o.price && o.currency === 'EUR' && /^1\s*kg$/i.test(o.weight) && +f.initial_g.value === 1000);
      price = (sold.find(o => o.refill === (f.format.value === 'refill')) || (f.format.value ? null : sold[0]) || {}).price || null;
    }
    if (now !== turn || typed() || !f.price.isConnected) return;
    f.price.value = mine = price ? String(+(price * f.count.value).toFixed(2)) : '';
    redraw();
    if (price) $('#price-each').textContent += ' Prix actuel de la boutique, à corriger si vous avez payé autre chose.';
  };
  for (const k of ['brand', 'material', 'variant', 'color_name', 'format', 'initial_g', 'count']) f[k].addEventListener('change', guard(look));
  await look().catch(() => {});       // boutique injoignable : le prix reste vide
}
