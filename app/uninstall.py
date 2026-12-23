"""Désinstallation du paquet NAS, seulement si la personne a choisi « Tout supprimer » dans l'assistant.

Lancé seul par synology/scripts/postuninst, sans le reste de l'application : python desinstaller.py <var> <tmp>.
Dans les dossiers partagés, n'efface que ce que l'application a écrit : ses copies 3MF non modifiées, ses sauvegardes
de la base et les dossiers devenus vides. Tout autre fichier reste. Le dossier partagé lui-même appartient à DSM."""
from __future__ import annotations

import json
import os
import re
import shutil
import sqlite3
import stat
import sys

BACKUP = re.compile(r"filaments-\d{4}-\d{2}-\d{2}\.json(\.tmp)?")
BACKUPS = "Base de données"
PART = re.compile(r"\.[0-9a-f]{16}\.suivi-part")
LEFTOVERS = {"@eadir", ".ds_store", "thumbs.db", "desktop.ini"}


def attempt(work, *args):
    try:
        return work(*args)
    except OSError:
        return None


def entries(folder: str) -> list[str]:
    return attempt(os.listdir, folder) or []


def drop_if_empty(folder: str):
    """Retire un dossier où il ne reste que les traces de DSM ou d'un ordinateur."""
    if os.path.islink(folder) or not os.path.isdir(folder):
        return
    names = entries(folder)
    if all(n.lower() in LEFTOVERS for n in names):
        for name in names:
            path = os.path.join(folder, name)
            shutil.rmtree(path, ignore_errors=True) if os.path.isdir(path) and not os.path.islink(path) else attempt(os.unlink, path)
        attempt(os.rmdir, folder)


def ours(path: str, size: int, mtime: int) -> bool:
    """La copie telle que l'application l'a écrite ; retravaillée depuis, elle est à la personne."""
    info = attempt(os.lstat, path)
    return bool(info and stat.S_ISREG(info.st_mode) and info.st_size == size and abs(info.st_mtime - mtime) <= 3)


def known_files(var: str) -> list[tuple]:
    path = os.path.join(var, "data", "filaments.db")
    if not os.path.isfile(path):
        return []
    try:
        db = sqlite3.connect(path)
        try:
            return db.execute("SELECT folder, name, size, mtime FROM files").fetchall()
        finally:
            db.close()
    except sqlite3.Error:
        return []


def clean(var: str, tmp: str, shares: list[str]):
    shares = [s for s in shares if os.path.isabs(s) and os.path.isdir(s)]
    folders = set()
    for folder, name, size, mtime in known_files(var):
        path = os.path.join(folder, name)
        if ours(path, size, mtime):
            attempt(os.unlink, path)
        folders.add(folder)
    for share in shares:
        backups = os.path.join(share, BACKUPS)
        if not os.path.islink(backups):
            for name in entries(backups):
                if BACKUP.fullmatch(name):
                    attempt(os.unlink, os.path.join(backups, name))
        folders |= {os.path.join(share, n) for n in entries(share) if not n.startswith(("@", "#", "."))}
    for folder in folders:
        for name in entries(folder):
            if PART.fullmatch(name):
                attempt(os.unlink, os.path.join(folder, name))
    # Un dossier choisi à la main dans l'application reste, même vide : elle ne l'a pas créé.
    for folder in folders - set(shares):
        if any(os.path.dirname(folder) == s for s in shares) or os.path.dirname(folder) in folders:
            drop_if_empty(folder)
    for root in (var, tmp):
        for name in entries(root) if root else []:
            path = os.path.join(root, name)
            shutil.rmtree(path, ignore_errors=True) if os.path.isdir(path) and not os.path.islink(path) else attempt(os.unlink, path)


if __name__ == "__main__":
    here, temporary = sys.argv[1], sys.argv[2]
    try:
        with open(os.path.join(here, "partages.json"), encoding="utf-8") as listed:
            found = json.load(listed)
    except (OSError, ValueError):
        found = []
    clean(here, temporary, found)
