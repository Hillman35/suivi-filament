"""Sauvegarde automatique : un fichier par jour où la base change. Sous Windows, dans un dossier au choix ; sur le NAS,
dans le dossier partagé du paquet, pour la retrouver dans File Station. La base elle-même reste dans le dossier interne.

C'est le même fichier que le bouton « Sauvegarder » ; il se restaure au même endroit."""
from __future__ import annotations

import datetime
import json
import logging
import os
import re
import threading

from . import backup
from . import folders_pc as folders

log = logging.getLogger("sauvegarde")
KEEP = 30
BIGGEST = 20 * 1024 * 1024
SUBFOLDER = "Base de données"
NAME = re.compile(r"filaments-\d{4}-\d{2}-\d{2}\.json")


class AutoBackup:
    def __init__(self, db, share: str = ""):
        """share : dossier partagé créé par DSM ; vide sous Windows."""
        self.db, self.share, self.error, self.lock = db, share, "", threading.Lock()
        self.written = None                  # (fichier, contenu) : rien n'est réécrit sans changement, le NAS peut mettre ses disques en veille
        self.stop = threading.Event()

    def folder(self) -> str:
        if self.share:
            return os.path.join(os.path.realpath(self.share), SUBFOLDER)
        return self.db.settings()["backup_dir"] or os.path.join(folders.known("Personal"), "Suivi filament", "Sauvegardes")

    def start(self):
        threading.Thread(target=self._loop, daemon=True).start()

    def _loop(self):
        while True:
            self.run()
            if self.stop.wait(3600):
                return

    def run(self) -> bool:
        """Remplace la sauvegarde du jour. Une application encore vide n'écrit rien."""
        with self.lock:
            try:
                data, folder = backup.dump(self.db), self.folder()
                if self.share:                  # visible dans File Station dès l'installation
                    if not os.path.isdir(self.share):
                        raise OSError("dossier partagé absent")
                    os.makedirs(folder, exist_ok=True)
                if not any(data["data"][t] for t in ("spools", "prints", "products")):
                    self.error = ""
                    return False
                os.makedirs(folder, exist_ok=True)
                path = os.path.join(folder, f"filaments-{datetime.date.today().isoformat()}.json")
                last, content = self.written or ("", None)
                if content != data["data"] or os.path.dirname(last) != folder or not os.path.isfile(last):
                    with open(path + ".tmp", "w", encoding="utf-8") as out:
                        json.dump(data, out, ensure_ascii=False)
                    os.replace(path + ".tmp", path)
                    self.written = (path, data["data"])
                for old in sorted(n for n in os.listdir(folder) if NAME.fullmatch(n))[:-KEEP]:
                    os.unlink(os.path.join(folder, old))
                self.error = ""
                return True
            except OSError as error:
                log.warning("Sauvegarde automatique impossible : %s", error)
                self.error = "La dernière sauvegarde automatique a échoué. " + (
                    "Vérifiez dans DSM que le dossier partagé existe et que l'application, nommée SuiviFilament dans DSM, peut y écrire." if self.share else "Vérifiez ce dossier ou choisissez-en un autre.")
                return False

    def set_folder(self, path: str):
        """Vide : le dossier de départ, dans Documents."""
        if path:
            path = folders.check(path)
            if not folders.writable(path):
                raise PermissionError(path)
        self.db.set_settings({"backup_dir": path})
        self.run()

    def view(self) -> dict:
        folder, files = self.folder(), []
        try:
            files = [{"name": e.name, "date": int(e.stat().st_mtime)} for e in os.scandir(folder)
                     if e.name.lower().endswith(".json") and not e.name.startswith(".") and e.is_file(follow_symlinks=False)]
        except OSError:
            pass
        files.sort(key=lambda f: (f["date"], f["name"]), reverse=True)
        return {"folder": "/".join((os.path.basename(os.path.dirname(folder)), SUBFOLDER)) if self.share else folder,
                "last": max((f["name"][10:20] for f in files if NAME.fullmatch(f["name"])), default=""),
                "error": self.error, "keep": KEEP, "files": files[:KEEP], "fixed": bool(self.share)}

    def read(self, name) -> dict:
        """Une copie de ce dossier, écrite par l'application ou déposée par la personne."""
        path = os.path.join(self.folder(), str(name))
        if name not in [f["name"] for f in self.view()["files"]]:
            raise ValueError("Cette sauvegarde n'est plus dans le dossier.")
        try:
            if os.path.getsize(path) > BIGGEST:
                raise ValueError
            with open(path, encoding="utf-8") as file:
                data = json.load(file)
        except OSError:
            raise ValueError("Cette sauvegarde ne peut pas être lue.") from None
        except ValueError:
            data = None
        if not isinstance(data, dict):
            raise ValueError("Ce fichier n'est pas une sauvegarde de MakerDesk.")
        return data
