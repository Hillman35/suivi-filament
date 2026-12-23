"""Filaments demandés par un fichier 3MF rangé sur la machine, pour dire dans l'onglet Fichiers s'ils sont en stock.

Mêmes règles que read() dans static/threemf.js, qui lit les fichiers pas encore importés : une règle changée là-bas
doit l'être ici. La comparaison avec le stock reste dans la page, au même endroit pour tous les fichiers."""
from __future__ import annotations

import json
import os
import re
import threading
import time
import zipfile
import zlib
from xml.etree import ElementTree

RULES = 1                  # à augmenter si la lecture change : les résultats gardés sont alors refaits
MAX = 30 * 1024 * 1024
SECONDS = 8                # par réponse ; la page redemande la suite
SLOT = re.compile(r"extruder|(wall|sparse_infill|solid_infill|support|support_interface)_filament")
MODEL = re.compile(r"3d/.*\.model", re.S)
BROKEN = (ValueError, KeyError, zipfile.BadZipFile, zlib.error, ElementTree.ParseError, EOFError, RuntimeError, NotImplementedError)


def number(value) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return 0


def colour(value) -> str:
    value = value or ""
    if re.fullmatch(r"#?[0-9a-f]{6}00", value, re.I):
        return "E8E8E8"                      # transparent, comme dans le catalogue
    found = re.match(r"#?([0-9a-f]{6})", value, re.I)
    return found[1].upper() if found else ""


def as_list(value) -> list[str]:
    return [str(v) for v in value] if isinstance(value, list) else value.split(";") if isinstance(value, str) else []


def meta(node, key: str) -> str:
    return next((m.get("value") or "" for m in node.findall("metadata") if m.get("key") == key), "")


def painted(archive, entries: dict) -> bool:
    """Un modèle peint au pinceau utilise des couleurs que les fiches ne citent pas."""
    try:
        for info in sorted((i for n, i in entries.items() if MODEL.fullmatch(n)), key=lambda i: i.file_size):
            with archive.open(info) as part:
                rest = b""
                while chunk := part.read(1 << 20):
                    if b"paint_color=" in rest + chunk or b"mmu_segmentation=" in rest + chunk:
                        return True
                    rest = chunk[-32:]
        return False
    except BROKEN:
        return True


def slots(model, settings: dict, layers) -> list[tuple]:
    """Fichier non découpé : [(numéro, nom, emplacements)] par plateau, d'après les réglages de ses objets."""
    def own(node):
        return [(m.get("key"), int(number(m.get("value")))) for m in node.findall("metadata") if SLOT.fullmatch(m.get("key") or "") and number(m.get("value")) > 0]
    objects = {}
    for item in model.findall("object"):
        mine = own(item)
        main, used = next((v for k, v in mine if k == "extruder"), 1), {v for k, v in mine if k != "extruder"}
        parts = item.findall("part")
        if not parts:
            used.add(main)
        for part in parts:
            theirs = own(part)
            if not any(k == "extruder" for k, _ in theirs):
                used.add(main)
            used |= {v for _, v in theirs}
        objects[item.get("id")] = used
    common = {int(number(v)) for k, v in settings.items() if SLOT.fullmatch(k) and k != "extruder" and number(v) > 0
              and (not k.startswith("support") or str(settings.get("enable_support")) == "1")}

    def changes(no):
        return {int(number(layer.get("extruder"))) for p in (layers.iter("plate") if layers is not None else ())
                if (info := p.find(".//plate_info")) is not None and info.get("id") == no for layer in p.iter("layer") if layer.get("type") == "2"}
    plates = []
    for plate in model.findall("plate"):
        no, used = meta(plate, "plater_id") or "1", set()
        for instance in plate.iter("model_instance"):
            used |= objects.get(meta(instance, "object_id"), set())
        if used:
            plates.append((no, meta(plate, "plater_name"), used | common | changes(no)))
    everything = set().union(*objects.values()) if objects else set()
    return plates or ([("1", "", everything | common | changes("1"))] if everything else [])


def read(path: str) -> list[dict]:
    """[{no, name, needs: [{material, color, label, slot, grams ou None, maybe}]}]. ValueError si le fichier n'en dit rien."""
    with zipfile.ZipFile(path) as archive:
        entries = {i.filename.replace("\\", "/").lstrip("/").lower(): i for i in archive.infolist()}

        def text(name):
            info = entries.get(f"metadata/{name}")
            if info and info.file_size > MAX:
                raise ValueError("fiche trop grande")
            return archive.read(info) if info else None

        def tree(name):
            raw = text(name)
            return ElementTree.fromstring(raw) if raw else None
        try:
            settings = json.loads(text("project_settings.config") or b"{}")
        except ValueError:
            settings = {}
        settings = settings if isinstance(settings, dict) else {}
        types, colors, names = (as_list(settings.get(k)) for k in ("filament_type", "filament_colour", "filament_settings_id"))

        def at(values, i):
            return values[i] if 0 <= i < len(values) else ""

        def label(i):
            return at(names, i).split("@")[0].strip()
        model, cut = tree("model_settings.config"), tree("slice_info.config")
        titles = {meta(p, "plater_id"): meta(p, "plater_name") for p in model.iter("plate")} if model is not None else {}
        plates = []
        for plate in cut.iter("plate") if cut is not None else ():
            needs = []
            for f in plate.findall("filament"):
                i, used = int(number(f.get("id"))) - 1, number(f.get("used_g"))
                if used > 0:
                    needs.append({"material": f.get("type") or at(types, i), "color": colour(f.get("color")) or colour(at(colors, i)), "label": label(i), "slot": i + 1, "grams": used})
            no = meta(plate, "index") or str(len(plates) + 1)
            if needs:
                plates.append({"no": no, "name": titles.get(no, ""), "needs": needs})
        if plates:
            return plates
        if not types:
            raise ValueError("aucun filament indiqué")
        found = slots(model, settings, tree("custom_gcode_per_layer.xml")) if model is not None else []
        doubt = bool(found) and len(types) > 1 and painted(archive, entries)
        found = found or [("1", "", set(range(1, len(types) + 1)))]
        listed = [{"no": no, "name": name, "needs": [{"material": t, "color": colour(at(colors, i)), "label": label(i), "slot": i + 1, "grams": None, "maybe": i + 1 not in used}
                                                     for i, t in enumerate(types) if doubt or i + 1 in used]} for no, name, used in found]
        return [p for p in listed if p["needs"]]


class Needs:
    """Garde le résultat de chaque fichier tant qu'il ne change pas."""
    def __init__(self, db):
        self.db, self.lock = db, threading.Lock()

    def one(self, path: str) -> tuple[list | None, bool]:
        """(plateaux, déjà connu) ; None si le fichier ne dit pas quels filaments il demande."""
        info = os.stat(path)
        stamp = f"{RULES}:{info.st_size}:{info.st_mtime_ns}"
        row = self.db.one("SELECT plates FROM file_needs WHERE path = ? AND stamp = ?", (path, stamp))
        if row:
            return json.loads(row["plates"]), True
        try:
            plates = read(path) or None
        except BROKEN:
            plates = None
        self.db.run("INSERT OR REPLACE INTO file_needs VALUES (?, ?, ?)", (path, stamp, json.dumps(plates, ensure_ascii=False)))
        return plates, False

    def many(self, folder: str, names: list[str]) -> dict:
        """{files: {nom: plateaux}, more} : more dit qu'il en reste à lire."""
        end, files = time.monotonic() + SECONDS, {}
        with self.lock:
            for n, name in enumerate(names):
                try:
                    files[name], known = self.one(os.path.join(folder, name))
                except OSError:
                    files[name], known = None, True
                if not known and time.monotonic() > end and n + 1 < len(names):
                    return {"files": files, "more": True}
            for row in self.db.all("SELECT path FROM file_needs"):
                if os.path.dirname(row["path"]) == folder and not os.path.exists(row["path"]):
                    self.db.run("DELETE FROM file_needs WHERE path = ?", (row["path"],))
        return {"files": files, "more": False}
