// node tests/labels.test.js
const assert = require('node:assert'), fs = require('node:fs'), path = require('node:path');
const src = fs.readFileSync(path.join(__dirname, '../app/static/labels.js'), 'utf8');
const Labels = new Function('document', `${src}; return Labels;`)({ currentScript: { src: 'labels.js' } });

assert.equal(Labels.number({ id: 12, created_at: 1798102007 }), 12007);
for (const typed of ['http://192.168.1.20:8484/b/12007', 'https://nas.exemple.fr/x/b/12007', 'httpM!!&çé:&-_:&:éàM_\'_\'!b!&éààè', 'httpM==&çé:&§!:&:éàM!\'!\'=b=&éààè']) assert.equal(Labels.parse(typed), 12007, typed);
for (const other of ['6937285500663', 'http://192.168.1.20:8484/', '10300', '', null]) assert.equal(Labels.parse(other), 0);
const item = { qr: '', title: '', color: '', brand: '' };
assert.equal(Labels.pages(Array(5).fill(item), Labels.FORMATS.sheet21, 19).html.match(/class="page"/g).length, 2);
console.log('ok');
