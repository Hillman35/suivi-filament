'use strict';
/* Lecture des codes-barres : sur une photo, ou envoyés par un lecteur qui se comporte comme un clavier. */
const Scan = (() => {
  const self = document.currentScript.src;
  // Zone de la photo, taille de travail et finesse : du plus courant au plus difficile (étiquette petite ou floue).
  const TRIES = [[1, 1600, 'medium'], [.6, 1600, 'medium'], [1, 1000, 'small'], [1, 1000, 'medium'], [.6, 1000, 'medium'], [.6, 1000, 'small'],
    [.35, 1000, 'medium'], [1, 2400, 'medium']];
  let loading;
  const load = () => loading || (loading = new Promise((done, fail) => {
    const s = document.createElement('script');
    s.src = self.replace('scan.js', 'quagga.min.js');
    s.onload = () => done(window.Quagga);
    s.onerror = () => { loading = null; s.remove(); fail(new Error('Le lecteur de photos n\'a pas pu se charger. Réessayez.')); };
    document.head.append(s);
  }));

  function image(file) {
    return new Promise((done, fail) => {
      const img = new Image(), url = URL.createObjectURL(file);
      img.onload = () => { URL.revokeObjectURL(url); done(img); };
      img.onerror = () => { URL.revokeObjectURL(url); fail(new Error('Cette image ne peut pas être lue. Prenez une photo normale.')); };
      img.src = url;
    });
  }

  async function attempt(Quagga, img, [zone, size, patchSize]) {
    const w = img.naturalWidth * zone, h = img.naturalHeight * zone, k = Math.min(1, size / Math.max(w, h));
    const canvas = Object.assign(document.createElement('canvas'), { width: Math.round(w * k), height: Math.round(h * k) });
    canvas.getContext('2d').drawImage(img, (img.naturalWidth - w) / 2, (img.naturalHeight - h) / 2, w, h, 0, 0, canvas.width, canvas.height);
    const url = URL.createObjectURL(await new Promise(done => canvas.toBlob(done, 'image/jpeg', .95)));
    canvas.width = canvas.height = 0;       // Safari garde sinon la mémoire de chaque essai
    try {
      const found = await new Promise(done => Quagga.decodeSingle({ src: url, inputStream: { size }, locate: true, numOfWorkers: 0,
        locator: { patchSize, halfSample: true }, decoder: { readers: ['code_128_reader', 'ean_reader', 'upc_reader'] } }, done));
      return (found && found.codeResult && found.codeResult.code) || '';
    } finally { URL.revokeObjectURL(url); }
  }

  /* Code lu sur la photo, ou une chaîne vide. La photo ne quitte pas l'appareil. */
  async function read(file) {
    const [Quagga, img] = await Promise.all([load(), image(file)]);
    for (const t of TRIES) {
      const code = await attempt(Quagga, img, t);
      if (/^[\w.\-]{6,40}$/.test(code)) return code;
    }
    return '';
  }

  /* fn reçoit le code et répond true si elle s'en occupe : la touche Entrée n'agit alors pas sur la page. */
  function listen(fn) {
    let keys = '', last = 0;
    document.addEventListener('keydown', e => {
      const field = e.target.closest && e.target.closest('input:not([type=checkbox]), select, textarea');
      if (field || e.ctrlKey || e.metaKey || e.altKey) { keys = ''; return; }
      const now = performance.now();
      if (now - last > 150) keys = '';
      if (e.key === 'Enter') {
        if (keys.length >= 6 && fn(keys)) { e.preventDefault(); e.stopPropagation(); }
        keys = '';
      } else if (e.key.length === 1) { keys += e.key; last = now; }
    }, true);
  }

  return { read, listen, phone: matchMedia('(pointer: coarse)').matches };
})();
