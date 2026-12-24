"""Messages d'erreur, d'avertissement et d'entretien de l'imprimante : explication, page d'aide et journal.

L'imprimante n'envoie que des numéros : la liste « hms », où chaque alerte a deux nombres, et « print_error », où 0 veut
dire « rien ». Les textes français et les pages du wiki Bambu Lab viennent de alertes.json.gz (voir NOTICE-alertes.txt)."""
from __future__ import annotations

import gzip
import json
import os
import re

from .db import DB, now

DATA = os.path.join(os.path.dirname(os.path.abspath(__file__)), "alertes.json.gz")
REFUSED = (0x05000500, 0x00010007)      # commande refusée : c'est l'onglet Réglages qui l'explique (control.py)
# Ni panne ni entretien : première couche en cours d'inspection, puis impression annulée par la personne.
IGNORED = {"0C0003000003000B", "0300400C", "0500400E"}
CARE = re.compile(r"^050104000003")     # « nettoyer », « lubrifier », « remplacer le filtre »
AGAIN = 600         # secondes : une alerte qui revient aussi vite est la même
LATE = 120          # secondes : l'erreur peut arriver juste après la fin de l'impression
PAGE = 50
WIKI = "https://wiki.bambulab.com"
ERRORS = WIKI + "/en/hms/error-code"    # liste des codes à huit chiffres, qui n'ont pas chacun leur page

_data = None


def data() -> dict:
    global _data
    if _data is None:
        with gzip.open(DATA, "rt", encoding="utf-8") as f:
            _data = json.load(f)
    return _data


def short(model: str) -> str:
    """Nom du modèle dans alertes.json.gz."""
    return {"X1 Carbon": "X1C"}.get(model, model.replace(" ", "").upper())


def pick(choices, model: str) -> str:
    """Texte ou page propre au modèle, sinon celui qui vaut pour tous."""
    general = ""
    for value, models in choices or []:
        if short(model) in models:
            return value
        if not models:
            general = value
    return general


def text(code: str, model: str) -> str:
    choices = data()["texts"].get(code)
    return pick(choices, model) or (choices[0][0] if choices else "")


def link(code: str, model: str) -> dict:
    page = pick(data()["pages"].get(code), model)
    if page:
        return {"url": WIKI + page, "exact": True}
    if len(code) == 8:
        return {"url": ERRORS, "exact": False}
    # Adresse que Bambu Studio ouvre lui-même pour un code (src/slic3r/GUI/HMS.cpp), sans le numéro de série.
    return {"url": f"https://e.bambulab.com/index.php?e={code}&s=device_hms&lang=fr", "exact": False}


def level(code: str) -> str:
    """Gravité, écrite dans le code lui-même."""
    if CARE.match(code):
        return "care"
    if len(code) == 8:
        return {"4": "error", "8": "warning"}.get(code[4], "info")
    return {"0001": "error", "0002": "warning"}.get(code[8:12], "info")


def read(state: dict) -> list[str]:
    """Codes présents dans l'état de l'imprimante."""
    codes = []
    for item in state.get("hms") or []:
        try:
            pair = int(item["attr"]) & 0xFFFFFFFF, int(item["code"]) & 0xFFFFFFFF
        except (KeyError, TypeError, ValueError):
            continue
        if pair != REFUSED and any(pair):
            codes.append("%08X%08X" % pair)
    try:
        error = "%08X" % (int(state.get("print_error") or 0) & 0xFFFFFFFF)
    except (TypeError, ValueError):
        error = "00000000"
    # Un « print_error » sans texte connu arrive aussi quand tout va bien.
    if error in data()["texts"]:
        codes.append(error)
    return [c for c in dict.fromkeys(codes) if c not in IGNORED]


class Alerts:
    def __init__(self, db: DB):
        self.db = db

    def update(self, state: dict, print_id: int | None, model: str):
        """Compare l'état reçu au journal. L'imprimante répète ses alertes : une ligne par alerte, avec début et fin."""
        with self.db:
            codes, at = read(state), now()
            opened = {r["code"]: r["id"] for r in self.db.all("SELECT id, code FROM alerts WHERE ended_at IS NULL")}
            for code, row in opened.items():
                if code not in codes:
                    self.db.run("UPDATE alerts SET ended_at = ? WHERE id = ?", (at, row))
            for code in codes:
                if code in opened:
                    continue
                last = self.db.one("SELECT id, ended_at, print_id FROM alerts WHERE code = ? ORDER BY id DESC LIMIT 1", (code,))
                if print_id is None:
                    late = self.db.one("SELECT id FROM prints WHERE ended_at >= ? AND status != 'manual' ORDER BY ended_at DESC LIMIT 1", (at - LATE,))
                    print_id = late and late["id"]
                if last and at - last["ended_at"] < AGAIN and last["print_id"] == print_id:
                    self.db.run("UPDATE alerts SET ended_at = NULL WHERE id = ?", (last["id"],))
                else:
                    self.db.run("INSERT INTO alerts (code, model, print_id, started_at) VALUES (?, ?, ?, ?)", (code, model, print_id, at))

    def close(self):
        self.db.run("UPDATE alerts SET ended_at = ? WHERE ended_at IS NULL", (now(),))

    def _view(self, row: dict) -> dict:
        code = row["code"]
        return {"id": row["id"], "code": "_".join(code[i:i + 4] for i in range(0, len(code), 4)), "level": level(code),
                "text": text(code, row["model"]), "link": link(code, row["model"]),
                "started_at": row["started_at"], "ended_at": row["ended_at"], "print": row["print"]}

    def _rows(self, where: str, args=()) -> list[dict]:
        return [self._view(r) for r in self.db.all(
            f"SELECT a.*, p.name AS print FROM alerts a LEFT JOIN prints p ON p.id = a.print_id {where}", args)]

    def active(self) -> list[dict]:
        order = ("error", "warning", "care", "info")
        return sorted(self._rows("WHERE a.ended_at IS NULL ORDER BY a.id DESC"), key=lambda a: order.index(a["level"]))

    def page(self, offset: int) -> dict:
        rows = self._rows("ORDER BY a.started_at DESC, a.id DESC LIMIT ? OFFSET ?", (PAGE + 1, offset))
        return {"alerts": rows[:PAGE], "more": len(rows) > PAGE}
