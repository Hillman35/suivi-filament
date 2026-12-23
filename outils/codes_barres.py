"""Prépare app/codes-barres.json : le code-barres de l'étiquette vers la couleur Bambu Lab.

    python3 outils/codes_barres.py

Source : Open Filament Database (licence MIT), https://github.com/SimplyPrint/open-filament-database.
Bambu Lab ne publie pas ces codes. Quand une fiche ne donne pas le code couleur à 5 chiffres, il est déduit
des autres formats de la même couleur, sinon du nom anglais. Ce qui reste ambigu est laissé de côté.
Le format (recharge ou avec bobine) n'est pas repris : les sources se contredisent trop souvent."""
from __future__ import annotations

import io
import json
import os
import re
import sys
import tarfile
import time
import urllib.request
from collections import defaultdict

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from app.barcodes import BUNDLED, normal  # noqa: E402
from app.catalog import URL  # noqa: E402

SOURCE = "https://codeload.github.com/SimplyPrint/open-filament-database/tar.gz/HEAD"
# Dossiers de la source dont le nom ne se retrouve pas tel quel dans les gammes Bambu.
RANGES = {"PLA/basic": "PLA Basic", "PLA/matte": "PLA Matte", "PETG/hf": "PETG HF", "PETG/petg_basic": "PETG Basic",
          "PETG/translucent": "PETG Translucent", "PET/pet_cf": "PET-CF", "PA6/pa6_cf": "PA6-CF", "PA6/paht_cf": "PAHT-CF"}


def get(url):
    with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "suivi-filament"}), timeout=60) as r:
        return r.read()


def main():
    official = json.loads(get(URL))["data"]
    known = {str(r["fila_color_code"]) for r in official}
    by_name = defaultdict(set)
    for r in official:
        by_name[r["fila_type"], r["fila_color_name"].get("en", "").strip().lower()].add(str(r["fila_color_code"]))
    folders = defaultdict(dict)
    with tarfile.open(fileobj=io.BytesIO(get(SOURCE))) as tar:
        for m in tar:
            found = re.search(r"/data/bambu_lab/([^/]+/[^/]+)/([^/]+)/(sizes|variant)\.json$", m.name)
            if found:
                folders[found[1], found[2]][found[3]] = json.load(tar.extractfile(m))
    seen, skipped = defaultdict(set), []
    for (kind, _), f in sorted(folders.items()):
        sizes, name = f.get("sizes", []), f["variant"]["name"].strip()
        siblings = {str(s["article_number"]) for s in sizes if str(s.get("article_number")) in known}
        named = by_name.get((RANGES.get(kind), name.lower()), set())
        for s in sizes:
            article = str(s.get("article_number") or "")
            guess = {article} if article in known else siblings if len(siblings) == 1 else named
            for barcode in {normal(s[k]) for k in ("gtin", "ean", "barcode_identifier") if s.get(k)}:
                if len(guess) == 1:
                    seen[barcode].add((next(iter(guess)), int(s["filament_weight"])))
                else:
                    skipped.append(f"{kind} {name} {barcode}")
    codes = {}
    for barcode, facts in sorted(seen.items()):
        if len(facts) > 1:
            skipped.append(f"{barcode} contradictoire {facts}")
            continue
        codes[barcode] = next(iter(facts))
    with open(BUNDLED, "w", encoding="utf-8") as out:
        json.dump({"date": int(time.time()), "codes": codes}, out, separators=(",", ":"))
    print(len(codes), "codes-barres,", len({c[0] for c in codes.values()}), "couleurs sur", len(known))
    print("Laissés de côté :", *skipped, sep="\n  ")


if __name__ == "__main__":
    main()
