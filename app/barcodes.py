"""Codes-barres des étiquettes : la liste livrée pour Bambu Lab, et ceux que la personne a déjà associés."""
from __future__ import annotations

import json
import os
import re

BUNDLED = os.path.join(os.path.dirname(__file__), "codes-barres.json")
FIELDS = ("brand", "material", "variant", "color_name", "color_hex", "initial_g", "core_g", "price", "format")
# Un lecteur réglé en clavier américain tape ces caractères sur un ordinateur français (Windows, puis Mac).
AZERTY = {**dict(zip("&é\"'(-è_çà", "1234567890")), "§": "6", "!": "8"}


def normal(value) -> str:
    """Forme unique d'un code. Le même produit se lit 850… (UPC) ou 0850… (EAN) selon le lecteur. Vide si illisible."""
    text = re.sub(r"\s", "", str(value or ""))
    if text and all(c in AZERTY for c in text):
        text = "".join(AZERTY[c] for c in text)
    if text.isdigit():
        text = text.lstrip("0")
    return text.upper() if re.fullmatch(r"[0-9A-Za-z._\-]{5,40}", text) else ""


class Barcodes:
    def __init__(self, db, catalog):
        self.db, self.catalog = db, catalog
        with open(BUNDLED, encoding="utf-8") as src:
            self.codes = json.load(src)["codes"]

    def find(self, value) -> dict:
        """source : « mine » (déjà associé ici), « bambu » (liste livrée) ou vide si le code est inconnu."""
        barcode = normal(value)
        out = {"barcode": barcode, "source": "", "fields": {}}
        color, weight = self.codes.get(barcode) or (barcode, 1000)
        mine = self.db.one("SELECT * FROM barcodes WHERE barcode = ?", (barcode,))
        item = next((i for i in self.catalog.current["items"] if i["code"] == color), None)
        if mine:
            out.update(source="mine", fields={k: mine[k] for k in FIELDS})
        elif item:
            out.update(source="bambu", fields={
                "brand": "Bambu Lab", "material": item["material"], "variant": item["variant"],
                "color_name": item["name"], "color_hex": item["colors"][0], "initial_g": weight})
        return out

    def learn(self, value, spool: dict):
        barcode = normal(value)
        # Un code couleur à 5 chiffres, tapé à la main, n'est pas un code-barres.
        if len(barcode) > 5:
            self.db.run(f"INSERT OR REPLACE INTO barcodes (barcode, {', '.join(FIELDS)}) VALUES ({', '.join('?' * (len(FIELDS) + 1))})",
                        (barcode, *(spool[k] for k in FIELDS)))
