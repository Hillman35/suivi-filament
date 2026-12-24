'use strict';
/* Étiquettes à QR code. Le code est une adresse, http://NAS:8484/b/12345 : l'appareil photo du téléphone l'ouvre, et un lecteur
   qui se comporte comme un clavier la tape dans l'application, qui n'en retient que le numéro final. */
const Labels = (() => {
  const self = document.currentScript.src;
  let loading;
  const load = () => loading || (loading = new Promise((done, fail) => {
    const s = document.createElement('script');
    s.src = self.replace('labels.js', 'qrcode.js');
    s.onload = () => done();
    s.onerror = () => { loading = null; s.remove(); fail(new Error('Les QR codes n\'ont pas pu se charger. Réessayez.')); };
    document.head.append(s);
  }));

  /* Le numéro d'une bobine supprimée peut resservir. Trois chiffres tirés de sa date d'ajout évitent qu'une vieille étiquette ouvre la nouvelle. */
  const number = s => s.id * 1000 + s.created_at % 1000;

  /* Un lecteur réglé en clavier américain, sur un ordinateur français, tape « /b/12 » ainsi : « !b!&é » sous Windows, « =b=&é » sur Mac.
     Avec le verrouillage des majuscules, « / » donne aussi « § ». */
  const AZERTY = { '&': 1, 'é': 2, '"': 3, '\'': 4, '(': 5, '-': 6, '§': 6, 'è': 7, '_': 8, '!': 8, 'ç': 9, 'à': 0 };
  function parse(text) {
    const m = /^https?.*[/!=§]b[/!=§]([0-9&é"'(\-§è_!çà]{4,14})$/i.exec(String(text || '').trim());
    return m ? +[...m[1].toLowerCase()].map(c => c in AZERTY ? AZERTY[c] : c).join('') : 0;
  }

  function code(text) {
    const q = qrcode(0, 'M');
    q.addData(text); q.make();
    return q;
  }
  function qr(text) {
    const q = code(text), n = q.getModuleCount();
    let path = '';
    for (let y = 0; y < n; y++) for (let x = 0; x < n; x++) if (q.isDark(y, x)) path += `M${x + 4} ${y + 4}h1v1h-1z`;
    // Quatre modules blancs tout autour : la marge que demandent les lecteurs.
    return `<svg viewBox="0 0 ${n + 8} ${n + 8}" shape-rendering="crispEdges" role="img" aria-label="QR code"><path fill="#fff" d="M0 0h${n + 8}v${n + 8}H0z"/><path d="${path}"/></svg>`;
  }

  /* Tailles en millimètres. Les feuilles d'autocollants courantes, et une étiquette seule pour une étiqueteuse. */
  const FORMATS = {
    cut: { name: 'Feuille A4, 24 étiquettes (70 × 37 mm)', w: 70, h: 37, cols: 3, rows: 8, left: 0, top: .5, gap: 0, lines: true },
    sheet21: { name: 'Feuille A4, 21 autocollants (63,5 × 38,1 mm)', w: 63.5, h: 38.1, cols: 3, rows: 7, left: 7.2, top: 15.15, gap: 2.5 },
    niimbot: { name: 'Étiqueteuse NIIMBOT, rouleau de 50 × 30 mm', w: 50, h: 30 },
    single: { name: 'Autre étiqueteuse, taille à régler' },
  };

  function one(item, w, h) {
    const wide = w / h >= 1.4, side = wide ? Math.min(h - 2, w * .5) : Math.min(w - 2, h * .62);
    const font = wide ? Math.min(h / 8.5, (w - side) / 9) : Math.min((h - side) / 5, w / 11);
    return `<div class="label ${wide ? '' : 'tall'}" style="width:${w}mm;height:${h}mm;font-size:${font.toFixed(2)}mm"><div style="width:${side.toFixed(2)}mm">${item.qr}</div>
      <div class="text"><b>${item.title}</b><span>${item.color}</span><span>${item.brand}</span></div></div>`;
  }

  /* Pages prêtes à imprimer, et la règle @page qui va avec. first : première case libre d'une feuille entamée. */
  function pages(items, f, first = 0) {
    if (!f.cols) return { css: `@page{size:${f.w}mm ${f.h}mm;margin:0}`, html: items.map(i => `<div class="page" style="width:${f.w}mm;height:${f.h}mm">${one(i, f.w, f.h)}</div>`).join('') };
    const cells = [...Array(first).fill(null), ...items], per = f.cols * f.rows, out = [];
    for (let p = 0; p < cells.length; p += per) {
      out.push(`<div class="page" style="width:210mm;height:296.5mm">${cells.slice(p, p + per).map((c, i) => c ? `<div class="cell ${f.lines ? 'lines' : ''}" style="left:${(f.left + i % f.cols * (f.w + f.gap)).toFixed(2)}mm;top:${(f.top + Math.floor(i / f.cols) * f.h).toFixed(2)}mm">${one(c, f.w, f.h)}</div>` : '').join('')}</div>`);
    }
    return { css: '@page{size:A4 portrait;margin:0}', html: out.join('') };
  }

  /* Image d'une étiquette à 300 points par pouce, en noir et blanc : pour les étiqueteuses qui passent par leur propre application.
     Chaque carré du QR code couvre un nombre entier de points, sinon ses bords deviennent flous. */
  function image(text, lines, w, h) {
    const dot = 300 / 25.4, W = Math.round(w * dot), H = Math.round(h * dot), pad = Math.round(1.5 * dot);
    const canvas = Object.assign(document.createElement('canvas'), { width: W, height: H }), g = canvas.getContext('2d');
    g.fillStyle = '#fff'; g.fillRect(0, 0, W, H); g.fillStyle = '#000';
    const q = code(text), n = q.getModuleCount(), wide = w / h >= 1.4;
    const size = Math.max(1, Math.floor((wide ? Math.min(H - 2 * pad, W * .5) : Math.min(W - 2 * pad, H * .58)) / (n + 4))), side = size * n;
    const x0 = wide ? pad + 2 * size : Math.round((W - side) / 2), y0 = wide ? Math.round((H - side) / 2) : pad + 2 * size;
    for (let y = 0; y < n; y++) for (let x = 0; x < n; x++) if (q.isDark(y, x)) g.fillRect(x0 + x * size, y0 + y * size, size, size);
    // Texte à droite du QR code, ou dessous, réduit jusqu'à tenir en entier.
    const box = wide ? { x: x0 + side + 4 * size, y: pad, w: W - pad - (x0 + side + 4 * size), h: H - 2 * pad } : { x: pad, y: y0 + side + 4 * size, w: W - 2 * pad, h: H - pad - (y0 + side + 4 * size) };
    const font = (px, bold) => { g.font = `${bold ? 'bold ' : ''}${px}px system-ui, -apple-system, "Segoe UI", Roboto, sans-serif`; };
    const wrap = t => {
      const out = [];
      for (const word of t.split(/\s+/)) {
        const last = out[out.length - 1];
        if (last !== undefined && g.measureText(`${last} ${word}`).width <= box.w) out[out.length - 1] = `${last} ${word}`; else out.push(word);
      }
      return out;
    };
    let rows, px = Math.round(Math.min(box.h / 4, 4.6 * dot));
    for (; ; px--) {
      rows = lines.filter(Boolean).flatMap((t, i) => { font(i ? px * .8 : px, !i); return wrap(t).map(s => ({ s, bold: !i, px: i ? px * .8 : px, w: g.measureText(s).width })); });
      if (px <= 14 || (rows.every(r => r.w <= box.w) && rows.reduce((t, r) => t + r.px * 1.25, 0) <= box.h)) break;
    }
    let y = box.y + Math.max(0, (box.h - rows.reduce((t, r) => t + r.px * 1.25, 0)) / 2);
    g.textBaseline = 'top'; g.textAlign = wide ? 'left' : 'center';
    for (const r of rows) { font(r.px, r.bold); g.fillText(r.s, wide ? box.x : W / 2, y, box.w); y += r.px * 1.25; }
    return new Promise((done, fail) => canvas.toBlob(b => b ? done(b) : fail(new Error('L\'image n\'a pas pu être créée.')), 'image/png'));
  }

  return { load, number, parse, qr, one, pages, image, FORMATS };
})();
