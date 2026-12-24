'use strict';
/* Avant de lancer un fichier : les bobines chargées tiennent-elles jusqu'à la fin, et sinon laquelle mettre.
   Utilise les outils de app.js, chargé juste après ; la comparaison elle-même est dans threemf.js. */
const loadedSlots = () => new Map(S.printer.slots.filter(x => x.spool_id).map(x => [x.spool_id, x.slot]));
const place = no => no >= 247 ? 'en bobine externe' : `en ${slotCode(no)}`;
const spoolAt = s => `${spoolName(s)}, ${grams(s.remaining_g)}${s.location ? `, rangement : ${s.location}` : ''}`;
const TIGHT = 15;       // le poids restant est une estimation : en dessous, la fin de bobine est incertaine

/* Un conseil par filament du fichier. act : swap (la bobine chargée ne suffira pas), load (rien de chargé), tight, '' (rien à faire). */
function launchPlan(needs, res) {
  const slots = loadedSlots();
  return needs.map((n, i) => {
    const r = res[i], main = r.use[0];
    if (n.maybe || !main) return { act: '', text: '' };
    const at = slots.get(main.id), weak = r.weak.filter(x => x.s.id !== main.id || r.status !== 'ok');
    const ends = weak.map(x => `La bobine ${place(slots.get(x.s.id))} sera vide avant la fin : ${grams(x.g)} disponibles pour ${grams1(n.grams)}.`).join(' ');
    if (r.status === 'several') {
      const spare = r.use.filter(s => !slots.has(s.id));
      return { act: 'swap', text: `${ends} Aucune bobine ne suffit seule. ${spare.length ? `Gardez prête pour la suite : ${spare.map(spoolAt).join(' ; ')}.` : `Les bobines ${r.use.map(s => place(slots.get(s.id))).join(' et ')} suffisent ensemble, si la relève automatique est activée sur l'imprimante.`}`.trim() };
    }
    if (r.status === 'short') return weak.length ? { act: 'swap', text: `${ends} Aucune autre bobine en stock ne suffit.` } : { act: '', text: '' };
    if (at === undefined) return weak.length ? { act: 'swap', text: `${ends} Mettez à la place : ${spoolAt(main)}.` } : { act: 'load', text: `À charger : ${spoolAt(main)}.` };
    if (weak.length) return { act: 'swap', text: `${ends} Choisissez plutôt celle ${place(at)}, déjà chargée.` };
    const left = n.grams === null ? null : r.left;
    return left !== null && left < TIGHT ? { act: 'tight', text: `Déjà chargée ${place(at)}, mais de justesse : il restera environ ${grams(left)}.` } : { act: '', text: `Déjà chargée ${place(at)}.` };
  });
}
const launchTone = p => p.act === 'swap' || p.act === 'tight' ? 'warn' : 'soft';
const launchHtml = p => p.text ? `<span class="small ${launchTone(p)} advice">${esc(p.text)}</span>` : '';
const launchList = (needs, plan) => `<ul class="lack">${needs.map((n, i) => plan[i].text ? `<li><i class="dot" style="background:${color(n.color)}"></i><span><strong>${esc(needName(n))}</strong>${n.grams ? ` <span class="small soft num">${grams1(n.grams)}</span>` : ''}<br>${launchHtml(plan[i])}</span></li>` : '').join('')}</ul>`;
const swaps = plan => plan.filter(p => p.act === 'swap').length;
const swapText = n => n > 1 ? `${n} bobines seront vides avant la fin` : 'Une bobine sera vide avant la fin';

/* Fiche du catalogue de fichiers : détail des bobines à changer. */
async function swapFile(f) {
  await loadCatalog().catch(() => {});
  const { needs, res } = stockFor(fileNeeds.get(needsKey(f))), plan = needs ? launchPlan(needs, res) : [];
  if (!swaps(plan)) return renderFiles();      // une bobine vient d'être changée
  open(`<h2>${swapText(swaps(plan))}</h2><p>${esc(f.name)}</p>${launchList(needs, plan)}<div class="actions"><button type="button" class="main" data-act="close">Fermer</button></div>`);
}
/* Impression en cours : quelle bobine préparer. */
function relief(s) {
  const need = { material: s.material, color: s.color_hex, label: '', grams: s.reserved_g - s.remaining_g };
  const r = ThreeMF.compare([need], S.spools.filter(x => !x.archived && x.id !== s.id))[0];
  return r.use.length && !r.close ? ` Préparez pour la suite : ${r.use.map(spoolAt).join(' ; ')}.` : ' Aucune autre bobine de cette couleur en stock.';
}
