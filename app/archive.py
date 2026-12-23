"""Copies des fichiers 3MF gardées sur le NAS pour être enregistrées depuis l'historique : la version découpée,
lue sur l'imprimante, et le projet d'origine, déposé par le navigateur.

Un fichier porte l'empreinte de son contenu : une impression relancée ne prend pas de place en plus.
La place est limitée ; au-delà, les copies les plus anciennes sont effacées d'abord."""
from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import shutil
import threading
import zipfile
from xml.etree import ElementTree

from .db import now
from .handoff import safe_name

log = logging.getLogger("archive")

GB = 1024 ** 3
SPARE = GB          # place toujours laissée libre sur le NAS
CHOICES = (0, 1, 2, 5, 10, 20, 50)


def has_model(path: str) -> bool:
    """Vrai si le fichier contient encore l'objet modifiable. Bambu Studio ne l'envoie pas à l'imprimante."""
    with zipfile.ZipFile(path) as archive:
        for info in archive.infolist():
            name = info.filename.lower().lstrip("/")
            if name.startswith("3d/") and name.endswith(".model"):
                with archive.open(info) as part:
                    rest = b""
                    while chunk := part.read(1 << 20):
                        if b"<triangle " in rest + chunk:
                            return True
                        rest = chunk[-16:]
    return False


def plain(name: str) -> str:
    """Forme comparable d'un nom de fichier ou d'impression."""
    return re.sub(r"[\W_]+", "", re.sub(r"(\.gcode)?\.3mf$", "", name, flags=re.I)).lower()


def plate_names(path: str) -> list[str]:
    try:
        with zipfile.ZipFile(path) as archive:
            info = archive.getinfo("Metadata/model_settings.config")
            root = ElementTree.fromstring(archive.read(info) if info.file_size < 50 << 20 else b"<config/>")
    except (KeyError, zipfile.BadZipFile, ElementTree.ParseError):
        return []
    nodes = [p.find("metadata[@key='plater_name']") for p in root.findall("plate")]
    return [n.get("value") for n in nodes if n is not None and n.get("value")]


def job_keys(name: str, plates: list[str]) -> set[str]:
    """Noms que Bambu Studio peut donner à l'impression d'un projet : le sien, suivi du plateau s'il y en a plusieurs.
    Le projet a pu être ouvert par notre bouton, donc sous son nom simplifié."""
    keys = set()
    for base in {plain(name), plain(safe_name(name))} - {""}:
        keys |= {base, *(f"{base}plate{i}" for i in range(1, 37)), *(base + plain(p) for p in plates)}
    return keys


class Archive:
    def __init__(self, db, data_dir: str):
        self.db, self.root = db, os.path.join(data_dir, "3mf")
        self.lock = threading.RLock()
        os.makedirs(self.root, exist_ok=True)
        self.tidy()

    def limit(self) -> int:
        return int(self.db.settings()["files_gb"]) * GB

    def path(self, key: str) -> str | None:
        # L'empreinte peut venir d'une sauvegarde restaurée : jamais de chemin arbitraire.
        path = os.path.join(self.root, f"{key}.3mf") if re.fullmatch(r"[0-9a-f]{64}", key or "") else None
        return path if path and os.path.isfile(path) else None

    def _store(self, source: str, need_model=False) -> tuple[str, int, bool]:
        """Range une copie. Lève ValueError, avec un message pour la personne, si elle ne peut pas être gardée."""
        size = os.path.getsize(source)
        if not self.limit():
            raise ValueError("Les réglages demandent de ne garder aucun fichier 3MF sur le NAS.")
        if size > self.limit():
            raise ValueError("Ce fichier dépasse la place prévue sur le NAS. Augmentez-la dans les réglages.")
        try:
            model = has_model(source)
        except zipfile.BadZipFile:
            raise ValueError("Ce fichier n'est pas un 3MF lisible.") from None
        if need_model and not model:
            raise ValueError("Ce fichier est déjà découpé : il ne contient pas le modèle modifiable.")
        digest = hashlib.sha256()
        with open(source, "rb") as file:
            while chunk := file.read(1 << 20):
                digest.update(chunk)
        key = digest.hexdigest()
        if not self.path(key):
            if shutil.disk_usage(self.root).free < size + SPARE:
                raise ValueError("Le NAS est presque plein, la copie n'a pas été gardée.")
            target = os.path.join(self.root, f"{key}.3mf")
            try:
                shutil.copyfile(source, target + ".part")
                os.replace(target + ".part", target)
            finally:
                if os.path.exists(target + ".part"):
                    os.unlink(target + ".part")
        return key, size, model

    def keep(self, print_id: int, source: str):
        """Copie le fichier d'une impression. Un échec ne doit pas empêcher de lire son poids."""
        try:
            with self.lock:
                key, size, model = self._store(source)
                self.db.run("UPDATE prints SET file_key = ?, file_size = ?, file_model = ? WHERE id = ?", (key, size, int(model), print_id))
                self.tidy()
        except (OSError, ValueError) as error:
            log.warning("Copie du fichier 3MF impossible : %s", error)

    # ---------------------------------------------------------------- projets d'origine

    def add_project(self, source: str, name: str) -> int:
        """Garde un projet modifiable. L'imprimante ne le reçoit jamais : il vient du navigateur."""
        with self.lock:
            key, size, _ = self._store(source, need_model=True)
            name = os.path.basename(name.replace("\\", "/")).strip()[:200] or "projet.3mf"
            old = self.db.one("SELECT id FROM projects WHERE file_key = ? AND name = ?", (key, name))
            if old:
                self.db.run("UPDATE projects SET used_at = ? WHERE id = ?", (now(), old["id"]))
                return old["id"]
            new = self.db.run("INSERT INTO projects (name, file_key, file_size, plates, created_at, used_at) VALUES (?, ?, ?, ?, ?, ?)",
                              (name, key, size, json.dumps(plate_names(source)), now(), now())).lastrowid
            self.tidy()
            return new

    def attach(self, prints: list[dict]):
        """Ajoute « project » à chaque impression : le projet choisi par la personne, sinon celui qui porte le même nom."""
        projects = self.db.all("SELECT * FROM projects ORDER BY created_at, id")
        names = [(p, job_keys(p["name"], json.loads(p["plates"]))) for p in projects]
        for row in prints:
            if row["project_set"]:
                found = next((p for p in projects if p["id"] == row["project_id"]), None)
            else:
                key = plain(row["name"])
                same = [p for p, keys in names if key and key in keys] if row["status"] != "manual" else []
                # Le dernier enregistré avant l'impression ; à défaut, le premier enregistré après.
                before = [p for p in same if p["created_at"] <= row["started_at"]]
                found = before[-1] if before else same[0] if same else None
            row["project"] = found and {"id": found["id"], "name": found["name"], "size": found["file_size"], "chosen": bool(row["project_set"])}
        return prints

    def tidy(self):
        """Applique la limite, oublie les copies disparues et efface celles qui ne servent plus."""
        with self.lock:
            limit, total, full, kept = self.limit(), 0, False, set()
            rows = [("prints", p["id"], p["file_key"], p["started_at"]) for p in
                    self.db.all("SELECT id, file_key, started_at FROM prints WHERE file_key != '' ORDER BY id DESC")]
            used = {}
            for p in self.attach(self.db.all("SELECT id, name, status, started_at, project_id, project_set FROM prints")):
                if p["project"]:
                    used[p["project"]["id"]] = max(used.get(p["project"]["id"], 0), p["started_at"])
            rows += [("projects", p["id"], p["file_key"], max(p["used_at"], used.get(p["id"], 0)))
                     for p in self.db.all("SELECT * FROM projects ORDER BY id DESC")]
            for table, row_id, key, _ in sorted(rows, key=lambda r: -r[3]):
                path = self.path(key)
                if path and key not in kept and not full:
                    size = os.path.getsize(path)
                    full = total + size > limit
                    if not full:
                        total += size
                        kept.add(key)
                if key not in kept:
                    self.db.run("UPDATE prints SET file_key = '' WHERE id = ?" if table == "prints" else "DELETE FROM projects WHERE id = ?", (row_id,))
            for name in os.listdir(self.root):
                if name.rsplit(".3mf", 1)[0] not in kept:
                    os.unlink(os.path.join(self.root, name))

    def usage(self) -> dict:
        with self.lock:
            sizes = [e.stat().st_size for e in os.scandir(self.root) if e.name.endswith(".3mf")]
            return {"count": len(sizes), "size": sum(sizes)}
