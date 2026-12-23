"""Rangement des fichiers 3MF par dossier (Figurines, Bureau, Garage...), dans le dossier des copies.

Les dossiers réels font foi : ceux créés dans File Station ou l'Explorateur apparaissent aussi, avec leurs fichiers.
Un fichier rangé par la personne n'est plus jamais effacé par la limite de place ni par une purge."""
from __future__ import annotations

import os
import re
import stat
import unicodedata

HIDDEN = ("@", "#", "$", ".")
RESERVED = {"base de données", "sauvegardes"}       # dossiers des sauvegardes de l'application
LEFTOVERS = {"@eadir", ".ds_store", "thumbs.db", "desktop.ini"}      # écrits par DSM, macOS et Windows
WINDOWS_NAMES = re.compile(r"(con|prn|aux|nul|com\d|lpt\d)(\..*)?", re.I)
MOST = 3000


def valid(name) -> str:
    name = unicodedata.normalize("NFC", str(name or "")).strip()
    if not name:
        raise ValueError("Donnez un nom au dossier.")
    if len(name) > 50 or re.search(r'[\x00-\x1f\x7f/\\:*?"<>|]', name) or name.startswith(HIDDEN) or name.endswith(".") or WINDOWS_NAMES.fullmatch(name):
        raise ValueError("Ce nom ne convient pas pour un dossier. Utilisez 50 lettres, chiffres ou espaces au maximum, sans / \\ : * ? \" < > |.")
    if name.lower() in RESERVED:
        raise ValueError("Ce nom est réservé aux sauvegardes de l'application.")
    return name


def is_3mf(entry) -> bool:
    return entry.name.lower().endswith(".3mf") and not entry.name.startswith(".") and entry.is_file(follow_symlinks=False)


class Library:
    def __init__(self, archive):
        self.archive, self.db, self.lock = archive, archive.db, archive.lock

    def names(self) -> list[str]:
        try:
            with os.scandir(self.archive.folder()) as entries:
                return sorted((e.name for e in entries if e.is_dir(follow_symlinks=False) and not e.name.startswith(HIDDEN)
                               and unicodedata.normalize("NFC", e.name).lower() not in RESERVED), key=str.lower)
        except OSError:
            return []

    def _known(self, name) -> str:
        if name not in self.names():
            raise ValueError("Ce dossier n'existe plus. Actualisez la page.")
        return name

    def _free(self, name: str, but: str = ""):
        if any(n.lower() == name.lower() and n != but for n in self.names()) or (
                name.lower() != but.lower() and os.path.lexists(self.archive.place(name))):
            raise ValueError("Un dossier porte déjà ce nom.")

    def view(self) -> dict:
        with self.lock:
            self.archive.forget_lost()
            ready = os.path.isdir(self.archive.folder())
            names, files = self.names(), []
            for name in ["", *names]:
                try:
                    with os.scandir(self.archive.place(name)) as entries:
                        files += [{"folder": name, "name": e.name, "size": e.stat().st_size, "date": int(e.stat().st_mtime)} for e in entries if is_3mf(e)]
                except OSError:
                    continue
            files.sort(key=lambda f: (-f["date"], f["name"].lower()))
            return {"folders": names, "files": files[:MOST], "ready": ready, "inner": not self.db.settings()["files_dir"]}

    # ---------------------------------------------------------------- dossiers

    def create(self, name) -> str:
        with self.lock:
            name = valid(name)
            self._free(name)
            os.mkdir(self.archive.place(name))
            return name

    def rename(self, old, new) -> str:
        with self.lock:
            old, new = self._known(old), valid(new)
            self._free(new, but=old)
            before, after = self.archive.place(old), self.archive.place(new)
            os.rename(before, after)
            self.db.run("UPDATE files SET folder = ? WHERE folder = ?", (after, before))
            self.db.run("UPDATE files SET category = ? WHERE category = ?", (new, old))
            return new

    def remove(self, name) -> int:
        """Supprime un dossier sans effacer de fichier 3MF : ils passent dans « Sans dossier »."""
        with self.lock:
            folder = self.archive.place(self._known(name))
            with os.scandir(folder) as entries:
                entries = list(entries)
            files = [e.name for e in entries if is_3mf(e)]
            junk = [e for e in entries if e.name.lower() in LEFTOVERS]
            if len(files) + len(junk) != len(entries):
                raise ValueError("Ce dossier contient aussi d'autres fichiers ou des sous-dossiers. Déplacez-les d'abord, l'application n'y touche pas.")
            for file in files:
                self.move(name, file, "")
            self.db.run("UPDATE files SET category = '' WHERE category = ?", (name,))      # copies pas encore déplacées d'un ancien dossier
            for entry in junk:
                self._clear(entry.path)
            os.rmdir(folder)
            return len(files)

    def _clear(self, path: str):
        if os.path.isdir(path) and not os.path.islink(path):
            for name in os.listdir(path):
                self._clear(os.path.join(path, name))
            os.rmdir(path)
        else:
            os.unlink(path)

    # ---------------------------------------------------------------- fichiers

    def path(self, folder, name) -> str:
        """Chemin d'un fichier 3MF de la liste ; jamais un lien ni un fichier d'ailleurs."""
        folder, name = folder or "", str(name or "")
        if folder:
            self._known(folder)
        path = os.path.join(self.archive.place(folder), name)
        try:
            fine = name.lower().endswith(".3mf") and not re.search(r"[/\\\x00]", name) and not name.startswith(".") and stat.S_ISREG(os.lstat(path).st_mode)
        except OSError:
            fine = False
        if not fine:
            raise ValueError("Ce fichier n'est plus à cet endroit. Actualisez la page.")
        return path

    def move(self, folder, name, to, title=None) -> dict:
        """Range un fichier dans un autre dossier, sous un autre nom si title est donné. Le nom reçoit un numéro s'il est pris."""
        with self.lock:
            path, folder, to = self.path(folder, name), folder or "", to or ""
            if to:
                self._known(to)
            new = self.archive.renamed(name, title) if title is not None else name
            if to != folder or new != name:
                if to != folder or new.lower() != name.lower():
                    new = self.archive.free_name(self.archive.place(to), new)
                os.rename(path, os.path.join(self.archive.place(to), new))
            self.db.run("UPDATE files SET folder = ?, name = ?, category = ?, pinned = 1 WHERE folder = ? AND name = ?",
                        (self.archive.place(to), new, to, self.archive.place(folder), name))
            return {"folder": to, "name": new}

    def delete(self, folder, name):
        with self.lock:
            os.unlink(self.path(folder, name))
            self.db.run("DELETE FROM files WHERE folder = ? AND name = ?", (self.archive.place(folder or ""), name))
            self.archive.tidy()
