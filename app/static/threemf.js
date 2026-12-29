'use strict';
/* Lecture d'un fichier 3MF et comparaison avec le stock. Tout se passe dans le navigateur :
   le fichier n'est pas envoyé au NAS, ce qui reste rapide même par QuickConnect. */
const ThreeMF = (() => {
  const u16 = (v, o) => v.getUint16(o, true), u32 = (v, o) => v.getUint32(o, true), u64 = (v, o) => Number(v.getBigUint64(o, true));
  const view = async (file, from, to) => new DataView(await file.slice(from, to).arrayBuffer());
  const MAX = 30 * 1024 * 1024;

  /* Sommaire du zip : seules les petites fiches utiles sont ensuite décompressées, pas les modèles. */
  async function zipIndex(file) {
    const start = Math.max(0, file.size - 65557), tail = await view(file, start, file.size);
    let end = tail.byteLength - 22;
    while (end >= 0 && u32(tail, end) !== 0x06054b50) end--;
    if (end < 0) throw new Error('Ce fichier n\'est pas un 3MF lisible.');
    let count = u16(tail, end + 10), size = u32(tail, end + 12), offset = u32(tail, end + 16);
    if ((offset === 0xffffffff || count === 0xffff || size === 0xffffffff) && end >= 20 && u32(tail, end - 20) === 0x07064b50) {
      const at = u64(tail, end - 12), big = await view(file, at, at + 56);
      count = u64(big, 32); size = u64(big, 40); offset = u64(big, 48);
    }
    if (size > MAX) throw new Error('Ce fichier n\'est pas un 3MF lisible.');
    const dir = await view(file, offset, offset + size), entries = new Map(), text = new TextDecoder();
    for (let p = 0, i = 0; i < count && p + 46 <= dir.byteLength && u32(dir, p) === 0x02014b50; i++) {
      const nameLen = u16(dir, p + 28), extraLen = u16(dir, p + 30);
      const name = text.decode(new Uint8Array(dir.buffer, p + 46, nameLen)).replace(/\\/g, '/').replace(/^\//, '');
      const e = { method: u16(dir, p + 10), packed: u32(dir, p + 20), size: u32(dir, p + 24), at: u32(dir, p + 42),
        record: new Uint8Array(dir.buffer, p, 46 + nameLen + extraLen + u16(dir, p + 32)) };
      for (let x = p + 46 + nameLen, stop = x + extraLen; x + 4 <= stop; x += 4 + u16(dir, x + 2)) {
        if (u16(dir, x) !== 1) continue;
        let q = x + 4;
        for (const key of ['size', 'packed', 'at']) if (e[key] === 0xffffffff && q + 8 <= stop) { e[key] = u64(dir, q); q += 8; }
      }
      entries.set(name.toLowerCase(), e);
      p += 46 + nameLen + extraLen + u16(dir, p + 32);
    }
    entries.dirAt = offset;
    return entries;
  }

  async function open(file, entries, name, max = MAX) {
    const e = entries.get(name.toLowerCase());
    if (!e) return null;
    if (e.size > max || (e.method !== 0 && e.method !== 8)) throw new Error('Ce fichier 3MF est dans un format inattendu.');
    const head = await view(file, e.at, e.at + 30), from = e.at + 30 + u16(head, 26) + u16(head, 28);
    const raw = file.slice(from, from + e.packed);
    const stream = e.method === 8 ? raw.stream().pipeThrough(new DecompressionStream('deflate-raw')) : raw.stream();
    return new Response(stream);
  }
  const readText = async (...a) => { const r = await open(...a); return r && r.text(); };

  /* Images rangées dans le fichier : celle du projet (no vide) et une par plateau. [{ no, blob }] */
  async function covers(file, entries) {
    const plates = [...entries.keys()].map(n => /^metadata\/plate_(\d+)\.png$/.exec(n)).filter(Boolean).sort((a, b) => a[1] - b[1]);
    const names = ['auxiliaries/.thumbnails/thumbnail_middle.png', 'auxiliaries/.thumbnails/thumbnail_3mf.png', 'metadata/thumbnail.png'].filter(n => entries.has(n)).slice(0, 1).map(n => ['', n]).concat(plates.map(m => [m[1], m[0]]));
    const found = await Promise.all(names.map(async ([no, name]) => {
      try { return { no, blob: new Blob([await (await open(file, entries, name)).arrayBuffer()], { type: 'image/png' }) }; }
      catch { return null; }          // une image abîmée n'empêche pas la vérification
    }));
    return found.filter(c => c && c.blob.size > 100);
  }

  const hex = v => {
    if (/^#?[0-9a-f]{6}00$/i.test(v || '')) return 'E8E8E8';   // transparent, comme dans le catalogue
    const m = /^#?([0-9a-f]{6})/i.exec(v || ''); return m ? m[1].toUpperCase() : '';
  };
  const list = v => Array.isArray(v) ? v.map(String) : typeof v === 'string' ? v.split(';') : [];
  const xml = text => {
    const doc = new DOMParser().parseFromString(text, 'application/xml');
    if (doc.querySelector('parsererror')) throw new Error('Une partie du fichier 3MF est illisible.');
    return doc;
  };
  const meta = (node, key) => [...node.children].find(c => c.tagName === 'metadata' && c.getAttribute('key') === key)?.getAttribute('value');

  /* Un modèle peint au pinceau utilise des couleurs que les fiches ne citent pas. On cherche la marque sans garder le modèle. */
  async function painted(file, entries) {
    for (const [name] of [...entries].filter(([n]) => /^3d\/.*\.model$/.test(n)).sort((a, b) => a[1].size - b[1].size)) {
      const response = await open(file, entries, name, Infinity), reader = response.body.getReader(), text = new TextDecoder('latin1');
      for (let rest = '', part; !(part = await reader.read()).done;) {
        rest += text.decode(part.value, { stream: true });
        if (/paint_color=|mmu_segmentation=/.test(rest)) { reader.cancel(); return true; }
        rest = rest.slice(-32);
      }
    }
    return false;
  }

  /* Fichier non découpé : filaments demandés par chaque plateau, d'après les réglages de ses objets. */
  const SLOT = /^(extruder|(wall|sparse_infill|solid_infill|support|support_interface)_filament)$/;
  function slots(model, settings, layers) {
    const own = node => [...node.children].filter(c => c.tagName === 'metadata' && SLOT.test(c.getAttribute('key')) && Number(c.getAttribute('value')) > 0)
      .map(c => [c.getAttribute('key'), Number(c.getAttribute('value'))]);
    const objects = new Map();
    for (const o of model.querySelectorAll('config > object')) {
      const mine = own(o), main = (mine.find(([k]) => k === 'extruder') || [0, 1])[1], used = new Set(mine.filter(([k]) => k !== 'extruder').map(([, v]) => v));
      const parts = [...o.children].filter(c => c.tagName === 'part');
      if (!parts.length) used.add(main);
      for (const p of parts) {
        const theirs = own(p);
        if (!theirs.some(([k]) => k === 'extruder')) used.add(main);
        theirs.forEach(([, v]) => used.add(v));
      }
      objects.set(o.getAttribute('id'), used);
    }
    const common = Object.keys(settings).filter(k => SLOT.test(k) && k !== 'extruder' && (!k.startsWith('support') || String(settings.enable_support) === '1'))
      .map(k => Number(settings[k])).filter(v => v > 0);
    const changes = no => layers ? [...layers.querySelectorAll('plate')].filter(p => p.querySelector('plate_info')?.getAttribute('id') === no)
      .flatMap(p => [...p.querySelectorAll('layer[type="2"]')].map(l => Number(l.getAttribute('extruder')))) : [];
    const plates = [...model.querySelectorAll('config > plate')].map(p => {
      const no = meta(p, 'plater_id') || '1', used = [...p.querySelectorAll('model_instance')].flatMap(i => [...objects.get(meta(i, 'object_id')) || []]);
      return { no, name: meta(p, 'plater_name') || '', used: new Set(used.length ? [...used, ...common, ...changes(no)] : []) };
    }).filter(p => p.used.size);
    if (plates.length) return plates;
    const used = new Set([...objects.values()].flatMap(o => [...o]));
    return used.size ? [{ no: '1', name: '', used: new Set([...used, ...common, ...changes('1')]) }] : [];
  }

  /* { sliced, plates: [{ no, name, needs: [{ material, color, label, slot, grams|null, maybe }] }], covers: [{ no, blob }],
     colored : ses couleurs peuvent être changées } */
  async function read(file) {
    const entries = await zipIndex(file);
    const [slice, project, model] = await Promise.all(['slice_info', 'project_settings', 'model_settings']
      .map(n => readText(file, entries, `Metadata/${n}.config`)));
    const pictures = await covers(file, entries);
    // Un fichier envoyé à l'imprimante n'a plus que la fiche du modèle, sans ses formes.
    const editable = [...entries].some(([n, e]) => /^3d\/.*\.model$/.test(n) && e.size > 1000);
    let settings = {};
    try { settings = JSON.parse(project || '{}'); } catch { /* les poids suffisent */ }
    const types = list(settings.filament_type), colors = list(settings.filament_colour), names = list(settings.filament_settings_id);
    const label = i => (names[i] || '').split('@')[0].trim();
    const modelDoc = model ? xml(model) : null;
    const plateNames = {};
    for (const p of modelDoc ? modelDoc.querySelectorAll('plate') : []) plateNames[meta(p, 'plater_id')] = meta(p, 'plater_name') || '';

    const plates = [];
    for (const p of slice ? xml(slice).querySelectorAll('plate') : []) {
      const needs = [...p.children].filter(c => c.tagName === 'filament').map(f => {
        const i = Number(f.getAttribute('id')) - 1;
        return { material: f.getAttribute('type') || types[i] || '', color: hex(f.getAttribute('color')) || hex(colors[i]), label: label(i), slot: i + 1,
          grams: Number(f.getAttribute('used_g')) || 0 };
      }).filter(n => n.grams > 0);
      const no = meta(p, 'index') || String(plates.length + 1);
      if (needs.length) plates.push({ no, name: plateNames[no] || '', needs });
    }
    if (plates.length) return { sliced: true, plates, total: Math.max(plates.length, Object.keys(plateNames).length), covers: pictures, editable, colored: editable && colors.length >= types.length && types.length > 0 };

    if (!types.length) throw new Error('Ce 3MF n\'indique aucun filament. Ouvrez-le dans Bambu Studio, découpez-le, puis exportez le plateau découpé.');
    const layers = await readText(file, entries, 'Metadata/custom_gcode_per_layer.xml');
    let found = modelDoc ? slots(modelDoc, settings, layers ? xml(layers) : null) : [];
    const known = found.length > 0;
    if (!known) found = [{ no: '1', name: '', used: new Set(types.map((t, i) => i + 1)) }];
    // Un modèle illisible ou peint laisse un doute : les autres filaments du projet restent affichés comme possibles.
    const doubt = known && types.length > 1 && await painted(file, entries).catch(() => true);
    const listed = found.map(p => ({ no: p.no, name: p.name, needs: types.map((t, i) => ({ material: t, color: hex(colors[i]), label: label(i), slot: i + 1, grams: null, maybe: !p.used.has(i + 1) }))
      .filter(n => doubt || !n.maybe) })).filter(p => p.needs.length);
    return { sliced: false, plates: listed, total: listed.length, covers: pictures, editable, colored: editable && colors.length >= types.length };
  }

  /* Réunit les plateaux choisis : le même filament sur deux plateaux ne compte qu'une fois, avec son poids total.
     Sans poids, c'est l'emplacement dans le projet qui dit s'il s'agit du même filament. */
  function merge(plates) {
    const all = new Map();
    for (const n of plates.flatMap(p => p.needs)) {
      const key = n.grams === null ? n.slot : [n.material, n.color, n.label].join('|'), old = all.get(key);
      if (!old) all.set(key, { ...n, slots: [n.slot] });
      else {
        if (n.grams === null) old.maybe = old.maybe && n.maybe; else old.grams += n.grams;
        if (!old.slots.includes(n.slot)) old.slots.push(n.slot);
      }
    }
    const merged = [...all.values()];
    return merged.some(n => n.grams === null) ? merged.sort((a, b) => a.slot - b.slot) : merged;
  }

  const family = m => String(m || '').trim().toUpperCase().split(/\s+/)[0];
  function lab(color) {
    const [r, g, b] = [0, 2, 4].map(i => parseInt(color.slice(i, i + 2), 16) / 255).map(c => c <= .04045 ? c / 12.92 : ((c + .055) / 1.055) ** 2.4);
    const f = t => t > .008856 ? Math.cbrt(t) : 7.787 * t + 16 / 116;
    const x = f((.4124 * r + .3576 * g + .1805 * b) / .95047), y = f(.2126 * r + .7152 * g + .0722 * b), z = f((.0193 * r + .1192 * g + .9505 * b) / 1.08883);
    return [116 * y - 16, 500 * (x - y), 200 * (y - z)];
  }
  const distance = (a, b) => { if (!a || !b) return Infinity; const p = lab(a), q = lab(b); return Math.hypot(p[0] - q[0], p[1] - q[1], p[2] - q[2]); };
  const SAME = 8, CLOSE = 25;

  /* Attribue les bobines. Une bobine partagée par deux filaments n'est comptée qu'une fois.
     statut : ok, several (plusieurs bobines), short (pas assez), none ; close = couleur seulement proche.
     loaded : bobines dans l'imprimante, prises d'abord si elles suffisent ; weak : celles qui n'iront pas au bout. */
  function compare(needs, spools, picks = {}, loaded = new Set()) {
    const free = new Map(spools.filter(s => !s.archived).map(s => [s.id, Math.max(0, s.remaining_g - (s.reserved_g || 0))]));
    const byId = new Map(spools.map(s => [s.id, s])), result = [];
    const order = needs.map((n, i) => i).sort((a, b) => !!picks[b] - !!picks[a] || (needs[b].grams || 0) - (needs[a].grams || 0));
    for (const i of order) {
      const n = needs[i], stock = [...free].filter(([, g]) => g > 0).map(([id, g]) => ({ s: byId.get(id), g }));
      const same = stock.filter(x => family(x.s.material) === family(n.material)).map(x => ({ ...x, d: distance(x.s.color_hex, n.color) })).sort((a, b) => a.d - b.d);
      let pool, close = false;
      if (picks[i]) pool = [{ s: byId.get(picks[i]), g: free.get(picks[i]) || 0 }];
      else {
        pool = same.filter(x => x.d <= SAME);
        if (!pool.length && (pool = same.filter(x => x.d <= CLOSE)).length) { close = true; if (!pool.some(x => x.g >= (n.grams || 0))) pool = pool.slice(0, 1); }
      }
      const others = same.filter(x => !pool.some(y => y.s.id === x.s.id)).map(x => x.s);
      if (!pool.length) { result[i] = { status: 'none', use: [], weak: [], have: 0, close, others }; continue; }
      const have = pool.reduce((t, x) => t + x.g, 0);
      if (n.grams === null) { result[i] = { status: 'ok', use: [...pool].sort((a, b) => loaded.has(b.s.id) - loaded.has(a.s.id)).map(x => x.s), weak: [], have, close, others }; continue; }
      // Une bobine déjà chargée, sinon la plus entamée de celles qui suffisent, pour finir les restes d'abord.
      const enough = pool.filter(x => x.g >= n.grams).sort((a, b) => loaded.has(b.s.id) - loaded.has(a.s.id) || a.g - b.g)[0];
      const weak = pool.filter(x => loaded.has(x.s.id) && x.g < n.grams);
      const use = enough ? [enough] : [...pool].sort((a, b) => b.g - a.g);
      let left = n.grams;
      const taken = use.filter(x => { if (left <= 0 && !enough) return false; const g = Math.min(left, x.g); free.set(x.s.id, x.g - g); left -= g; return true; });
      result[i] = { status: enough ? 'ok' : left > .05 ? 'short' : 'several', use: taken.map(x => x.s), weak, left: enough ? enough.g - n.grams : 0, have: taken.reduce((t, x) => t + x.g, 0), missing: Math.max(left, 0), close, others };
    }
    return result;
  }
  /* Couleur Bambu à acheter pour un filament du fichier : dans la gamme écrite dans le fichier si elle existe,
     sinon dans la gamme courante de la même matière. */
  const USUAL = { PLA: 'PLA Basic', PETG: 'PETG Basic', ABS: 'ABS', ASA: 'ASA', TPU: 'TPU 95A HF', PC: 'PC' };
  function product(need, items) {
    const said = String(need.label || '').replace(/^bambu\s+(lab\s+)?/i, '').toLowerCase();
    const range = items.some(i => i.range.toLowerCase() === said) ? said : (USUAL[family(need.material)] || need.material || '').toLowerCase();
    const best = items.filter(i => i.range.toLowerCase() === range).map(i => ({ i, d: distance(i.colors[0], need.color) + (i.colors.length > 1 ? SAME : 0) }))
      .sort((a, b) => a.d - b.d)[0];
    return best && best.d < Infinity ? { item: best.i, exact: best.d <= SAME } : null;
  }

  /* Liste d'achats : ce qui manque, réuni par couleur Bambu, en bobines de 1 kg. */
  function shopping(needs, result, items) {
    const all = new Map(), unknown = [];
    needs.forEach((n, i) => {
      const r = result[i];
      if (n.maybe || (r.status !== 'none' && r.status !== 'short')) return;
      // Une bobine Bambu entamée se rachète à l'identique.
      const same = r.use.map(s => items.find(x => x.code === s.color_code)).find(Boolean);
      const p = same ? { item: same, exact: !r.close } : product(n, items);
      if (!p) return unknown.push(n);
      const old = all.get(p.item.code) || { ...p, grams: 0 };
      old.grams += r.status === 'short' ? r.missing : n.grams || 0;
      old.exact = old.exact && p.exact;
      all.set(p.item.code, old);
    });
    return { list: [...all.values()].map(p => ({ ...p, count: Math.max(1, Math.ceil(p.grams / 1000)) })), unknown };
  }
  return { read, merge, compare, shopping, product, zipIndex, readText, hex, sameColor: (a, b) => distance(a, b) <= SAME };
})();
if (typeof module !== 'undefined') module.exports = ThreeMF;
