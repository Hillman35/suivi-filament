"""Suit les messages de l'imprimante et tient à jour les impressions et les bobines montées.

L'A1 envoie un état complet à la demande, puis seulement ce qui change : il faut donc
fusionner les messages. La correspondance filament -> emplacement n'arrive qu'au lancement.
"""
from __future__ import annotations

import json
import logging
import os
import re
import threading
import time

from . import models
from .alerts import Alerts
from .archive import Archive
from .catalog import visible_color
from .db import DB, now
from .stages import Stages

log = logging.getLogger("tracker")

ACTIVE = {"PREPARE", "SLICING", "RUNNING", "PAUSE"}
IDLE = {"IDLE", "FINISH", "FAILED"}
EXTERNAL = 254
START_MAX_AGE = 600
NO_TAG = re.compile(r"^0*$")


def to_int(value, default=None):
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


# Numéros d'emplacement, comme dans « ams_mapping » : 0 à 15 pour quatre AMS de quatre bobines, 16 à 23 pour les AMS HT
# (unités 128 à 135, une bobine chacune), 24 à 27 pour l'AMS lite d'une A2L (unité 16), 28 à 36 pour l'AMS 3H intégré
# à la H3C (unité 32), 37 à 43 pour l'AMS 3P intégré à la P3C (unité 33). Ces numéros sont aussi les bits de
# « tray_exist_bits ». Bobines externes : 254, plus 255 avec deux buses, et 247 à 255, une par buse, sur H3C et P3C.
AMS_SLOTS = 44
EXTERNALS = range(247, 256)
SHUTDOWN = 20       # secondes


def unit_slot(unit, tray) -> int | None:
    """Emplacement d'après le numéro d'unité et la position dans l'unité."""
    if unit is None or tray is None or tray < 0:
        return None
    if 0 <= unit < 4 and tray < 4:
        return unit * 4 + tray
    if 128 <= unit < 136 and tray == 0:
        return 16 + unit - 128
    if unit == 16 and tray < 4:
        return 24 + tray
    if unit == 32 and tray < 9:
        return 28 + tray
    if unit == 33 and tray < 7:
        return 37 + tray
    return None


def external(unit, dual=False) -> int:
    """« dual » : plusieurs bobines externes. Une imprimante à une buse n'a qu'une bobine externe, numérotée 254 ou 255 selon les messages."""
    return unit if dual else EXTERNAL


def flat_slot(value, detail=None, dual=False) -> int | None:
    """Emplacement d'après « ams_mapping », complété par « ams_mapping2 » : {'ams_id', 'slot_id'}, seul à dire
    qu'un filament vient de la bobine externe sur les modèles récents."""
    if isinstance(detail, dict):
        unit, tray = to_int(detail.get("ams_id")), to_int(detail.get("slot_id"))
        if unit in EXTERNALS:
            return None if tray == 255 else external(unit, dual)
        slot = unit_slot(unit, tray)
        if slot is not None:
            return slot
    value = to_int(value)
    if value is None or value < 0:
        return None
    if value in EXTERNALS:
        return external(value, dual)
    if value >= 512:                        # AMS HT, impression lancée depuis l'écran : unité x 4
        return unit_slot(value // 4, value % 4)
    if value >= 128:
        return unit_slot(value, 0)
    return value if value < AMS_SLOTS else None


def packed_slot(value, dual=False) -> int | None:
    """Emplacement d'après « mapping », codé unité << 8 | position."""
    value = to_int(value)
    if value is None or value == 0xFFFF or value < 0:
        return None
    unit, tray = value >> 8, value & 0xFF
    return external(unit, dual) if unit in EXTERNALS else unit_slot(unit, tray)


class Tracker:
    def __init__(self, db: DB, data_dir: str, on_need_file=lambda print_id: None):
        self.db = db
        self.covers = os.path.join(data_dir, "covers")
        os.makedirs(self.covers, exist_ok=True)
        self.archive = Archive(db, data_dir)
        self.alerts = Alerts(db)
        self.on_need_file = on_need_file
        self.lock = threading.RLock()
        self.reset()

    def reset(self):
        with self.lock:
            self.state: dict = {}
            self.trays: dict[int, dict] = {}
            self.has_ams = False
            self.dual = False           # deux buses, donc deux bobines externes
            self.outside = False
            self.units: dict[int, dict] = {}         # type d'AMS et buse alimentée, par numéro d'unité
            self.air: dict[int, dict] = {}           # humidité et séchage en cours, par numéro d'unité
            self.loaded: dict[int, int | None] = {}  # emplacement engagé dans chaque buse
            self.emptied: tuple | None = None
            self.start_cmd: dict | None = None
            self.stages = Stages()
            self.need_sync = True

    def replaced(self):
        """Une autre imprimante prend la suite : bobines et historique restent, les emplacements repartent de zéro."""
        with self.lock, self.db:
            cur = self.current()
            if cur:
                self._finish(cur, "unknown", live=False)
            self.db.run("DELETE FROM slots")
            self.alerts.close()
            self.db.run("UPDATE prints SET file_path = ''")
            self.reset()

    def disconnected(self):
        """Une impression a pu finir et une autre commencer pendant la coupure."""
        with self.lock:
            self.need_sync = True
            self.emptied = None

    # ---------------------------------------------------------------- messages

    def current(self) -> dict | None:
        return self.db.one("SELECT * FROM prints WHERE ended_at IS NULL ORDER BY id DESC LIMIT 1")

    def handle(self, msg: dict):
        with self.lock, self.db:
            if msg.get("command") == "project_file":
                self._started_by(msg)
                return
            if msg.get("command", "push_status") != "push_status":
                return
            for key, value in msg.items():
                if key not in ("ams", "vt_tray", "vir_slot"):
                    self.state[key] = value
            self._merge_trays(msg)
            self.stages.update(self.state)
            first = self.need_sync
            if first:
                if "gcode_state" not in msg or "subtask_name" not in msg:
                    return
                self.need_sync = False
                self._sync()
            before = self.current()
            self._lifecycle(msg)
            if first or "hms" in msg or "print_error" in msg:
                s, cur = self.db.settings(), self.current() or before      # l'erreur et la fin peuvent arriver ensemble
                self.alerts.update(self.state, cur and cur["id"], s["model"] or models.PREFIXES.get(s["serial"][:3], ""))

    def _started_by(self, msg):
        if str(msg.get("result", "success")).lower() != "success":
            return
        mapping = None
        flat, detail = msg.get("ams_mapping") or [], msg.get("ams_mapping2") or []
        if msg.get("use_ams") is False and not self.dual:
            mapping = "external"
        elif flat or detail:
            size = max(len(flat), len(detail))
            detail = detail if len(detail) == size else [None] * size      # listes de tailles différentes : on ignore le détail
            mapping = [flat_slot(v, d, self.dual) for v, d in zip([*flat, *[None] * (size - len(flat))], detail)]
        plate = re.search(r"plate_(\d+)\.gcode", str(msg.get("param", "")))
        self.start_cmd = {"at": time.monotonic(), "name": msg.get("subtask_name") or "",
                          "mapping": mapping, "plate": int(plate[1]) if plate else None}
        cur = self.current()
        if cur and not cur["mapping"] and now() - cur["started_at"] < 120:
            self._apply_start_cmd(cur)

    def _apply_start_cmd(self, cur):
        cmd = self.start_cmd
        if not cmd or time.monotonic() - cmd["at"] > START_MAX_AGE:
            return
        # Le nom affiché à la création peut encore être celui de l'impression précédente.
        self.start_cmd = None
        self.db.run("UPDATE prints SET mapping = COALESCE(?, mapping), plate = COALESCE(?, plate) WHERE id = ?",
                    (json.dumps(cmd["mapping"]) if cmd["mapping"] else None, cmd["plate"], cur["id"]))

    # ---------------------------------------------------------------- bobines montées

    def _merge_trays(self, msg):
        touched = set()
        ams = self._really_empty(msg.get("ams"))
        if isinstance(ams, dict):
            for key, value in ams.items():
                if key != "ams":
                    self.state[key] = value
            for unit in ams.get("ams") or []:
                uid = to_int(unit.get("id"))
                self._read_unit(uid, unit.get("info"))
                self._read_air(uid, unit)
                for tray in unit.get("tray") or []:
                    tid = to_int(tray.get("id"))
                    slot = unit_slot(uid, tid)
                    if slot is None:
                        continue
                    self.has_ams = True
                    # Un emplacement vidé n'a plus que son numéro. S'il y a aussi « state », la bobine
                    # peut être en cours de lecture : seul tray_exist_bits dit alors si elle est là.
                    if set(tray) == {"id"}:
                        self.trays[slot] = {"id": tray["id"]}
                    else:
                        self.trays.setdefault(slot, {}).update(tray)
                    touched.add(slot)
            bits = ams.get("tray_exist_bits")
            if bits is not None and self.has_ams:
                try:
                    mask = int(str(bits), 16)
                except ValueError:
                    mask = None
                if mask is not None:
                    for slot in self.trays:
                        if slot < AMS_SLOTS:
                            self.trays[slot]["_exists"] = bool(mask >> slot & 1)
                            touched.add(slot)
        extruders = ((msg.get("device") or {}).get("extruder") or {}).get("info") if isinstance(msg.get("device"), dict) else None
        for e in extruders or []:
            if isinstance(e, dict) and "snow" in e:
                self.loaded[to_int(e.get("id"), 0)] = to_int(e["snow"])
        outside = [v for v in msg.get("vir_slot") or [] if isinstance(v, dict) and to_int(v.get("id")) in EXTERNALS]
        self.dual = self.dual or len(extruders or []) > 1 or len(outside) > 1
        if outside:                 # modèles récents ; ils envoient aussi « vt_tray », moins précis
            self.outside = True
        elif isinstance(msg.get("vt_tray"), dict) and not self.outside:
            outside = [{"id": EXTERNAL, **msg["vt_tray"]}]
        for tray in outside:
            slot = external(to_int(tray.get("id"), EXTERNAL), self.dual)
            self.trays.setdefault(slot, {}).update(tray)
        for slot in touched:
            self._sync_slot(slot)

    def _read_unit(self, uid, info):
        """« info », en hexadécimal : type d'AMS dans les bits 0 à 3, buse alimentée dans les bits 8 à 11."""
        try:
            value = int(str(info), 16)
        except ValueError:
            return
        nozzle = value >> 8 & 0xF
        self.units[uid] = {"type": value & 0xF, "nozzle": nozzle if nozzle in (0, 1) else None}

    def _read_air(self, uid, unit):
        """Humidité et séchage. Un AMS à plusieurs compartiments les donne par compartiment : on garde le plus humide."""
        air = self.air.setdefault(uid, {})
        parts = [unit] + [z for z in unit.get("zone_info") or [] if isinstance(z, dict)]
        for name, key, low, high, worst in (("level", "humidity", 1, 5, min), ("percent", "humidity_raw", 1, 100, max), ("dry_min", "dry_time", 0, 10 ** 5, max)):
            seen = [v for v in (to_int(p.get(key)) for p in parts if key in p) if v is not None and low <= v <= high]
            if seen:
                air[name] = worst(seen)

    def active(self) -> list[int]:
        """Emplacements dont le filament est engagé dans une buse."""
        if self.loaded:             # modèles récents : « tray_now » n'y dit pas de quelle unité il s'agit
            found = [packed_slot(v, self.dual) for v in self.loaded.values()]
        elif self.dual:
            found = []
        else:
            now_slot = to_int(self.state.get("tray_now"))
            found = [None if now_slot == 255 else flat_slot(now_slot)]
        return sorted({s for s in found if s is not None})

    def _view_units(self, slots) -> list[dict]:
        groups: dict[int, list[int]] = {}
        for s in slots:
            unit = s // 4 if s < 16 else 112 + s if s < 24 else 16 if s < 28 else 32 if s < 37 else 33
            groups.setdefault(unit, []).append(s)
        return [{"id": u, "slots": group, "air": self.air.get(u, {}), "type": self.units.get(u, {}).get("type"),
                 "nozzle": self.units.get(u, {}).get("nozzle") if self.dual else None} for u, group in groups.items()]

    def _really_empty(self, ams):
        """En s'éteignant, l'imprimante annonce parfois tous ses emplacements vides. Les bobines y sont encore : on
        n'y croit que si elle continue à envoyer des messages ensuite."""
        if isinstance(ams, dict) and ams.get("tray_exist_bits") is not None:
            if str(ams["tray_exist_bits"]).strip("0") == "" and not ams.get("power_on_flag") and any(
                    s < AMS_SLOTS for s in self.db.slots()):
                self.emptied = self.emptied or (time.monotonic(), ams)
                ams = None
            else:
                self.emptied = None
        if self.emptied and time.monotonic() - self.emptied[0] > SHUTDOWN:
            ams, self.emptied = self.emptied[1], None
        return ams

    def _sync_slot(self, slot):
        assigned = self.db.slots().get(slot)
        if not self.tray_present(slot):
            if assigned:
                self.db.assign_slot(slot, None)
            return
        tag = self.tray_tag(slot)
        if not tag:
            # Une bobine sans puce a remplacé une bobine Bambu : on ne sait plus laquelle c'est.
            if assigned and "tray_uuid" in self.trays[slot]:
                spool = self.db.spool(assigned)
                if spool["tag"]:
                    self.db.assign_slot(slot, None)
            return
        known = self.db.one("SELECT id FROM spools WHERE tag = ?", (tag,))
        if known and known["id"] != assigned:
            self.db.run("UPDATE spools SET archived = 0 WHERE id = ?", (known["id"],))
            self.db.assign_slot(slot, known["id"])
        elif not known and assigned and self.db.spool(assigned)["tag"]:
            self.db.assign_slot(slot, None)

    def tray_present(self, slot) -> bool:
        tray = self.trays.get(slot)
        if tray is None:
            return False
        return tray.get("_exists", bool(tray.get("tray_type") or self.tray_tag(slot)))

    def tray_tag(self, slot) -> str | None:
        tag = str(self.trays.get(slot, {}).get("tray_uuid") or "")
        return None if NO_TAG.match(tag) else tag

    # ---------------------------------------------------------------- impressions

    def _job_id(self) -> str:
        for key in ("subtask_id", "task_id"):
            value = str(self.state.get(key) or "")
            if value not in ("", "0", "-1"):
                return value
        return ""

    def _is_system_job(self) -> bool:
        return (str(self.state.get("gcode_file") or "").startswith("/usr/")
                or self.state.get("print_type") == "system")

    def _same_job(self, cur) -> bool:
        job = self._job_id()
        if job and cur["job_id"]:
            return job == cur["job_id"]
        return (self.state.get("subtask_name") or "") in (cur["name"], "")

    def _sync(self):
        """Premier état complet après une connexion : l'impression ouverte est-elle toujours la même ?"""
        cur = self.current()
        if not cur:
            return
        gs = self.state.get("gcode_state")
        if not self._same_job(cur) or gs == "IDLE":
            self._finish(cur, "unknown", live=False)

    def _lifecycle(self, msg):
        gs = self.state.get("gcode_state")
        cur = self.current()
        if gs in ACTIVE:
            if self._is_system_job():
                return
            if cur is None:
                cur = self._start()
            elif {"subtask_name", "subtask_id", "task_id", "gcode_file"} & msg.keys():
                # Juste après le lancement, le nom et l'identifiant peuvent arriver dans un second message.
                self.db.run("UPDATE prints SET name = ?, job_id = ?, gcode_file = ? WHERE id = ?",
                            (self._name(), self._job_id(), self.state.get("gcode_file") or "", cur["id"]))
            if gs in ("RUNNING", "PAUSE"):
                # Seulement si ce message le contient : sinon c'est la valeur de l'impression d'avant.
                percent = to_int(msg.get("mc_percent"))
                if percent is not None:
                    self.db.run("UPDATE prints SET progress = ? WHERE id = ?", (percent, cur["id"]))
                if msg.get("gcode_state") in ("RUNNING", "PAUSE") and not cur["has_data"]:
                    self.on_need_file(cur["id"])
                self.resolve(cur["id"])
        elif gs in IDLE and cur and "gcode_state" in msg:
            self._finish(cur, {"FINISH": "done", "FAILED": "failed"}.get(gs, "unknown"))

    def _name(self) -> str:
        name = self.state.get("subtask_name") or os.path.basename(self.state.get("gcode_file") or "")
        return name or "Impression sans nom"

    def _start(self) -> dict:
        plate = re.search(r"plate_(\d+)\.gcode", str(self.state.get("gcode_file") or ""))
        cur_id = self.db.run(
            "INSERT INTO prints (job_id, name, gcode_file, plate, started_at, status, slots_snapshot) "
            "VALUES (?, ?, ?, ?, ?, 'printing', ?)",
            (self._job_id(), self._name(), self.state.get("gcode_file") or "",
             int(plate[1]) if plate else to_int(self.state.get("plate_idx")) or None,
             now(), json.dumps(self.db.slots()))).lastrowid
        log.info("Impression démarrée : %s", self._name())
        self._apply_start_cmd({"id": cur_id})
        return self.current()

    def _finish(self, cur, status, live=True):
        self.resolve(cur["id"], live)
        self.db.run("UPDATE prints SET ended_at = ?, status = ?, progress = CASE WHEN ? = 'done' THEN 100 ELSE progress END "
                    "WHERE id = ?", (now(), status, status, cur["id"]))
        self._compute_used(cur["id"])
        log.info("Impression terminée (%s) : %s", status, cur["name"])
        if not cur["has_data"]:
            self.on_need_file(cur["id"])

    def _compute_used(self, print_id):
        self.db.run("""UPDATE usages SET used_g = ROUND(planned_g *
                       (SELECT progress FROM prints WHERE id = usages.print_id) / 100.0, 2)
                       WHERE print_id = ? AND edited = 0 AND planned_g IS NOT NULL""", (print_id,))

    # ---------------------------------------------------------------- poids et emplacements

    def set_file_data(self, print_id, data: dict, path: str = ""):
        """Poids lus dans le fichier découpé ; peut arriver après la fin de l'impression."""
        with self.lock, self.db:
            row = self.db.one("SELECT * FROM prints WHERE id = ?", (print_id,))
            if row is None or row["has_data"]:
                return
            note = "Plusieurs plateaux dans ce fichier : vérifiez le poids." if data["ambiguous"] else ""
            has_cover = 0
            if data["cover"]:
                with open(os.path.join(self.covers, f"{print_id}.png"), "wb") as out:
                    out.write(data["cover"])
                has_cover = 1
            self.db.run("UPDATE prints SET has_data = 1, note = ?, has_cover = ?, plate = COALESCE(plate, ?), file_path = ? WHERE id = ?",
                        (note, has_cover, data["plate"], path, print_id))
            for f in data["filaments"]:
                if f["grams"] > 0:
                    self.db.run("INSERT INTO usages (print_id, filament_no, material, color_hex, planned_g) "
                                "VALUES (?, ?, ?, ?, ?)", (print_id, f["no"], f["material"], f["color"], f["grams"]))
            # Une fois l'impression finie, l'emplacement actif n'est plus celui qui a servi.
            self.resolve(print_id, live=row["ended_at"] is None)
            if row["ended_at"] is not None:
                self._compute_used(print_id)

    def set_file_error(self, print_id, message: str):
        self.db.run("UPDATE prints SET note = ? WHERE id = ? AND has_data = 0", (message, print_id))

    def resolve(self, print_id, live=True):
        """Relie chaque filament de l'impression à un emplacement, puis à la bobine qui s'y trouvait."""
        usages = self.db.all("SELECT * FROM usages WHERE print_id = ? AND slot IS NULL AND planned_g IS NOT NULL",
                             (print_id,))
        if not usages:
            return
        row = self.db.one("SELECT * FROM prints WHERE id = ?", (print_id,))
        total = self.db.one("SELECT COUNT(*) n FROM usages WHERE print_id = ?", (print_id,))["n"]
        mapping = json.loads(row["mapping"]) if row["mapping"] else None
        snapshot = json.loads(row["slots_snapshot"] or "{}")
        for u in usages:
            slot = self._slot_for(u, mapping, total, live)
            if slot is None:
                continue
            spool = snapshot.get(str(slot)) or (self.db.slots().get(slot) if live else None)
            if spool and not self.db.spool(spool):
                spool = None
            self.db.run("UPDATE usages SET slot = ?, spool_id = COALESCE(spool_id, ?) WHERE id = ?",
                        (slot, spool, u["id"]))

    def _slot_for(self, usage, mapping, total, live) -> int | None:
        if mapping == "external":
            return EXTERNAL
        index = usage["filament_no"] - 1
        if mapping and index < len(mapping) and mapping[index] is not None:
            return mapping[index]
        if self.trays and not self.has_ams:
            return None if self.dual else EXTERNAL
        if not live:
            return None
        packed = self.state.get("mapping")
        if isinstance(packed, list) and index < len(packed) and packed_slot(packed[index], self.dual) is not None:
            return packed_slot(packed[index], self.dual)
        # Avec deux buses, « tray_now » ne dit pas de quelle unité il s'agit.
        if total == 1 and not self.dual and self.state.get("gcode_state") == "RUNNING":
            now_slot = to_int(self.state.get("tray_now"))
            now_slot = None if now_slot == 255 else flat_slot(now_slot)
            if now_slot is not None and (now_slot == EXTERNAL or now_slot in self.trays):
                return now_slot
        same = [s for s, t in self.trays.items() if self.tray_present(s) and t.get("tray_type") == usage["material"]
                and str(t.get("tray_color", ""))[:6].upper() == usage["color_hex"]]
        return same[0] if len(same) == 1 else None

    # ---------------------------------------------------------------- vue

    def view(self) -> dict:
        with self.lock:
            slots = sorted(s for s in self.trays if s < AMS_SLOTS)
            assigned = self.db.slots()
            if any(s >= 28 for s in slots):         # une entrée externe par buse : seulement celles qui servent
                slots += [s for s in EXTERNALS if self.tray_present(s)]
            else:
                slots += [254, 255] if self.dual else [EXTERNAL]
            slots += [s for s in assigned if s not in slots]
            return {
                "gcode_state": self.state.get("gcode_state"),
                "remaining_min": to_int(self.state.get("mc_remaining_time")), "stage": self.stages.view(self.state),
                "active": self.active(), "units": self._view_units([s for s in slots if s < AMS_SLOTS]),
                "has_ams": self.has_ams, "dual": self.dual,
                "slots": [{
                    "slot": s, "spool_id": assigned.get(s),
                    "present": self.tray_present(s),
                    "material": self.trays.get(s, {}).get("tray_type") or "",
                    "variant": self.trays.get(s, {}).get("tray_sub_brands") or "",
                    "color": visible_color(self.trays.get(s, {}).get("tray_color")),
                    "weight": to_int(self.trays.get(s, {}).get("tray_weight")) or None,
                    "tag": self.tray_tag(s),
                } for s in slots],
            }
