"""Copies des fichiers 3MF gardées sur le NAS pour être enregistrées depuis l'historique : la version découpée,
lue sur l'imprimante, et le projet d'origine, déposé par le navigateur.

Un contenu n'est gardé qu'une fois : une impression relancée ne prend pas de place en plus.
La place est limitée ; au-delà, les copies les plus anciennes sont effacées d'abord.

Le dossier peut être un dossier partagé où la personne range aussi ses fichiers. La table « files » dit lesquels
viennent de l'application ; une copie modifiée depuis appartient à la personne et n'est plus effacée ni déplacée."""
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
from .library import Library, is_3mf
from .system import MACHINE, PERSONAL

if PERSONAL:
    from . import folders_pc as folders
else:
    from . import folders

log = logging.getLogger("archive")

GB = 1024 ** 3
SPARE = GB          # place toujours laissée libre sur le NAS
PART = ".suivi-part"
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


def readable(name: str, model: bool) -> str:
    """Nom de fichier valable partout (DSM, Windows), d'après celui d'un projet ou d'une impression."""
    stem = re.sub(r"(\.gcode)?\.3mf$", "", name, flags=re.I)
    stem = re.sub(r'[\x00-\x1f/\\:*?"<>|]+', " ", stem).strip(" .")
    stem = stem.encode()[:180].decode(errors="ignore").strip() or "impression"
    return stem + (".3mf" if model else ".gcode.3mf")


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


def untouched(info: os.stat_result, row: dict) -> bool:
    return info.st_size == row["size"] and abs(info.st_mtime - row["mtime"]) <= 3      # les clés USB arrondissent l'heure


class Archive:
    def __init__(self, db, data_dir: str):
        self.db, self.root = db, os.path.join(os.path.abspath(data_dir), "3mf")
        self.lock = threading.RLock()
        self.mover: threading.Thread | None = None
        self.move_error = ""
        self.library = Library(self)
        os.makedirs(self.root, exist_ok=True)
        for name in os.listdir(self.root):         # avant la 1.15, les copies portaient leur empreinte
            path = os.path.join(self.root, name)
            if re.fullmatch(r"[0-9a-f]{64}\.3mf", name) and not self._row(name[:64]):
                self._record(name[:64], self.root, name)
            elif name.endswith(PART):
                os.unlink(path)
        self.tidy()
        self.move()

    def limit(self) -> int:
        return int(self.db.settings()["files_gb"]) * GB

    def folder(self) -> str:
        return self.db.settings()["files_dir"] or self.root

    def place(self, category: str) -> str:
        return os.path.join(self.folder(), category) if category else self.folder()

    # ---------------------------------------------------------------- copies sur le disque

    def _row(self, key: str) -> dict | None:
        return self.db.one("SELECT * FROM files WHERE key = ?", (key or "",))

    def _record(self, key: str, folder: str, name: str):
        info = os.stat(os.path.join(folder, name))
        self.db.run("INSERT INTO files (key, folder, name, size, mtime) VALUES (?, ?, ?, ?, ?) ON CONFLICT(key) DO UPDATE SET "
                    "folder = excluded.folder, name = excluded.name, size = excluded.size, mtime = excluded.mtime",
                    (key, folder, name, info.st_size, int(info.st_mtime)))

    def path(self, key: str) -> str | None:
        row = self._row(key)
        path = row and os.path.join(row["folder"], row["name"])
        return path if path and os.path.isfile(path) else None

    def _lost(self, row: dict) -> bool:
        """Vrai si la copie a été enlevée. Un disque débranché ou un dossier verrouillé ne fait rien oublier."""
        try:
            os.stat(os.path.join(row["folder"], row["name"]))
            return False
        except FileNotFoundError:
            return os.path.isdir(os.path.dirname(row["folder"]) if row["category"] else row["folder"])
        except OSError:
            return False

    def _follow(self, row: dict) -> bool:
        """Retrouve une copie que la personne a déplacée ou renommée elle-même dans le dossier, à sa taille et à sa date."""
        for category in ["", *self.library.names()]:
            folder = self.place(category)
            try:
                with os.scandir(folder) as entries:
                    name = next((e.name for e in entries if is_3mf(e) and untouched(e.stat(), row)
                                 and not self.db.one("SELECT 1 FROM files WHERE folder = ? AND name = ?", (folder, e.name))), None)
            except OSError:
                continue
            if name:
                self.db.run("UPDATE files SET folder = ?, name = ?, category = ?, pinned = MAX(pinned, ?) WHERE key = ?",
                            (folder, name, category, int(bool(category)), row["key"]))
                return True
        return False

    def forget_lost(self):
        for row in self.db.all("SELECT * FROM files"):
            if self._lost(row) and not self._follow(row):
                self.db.run("DELETE FROM files WHERE key = ?", (row["key"],))

    def _drop(self, row: dict) -> bool:
        """Efface une copie, sauf si la personne l'a modifiée : dans ce cas on cesse seulement de la suivre."""
        path = os.path.join(row["folder"], row["name"])
        try:
            info = os.stat(path)
            if untouched(info, row):
                os.unlink(path)
        except FileNotFoundError:
            if not self._lost(row):
                return False
        except OSError as error:
            log.warning("Copie impossible à effacer : %s", error)
            return False
        self.db.run("DELETE FROM files WHERE key = ?", (row["key"],))
        return True

    def renamed(self, name: str, title) -> str:
        """Nouveau nom donné par la personne ; l'extension dit si le fichier est découpé, elle ne change pas."""
        if not re.sub(r"(\.gcode)?\.3mf$", "", str(title), flags=re.I).strip(" ."):
            raise ValueError("Donnez un nom au fichier.")
        return readable(str(title), not name.lower().endswith(".gcode.3mf"))

    def free_name(self, folder: str, name: str) -> str:
        stem = name[:-4]
        tries = (f"{stem}.3mf" if n == 1 else f"{re.sub(r'[.]gcode$', '', stem)} ({n}){'.gcode' if stem.endswith('.gcode') else ''}.3mf" for n in range(1, 10000))
        return next(n for n in tries if not os.path.lexists(os.path.join(folder, n)))

    def _write(self, source: str, key: str, folder: str, name: str):
        """Copie source dans folder sous un nom libre, puis l'inscrit."""
        if shutil.disk_usage(folder).free < os.path.getsize(source) + SPARE:
            raise ValueError(f"Le {MACHINE} est presque plein, la copie n'a pas été gardée.")
        part = os.path.join(folder, f".{key[:16]}{PART}")
        try:
            shutil.copyfile(source, part)
            if os.path.getsize(part) != os.path.getsize(source):
                raise OSError("copie incomplète")
            free = self.free_name(folder, name)
            os.rename(part, os.path.join(folder, free))
        finally:
            if os.path.exists(part):
                os.unlink(part)
        self._record(key, folder, free)

    # ---------------------------------------------------------------- changement de dossier

    def set_folder(self, path: str):
        """Vide : le dossier de l'application. Les nouvelles copies y vont aussitôt, les anciennes suivent en arrière-plan."""
        if path:
            path = folders.check(path)
            if not folders.writable(path):
                raise PermissionError(path)
        self.db.set_settings({"files_dir": path})
        self.move()

    def adopt(self, path: str):
        """Le dossier partagé nommé à l'installation devient celui des copies, une seule fois par nom : un dossier choisi
        ensuite dans l'application reste, sauf si la personne donne un autre nom lors d'une mise à jour."""
        settings = self.db.settings()
        if not os.path.isdir(path):
            return
        try:
            share = folders.check(path)
            seen = settings["share_seen"]
            renamed = share != seen if seen.startswith("/") else os.path.basename(share) != "SuiviFilament"
            if renamed or (seen == "0" and not settings["files_dir"]):
                self.set_folder(share)
        except (OSError, ValueError) as error:
            log.warning("Dossier partagé pas encore utilisable, nouvel essai au prochain démarrage : %s", error)
            return
        self.db.set_settings({"share_seen": share})

    def _elsewhere(self) -> list[dict]:
        return [r for r in self.db.all("SELECT * FROM files") if r["folder"] != self.place(r["category"])]

    def move(self):
        with self.lock:
            if self._elsewhere() and not (self.mover and self.mover.is_alive()):
                self.move_error = ""
                self.mover = threading.Thread(target=self._move, daemon=True)
                self.mover.start()

    def _move(self):
        """Un fichier à la fois : l'ancien n'est effacé qu'une fois la copie en place. Reprend au démarrage si interrompu."""
        failed: set[str] = set()
        while True:
            with self.lock:
                row = next((r for r in self._elsewhere() if r["key"] not in failed), None)
                if row is None:
                    self.mover = None
                    return
                old = os.path.join(row["folder"], row["name"])
                try:
                    if not self._lost(row):
                        if row["category"] and os.path.isdir(self.folder()):
                            os.makedirs(self.place(row["category"]), exist_ok=True)
                        self._write(old, row["key"], self.place(row["category"]), self._title(row))
                        info = os.stat(old)
                        if untouched(info, row):
                            os.unlink(old)
                    else:
                        self.db.run("DELETE FROM files WHERE key = ?", (row["key"],))
                except (OSError, ValueError) as error:
                    log.warning("Déplacement impossible de %s : %s", old, error)
                    failed.add(row["key"])
                    self.move_error = ("Des copies n'ont pas pu être déplacées. Elles restent utilisables à leur ancien emplacement. "
                                       "Vérifiez la place libre et les droits, puis choisissez à nouveau le dossier.")

    def _title(self, row: dict) -> str:
        """Nom lisible d'une copie, d'après le projet ou l'impression."""
        if not re.fullmatch(r"[0-9a-f]{64}\.3mf", row["name"]):
            return re.sub(r" \(\d+\)(?=(\.gcode)?\.3mf$)", "", row["name"])
        project = self.db.one("SELECT name FROM projects WHERE file_key = ?", (row["key"],))
        if project:
            return readable(project["name"], True)
        done = self.db.one("SELECT name, file_model FROM prints WHERE file_key = ?", (row["key"],))
        return readable(done["name"], done["file_model"]) if done else row["name"]

    def _store(self, source: str, name: str, need_model=False, category: str | None = None) -> tuple[str, int, bool]:
        """Range une copie. category : dossier choisi par la personne, « "" » pour aucun ; le fichier est alors gardé sans
        limite de place. None : copie faite d'office. Lève ValueError, avec un message pour la personne, si elle ne peut pas être gardée."""
        size = os.path.getsize(source)
        if category and category not in self.library.names():
            raise ValueError("Ce dossier n'existe plus. Choisissez-en un autre.")
        if category is None and not self.limit():
            raise ValueError(f"Les réglages demandent de ne garder aucun fichier 3MF sur le {MACHINE}.")
        if category is None and size > self.limit():
            raise ValueError(f"Ce fichier dépasse la place prévue sur le {MACHINE}. Augmentez-la dans les réglages.")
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
            try:
                self._write(source, key, self.place(category or ""), readable(name, model))
            except OSError as error:
                log.warning("Copie impossible : %s", error)
                raise ValueError("Le dossier des fichiers 3MF n'est pas accessible. Vérifiez-le dans les réglages.") from None
            self.db.run("UPDATE files SET category = ?, pinned = ? WHERE key = ?", (category or "", int(category is not None), key))
        elif category is not None:
            row = self._row(key)
            if row["folder"] == self.place(row["category"]):
                self.library.move(row["category"], row["name"], category, name)
            else:                    # un changement de dossier est en cours : la copie ira directement au bon endroit
                self.db.run("UPDATE files SET category = ?, pinned = 1 WHERE key = ?", (category, key))
                self.move()
        return key, size, model

    def keep(self, print_id: int, source: str):
        """Copie le fichier d'une impression. Un échec ne doit pas empêcher de lire son poids."""
        try:
            with self.lock:
                key, size, model = self._store(source, self.db.one("SELECT name FROM prints WHERE id = ?", (print_id,))["name"])
                self.db.run("UPDATE prints SET file_key = ?, file_size = ?, file_model = ? WHERE id = ?", (key, size, int(model), print_id))
                self.tidy()
        except (OSError, ValueError) as error:
            log.warning("Copie du fichier 3MF impossible : %s", error)

    # ---------------------------------------------------------------- projets d'origine

    def add_import(self, source: str, name: str, category: str | None = None) -> dict:
        """Garde un fichier importé. Un fichier déjà découpé n'est gardé que si la personne le demande,
        et ne sert pas d'original dans l'historique."""
        with self.lock:
            with_model = has_model(source) if category is not None and zipfile.is_zipfile(source) else True
            project = self.add_project(source, name, category) if with_model else None
            if with_model:
                key = self.db.one("SELECT file_key FROM projects WHERE id = ?", (project,))["file_key"]
            else:
                key, *_ = self._store(source, os.path.basename(name.replace("\\", "/")).strip()[:200] or "projet.3mf", category=category)
            row = self._row(key)
            return {"project_id": project, "file": row and {"folder": row["category"], "name": row["name"]}}

    def add_project(self, source: str, name: str, category: str | None = None) -> int:
        """Garde un projet modifiable. L'imprimante ne le reçoit jamais : il vient du navigateur."""
        with self.lock:
            name = os.path.basename(name.replace("\\", "/")).strip()[:200] or "projet.3mf"
            key, size, _ = self._store(source, name, need_model=True, category=category)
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
            self.forget_lost()
            files = {f["key"]: f for f in self.db.all("SELECT * FROM files")}
            limit, total, full, kept = self.limit(), 0, False, {k for k, f in files.items() if f["pinned"]}
            rows = [("prints", p["id"], p["file_key"], p["started_at"]) for p in
                    self.db.all("SELECT id, file_key, started_at FROM prints WHERE file_key != '' ORDER BY id DESC")]
            used = {}
            for p in self.attach(self.db.all("SELECT id, name, status, started_at, project_id, project_set FROM prints")):
                if p["project"]:
                    used[p["project"]["id"]] = max(used.get(p["project"]["id"], 0), p["started_at"])
            rows += [("projects", p["id"], p["file_key"], max(p["used_at"], used.get(p["id"], 0)))
                     for p in self.db.all("SELECT * FROM projects ORDER BY id DESC")]
            for table, row_id, key, _ in sorted(rows, key=lambda r: -r[3]):
                if key in files and key not in kept and not full:
                    full = total + files[key]["size"] > limit
                    if not full:
                        total += files[key]["size"]
                        kept.add(key)
                if key not in kept:
                    self.db.run("UPDATE prints SET file_key = '' WHERE id = ?" if table == "prints" else "DELETE FROM projects WHERE id = ?", (row_id,))
            for key, row in files.items():
                if key not in kept:
                    self._drop(row)

    def usage(self) -> dict:
        total = self.db.one("SELECT COUNT(*) count, COALESCE(SUM(size), 0) size FROM files WHERE pinned = 0")
        chosen = self.db.settings()["files_dir"]
        moving = bool(self.mover)
        return {**total, "folder": chosen and folders.label(chosen), "ready": not chosen or folders.writable(chosen),
                "moving": len(self._elsewhere()) if moving else 0, "error": self.move_error, "account": folders.account()}
