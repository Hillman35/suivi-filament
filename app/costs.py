"""Coût d'une impression : le filament au prix payé pour chaque bobine, plus l'électricité estimée d'après la durée."""
from __future__ import annotations

from .db import DB, now

KWH = 0.2001            # € TTC : Tarif Bleu d'EDF, option Base, au 1er août 2026
SOURCE = "https://wiki.bambulab.com/en/general/power-consumption"
# Puissance moyenne pendant une impression, en watts, mesurée par Bambu Lab (page ci-dessus, relevée le 24/12/2026).
WATTS = {
    "A1": {"PLA": 95, "ABS": 200, "PC": 150}, "A1 mini": {"PLA": 80, "PETG": 75},
    "P1P": {"PLA": 110, "ABS": 170, "PC": 160}, "P1S": {"PLA": 105, "ABS": 140, "PC": 135},
    "X1 Carbon": {"PLA": 105, "ABS": 150, "PC": 135}, "X1E": {"PLA": 185, "ABS": 260, "PC": 230},
    "H2D": {"PLA": 197, "PETG": 150, "PC": 395},
}
# Pas de mesure publiée : le modèle le plus proche.
CLOSE = {"X1": "X1 Carbon", "A2L": "A1", "P2S": "P1S", "X2D": "P1S", "H2S": "H2D", "H2D Pro": "H2D", "H2C": "H2D", "H3C": "H2D", "P3C": "H2D"}


def family(material: str) -> str:
    """Famille mesurée la plus proche. Les plastiques techniques chauffent autant que le PC."""
    name = material.upper()
    if name.startswith(("ABS", "ASA")):
        return "ABS"
    if name.startswith(("PETG", "PCTG")):
        return "PETG"
    return "PC" if name.startswith(("PC", "PA", "PPA", "PPS", "PET-CF")) else "PLA"


def watts(model: str, materials) -> float:
    known = WATTS[model if model in WATTS else CLOSE.get(model, "A1")]
    hot = max(known.values())
    return max((known.get(f, known["PLA"] if f == "PETG" else hot) for f in map(family, materials)), default=known["PLA"])


class Costs:
    def __init__(self, db: DB, model):
        self.db, self.model = db, model

    def settings(self) -> dict:
        s = self.db.settings()
        return {"kwh": float(s["kwh"] or KWH), "watts": float(s["watts"]) if s["watts"] else None}

    def attach(self, prints: list[dict], remaining_min: int | None = None) -> list[dict]:
        """Ajoute « cost » à des impressions qui ont déjà leurs « usages ». En cours : prévision jusqu'à la fin."""
        if not prints:
            return prints
        spools = {s["id"]: s for s in self.db.all("SELECT id, material, price, initial_g FROM spools")}
        s, model = self.settings(), self.model()
        for p in prints:
            live, filament, unpriced = p["ended_at"] is None, 0.0, 0.0
            for u in p["usages"]:
                g, spool = u["planned_g"] or 0 if live else u["used_g"], spools.get(u["spool_id"])
                if spool and spool["price"] is not None:
                    filament += g * spool["price"] / spool["initial_g"]
                else:
                    unpriced += g
            power = None
            # Fin non observée : la durée comprend tout le temps où l'imprimante était injoignable.
            if p["status"] not in ("manual", "unknown") and not (live and remaining_min is None):
                hours = ((now() + remaining_min * 60 if live else p["ended_at"]) - p["started_at"]) / 3600
                materials = [u["material"] or (spools.get(u["spool_id"]) or {}).get("material", "") for u in p["usages"]]
                power = max(hours, 0) * (s["watts"] or watts(model, materials)) / 1000 * s["kwh"]
            p["cost"] = {"filament": round(filament, 4), "power": None if power is None else round(power, 4), "unpriced_g": round(unpriced, 1),
                         "total": round(filament + (power or 0), 4)}
        return prints

    def view(self) -> dict:
        model = self.model()
        s = self.settings()
        return {**s, "kwh_default": KWH, "model": model, "source": SOURCE, "like": "" if model in WATTS else CLOSE.get(model, "A1"),
                "measured": WATTS[model if model in WATTS else CLOSE.get(model, "A1")]}


def shop_price(offers: list[dict], spool: dict) -> float | None:
    """Prix de la boutique pour cette bobine, au même poids et si possible au même format."""
    same = [o for o in offers if o["price"] and o["currency"] == "EUR" and weight(o["weight"]) == spool["initial_g"]]
    if spool.get("format"):
        same = [o for o in same if o["refill"] is (spool["format"] == "refill")]
    # Format non précisé : le prix avec bobine, le plus courant pour un premier achat.
    same.sort(key=lambda o: (o["refill"] is True, o["price"]))
    return same[0]["price"] if same else None


def weight(text: str) -> float | None:
    number, unit = text.lower().replace(" ", "").rstrip("g"), 1
    if number.endswith("k"):
        number, unit = number[:-1], 1000
    try:
        return float(number) * unit
    except ValueError:
        return None
