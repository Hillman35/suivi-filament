// node tests/threemf.test.js
const assert = require('node:assert');
const { merge, compare } = require('../app/static/threemf.js');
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
assert.deepEqual(st([need('PLA', '0A2989', null)], [blue]), ['ok']);
assert.deepEqual(st([need('PLA', 'FFFFFF', 50)], [blue], { 0: 1 }), ['ok']);
assert.deepEqual(merge([{ needs: [need('PLA', 'FFFFFF', 5)] }, { needs: [need('PLA', 'FFFFFF', 7), need('PLA', '000000', 1)] }]).map(n => n.grams), [12, 1]);
console.log('3MF ok');
