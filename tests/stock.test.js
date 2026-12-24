// node tests/stock.test.js
const assert = require('node:assert');
const Stock = require('../app/static/stock.js');
const spool = (material, variant, color_name, color_hex, remaining_g, format = '') => ({ brand: 'Bambu Lab', material, variant, color_name, color_hex, remaining_g, format });
for (const [name, hex, want] of [['Noir', '000000', 'Noir'], ['Dark Gray', '555555', 'Gris'], ['Chocolat noir', '4D3324', 'Marron'], ['Onyx noir scintillant', '2D2B28', 'Noir'],
  ['', '000000', 'Noir'], ['', 'FFFFFF', 'Blanc'], ['', '0A2989', 'Bleu'], ['', 'C12E1F', 'Rouge'], ['', '', 'Gris'], ['Bleu gris', '5B6579', 'Bleu']]) assert.equal(Stock.family({ color_name: name, color_hex: hex }), want, name || hex);
const list = [spool('PLA', 'Basic', 'Noir', '000000', 1000, 'spool'), spool('PLA', 'Basic', 'Noir', '000000', 600, 'refill'), spool('PLA', 'Matte', 'Anthracite', '000000', 500), spool('PETG', '', 'Rouge', 'C12E1F', -5, 'refill')];
const black = list.filter(s => Stock.matches(s, { color: 'Noir' }));
assert.deepEqual(Stock.byKind(black).map(k => [k.name, k.spools.length, k.grams, k.split]), [['PLA Basic', 2, 1600, '1 avec bobine, 1 recharge'], ['PLA Matte', 1, 500, '']]);
assert.equal(Stock.split(list), '1 avec bobine, 2 recharges, 1 au format non précisé');
assert.equal(list.filter(s => Stock.matches(s, { kind: 'all:PLA' })).length, 3);
assert.equal(list.filter(s => Stock.matches(s, { format: 'none' })).length, 1);
assert.equal(Stock.weight(list), 2100);
console.log('ok');
