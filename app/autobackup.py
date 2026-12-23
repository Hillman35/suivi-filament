"""Sauvegarde automatique de la version Windows : un fichier par jour d'utilisation, dans un dossier au choix.

C'est le même fichier que le bouton « Sauvegarder » ; il se restaure au même endroit."""
from __future__ import annotations

import datetime
import json
import logging
import os
import re
import threading

from . import backup
from . import folders_windows as folders

log = logging.getLogger("sauvegarde")
KEEP = 30
NAME = re.compile(r"filaments-\d{4}-\d{2}-\d{2}\.json")


class AutoBackup:
    def __init__(self, db):
        self.db, self.error, self.lock = db, "", threading.Lock()
        self.stop = threading.Event()

    def folder(self) -> str:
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
                data = backup.dump(self.db)
                if not (data["data"]["spools"] or data["data"]["prints"]):
                    return False
                folder = self.folder()
                os.makedirs(folder, exist_ok=True)
                path = os.path.join(folder, f"filaments-{datetime.date.today().isoformat()}.json")
                with open(path + ".tmp", "w", encoding="utf-8") as out:
                    json.dump(data, out, ensure_ascii=False)
                os.replace(path + ".tmp", path)
                for old in sorted(n for n in os.listdir(folder) if NAME.fullmatch(n))[:-KEEP]:
                    os.unlink(os.path.join(folder, old))
                self.error = ""
                return True
            except OSError as error:
                log.warning("Sauvegarde automatique impossible : %s", error)
                self.error = "La dernière sauvegarde automatique a échoué. Vérifiez ce dossier ou choisissez-en un autre."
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
        folder, last = self.folder(), ""
        try:
            last = max((n[10:20] for n in os.listdir(folder) if NAME.fullmatch(n)), default="")
        except OSError:
            pass
        return {"folder": folder, "last": last, "error": self.error, "keep": KEEP}
