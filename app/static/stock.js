'use strict';
/* Stock par couleur : famille d'une couleur, et comptes par matière et par format. */
const Stock = (() => {
  const plain = t => String(t || '').normalize('NFD').replace(/[\u0300-\u036f]/g, '').toLowerCase();
  const FRENCH = { noir: 'Noir', onyx: 'Noir', blanc: 'Blanc', gris: 'Gris', argente: 'Gris', rouge: 'Rouge', orange: 'Orange', jaune: 'Jaune', dore: 'Jaune', vert: 'Vert', bleu: 'Bleu', cyan: 'Bleu',
    turquoise: 'Bleu', violet: 'Violet', rose: 'Rose', marron: 'Marron', beige: 'Beige', transparent: 'Transparent' };
  const ENGLISH = { black: 'Noir', white: 'Blanc', gray: 'Gris', grey: 'Gris', silver: 'Gris', red: 'Rouge', yellow: 'Jaune', green: 'Vert', blue: 'Bleu', purple: 'Violet', pink: 'Rose',
    brown: 'Marron', orange: 'Orange', beige: 'Beige', clear: 'Transparent' };

  /* Le premier mot en français (« Noir de jais »), sinon un mot anglais (« Dark Gray »), sinon la teinte : « Chocolat noir » est un marron. */
  function family(s) {
    const words = plain(s.color_name).split(/[^a-z]+/).filter(Boolean);
    const named = FRENCH[(words[0] || '').replace(/e$/, '')] || FRENCH[words[0]] || words.map(w => ENGLISH[w]).filter(Boolean).pop();
    if (named) return named;
    const [r, g, b] = (/^[0-9a-f]{6}$/i.test(s.color_hex || '') ? s.color_hex : '888888').match(/../g).map(x => parseInt(x, 16) / 255);
    const max = Math.max(r, g, b), min = Math.min(r, g, b), d = max - min, l = (max + min) / 2, sat = d ? d / (1 - Math.abs(2 * l - 1)) : 0;
    const hue = !d ? 0 : 60 * (max === r ? ((g - b) / d + 6) % 6 : max === g ? (b - r) / d + 2 : (r - g) / d + 4);
    if (l < .13) return 'Noir';
    if (l > .93) return 'Blanc';
    if (sat < .13 || d < .06) return l > .85 ? 'Blanc' : 'Gris';
    if (hue >= 15 && hue < 65 && l > .62 && sat < .6) return 'Beige';
    if (hue >= 8 && hue < 48 && l < .45 && sat < .85) return 'Marron';
    if (hue < 15 || hue >= 345) return l > .68 ? 'Rose' : 'Rouge';
    return hue < 42 ? 'Orange' : hue < 68 ? 'Jaune' : hue < 165 ? 'Vert' : hue < 255 ? 'Bleu' : hue < 290 ? 'Violet' : 'Rose';
  }

  const FORMATS = { spool: 'Avec bobine', refill: 'Recharge' };
  const kind = s => [s.material, s.variant].filter(Boolean).join(' ');
  const weight = list => list.reduce((t, s) => t + Math.max(s.remaining_g, 0), 0);
  /* « 2 avec bobine, 1 recharge, 1 au format non précisé ». Vide si aucun format n'est connu. */
  function split(list) {
    const n = f => list.filter(s => (s.format || '') === f).length, refill = n('refill');
    if (n('') === list.length) return '';
    return [n('spool') && `${n('spool')} avec bobine`, refill && `${refill} recharge${refill > 1 ? 's' : ''}`, n('') && `${n('')} au format non précisé`].filter(Boolean).join(', ');
  }
  const same = (a, b) => ['brand', 'material', 'variant', 'color_name'].every(k => (a[k] || '') === (b[k] || ''));
  const matches = (s, f) => (!f.color || family(s) === f.color) && (!f.format || (s.format || 'none') === f.format)
    && (!f.kind || (f.kind.startsWith('all:') ? s.material === f.kind.slice(4) : kind(s) === f.kind));
  /* Même filament, quel que soit le format. Le code couleur tranche s'il est connu des deux côtés, sinon le nom, sinon la teinte. */
  function alike(a, b) {
    if (['brand', 'material', 'variant'].some(k => plain(a[k]).trim() !== plain(b[k]).trim()) || !a.archived !== !b.archived) return false;
    if (a.color_code && b.color_code) return a.color_code === b.color_code;
    const [x, y] = [a, b].map(s => plain(s.color_name).trim());
    return x || y ? x === y : !!a.color_hex && plain(a.color_hex) === plain(b.color_hex);
  }
  /* Les bobines d'un même filament ensemble, à la place de la première. Dans un groupe : celles de l'imprimante, puis les plus entamées. */
  function groups(list) {
    const out = [];
    for (const s of list) { const g = out.find(g => alike(g[0], s)); if (g) g.push(s); else out.push([s]); }
    const loaded = s => (s.slot ?? null) !== null;
    return out.map(g => g.sort((a, b) => loaded(b) - loaded(a) || a.remaining_g - b.remaining_g));
  }
  /* Une ligne par matière, la plus fournie d'abord. */
  function byKind(list) {
    const rows = new Map();
    for (const s of list) rows.set(kind(s), [...(rows.get(kind(s)) || []), s]);
    return [...rows].map(([name, spools]) => ({ name, spools, grams: weight(spools), split: split(spools) })).sort((a, b) => b.grams - a.grams);
  }
  return { family, split, same, groups, matches, byKind, weight, kind, FORMATS };
})();
if (typeof module !== 'undefined') module.exports = Stock;
