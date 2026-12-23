"""Copies des fichiers 3MF imprimés, gardées sur le NAS pour être enregistrées depuis l'historique.

Un fichier porte l'empreinte de son contenu : une impression relancée ne prend pas de place en plus.
La place est limitée ; au-delà, les copies des impressions les plus anciennes sont effacées d'abord."""
from __future__ import annotations

import hashlib
import logging
import os
import re
import shutil
import threading
import zipfile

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

    def keep(self, print_id: int, source: str):
        """Copie le fichier d'une impression. Un échec ne doit pas empêcher de lire son poids."""
        try:
            size = os.path.getsize(source)
            with self.lock:
                if size > self.limit():
                    return
                digest = hashlib.sha256()
                with open(source, "rb") as file:
                    while chunk := file.read(1 << 20):
                        digest.update(chunk)
                key = digest.hexdigest()
                model = has_model(source)
                if not self.path(key):
                    if shutil.disk_usage(self.root).free < size + SPARE:
                        log.warning("Copie du fichier 3MF impossible : le NAS est presque plein.")
                        return
                    target = os.path.join(self.root, f"{key}.3mf")
                    try:
                        shutil.copyfile(source, target + ".part")
                        os.replace(target + ".part", target)
                    finally:
                        if os.path.exists(target + ".part"):
                            os.unlink(target + ".part")
                self.db.run("UPDATE prints SET file_key = ?, file_size = ?, file_model = ? WHERE id = ?", (key, size, int(model), print_id))
                self.tidy()
        except (OSError, zipfile.BadZipFile) as error:
            log.warning("Copie du fichier 3MF impossible : %s", error)

    def tidy(self):
        """Applique la limite, oublie les copies disparues et efface celles qui ne servent plus."""
        with self.lock:
            limit, total, full, kept = self.limit(), 0, False, set()
            for p in self.db.all("SELECT id, file_key FROM prints WHERE file_key != '' ORDER BY id DESC"):
                path = self.path(p["file_key"])
                if path and p["file_key"] not in kept and not full:
                    size = os.path.getsize(path)
                    full = total + size > limit
                    if not full:
                        total += size
                        kept.add(p["file_key"])
                if p["file_key"] not in kept:
                    self.db.run("UPDATE prints SET file_key = '' WHERE id = ?", (p["id"],))
            for name in os.listdir(self.root):
                if name.rsplit(".3mf", 1)[0] not in kept:
                    os.unlink(os.path.join(self.root, name))

    def usage(self) -> dict:
        with self.lock:
            sizes = [e.stat().st_size for e in os.scandir(self.root) if e.name.endswith(".3mf")]
            return {"count": len(sizes), "size": sum(sizes)}
