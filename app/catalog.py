"""Catalogue des filaments Bambu Lab : gammes, couleurs et noms français.

Source : le fichier que Bambu Lab publie avec Bambu Studio, sur GitHub. Une copie est livrée avec
l'application ; une version plus récente est cherchée une fois par semaine, ou sur demande."""
from __future__ import annotations

import json
import logging
import os
import re
import threading
import time
import urllib.request

log = logging.getLogger("catalog")

URL = ("https://raw.githubusercontent.com/bambulab/BambuStudio/master/"
       "resources/profiles/BBL/filament/filaments_color_codes.json")
BUNDLED = os.path.join(os.path.dirname(__file__), "catalogue.json")
WEEK = 7 * 86400
MAX_SIZE = 5 * 1024 * 1024
CLEAR = "E8E8E8"

# Matière telle que l'écrivent Bambu Studio et l'imprimante, quand ce n'est pas le premier mot de la gamme.
MATERIALS = {
    "PLA Aero": "PLA-AERO", "ASA Aero": "ASA-AERO", "PAHT-CF": "PA-CF", "PA6-GF": "PA-GF", "TPU for AMS": "TPU-AMS",
    "Support for PLA": "PLA-S", "Support for PLA/PETG": "PLA-S", "Support for PA/PET": "PA-S", "Support for ABS": "ABS-S",
}


def visible_color(value) -> str:
    """RRGGBB ; un filament transparent est noté 00000000, qu'il ne faut pas montrer en noir."""
    value = str(value or "").lstrip("#").upper()
    return CLEAR if len(value) == 8 and value.endswith("00") else value[:6]


def convert(raw: dict) -> list[dict]:
    items = []
    for row in raw["data"]:
        kind, names = str(row["fila_type"]).strip(), row["fila_color_name"]
        colors = [visible_color(c) for c in row["fila_color"]]
        if not kind or not colors or not all(re.fullmatch(r"[0-9A-F]{6}", c) for c in colors):
            continue
        first, _, rest = kind.partition(" ")
        french, english = (names.get("fr") or "").strip(), (names.get("en") or "").strip()
        items.append({"code": str(row["fila_color_code"]), "range": kind, "material": MATERIALS.get(kind, first),
                      "variant": "" if rest == "Aero" else kind if kind in MATERIALS else rest,
                      "name": french or english, "colors": colors, **({"en": english} if french and english not in ("", french) else {})})
    if len(items) < 100:
        raise ValueError("catalogue incomplet")
    return items


class Catalog:
    def __init__(self, data_dir: str, url: str = URL):
        self.path, self.url = os.path.join(data_dir, "catalogue.json"), url
        self.lock = threading.Lock()
        self.last_try = 0.0
        self.current = None
        for path in (self.path, BUNDLED):
            try:
                with open(path, encoding="utf-8") as src:
                    data = json.load(src)
            except (OSError, ValueError):
                continue
            # Après une mise à jour de l'application, sa copie peut être plus récente que celle téléchargée.
            if self.current is None or data["date"] > self.current["date"]:
                self.current = data

    def get(self) -> dict:
        if time.time() - max(self.current["date"], self.last_try) > WEEK:
            self.last_try = time.time()
            threading.Thread(target=self._quiet_refresh, daemon=True).start()
        return self.current

    def code(self, spool: dict) -> str:
        """Code couleur Bambu d'une bobine, d'après son nom ou à défaut sa teinte. Vide si on ne peut pas trancher."""
        if not spool["tag"] and "bambu" not in spool["brand"].lower():
            return ""
        same = [i for i in self.current["items"]
                if (i["material"], i["variant"]) == (spool["material"], spool["variant"])]
        name = spool["color_name"].strip().lower()
        for found in ([i for i in same if name and i["name"].lower() == name],
                      [i for i in same if i["colors"][0] == spool["color_hex"]]):
            if len(found) == 1:
                return found[0]["code"]
        return ""

    def _quiet_refresh(self):
        try:
            self.refresh()
        except Exception as error:
            log.warning("Catalogue Bambu Lab non actualisé : %s", error)

    def refresh(self) -> dict:
        with self.lock:
            request = urllib.request.Request(self.url, headers={"User-Agent": "suivi-filament"})
            with urllib.request.urlopen(request, timeout=20) as reply:
                raw = reply.read(MAX_SIZE + 1)
            if len(raw) > MAX_SIZE:
                raise ValueError("catalogue trop volumineux")
            fresh = {"date": int(time.time()), "items": convert(json.loads(raw))}
            with open(self.path + ".tmp", "w", encoding="utf-8") as out:
                json.dump(fresh, out, ensure_ascii=False, separators=(",", ":"))
            os.replace(self.path + ".tmp", self.path)
            self.current = fresh
            return fresh
