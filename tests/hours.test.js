// node tests/hours.test.js
const assert = require('node:assert');
const source = require('node:fs').readFileSync(require('node:path').join(__dirname, '../app/static/care.js'), 'utf8');
const hoursText = new Function(`${source.match(/const hoursText = [\s\S]*?\n};/)[0]} return hoursText;`)();
for (const [h, want] of [[0, '0 min'], [0.001, '1 min'], [0.7, '42 min'], [0.9999, '1 h'], [2, '2 h'], [12.0833, '12 h 5 min'], [1234.5, `${(1234).toLocaleString('fr-FR')} h 30 min`]]) assert.equal(hoursText(h), want);
console.log('ok');
