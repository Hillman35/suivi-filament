// node tests/threemf.test.js
const assert = require('node:assert');
const { merge, compare, shopping } = require('../app/static/threemf.js');
const spool = (id, material, color_hex, remaining_g, more) => ({ id, material, color_hex, remaining_g, reserved_g: 0, archived: 0, ...more });
const need = (material, color, grams) => ({ material, color, label: '', grams });
const st = (needs, spools, picks) => compare(needs, spools, picks).map(r => r.status + (r.close ? '~' : ''));
const blue = spool(1, 'PLA', '0A2989', 640), red = spool(2, 'PETG', 'C12E1F', 90);

assert.deepEqual(st([need('PLA', '0A2989', 84)], [blue, red]), ['ok']);
assert.deepEqual(st([need('PETG', 'C12E1F', 100)], [blue, red]), ['short']);
assert.equal(compare([need('PETG', 'C12E1F', 100)], [red])[0].missing, 10);
assert.deepEqual(st([need('PETG', '0A2989', 10)], [blue, red]), ['none']);            // bonne couleur, mauvaise matière
assert.deepEqual(st([need('PLA', 'C12E1F', 10)], [blue]), ['none']);
assert.deepEqual(st([need('PLA', '2F5FC8', 10)], [blue]), ['ok~']);
assert.deepEqual(st([need('PLA', '0A2989', 700)], [blue, spool(3, 'PLA', '0B2A88', 100)]), ['several']);
assert.deepEqual(st([need('PLA', '0A2989', 400), need('PLA', '0A2989', 400)], [blue]).sort(), ['ok', 'short']); // partagée
assert.deepEqual(st([need('PLA', '0A2989', 10)], [spool(1, 'PLA', '0A2989', 640, { archived: 1 })]), ['none']);
assert.deepEqual(st([need('PLA', '0A2989', 100)], [spool(1, 'PLA', '0A2989', 150, { reserved_g: 100 })]), ['short']);
assert.equal(compare([need('PLA', '0A2989', 50)], [blue, spool(3, 'PLA', '0A2989', 60)])[0].use[0].id, 3);  // finit les restes
// Bobine chargée : gardée si elle suffit, signalée sinon, avec sa remplaçante
const inside = (grams, spools, ...ids) => { const r = compare([need('PLA', '0A2989', grams)], spools, {}, new Set(ids))[0]; return [r.status, r.use.map(s => s.id), r.weak.map(x => x.s.id)]; };
const rest = spool(3, 'PLA', '0A2989', 60);
assert.deepEqual(inside(50, [blue, rest], 1), ['ok', [1], []]);
assert.deepEqual(inside(100, [blue, rest], 3), ['ok', [1], [3]]);
assert.deepEqual(inside(680, [blue, rest], 3), ['several', [1, 3], [3]]);
assert.deepEqual(inside(900, [blue, rest], 1), ['short', [1, 3], [1]]);
assert.deepEqual(st([need('PLA', '0A2989', null)], [blue]), ['ok']);
assert.deepEqual(st([need('PLA', 'FFFFFF', 50)], [blue], { 0: 1 }), ['ok']);
assert.deepEqual(merge([{ needs: [need('PLA', 'FFFFFF', 5)] }, { needs: [need('PLA', 'FFFFFF', 7), need('PLA', '000000', 1)] }]).map(n => n.grams), [12, 1]);

// Sans poids : même emplacement sur deux plateaux = un seul filament ; deux emplacements identiques restent distincts
const slot = (n, maybe) => ({ ...need('PETG', 'FFFFFF', null), slot: n, maybe });
assert.deepEqual(merge([{ needs: [slot(2, true)] }, { needs: [slot(1, false), slot(2, false)] }]).map(n => [n.slot, n.maybe]), [[1, false], [2, false]]);

// Liste d'achats
const items = require('../app/catalogue.json').items;
const buy = (needs, spools = []) => shopping(needs, compare(needs, spools), items);
const named = (label, color, grams, material = 'PLA') => ({ material, color, label, grams });
const codes = (...a) => buy(...a).list.map(p => `${p.item.code} x${p.count}${p.exact ? '' : ' ~'}`);
assert.deepEqual(codes([named('Bambu PLA Matte', '000000', 1200)]), ['11101 x2']);
assert.deepEqual(codes([named('', 'FF6A13', 20)]), ['10300 x1']);                        // sans gamme : PLA Basic
assert.deepEqual(codes([named('Generic PLA', 'FF6A13', 600), named('Bambu PLA Basic', 'FF6A13', 600)]), ['10300 x2']);
assert.deepEqual(codes([named('', 'FF00FF', null)]).map(c => c.endsWith('~')), [true]);
assert.deepEqual(codes([named('', '000000', 50)], [spool(1, 'PLA', '000000', 10, { color_code: '11101' })]), ['11101 x1']);
assert.deepEqual(codes([named('', '0A2989', 10)], [blue]), []);
assert.equal(buy([named('Autre', '000000', 5, 'HIPS')]).unknown.length, 1);
console.log('3MF ok');
