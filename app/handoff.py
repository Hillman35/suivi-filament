"""Passage d'un fichier 3MF à Bambu Studio.

Bambu Studio s'ouvre par un lien qui lui donne une adresse où lire le fichier, sans session DSM ni mot de passe.
Le navigateur dépose donc le fichier ici, par morceaux, et le NAS le sert un court moment à une adresse
impossible à deviner. Le fichier est effacé ensuite."""
from __future__ import annotations

import hashlib
import os
import re
import secrets
import shutil
import socket
import threading
import time
import unicodedata

from .system import MACHINE

KEEP = 15 * 60
MAX_SIZE = 500 * 1024 * 1024        # limite de Bambu Studio
PORT = int(os.environ.get("PORT", 8080))


def safe_name(name: str) -> str:
    """Nom sans espace, accent ni signe : il voyage dans deux adresses et sert de nom de fichier à Bambu Studio."""
    base = re.sub(r"\.3mf$", "", str(name), flags=re.I)
    base = "".join(c for c in unicodedata.normalize("NFD", base) if not unicodedata.combining(c))
    short = re.sub(r"[^A-Za-z0-9.-]+", "_", base).strip("._-")[:80]
    # D'un nom écrit en chinois, par exemple, il ne reste rien ou presque : l'empreinte évite de confondre ces projets.
    if not short or any(c.isalnum() and not c.isascii() for c in base):
        short = f"{short or 'projet'}_{hashlib.sha256(str(name).encode()).hexdigest()[:6]}"
    return short + ".3mf"


def lan_address(toward: str = "") -> str:
    """Adresse du NAS sur le réseau local, vue de l'imprimante si elle est connue. Rien n'est envoyé."""
    for host in (toward, "192.0.2.1"):
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
                s.connect((host, 9))
                if not s.getsockname()[0].startswith("127."):
                    return s.getsockname()[0]
        except OSError:
            continue
    return ""


class Handoff:
    def __init__(self, data_dir: str):
        self.root = os.path.join(data_dir, "envois")
        self.lock = threading.Lock()
        self.items: dict[str, dict] = {}
        shutil.rmtree(self.root, ignore_errors=True)      # restes d'avant un arrêt

    def _expire(self):
        with self.lock:
            for token in [t for t, i in self.items.items() if time.time() > i["until"]]:
                try:
                    os.unlink(self.items[token]["file"])
                except FileNotFoundError:
                    pass
                except OSError:         # Windows garde un fichier encore en lecture : effacé la fois suivante
                    continue
                del self.items[token]

    def _later(self):
        timer = threading.Timer(KEEP + 5, self._expire)
        timer.daemon = True
        timer.start()

    def create(self, name: str, size: int) -> str:
        self._expire()
        if not 0 < size <= MAX_SIZE:
            raise ValueError("Bambu Studio n'accepte pas les fichiers de plus de 500 Mo par ce moyen.")
        os.makedirs(self.root, exist_ok=True)
        if shutil.disk_usage(self.root).free < size + 200 * 1024 * 1024:
            raise ValueError(f"Il n'y a pas assez de place sur le {MACHINE} pour préparer ce fichier.")
        token = secrets.token_hex(16)
        with self.lock:
            if len(self.items) >= 40:          # on peut ranger une série de fichiers d'affilée
                raise ValueError("Plusieurs envois sont déjà en cours. Réessayez dans quelques minutes.")
            self.items[token] = {"name": safe_name(name), "size": size, "have": 0, "until": time.time() + KEEP,
                                 "file": os.path.join(self.root, token)}
        self._later()
        return token

    def add(self, token: str, at: int, data: bytes) -> dict:
        with self.lock:
            item = self.items.get(token)
            if not item or at != item["have"] or at + len(data) > item["size"] or (at == 0 and data[:2] != b"PK"):
                raise ValueError("L'envoi du fichier a été interrompu. Recommencez.")
            with open(item["file"], "ab") as out:
                out.write(data)
            item["have"] += len(data)
            item["until"] = time.time() + KEEP
            done = item["have"] == item["size"]
        if done:
            self._later()
        return {"path": f"/envoi/{token}/{item['name']}" if done else ""}

    def offer(self, path: str, name: str) -> str:
        """Même chose pour un fichier déjà sur la machine. Une copie est servie : l'original peut être déplacé entre-temps."""
        token = self.create(name, os.path.getsize(path))
        with self.lock:
            item = self.items[token]
        try:
            shutil.copyfile(path, item["file"])
        except OSError:
            item["until"] = 0
            self._expire()
            raise
        with self.lock:
            item.update(size=os.path.getsize(item["file"]), have=os.path.getsize(item["file"]), until=time.time() + KEEP)
        self._later()
        return f"/envoi/{token}/{item['name']}"

    def source(self, token: str) -> str | None:
        with self.lock:
            item = self.items.get(token)
            return item["file"] if item and item["have"] == item["size"] else None

    def file(self, token: str, name: str) -> str | None:
        self._expire()
        with self.lock:
            item = self.items.get(token)
            return item["file"] if item and item["name"] == name and item["have"] == item["size"] else None
