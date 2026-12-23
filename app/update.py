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
FRESH = 600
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
    def __init__(self, base: str = BASE):
        self.base = base
        self.lock = threading.Lock()
        self.entry: dict | None = None
        self.checked = 0.0
        self.error = ""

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
        name = data["file"]
        if not re.fullmatch(r"SuiviFilament-[0-9.\-]+\.spk", name) or not re.fullmatch(r"[0-9a-f]{32}", data["md5"]):
            raise ValueError("fiche de mise à jour invalide")
        return {"version": data["version"], "link": self.base + name, "md5": data["md5"], "size": int(data["size"]),
                "changelog": str(data.get("changelog", ""))}

    def feed(self) -> dict:
        e = self.latest()
        if not e:
            return {"packages": []}
        return {"packages": [{
            "package": "SuiviFilament", "version": e["version"], "dname": "Suivi filament",
            "desc": "Suit les bobines de filament et la consommation d'une imprimante Bambu Lab A1.",
            "link": e["link"], "md5": e["md5"], "size": e["size"], "changelog": e["changelog"],
            "thumbnail": [self.base + "icone-72.png", self.base + "icone-256.png"],
            "thumbnail_retina": [self.base + "icone-256.png"] * 2, "snapshot": [],
            "maintainer": "Hillman", "maintainer_url": f"https://github.com/{REPO}",
            "price": 0, "download_count": 0, "recent_download_count": 0,
            "qinst": True, "qupgrade": True, "qstart": True, "deppkgs": None, "conflictpkgs": None, "depsers": None,
        }]}

    def view(self, force=False) -> dict:
        e, mine = self.latest(force), installed()
        return {"installed": mine, "latest": e["version"] if e else "", "changelog": e["changelog"] if e else "",
                "error": self.error, "available": bool(e and mine and number(e["version"]) > number(mine))}
