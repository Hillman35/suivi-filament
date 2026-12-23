"""Dossiers partagés du NAS : les parcourir et vérifier que l'application peut y écrire.

Le paquet a son propre utilisateur, sans droit sur les dossiers partagés tant qu'on ne les lui donne pas dans DSM."""
from __future__ import annotations

import os
import re

try:
    import pwd
except ImportError:       # Windows : voir folders_windows.py
    pwd = None

ROOT = "/"           # les volumes de DSM sont à la racine ; changé par les tests
VOLUME = re.compile(r"volume(USB|SATA)?\d+$")
HIDDEN = ("@", "#", ".")


def account() -> str:
    try:
        return pwd.getpwuid(os.getuid()).pw_name
    except KeyError:
        return "SuiviFilament"


def _hidden(name: str) -> bool:
    return name.startswith(HIDDEN) or name == "lost+found"


def check(path: str) -> str:
    """Chemin réel d'un dossier partagé ou d'un de ses sous-dossiers ; jamais un dossier du système ou d'un paquet."""
    real = os.path.realpath(str(path))
    parts = os.path.relpath(real, os.path.realpath(ROOT)).split(os.sep)
    if len(parts) < 2 or not VOLUME.match(parts[0]) or any(_hidden(p) for p in parts) or "\0" in real:
        raise ValueError("Choisissez un dossier partagé du NAS.")
    return real


def label(path: str) -> str:
    """Nom vu dans File Station : « documents/3MF », avec le volume seulement s'il y en a plusieurs."""
    parts = os.path.relpath(path, os.path.realpath(ROOT)).split(os.sep)
    volumes = [n for n in os.listdir(ROOT) if VOLUME.match(n)]
    return "/".join(parts[1:]) + (f" ({parts[0]})" if len(volumes) > 1 else "")


def _children(path: str) -> list[str]:
    return sorted((e.path for e in os.scandir(path) if not _hidden(e.name) and e.is_dir(follow_symlinks=False)), key=str.lower)


def listing(path: str = "") -> dict:
    """{'path', 'label', 'parent', 'denied', 'folders': [{'path', 'name'}]} ; sans chemin, les dossiers partagés."""
    if not path:
        shares = []
        for volume in sorted(n for n in os.listdir(ROOT) if VOLUME.match(n)):
            try:
                shares += _children(os.path.join(os.path.realpath(ROOT), volume))
            except OSError:
                continue
        return {"path": "", "label": "", "parent": None, "denied": False, "folders": [{"path": p, "name": label(p)} for p in shares]}
    path = check(path)
    parent = os.path.dirname(path)
    try:
        parent = check(parent)
    except ValueError:
        parent = ""
    try:
        folders, denied = _children(path), False
    except PermissionError:
        folders, denied = [], True
    except OSError:
        raise ValueError("Ce dossier n'existe plus ou n'est pas accessible.") from None
    return {"path": path, "label": label(path), "parent": parent, "denied": denied,
            "folders": [{"path": p, "name": os.path.basename(p)} for p in folders]}


def writable(path: str) -> bool:
    """Essai réel : les droits de DSM (ACL) ne se lisent pas de façon fiable autrement."""
    probe = os.path.join(path, f".suivi-filament-{os.getpid()}")
    try:
        os.listdir(path)
        with open(probe, "xb") as file:
            file.write(b"test")
        os.unlink(probe)
        return True
    except OSError:
        return False
