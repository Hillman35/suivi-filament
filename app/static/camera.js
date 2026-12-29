'use strict';
/* Caméra et lumière de l'imprimante. Elles marchent aussi en mode Cloud, mais demandent le code d'accès. Voir camera.py et control.py. */
const Cam = { on: false, run: 0, number: 0, url: '', el: null };

function watchHtml() {
  if (S.printer.status !== 'online' || (!S.camera && S.light === null)) return '';
  return `<div class="commands">${S.camera ? `<button data-act="camera" aria-expanded="${Cam.on}">${Cam.on ? 'Fermer la caméra' : 'Voir la caméra'}</button>` : ''}
    ${S.light === null ? '' : `<button data-act="light" role="switch" aria-checked="${S.light}">Lumière : ${S.light ? 'allumée' : 'éteinte'}</button>`}</div>${Cam.on && S.camera ? '<figure id="camera"></figure>' : ''}`;
}
/* La page redessine l'état de l'imprimante quand il change : l'image reste la même, sans clignoter. */
function keepCamera() {
  const place = $('#camera');
  if (place && Cam.el && place !== Cam.el) place.replaceWith(Cam.el);
}

function setLight(b) {
  const on = !S.light;
  b.disabled = true;
  return withToken(async token => {
    const r = await api('POST', '/api/light', { on, token });
    if ($('#dialog').open) $('#dialog').close();
    toast(r.message || (on ? 'Lumière allumée' : 'Lumière éteinte'));
    await refresh();
  }).finally(() => { b.disabled = false; });
}

async function nextImage(token) {
  const r = await api('POST', '/api/camera', { token, after: Cam.number });
  const url = URL.createObjectURL(new Blob([Uint8Array.from(atob(r.data), c => c.charCodeAt(0))], { type: 'image/jpeg' }));
  Cam.number = r.number;
  return url;
}
function drawImage(url) {
  const img = $('img', Cam.el), old = Cam.url;
  Cam.url = url;
  img.onload = () => { if (old) URL.revokeObjectURL(old); };
  img.src = url;
  $('figcaption', Cam.el).textContent = `Image de ${new Date().toLocaleTimeString('fr-FR')}`;
}
async function openCamera(b) {
  b.disabled = true;
  toast('Connexion à la caméra…');
  try {
    await withToken(async token => {
      const url = await nextImage(token);       // une erreur s'affiche ici, avant d'ouvrir quoi que ce soit
      if (!Cam.el) {
        Cam.el = document.createElement('figure');
        Cam.el.id = 'camera';
        Cam.el.innerHTML = '<img alt="Image de la caméra de l\'imprimante"><figcaption class="small soft num"></figcaption>';
      }
      Cam.on = true;
      drawImage(url);
      if ($('#dialog').open) $('#dialog').close();
      renderPrinter();
      follow(token, ++Cam.run);
    });
  } finally { b.disabled = false; }
}
function closeCamera() {
  Cam.on = false; Cam.run++;
  renderPrinter();
}
async function follow(token, run) {
  const pause = ms => new Promise(done => setTimeout(done, ms)), mine = () => Cam.on && Cam.run === run;
  let missed = 0;
  while (mine()) {
    await pause(missed ? 3000 : DSM ? 1000 : 300);
    if (!mine()) return;
    if (document.hidden || !Cam.el.isConnected || $('#printer').hidden) { missed = 0; await pause(700); continue; }     // personne ne regarde : l'imprimante est libérée
    try {
      const url = await nextImage(token);
      if (!mine()) { URL.revokeObjectURL(url); return; }
      drawImage(url); missed = 0;
    } catch (e) {
      if (!mine()) return;
      if (e instanceof Locked || e instanceof NoSession || ++missed >= 5) { closeCamera(); toast(e.message); return; }
      $('figcaption', Cam.el).textContent = 'Image interrompue. Nouvel essai…';
    }
  }
}
