// node tests/recolor.test.js
const assert = require('node:assert');
const { zipIndex, readText } = require('../app/static/threemf.js');
const { apply, purge } = require('../app/static/recolor.js');

/* Petit zip écrit comme le fait Bambu Studio : tailles après les données ; et une fiche zip64 sur la première entrée. */
function zip(files) {
  const parts = [], dir = []; let at = 0;
  Object.entries(files).forEach(([name, text], i) => {
    const n = Buffer.from(name), data = Buffer.from(text), head = Buffer.alloc(30), tail = Buffer.alloc(16), rec = Buffer.alloc(46), extra = Buffer.alloc(i ? 0 : 28);
    head.writeUInt32LE(0x04034b50, 0); head.writeUInt16LE(8, 6); head.writeUInt16LE(n.length, 26);
    tail.writeUInt32LE(0x08074b50, 0); tail.writeUInt32LE(data.length, 8); tail.writeUInt32LE(data.length, 12);
    rec.writeUInt32LE(0x02014b50, 0); rec.writeUInt16LE(8, 8); rec.writeUInt16LE(n.length, 28); rec.writeUInt16LE(extra.length, 30);
    if (i) { rec.writeUInt32LE(data.length, 20); rec.writeUInt32LE(data.length, 24); rec.writeUInt32LE(at, 42); } else {
      [20, 24, 42].forEach(o => rec.writeUInt32LE(0xffffffff, o));
      extra.writeUInt16LE(1, 0); extra.writeUInt16LE(24, 2); [data.length, data.length, at].forEach((v, k) => extra.writeBigUInt64LE(BigInt(v), 4 + 8 * k));
    }
    parts.push(head, n, data, tail); dir.push(rec, n, extra); at += 46 + n.length + data.length;
  });
  const d = Buffer.concat(dir), end = Buffer.alloc(22), count = Object.keys(files).length;
  end.writeUInt32LE(0x06054b50, 0); end.writeUInt16LE(count, 8); end.writeUInt16LE(count, 10); end.writeUInt32LE(d.length, 12); end.writeUInt32LE(at, 16);
  return Buffer.concat([...parts, d, end]);
}
const settings = { filament_type: ['PLA', 'PLA', 'PETG'], filament_colour: ['#FFFFFF', '#0A2989', '#C12E1F'], filament_multi_colour: ['#FFFFFF', '#0A2989 #FFFFFF', '#C12E1F'],
  filament_colour_type: ['1', '0', '1'], nozzle_volume: ['92'], enable_long_retraction_when_cut: '2', filament_long_retractions_when_cut: ['1', '1', '1'],
  filament_retraction_distances_when_cut: ['18', '18', '18'], flush_volumes_matrix: ['0', '206', '650', '607', '0', '378', '650', '196', '0'], layer_height: '0.2' };
const files = {
  '3D/3dmodel.model': '<model><triangle v1="0" paint_color="8"/></model>',
  'Metadata/project_settings.config': JSON.stringify(settings),
  'Metadata/model_settings.config': '<config><plate><metadata key="gcode_file" value="Metadata/plate_1.gcode"/><metadata key="plater_id" value="1"/></plate></config>',
  'Metadata/_rels/model_settings.config.rels': '<Relationships>\n <Relationship Target="/Metadata/plate_1.gcode" Id="rel-1" Type="http://schemas.bambulab.com/package/2021/gcode"/>\n</Relationships>',
  'Metadata/slice_info.config': '<config><plate><filament id="1" type="PLA" color="#FFFFFF" used_g="3"/><filament id="2" type="PLA" color="#0A2989" used_g="4"/></plate></config>',
  'Metadata/custom_gcode_per_layer.xml': '<layer top_z="2" type="2" extruder="2" color="#0A2989"/><layer top_z="3" type="1" extruder="2" color="#0A2989"/>',
  'Metadata/plate_1.gcode': 'G1', 'Metadata/plate_1.gcode.md5': 'x', 'Metadata/plate_1.png': 'image',
};

(async () => {
  const source = new File([zip(files)], 'objet.gcode.3mf'), out = await apply(source, new Map([[2, 'F4EE2A']]));
  const entries = await zipIndex(out), text = name => readText(out, entries, name);
  assert.equal(out.name, 'objet.3mf');
  assert.deepEqual([...entries.keys()], Object.keys(files).map(n => n.toLowerCase()).filter(n => !n.includes('.gcode')));
  assert.equal(await text('3D/3dmodel.model'), files['3D/3dmodel.model']);          // le modèle peint suit : il cite le numéro du filament
  assert.equal(await text('Metadata/plate_1.png'), 'image');
  const now = JSON.parse(await text('Metadata/project_settings.config'));
  assert.deepEqual(now.filament_colour, ['#FFFFFF', '#F4EE2A', '#C12E1F']);
  assert.deepEqual(now.filament_multi_colour, ['#FFFFFF', '#F4EE2A', '#C12E1F']);
  assert.deepEqual(now.filament_colour_type, ['1', '1', '1']);
  assert.equal(now.layer_height, '0.2');
  assert.deepEqual([0, 2, 4, 6, 8].map(i => now.flush_volumes_matrix[i]), ['0', '650', '0', '650', '0']);      // paires sans la couleur changée
  assert.equal(now.flush_volumes_matrix[5], '378');                                                         // vers une autre matière : ne baisse pas
  assert.match(await text('Metadata/slice_info.config'), /id="1" type="PLA" color="#FFFFFF" used_g="3".*id="2" type="PLA" color="#F4EE2A" used_g="4"/);
  assert.match(await text('Metadata/custom_gcode_per_layer.xml'), /type="2" extruder="2" color="#F4EE2A".*type="1" extruder="2" color="#0A2989"/);
  assert.match(await text('Metadata/model_settings.config'), /key="gcode_file" value=""/);
  assert.doesNotMatch(await text('Metadata/_rels/model_settings.config.rels'), /gcode"/);
  assert.deepEqual(JSON.parse(await readText(source, await zipIndex(source), 'Metadata/project_settings.config')), settings);      // original intact

  // Valeurs calculées par Bambu Studio 2.9.2 pour une A1 (48 mm³ restent dans la buse).
  assert.deepEqual([purge('FFFFFF', '0A2989', 48), purge('0A2989', 'FFFFFF', 48), purge('C12E1F', '8E9089', 48)], [206, 607, 337]);
  await assert.rejects(apply(source, new Map([[4, '000000']])), /Bambu Studio/);
  await assert.rejects(apply(new File([zip({ '3D/3dmodel.model': '' })], 'x.3mf'), new Map([[1, '000000']])), /Bambu Studio/);
  console.log('couleurs ok');
})();
