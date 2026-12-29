"""Carnet d'entretien : ce que Bambu Lab conseille pour chaque modèle, et quand cela a été fait.

Les fréquences viennent du wiki Bambu Lab, à l'adresse gardée avec chaque liste. Elles sont en semaines, en mois ou en
bobines imprimées, jamais en heures : la limite en heures est un ajout possible de la personne, tâche par tâche."""
from __future__ import annotations

import json
import re
import time

from .alerts import WIKI
from .db import DB, now

WEEK, MONTH, QUARTER = 7, 30, 90        # jours
DAY = 86400
ABRASIVE = re.compile(r"(CF|GF)\d*\b", re.I)       # fibres de carbone ou de verre
OIL, GREASE = "huile Bambu Lab", "graisse Bambu Lab"
# Article de la boutique Bambu Lab utile à une tâche (parts.py). L'onglet Pièces ne montre que ceux prévus pour le modèle.
SUPPLIES = {"cutter": "replacement-filament-cutter", "ptfe": "ptfe-tubes", "filter": "activated-carbon-air-filter-x1-p1-series"}


def supplies(key: str, how: str) -> list[str]:
    return [h for h, on in (("lubricant-oil", OIL in how or how == IDLERS), ("lubricant-grease", GREASE in how), (SUPPLIES.get(key), key in SUPPLIES)) if on]


# clé : (nom, comment faire, jours, bobines ordinaires, bobines abrasives, fréquence écrite)
FANS = ("Ventilateurs de la tête", "Retirez la poussière et les brins de filament du ventilateur de pièce et de celui de la buse.", WEEK, None, None, "chaque semaine")
CUTTER = "Remplacez la lame si elle est émoussée ou ébréchée."
IDLERS = "Mettez une goutte d'huile entre la courroie et la poulie."
CUTTER_35 = ("Lame du coupe-filament", CUTTER, None, 3, 1, "toutes les 3 à 5 bobines, ou 1 à 2 avec des fibres")
CARBON = ("Tiges en carbone X", "Essuyez-les avec un chiffon et de l'alcool isopropylique. Jamais d'huile ni de graisse dessus.", MONTH, None, None, "chaque mois")
SCREWS_BOX = ("Vis sans fin Z", f"Nettoyez les vis, puis remettez de la {GREASE}.", QUARTER, None, None, "tous les 3 mois")
RODS = ("Tiges lisses Y et Z", "Retirez la poussière. Plus souvent, toutes les 5 bobines, si vous imprimez de l'ABS ou de l'ASA.", MONTH, None, None, "chaque mois")
RUST = ("Protection des tiges Y et Z", "Passez le produit antirouille conseillé par Bambu Lab.", QUARTER, None, None, "tous les 3 mois")
GEAR = ("Engrenage de l'extrudeur", "Vérifiez-le et retirez les restes de filament.", WEEK, None, None, "chaque semaine")
WHOLE = ("Nettoyage général", "Écran, plateau, tête, caméras, panneaux, ventilateurs et cache du filtre à charbon.", QUARTER, None, None, "tous les 3 mois")
COLD = ("Nettoyage de la buse", "Nettoyez l'intérieur de la buse.", None, 5, 2, "toutes les 5 bobines, ou 2 avec des fibres de carbone")
X_RAIL_H2 = ("Rail X", f"Nettoyez le rail, puis mettez de l'{OIL}.", MONTH, None, None, "chaque mois")
Y_RODS_H2 = ("Tiges lisses Y", f"Nettoyez-les, puis mettez de l'{OIL}.", QUARTER, None, None, "tous les 3 mois")
Z_H2 = ("Vis sans fin et tiges Z", f"Nettoyez-les, puis mettez de la {GREASE}.", QUARTER, None, None, "tous les 3 mois")
HEATER = ("Bloc chauffant de la buse", "Imprimante froide et éteinte, retirez la chaussette et la buse, puis essuyez le bloc avec un chiffon et de l'alcool.", MONTH, None, None, "chaque mois")

A1 = {
    "x_rail": ("Rail X", f"Retirez les saletés, essuyez le rail, puis mettez de l'{OIL}. Jamais de graisse sur ce rail.", MONTH, None, None, "chaque mois"),
    "y_rail": ("Rails Y", f"Retirez les saletés, essuyez les rails, puis mettez de l'{OIL} des deux côtés.", MONTH, None, None, "chaque mois"),
    "screws": ("Vis sans fin Z", f"Mettez de la {GREASE} sur les deux vis, puis faites monter et descendre l'axe X.", QUARTER, None, None, "tous les 3 mois"),
    "idlers": ("Poulies X et Y", IDLERS, QUARTER, None, None, "tous les 3 mois"),
    "fans": FANS, "heater": HEATER,
    "cutter": ("Lame du coupe-filament", CUTTER, None, 3, 3, "toutes les 3 bobines"),
    "ptfe": ("Tubes PTFE", "Remplacez les tubes qui guident le filament.", None, 6, 2, "toutes les 6 bobines, ou 2 avec des fibres de carbone"),
}
A1_MINI = {
    "rails": ("Rails X, Y et Z", f"Retirez les saletés, essuyez les rails, puis mettez de l'{OIL}.", MONTH, None, None, "chaque mois"),
    "screws": ("Vis sans fin Z", f"Nettoyez la vis, puis mettez de la {GREASE}.", QUARTER, None, None, "tous les 3 mois"),
    "idlers": ("Poulie X", IDLERS, QUARTER, None, None, "tous les 3 mois"),
    "fans": FANS, "heater": HEATER, "cutter": A1["cutter"], "ptfe": A1["ptfe"],
}
P1 = {
    "carbon": CARBON, "screws": SCREWS_BOX, "rods": RODS, "rust": RUST, "fans": FANS, "cutter": CUTTER_35,
    "ptfe": ("Tubes PTFE", "Remplacez les tubes qui guident le filament.", None, 10, 5, "toutes les 10 bobines environ, ou 5 avec des filaments abrasifs"),
}
X1 = {
    "carbon": CARBON, "screws": SCREWS_BOX, "rods": RODS, "rust": RUST, "fans": FANS, "gear": GEAR, "cutter": CUTTER_35,
    "filter": ("Filtre à charbon", "Remplacez-le. Chaque mois si l'imprimante tourne toute la journée.", QUARTER, None, None, "tous les 3 mois"),
}
H2S = {"x_rail": X_RAIL_H2, "y_rods": Y_RODS_H2, "screws": Z_H2, "gear": GEAR, "cutter": CUTTER_35, "nozzle": COLD, "whole": WHOLE}
H2D = {"x_rail": X_RAIL_H2, "lift": ("Rail de levage de la buse gauche", f"Nettoyez-le, puis mettez de l'{OIL}.", MONTH, None, None, "chaque mois"),
       **{k: v for k, v in H2S.items() if k != "x_rail"}}

GUIDES = {
    "A1": (A1, "/en/a1/maintenance/basic-maintenance"),
    "A1 mini": (A1_MINI, "/en/a1-mini/maintenance/period-maintenance"),
    "P1P": (P1, "/en/p1/maintenance/p1p-maintenance"), "P1S": (P1, "/en/p1/maintenance/p1p-maintenance"),
    **{m: (X1, "/en/x1/maintenance/basic-maintenance") for m in ("X1", "X1 Carbon", "X1E")},
    "H2S": (H2S, "/en/h2s/maintenance/period-maintenance"), "H2D": (H2D, "/en/h2/maintenance/period-maintenance"),
    # Fréquences non relevées pour ces modèles : l'application renvoie vers la page de Bambu Lab.
    "P2S": ({}, "/en/p2s/maintenance/period-maintenance"), "X2D": ({}, "/en/x2d/maintenance/periodic-maintenance"),
    "A2L": ({}, "/en/a2l/maintenance/period-maintenance"), "H2C": ({}, "/en/h2c/maintenance/period-maintenance"),
}
GENERAL = "/en/general/maintenance"
# Ce que l'imprimante réclame elle-même (voir alerts.py) : fin du code -> tâches.
ASKED = {"0001": ("carbon",), "0002": ("screws",), "0003": ("rods", "y_rods", "rails"), "0004": ("x_rail", "rods", "y_rods"), "0007": ("filter",)}


def duration(p: dict) -> int:
    """Secondes. Une fin non observée ne dit rien : l'imprimante a pu rester injoignable pendant des jours."""
    return 0 if p["status"] == "unknown" else max((p["ended_at"] or now()) - p["started_at"], 0)


def past_day(date: str) -> int:
    """Heure retenue pour une date saisie ; maintenant si elle est vide ou si c'est aujourd'hui."""
    at = now()
    if not date:
        return at
    try:
        day = time.strptime(date, "%Y-%m-%d")
        chosen = int(time.mktime(day))
    except (ValueError, OverflowError):
        raise ValueError("Date invalide.")
    if chosen > at or day.tm_year < 2015:
        raise ValueError("Choisissez une date passée.")
    return at if date == time.strftime("%Y-%m-%d") else chosen


def prints(db: DB, where: str = "") -> list[tuple]:
    """Impressions suivies : début, heures, bobines ordinaires et abrasives. Une bobine compte pour 1 kg de filament."""
    work = {p["id"]: [p["started_at"], duration(p) / 3600, 0, 0]
            for p in db.all(f"SELECT id, started_at, ended_at, status FROM prints {where}")}
    for u in db.all("SELECT u.print_id, u.material, u.used_g, COALESCE(s.material, '') AS spool FROM usages u LEFT JOIN spools s ON s.id = u.spool_id"):
        if u["print_id"] in work:
            work[u["print_id"]][3 if ABRASIVE.search(u["material"] or u["spool"]) else 2] += u["used_g"] / 1000
    return [tuple(w) for w in work.values()]


class Care:
    def __init__(self, db: DB):
        self.db = db

    def _start(self, serial: str) -> int:
        """Début du carnet pour cette imprimante : on ne sait rien de l'entretien d'avant."""
        row = self.db.one("SELECT done_at FROM care WHERE serial = ? AND task = ''", (serial,))
        if row:
            return row["done_at"]
        at = now()
        self.db.run("INSERT INTO care (serial, task, done_at) VALUES (?, '', ?)", (serial, at))
        return at

    def _work(self) -> list[tuple]:
        return prints(self.db) + [(w["at"], w["hours"], w["plain"], w["abrasive"]) for w in self.db.all("SELECT * FROM wear")]

    def view(self, model: str, alerts: list[dict]) -> dict:
        s = self.db.settings()
        serial = s["serial"]
        guide, page = GUIDES.get(model, ({}, GENERAL))
        if not serial:
            return {"ready": False, "model": model, "tasks": [], "source": WIKI + page}
        with self.db:
            start, work = self._start(serial), self._work()
            done = {}
            for r in self.db.all("SELECT * FROM care WHERE serial = ? AND task != '' ORDER BY done_at, id", (serial,)):
                done.setdefault(r["task"], []).append({"id": r["id"], "at": r["done_at"]})
        limits = json.loads(s["care_hours"])
        asked = {t for a in alerts if a["level"] == "care" for t in ASKED.get(a["code"][-4:], ())}
        tasks = []
        for key, (name, how, days, rolls, abrasive, every) in guide.items():
            last = done.get(key, [])[-1:]
            since = last[0]["at"] if last else start
            _, hours, plain, rough = [sum(c) for c in zip((0, 0, 0, 0), *(w for w in work if w[0] >= since))]
            limit, parts = limits.get(key), []
            if days:
                parts.append(((now() - since) / (days * DAY), "days", days - (now() - since) / DAY))
            if rolls:
                used = plain / rolls + rough / abrasive
                parts.append((used, "rolls", (1 - used) * rolls))
            if limit:
                parts.append((hours / limit, "hours", limit - hours))
            used, unit, left = max(parts)
            tasks.append({"key": key, "name": name, "how": how, "supplies": supplies(key, how), "every": every, "hours": round(hours, 3), "limit": limit,
                          "done": done.get(key, [])[::-1][:10], "asked": key in asked, "due": used >= 1 or key in asked,
                          "used": round(min(max(used, 0), 1), 3), "unit": unit, "left": round(left, 3 if unit == "hours" else 1)})      # heures à la minute près
        tasks.sort(key=lambda t: (not t["due"], -t["used"]))
        return {"ready": True, "model": model, "tasks": tasks, "source": WIKI + page, "start": start,
                "hours": round(sum(w[1] for w in work), 3), "first": min((w[0] for w in work), default=None)}

    def _task(self, model: str, key: str) -> str:
        if key not in GUIDES.get(model, ({}, ""))[0] or not self.db.settings()["serial"]:
            raise KeyError(key)
        return key

    def done(self, model: str, key: str, date: str = "") -> int:
        """Note une tâche comme faite, aujourd'hui ou à une date passée."""
        self._task(model, key)
        at = past_day(date)
        return self.db.run("INSERT INTO care (serial, task, done_at) VALUES (?, ?, ?)", (self.db.settings()["serial"], key, at)).lastrowid

    def limit(self, model: str, key: str, hours: float | None):
        with self.db:
            limits = json.loads(self.db.settings()["care_hours"])
            limits.pop(self._task(model, key), None)
            if hours:
                limits[key] = hours
            self.db.set_settings({"care_hours": json.dumps(limits)})


def keep_wear(db: DB):
    """Avant d'effacer l'historique : garde les heures et les bobines, sans quoi le carnet repartirait de zéro."""
    for row in prints(db, "WHERE ended_at IS NOT NULL"):
        db.run("INSERT INTO wear (at, hours, plain, abrasive) VALUES (?, ?, ?, ?)", row)
