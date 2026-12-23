"""Dossiers du PC : les parcourir et vérifier que l'application peut y écrire. Même contrat que folders.py."""
from __future__ import annotations

import os
import stat
import string

from .folders import writable  # noqa: F401  (fait partie du contrat)

SKIP = stat.FILE_ATTRIBUTE_HIDDEN | stat.FILE_ATTRIBUTE_SYSTEM


def account() -> str:
    return os.environ.get("USERNAME", "")


def known(name: str) -> str:
    """Dossier personnel de Windows, même déplacé par OneDrive : « Personal » pour Documents, « Desktop » pour le Bureau."""
    fallback = os.path.join(os.path.expanduser("~"), {"Personal": "Documents"}.get(name, name))
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Explorer\User Shell Folders") as key:
            return os.path.expandvars(winreg.QueryValueEx(key, name)[0])
    except (ImportError, OSError):
        return fallback


def _system() -> list[str]:
    names = ("SystemRoot", "ProgramFiles", "ProgramFiles(x86)", "ProgramData")
    return [os.path.normcase(os.path.abspath(os.environ[n])) for n in names if os.environ.get(n)]


def check(path: str) -> str:
    """Chemin complet d'un dossier existant, hors des dossiers de Windows et des programmes."""
    path = str(path)
    # abspath et non realpath : un lecteur réseau doit garder sa lettre.
    full = os.path.abspath(path) if path and "\0" not in path else ""
    if not os.path.isabs(path) or not os.path.isdir(full):
        raise ValueError("Ce dossier n'existe plus ou n'est pas accessible.")
    low = os.path.normcase(full)
    if any(low == s or low.startswith(s + os.sep) for s in _system()):
        raise ValueError("Choisissez un dossier personnel, pas un dossier de Windows.")
    return full


def label(path: str) -> str:
    return path


def _drives() -> list[str]:
    return [f"{c}:\\" for c in string.ascii_uppercase if os.path.isdir(f"{c}:\\")]


def _children(path: str) -> list[str]:
    found = []
    with os.scandir(path) as entries:
        for e in entries:
            try:
                if e.is_dir() and not e.name.startswith((".", "$")) and not getattr(e.stat(follow_symlinks=False), "st_file_attributes", 0) & SKIP:
                    found.append(check(e.path))
            except (OSError, ValueError):
                continue
    return sorted(found, key=str.lower)


def listing(path: str = "") -> dict:
    if not path:
        start = [("Documents", known("Personal")), ("Bureau", known("Desktop"))]
        return {"path": "", "label": "", "parent": None, "denied": False,
                "folders": [{"path": p, "name": n} for n, p in start if os.path.isdir(p)] + [{"path": d, "name": f"Disque {d}"} for d in _drives()]}
    path = check(path)
    parent = os.path.dirname(path)
    try:
        folders, denied = _children(path), False
    except PermissionError:
        folders, denied = [], True
    except OSError:
        raise ValueError("Ce dossier n'existe plus ou n'est pas accessible.") from None
    return {"path": path, "label": path, "parent": "" if parent == path else parent, "denied": denied,
            "folders": [{"path": p, "name": os.path.basename(p)} for p in folders]}
