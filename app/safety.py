"""Sauvegarde faite d'office avant d'effacer ou de remplacer la base, gardée à côté d'elle pour revenir en arrière."""
from __future__ import annotations

import datetime
import json
import os
import re

from . import backup

KEEP = 5
NAME = re.compile(r"avant-(purge|import)-(\d{4}-\d{2}-\d{2})-(\d{2})(\d{2})(\d{2})(-\d+)?\.json")


class Safety:
    def __init__(self, db, data_dir: str):
        self.db, self.folder = db, os.path.join(data_dir, "sauvegardes")

    def write(self, reason: str) -> str:
        """Lève OSError si elle ne peut pas être écrite : rien ne doit alors être effacé. Une base vide n'en a pas besoin."""
        data = backup.dump(self.db)
        if not any(data["data"][t] for t in ("spools", "prints", "barcodes")):
            return ""
        os.makedirs(self.folder, exist_ok=True)
        stem = f"avant-{reason}-{datetime.datetime.now():%Y-%m-%d-%H%M%S}"
        name = next(n for n in (f"{stem}{f'-{i}' if i else ''}.json" for i in range(1000)) if not os.path.exists(os.path.join(self.folder, n)))
        path = os.path.join(self.folder, name)
        with open(path + ".tmp", "w", encoding="utf-8") as out:
            json.dump(data, out, ensure_ascii=False)
            out.flush()
            os.fsync(out.fileno())
        os.replace(path + ".tmp", path)
        for old in self._names()[KEEP:]:
            os.unlink(os.path.join(self.folder, old))
        return name

    def _names(self) -> list[str]:
        try:
            names = [n for n in os.listdir(self.folder) if NAME.fullmatch(n)]
        except OSError:
            return []
        return sorted(names, key=lambda n: (os.stat(os.path.join(self.folder, n)).st_mtime_ns, n), reverse=True)

    def view(self) -> list[dict]:
        return [{"name": n, "reason": m[1], "date": m[2], "time": f"{m[3]}:{m[4]}"} for n in self._names() for m in [NAME.fullmatch(n)]]

    def read(self, name) -> dict:
        if not isinstance(name, str) or not NAME.fullmatch(name):
            raise ValueError("Sauvegarde introuvable.")
        try:
            with open(os.path.join(self.folder, name), encoding="utf-8") as file:
                return json.load(file)
        except FileNotFoundError:
            raise ValueError("Sauvegarde introuvable.") from None
