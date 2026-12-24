"""Source de paquets pour le Centre de paquets de DSM.

Le NAS interroge http://127.0.0.1:8484/paquets ; l'application lui transmet la dernière version publiée
sur GitHub. GitHub seul ne suffit pas : selon sa version, DSM envoie une requête GET ou POST, et un
hébergement de fichiers refuse les POST. DSM télécharge ensuite le paquet directement sur GitHub."""
from __future__ import annotations

import json
import logging
import os
import re
import threading
import time
import urllib.request

log = logging.getLogger("update")

REPO = "Hillman35/suivi-filament"
BASE = f"https://raw.githubusercontent.com/{REPO}/main/paquets/"
FRESH = 60
PATIENCE = 2          # secondes : DSM refuse une source qui tarde à répondre
VERSION_FILE = os.path.join(os.path.dirname(__file__), "version.txt")


def installed() -> str:
    try:
        with open(VERSION_FILE, encoding="ascii") as src:
            return src.read().strip()
    except OSError:
        return ""


def number(version: str) -> tuple:
    return tuple(int(n) for n in re.findall(r"\d+", version))


class Updates:
    def __init__(self, data_dir: str, base: str = BASE):
        self.base = base
        self.path = os.path.join(data_dir, "mise-a-jour.json")
        self.lock = threading.Lock()
        self.entry: dict | None = None
        self.checked = 0.0
        self.error = ""
        self.asked: dict | None = None          # dernière demande du Centre de paquets
        try:
            with open(self.path, encoding="utf-8") as src:
                self.entry = self._entry(json.load(src))
        except (OSError, ValueError, KeyError, TypeError):
            pass

    def latest(self, force=False) -> dict | None:
        """Dernière version publiée. En cas de panne, garde la réponse précédente."""
        with self.lock:
            if force or time.monotonic() - self.checked > FRESH or not self.checked:
                self.checked = time.monotonic()
                try:
                    self.entry, self.error = self._fetch(), ""
                except Exception as error:
                    self.error = "Le NAS n'a pas pu consulter les mises à jour sur GitHub."
                    log.warning("Mises à jour : %s", error)
            return self.entry

    def _fetch(self) -> dict:
        request = urllib.request.Request(self.base + "index.json", headers={"User-Agent": "suivi-filament"})
        with urllib.request.urlopen(request, timeout=15) as reply:
            data = json.loads(reply.read(65536))
        entry = self._entry(data)
        try:
            with open(self.path, "w", encoding="utf-8") as out:
                json.dump(data, out)
        except OSError as error:
            log.warning("Fiche de mise à jour non enregistrée : %s", error)
        return entry

    def _entry(self, data: dict) -> dict:
        name = data["file"]
        if not re.fullmatch(r"SuiviFilament-[0-9.\-]+\.spk", name) or not re.fullmatch(r"[0-9a-f]{32}", data["md5"]):
            raise ValueError("fiche de mise à jour invalide")
        return {"version": data["version"], "link": self.base + name, "md5": data["md5"], "size": int(data["size"]),
                "changelog": str(data.get("changelog", ""))}

    def waiting(self) -> str:
        """Version à installer, sans attendre GitHub. Vérifie en arrière-plan toutes les 6 heures."""
        if not self.checked or time.monotonic() - self.checked > 6 * 3600:
            if not self.lock.locked():
                threading.Thread(target=self.latest, daemon=True).start()
        e, mine = self.entry, installed()
        return e["version"] if e and mine and number(e["version"]) > number(mine) else ""

    def feed(self) -> dict:
        """Réponse au Centre de paquets, sans l'attente de GitHub : au besoin, la dernière fiche connue."""
        start = time.monotonic()
        worker = threading.Thread(target=self.latest, daemon=True)
        worker.start()
        worker.join(PATIENCE)
        e = self.entry
        self.asked = {"at": int(time.time()), "seconds": round(time.monotonic() - start, 1), "version": e["version"] if e else ""}
        log.info("Centre de paquets : version %s proposée en %s s", self.asked["version"] or "aucune", self.asked["seconds"])
        if not e:
            return {"packages": []}
        return {"packages": [{
            "package": "SuiviFilament", "version": e["version"], "dname": "MakerDesk",
            "desc": "Gère les bobines de filament, les fichiers 3D et l'entretien d'une imprimante Bambu Lab.",
            "link": e["link"], "md5": e["md5"], "size": e["size"], "changelog": e["changelog"],
            "thumbnail": [self.base + "makerdesk-72.png", self.base + "makerdesk-256.png"],
            "thumbnail_retina": [self.base + "makerdesk-256.png"] * 2, "snapshot": [],
            "maintainer": "Hillman", "maintainer_url": f"https://github.com/{REPO}",
            "price": 0, "download_count": 0, "recent_download_count": 0,
            "qinst": True, "qupgrade": True, "qstart": True, "deppkgs": None, "conflictpkgs": None, "depsers": None,
        }]}

    def view(self, force=False) -> dict:
        e, mine = self.latest(force), installed()
        return {"installed": mine, "latest": e["version"] if e else "", "changelog": e["changelog"] if e else "",
                "link": e["link"] if e else "", "asked": self.asked,
                "error": self.error, "available": bool(e and mine and number(e["version"]) > number(mine))}
