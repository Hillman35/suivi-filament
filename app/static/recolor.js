'use strict';
/* Met d'autres couleurs de filament dans un projet 3MF, sans toucher aux modèles : seules les fiches de réglages sont
   réécrites, le reste du zip est recopié tel quel. Tout se passe dans le navigateur, sur une copie du fichier. */
const Recolor = (() => {
  const Zip = typeof ThreeMF === 'undefined' ? require('./threemf.js') : ThreeMF;
  const ERROR = 'Les couleurs de ce fichier ne peuvent pas être changées ici. Changez-les dans Bambu Studio.';

  const table = Uint32Array.from({ length: 256 }, (_, n) => { for (let i = 0; i < 8; i++) n = n & 1 ? 0xedb88320 ^ (n >>> 1) : n >>> 1; return n >>> 0; });
  const crc = bytes => { let c = 0xffffffff; for (const b of bytes) c = table[(c ^ b) & 255] ^ (c >>> 8); return (c ^ 0xffffffff) >>> 0; };

  /* Même zip, avec les entrées de texts (nom en minuscules -> texte) remplacées et celles de dropped retirées. */
  function rebuild(file, entries, texts, dropped) {
    const all = [...entries].sort((a, b) => a[1].at - b[1].at), parts = [], directory = [];
    if (all.length > 65000 || file.size > 0xf0000000) throw new Error(ERROR);
    let at = 0;
    all.forEach(([name, e], i) => {
      if (dropped.has(name)) return;
      const old = new DataView(e.record.buffer, e.record.byteOffset), nameLen = old.getUint16(28, true), extraLen = old.getUint16(30, true);
      // Les tailles et la position tiennent toujours sur 32 bits ici : la fiche zip64 n'a plus lieu d'être.
      const extra = [];
      for (let x = 46 + nameLen, stop = x + extraLen; x + 4 <= stop;) {
        const next = x + 4 + old.getUint16(x + 2, true);
        if (old.getUint16(x, true) !== 1) extra.push(...e.record.subarray(x, next));
        x = next;
      }
      const record = new Uint8Array([...e.record.subarray(0, 46 + nameLen), ...extra, ...e.record.subarray(46 + nameLen + extraLen)]), v = new DataView(record.buffer);
      v.setUint16(30, extra.length, true);
      let size, packed = e.packed, length;
      if (texts.has(name)) {
        const data = new TextEncoder().encode(texts.get(name)), head = new Uint8Array(30 + nameLen), h = new DataView(head.buffer);
        v.setUint16(8, old.getUint16(8, true) & ~8, true);      // plus de tailles écrites après les données
        v.setUint16(10, 0, true); v.setUint32(16, crc(data), true);
        size = packed = data.length;
        h.setUint32(0, 0x04034b50, true);
        head.set(record.subarray(6, 16), 4);                      // version, options, méthode, heure et date
        h.setUint32(14, crc(data), true); h.setUint32(18, size, true); h.setUint32(22, size, true); h.setUint16(26, nameLen, true);
        head.set(record.subarray(46, 46 + nameLen), 30);
        parts.push(head, data); length = head.length + size;
      } else {
        const end = i + 1 < all.length ? all[i + 1][1].at : entries.dirAt;
        size = e.size; length = end - e.at;
        parts.push(file.slice(e.at, end));
      }
      v.setUint32(20, packed, true); v.setUint32(24, size, true); v.setUint16(34, 0, true); v.setUint32(42, at, true);
      directory.push(record);
      at += length;
    });
    const size = directory.reduce((t, r) => t + r.length, 0), end = new DataView(new ArrayBuffer(22));
    end.setUint32(0, 0x06054b50, true); end.setUint16(8, directory.length, true); end.setUint16(10, directory.length, true);
    end.setUint32(12, size, true); end.setUint32(16, at, true);
    return [...parts, ...directory, end.buffer];
  }

  /* Volume de purge pour passer d'une couleur à l'autre, en mm³. Sans ce calcul, un fichier prévu pour deux gris
     garderait une purge trop faible pour du noir puis du blanc. C'est l'estimation générale de Bambu Studio
     (FlushVolCalc.cpp), sans ses mesures par couleur : le résultat peut être plus élevé que le sien. */
  function purge(from, to, least) {
    const rgb = c => [0, 2, 4].map(i => parseInt(c.slice(i, i + 2), 16) / 255);
    const a = rgb(from), b = rgb(to), light = c => c[0] * .3 + c[1] * .59 + c[2] * .11;
    const tint = c => {
      const top = Math.max(...c), gap = top - Math.min(...c), [r, g, l] = c;
      const angle = (gap < .001 ? 0 : top === r ? (g - l) / gap : top === g ? (l - r) / gap + 2 : (r - g) / gap + 4) * Math.PI / 3;
      return [Math.cos(angle) * gap, Math.sin(angle) * gap, top];
    };
    const p = tint(a), q = tint(b), before = light(a), after = light(b);
    let hue = Math.min(1.2, Math.hypot(p[0] - q[0], p[1] - q[1])), shade;
    if (after >= before) shade = (after - before) ** .7 * 560;
    else { shade = (before - after) * 80; hue = Math.min(.67 * q[2] + .33 * p[2], hue); }
    hue *= 230;
    return Math.min(900, Math.floor(Math.max(60, Math.sqrt(hue * hue + shade * shade + hue * shade)) + least));
  }

  function purges(settings, colors, changed) {
    const n = colors.length, old = settings.flush_volumes_matrix, heads = Array.isArray(old) ? old.length / (n * n) : 0;
    if (n < 2 || !Number.isInteger(heads) || heads < 1) return;
    const values = key => [].concat(settings[key] ?? []), types = values('filament_type'), support = values('filament_is_support'), room = values('nozzle_volume');
    // Filament resté dans la buse, moins la longueur que l'imprimante retire avant de couper.
    const cut = values('filament_long_retractions_when_cut'), pull = values('filament_retraction_distances_when_cut'), wide = values('filament_diameter');
    const least = (head, from) => {
      const back = String(settings.enable_long_retraction_when_cut) === '2' && cut.length === n && cut[from] === '1' ? Number(pull[from]) || 0 : 0;
      return Math.max(0, Math.trunc((Math.trunc(Number(room[head] ?? room[0])) || 0) - Math.PI * (Number(wide[from]) || 1.75) ** 2 / 4 * Math.trunc(back)));
    };
    settings.flush_volumes_matrix = old.map((v, k) => {
      const head = Math.floor(k / (n * n)), from = Math.floor(k / n) % n, to = k % n;
      if (from === to || !(changed.has(from) || changed.has(to)) || support[to] === '1' || !colors[from] || !colors[to]) return v;
      const now = purge(colors[from], colors[to], least(head, from));
      // Entre deux matières, ou après un support, la purge dépend surtout de la matière : elle ne baisse jamais.
      return String(types[from] !== types[to] || support[from] === '1' ? Math.max(now, Number(v) || 0) : now);
    });
  }

  const attribute = (tag, name) => (new RegExp(`\\s${name}\\s*=\\s*"([^"]*)"`).exec(tag) || [])[1];
  const paint = (tag, hex) => tag.replace(/(\scolor\s*=\s*")[^"]*"/, `$1#${hex}"`);

  /* changes : Map du numéro de filament dans le projet (à partir de 1) vers sa couleur, « 0A2989 ». Renvoie un nouveau fichier.
     Une découpe déjà faite est retirée, car sa purge est prévue pour les anciennes couleurs ; ses poids restent comme indication. */
  async function apply(file, changes) {
    const entries = await Zip.zipIndex(file), texts = new Map(), dropped = new Set();
    const edit = async (name, change) => { const old = await Zip.readText(file, entries, name); if (old !== null) texts.set(name, change(old)); };
    let done = false;
    await edit('metadata/project_settings.config', old => {
      let settings;
      try { settings = JSON.parse(old); } catch { throw new Error(ERROR); }
      const colors = settings.filament_colour;
      if (!Array.isArray(colors) || [...changes.keys()].some(slot => !(slot >= 1 && slot <= colors.length))) throw new Error(ERROR);
      for (const [slot, hex] of changes) {
        colors[slot - 1] = `#${hex}`;
        if (Array.isArray(settings.filament_multi_colour) && slot <= settings.filament_multi_colour.length) settings.filament_multi_colour[slot - 1] = `#${hex}`;
        if (Array.isArray(settings.filament_colour_type) && slot <= settings.filament_colour_type.length) settings.filament_colour_type[slot - 1] = '1';
      }
      purges(settings, colors.map(Zip.hex), new Set([...changes.keys()].map(slot => slot - 1)));
      done = true;
      return JSON.stringify(settings, null, 4);
    });
    if (!done) throw new Error(ERROR);
    await edit('metadata/slice_info.config', old => old.replace(/<filament\s[^>]*>/g, tag => { const hex = changes.get(Number(attribute(tag, 'id'))); return hex ? paint(tag, hex) : tag; }));
    await edit('metadata/custom_gcode_per_layer.xml', old => old.replace(/<layer\s[^>]*>/g, tag => {      // changements de filament à une hauteur
      const hex = attribute(tag, 'type') === '2' && changes.get(Number(attribute(tag, 'extruder')));
      return hex ? paint(tag, hex) : tag;
    }));
    for (const name of entries.keys()) if (/^metadata\/plate_\d+\.gcode(\.md5)?$/.test(name)) dropped.add(name);
    if (dropped.size) {
      await edit('metadata/model_settings.config', old => old.replace(/<metadata\s[^>]*>/g, tag => attribute(tag, 'key') === 'gcode_file' ? tag.replace(/(\svalue\s*=\s*")[^"]*"/, '$1"') : tag));
      await edit('metadata/_rels/model_settings.config.rels', old => old.replace(/<Relationship\s[^>]*\.gcode"[^>]*\/>\s*/g, ''));
    }
    return new File(rebuild(file, entries, texts, dropped), file.name.replace(/\.gcode\.3mf$/i, '.3mf'), { type: file.type });
  }
  return { apply, purge };
})();
if (typeof module !== 'undefined') module.exports = Recolor;
