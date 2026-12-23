"""Fichiers d'impression de la carte SD de l'imprimante : liste, suppression à la main ou après impression.

En dehors des commandes du mode LAN (control.py), c'est le seul endroit où l'application modifie quelque chose sur
l'imprimante. Elle ne touche qu'aux fichiers
d'impression des dossiers où l'imprimante les range, jamais pendant une impression, et ne formate rien."""
from __future__ import annotations

import ftplib
import json
import logging

from . import threemf
from .tracker import IDLE

log = logging.getLogger("sdcard")

KINDS = (".3mf", ".gcode")
BUSY = "Une impression est en cours. Les fichiers pourront être supprimés quand elle sera terminée."


def listing(ftp) -> list[dict]:
    """Fichiers d'impression : [{'path', 'name', 'size'}]. Un dossier absent est ignoré, une panne ne l'est pas."""
    found = []
    for folder in threemf.DIRS:
        lines: list[str] = []
        try:
            ftp.cwd(folder)
            ftp.retrlines("LIST", lines.append)
        except ftplib.error_perm:
            continue
        for line in lines:
            # -rw-rw-rw-   1 root  root   1234567 Nov 30 10:15 Nom du fichier.gcode.3mf
            parts = line.split(None, 8)
            if len(parts) == 9 and line[0] == "-" and parts[4].isdigit() and parts[8].lower().endswith(KINDS):
                found.append({"path": folder + parts[8], "name": parts[8], "size": int(parts[4])})
    return found


class SdCard:
    def __init__(self, db, tracker, printer):
        self.db, self.tracker, self.printer = db, tracker, printer

    def busy(self) -> bool:
        """Dans le doute (imprimante muette, état incomplet), on considère qu'elle imprime."""
        t = self.tracker
        return (self.printer.status != "online" or t.need_sync or t.current() is not None
                or t.state.get("gcode_state") not in IDLE)

    def files(self) -> dict:
        items = self.printer.files(listing)
        prints = self.db.all("SELECT name, gcode_file, file_path, has_data FROM prints WHERE status != 'manual' ORDER BY id")
        folders = {f: [i["name"] for i in items if i["path"] == f + i["name"]] for f in threemf.DIRS}
        state = {}
        for p in prints:        # la plus récente impression d'un fichier l'emporte
            path = p["file_path"] or threemf.find(folders, p["name"], p["gcode_file"])
            if path:
                state[path] = "saved" if p["has_data"] else "waiting"
        for i in items:
            i["state"] = state.get(i["path"], "unknown")
        return {"files": sorted(items, key=lambda i: (i["state"] != "saved", i["name"].lower())), "busy": self.busy()}

    def delete(self, paths) -> dict:
        """Supprime des fichiers choisis par la personne. Seuls ceux qui figurent dans la liste relue sont acceptés."""
        if self.busy():
            raise ValueError(BUSY)
        return self._delete(set(paths))

    def _delete(self, paths: set, allowed=lambda: True) -> dict:
        sizes: dict[str, int] = {}
        failed = set()

        def run(ftp):
            present = {i["path"]: i["size"] for i in listing(ftp)}
            for path in sorted(paths):
                if path not in present:
                    self._forget(path)
                    continue
                if self.busy() or not allowed():
                    failed.add(path)
                    continue
                try:
                    ftp.delete(path)
                except ftplib.error_perm as error:
                    log.warning("Suppression refusée pour %s : %s", path, error)
                    failed.add(path)
                    continue
                sizes[path] = present[path]
                self._forget(path)
                log.info("Fichier supprimé de la carte SD : %s", path)

        self.printer.files(run)
        return {"deleted": len(sizes), "failed": len(failed), "size": sum(sizes.values())}

    def _forget(self, path):
        self.db.run("UPDATE prints SET file_path = '' WHERE file_path = ?", (path,))
        kept = self._kept()
        if path in kept:
            self.db.set_settings({"sd_keep": json.dumps(sorted(kept - {path}))})

    def _kept(self) -> set:
        return set(json.loads(self.db.settings()["sd_keep"] or "[]"))

    # ---------------------------------------------------------------- après chaque impression

    def set_auto(self, on: bool):
        """À l'activation, tout ce qui est déjà sur la carte est mis à l'abri : seuls les envois suivants sont concernés."""
        if on:
            self.db.set_settings({"sd_keep": json.dumps([i["path"] for i in self.printer.files(listing)])})
        self.db.set_settings({"sd_auto": "1" if on else "0"})

    def due(self) -> set:
        """Fichiers dont la dernière impression est allée au bout et dont le poids est enregistré."""
        if self.db.settings()["sd_auto"] != "1":
            return set()
        last = {p["file_path"]: p for p in self.db.all("SELECT * FROM prints WHERE file_path != '' ORDER BY id")}
        return {path for path, p in last.items() if p["status"] == "done" and p["has_data"]} - self._kept()

    def clean(self):
        paths = self.due()
        if paths and not self.busy():
            self._delete(paths, allowed=lambda: self.db.settings()["sd_auto"] == "1")
