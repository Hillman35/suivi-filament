"""Mises à jour de la version Windows, publiées dans les « Releases » du dépôt GitHub (étiquettes windows-1.2.3).

L'installateur est téléchargé ici, comparé à l'empreinte donnée par GitHub, puis lancé sans question. Il ferme
l'application, la remplace et la relance ; les données n'y sont pas touchées."""
from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import shutil
import subprocess
import threading
import time
import urllib.request

from .update import REPO, installed, number

log = logging.getLogger("update")

FEED = f"https://api.github.com/repos/{REPO}/releases?per_page=30"
FRESH = 60
MAX_SIZE = 300 * 1024 * 1024


class WindowsUpdates:
    def __init__(self, data_dir: str, feed: str = ""):
        self.feed_url = feed or os.environ.get("SUIVI_MISES_A_JOUR", FEED)
        self.folder = os.path.join(data_dir, "mise-a-jour")
        self.lock = threading.Lock()
        self.entry: dict | None = None
        self.checked = 0.0
        self.error = ""
        self.installing = False
        shutil.rmtree(self.folder, ignore_errors=True)       # installateur de la fois précédente

    def latest(self, force=False) -> dict | None:
        with self.lock:
            if force or not self.checked or time.monotonic() - self.checked > FRESH:
                self.checked = time.monotonic()
                try:
                    self.entry, self.error = self._fetch(), ""
                except Exception as error:
                    self.error = "Le PC n'a pas pu consulter les mises à jour sur GitHub."
                    log.warning("Mises à jour : %s", error)
            return self.entry

    def _open(self, url: str, timeout: float):
        return urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "suivi-filament"}), timeout=timeout)

    def _fetch(self) -> dict | None:
        with self._open(self.feed_url, 15) as reply:
            releases = json.loads(reply.read(4 << 20))
        found = [e for e in map(self._entry, releases) if e]
        return max(found, key=lambda e: number(e["version"]), default=None)

    @staticmethod
    def _entry(release: dict) -> dict | None:
        tag = re.fullmatch(r"windows-(\d+(?:\.\d+){1,3})", str(release.get("tag_name")))
        if not tag or release.get("draft") or release.get("prerelease"):
            return None
        for asset in release.get("assets") or []:
            digest = re.fullmatch(r"sha256:([0-9a-f]{64})", str(asset.get("digest")))
            if asset.get("name") == f"SuiviFilament-Windows-{tag[1]}.exe" and digest:
                return {"version": tag[1], "link": asset["browser_download_url"], "sha256": digest[1],
                        "size": int(asset["size"]), "changelog": str(release.get("body") or "")[:2000]}
        return None

    def waiting(self) -> str:
        """Version à installer, sans attendre GitHub. Vérifie en arrière-plan toutes les 6 heures."""
        if (not self.checked or time.monotonic() - self.checked > 6 * 3600) and not self.lock.locked():
            threading.Thread(target=self.latest, daemon=True).start()
        e, mine = self.entry, installed()
        return e["version"] if e and mine and number(e["version"]) > number(mine) else ""

    def view(self, force=False) -> dict:
        e, mine = self.latest(force), installed()
        return {"installed": mine, "latest": e["version"] if e else "", "changelog": e["changelog"] if e else "",
                "error": self.error or ("" if e else "Aucune mise à jour publiée pour le moment."),
                "available": bool(e and mine and number(e["version"]) > number(mine))}

    def install(self) -> str:
        """Télécharge, vérifie et lance l'installateur. Lève ValueError, avec un message pour la personne."""
        e = self.latest(True)
        if not e or number(e["version"]) <= number(installed()):
            raise ValueError(self.error or "Vous avez déjà la dernière version.")
        with self.lock:
            if self.installing:
                raise ValueError("L'installation est déjà en cours.")
            self.installing = True
        try:
            path = self._download(e)
            self._launch(path)
        except BaseException as error:
            self.installing = False
            if isinstance(error, OSError):
                log.warning("Installation impossible : %s", error)
                raise ValueError("La mise à jour n'a pas pu être téléchargée ou lancée. Réessayez plus tard.") from None
            raise
        # Si l'installateur échoue sans fermer l'application, le bouton redevient utilisable.
        timer = threading.Timer(180, setattr, (self, "installing", False))
        timer.daemon = True
        timer.start()
        return e["version"]

    def _download(self, e: dict) -> str:
        if e["size"] > MAX_SIZE:
            raise ValueError("Le fichier de mise à jour est anormalement gros. Il n'a pas été installé.")
        os.makedirs(self.folder, exist_ok=True)
        path = os.path.join(self.folder, f"SuiviFilament-Windows-{e['version']}.exe")
        digest, size = hashlib.sha256(), 0
        with self._open(e["link"], 60) as reply, open(path, "wb") as out:
            while size <= e["size"] and (chunk := reply.read(1 << 18)):
                size += len(chunk)
                digest.update(chunk)
                out.write(chunk)
        if size != e["size"] or digest.hexdigest() != e["sha256"]:
            os.unlink(path)
            raise ValueError("Le fichier de mise à jour est arrivé abîmé. Il n'a pas été installé. Réessayez.")
        return path

    def _launch(self, path: str):
        # PyInstaller prépare le chargement de ses propres bibliothèques : l'installateur n'en hérite pas.
        env = {**os.environ, "PYINSTALLER_RESET_ENVIRONMENT": "1"}
        subprocess.Popen([path, "/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART", "/MAJ=1"], env=env, close_fds=True,
                         creationflags=getattr(subprocess, "DETACHED_PROCESS", 0))
