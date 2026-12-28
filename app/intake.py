"""Ajout de bobines depuis un tableau (sheet.py) : reconnaît les colonnes, la matière et la couleur, puis signale ce qui est à corriger.

Rien n'est enregistré avant l'accord de la personne. La page renvoie toujours les textes du tableau : c'est ici qu'ils sont compris."""
from __future__ import annotations

import re
import unicodedata

from . import sheet
from .db import now
from .products import default_core

MOST = 3000             # bobines par import
FIELDS = {              # nom affiché ; titres de colonne reconnus, du plus précis au plus vague
    "brand": ("Marque", "marque|brand|fabricant|manufacturer|vendor|constructeur|fournisseur"),
    "material": ("Matière", "matiere|material|type de filament|filament type|type filament|matiere filament|type|plastique|materiau"),
    "variant": ("Variante", "variante|variant|gamme|serie|finition|finish|sous type|subtype|modele|range|effet"),
    "color_name": ("Couleur", "couleur|color|colour|nom couleur|nom de la couleur|color name|coloris|teinte"),
    "color_code": ("Code couleur", "code bambu|code couleur bambu|code couleur|color code|hex|code hex|couleur hex|color hex|code|sku|reference|ref"),
    "label": ("Nom complet", "nom complet|filament|designation|nom|name|produit|product|article|description|libelle|bobine"),
    "initial_g": ("Poids au départ", "depart|poids au depart|poids initial|poids de depart|initial weight|poids net|net weight|contenance|poids neuf|poids total|capacite|poids|weight|grammage"),
    "remaining_g": ("Restant", "restant|poids restant|reste|remaining|remaining weight|poids actuel|current weight|quantite restante|stock g|restant estime|left|poids sur la balance|balance|poids brut|gross weight|poids pese"),
    "count": ("Quantité", "quantite|qte|qty|quantity|nombre|nombre de bobines|nb|nb bobines|nbre|count|stock|bobines|nombre bobines|en stock"),
    "format": ("Format", "format|recharge|refill|conditionnement|avec bobine"),
    "price": ("Prix d'une bobine", "prix d une bobine|prix unitaire|prix|price|unit price|cout|cost|prix achat|prix d achat|tarif"),
    "location": ("Rangement", "rangement|emplacement|ou|location|lieu|etagere|boite|storage|place|localisation"),
    "core_g": ("Bobine vide", "bobine vide|poids bobine vide|tare|empty spool|spool weight|poids bobine"),
    "archived": ("Archivée", "archivee|archive|archived|vide|terminee"),
}
MATERIALS = ["PLA-CF", "PLA-GF", "PLA", "PETG-CF", "PETG-GF", "PETG", "PCTG", "PET-CF", "PET-GF", "PET", "ABS-GF", "ABS-CF", "ABS", "ASA-CF", "ASA-GF", "ASA", "TPU", "TPE", "TPC",
             "PPA-CF", "PPA-GF", "PPA", "PPS-CF", "PPS", "PA6-CF", "PA6-GF", "PA12-CF", "PA12", "PA6", "PAHT-CF", "PA-CF", "PA-GF", "PA", "PC-CF", "PC", "PVA", "BVOH", "HIPS", "PVB", "PP", "PEEK", "PEI", "EVA"]
SAME = {"NYLON": "PA", "POLYAMIDE": "PA", "PETGCF": "PETG-CF", "PLACF": "PLA-CF", "POLYCARBONATE": "PC", "FLEX": "TPU", "PET-G": "PETG"}
COLOURS = {             # teinte approchante quand le tableau ne donne qu'un mot
    "000000": "noir|black|noire", "FFFFFF": "blanc|white|blanche", "8E9089": "gris|grey|gray|grise", "C12E1F": "rouge|red", "0A2989": "bleu|blue|bleue", "00AE42": "vert|green|verte",
    "F4EE2A": "jaune|yellow", "FF6A13": "orange", "5E43B7": "violet|purple|violette|mauve", "F55A74": "rose|pink", "9D432C": "marron|brown|brun", "F7E6DE": "beige", "E4BD68": "or|gold|dore",
    "A6A9AA": "argent|silver|argente", "0086D6": "cyan", "EC008C": "magenta", "00B1B7": "turquoise|teal|sarcelle", "545454": "anthracite|charcoal", "847D48": "bronze", "B87333": "cuivre|copper",
    "9D2235": "bordeaux|burgundy", "FFF6D8": "creme|cream|ivoire|ivory", "56B7E6": "bleu ciel|sky blue|bleu clair|light blue", "042F56": "bleu marine|navy|navy blue|bleu fonce|dark blue",
    "164B35": "vert fonce|dark green", "BECF00": "vert clair|light green|lime|citron vert", "61707A": "titane|titanium|titan", "E8E8E8": "transparent|clear|translucide|naturel|natural",
}
YES, NO = {"oui", "yes", "x", "1", "vrai", "true", "o", "y"}, {"non", "no", "0", "faux", "false", "n", ""}


def plain(text) -> str:
    """Minuscules, sans accents ni ponctuation."""
    text = unicodedata.normalize("NFD", str(text)).encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9+]+", " ", text).strip()


def score(title: str, words: str) -> int:
    name = plain(re.sub(r"\(.*?\)", " ", title)) or plain(title)
    name = re.sub(r" (en )?(g|gr|grammes?|kg|eur|euros?)$", "", name)
    if not name:
        return 0
    best = 0
    for i, word in enumerate(words.split("|")):
        if name == word:
            best = max(best, 100 - i)
        elif len(word) > 3 and re.search(rf"\b{re.escape(word)}\b", name):
            best = max(best, 30 + len(word) - i)
    return best


def guess(titles: list[str]) -> dict[str, int]:
    """Champ → numéro de colonne ; une colonne ne sert qu'une fois."""
    pairs = sorted(((score(t, words), f, c) for f, (_, words) in FIELDS.items() for c, t in enumerate(titles)), key=lambda p: (-p[0], p[2]))
    found: dict[str, int] = {}
    for points, field, col in pairs:
        if points and field not in found and col not in found.values():
            found[field] = col
    return found


def open_table(name: str, raw: bytes) -> dict:
    """Choisit la feuille et la ligne de titres les plus parlantes."""
    best = None
    for title, rows in sheet.read(name, raw):
        if plain(title) in ("exemple", "aide"):         # feuilles du modèle
            continue
        for n, row in enumerate(rows[:15]):
            found = guess(row)
            if len(found) < 2 and not (len(found) == 1 and n == 0):
                continue
            rank = (len(found), len(rows) - n > 1)
            if best is None or rank > best[0]:
                best = (rank, title, rows, n, found)
        if best is None and rows:
            best = ((0, False), title, rows, -1, {})
    if best is None:
        raise ValueError("Ce tableau est vide.")
    _, title, rows, n, found = best
    body = [{"line": i + 1, "cells": r} for i, r in enumerate(rows) if i > n and any(r)]
    if not body:
        raise ValueError("Ce tableau n'a que des titres. Remplissez au moins une ligne.")
    heads = rows[n] if n >= 0 else [""] * len(rows[0])
    return {"sheet": title, "columns": [h or f"Colonne {sheet.letter(i)}" for i, h in enumerate(heads)], "map": found, "rows": body}


def amount(text: str):
    """(nombre, unité) ; None si ce n'est pas un nombre."""
    found = re.fullmatch(r"\s*([+-]?\d[\d\s\u00a0\u202f.,]*)\s*(kg|kilos?|g|gr|grammes?|%|€|eur|euros?)?\.?\s*", str(text).replace("€", " eur").replace("eur ", "eur"), re.I)
    if not found:
        return None
    digits = re.sub(r"\s", "", found[1]).rstrip(".,")
    if "," in digits and "." in digits:       # 1.234,50 ou 1,234.50 : le dernier signe est la virgule
        digits = digits.replace("," if digits.rfind(",") < digits.rfind(".") else ".", "")
    try:
        return float(digits.replace(",", ".")), (found[2] or "").lower()
    except ValueError:
        return None


class Intake:
    def __init__(self, db, catalog, products):
        self.db, self.catalog, self.products = db, catalog, products

    # ---------------------------------------------------------------- comprendre une ligne

    def _range(self, text: str):
        """Gamme Bambu citée dans un texte : (matière, variante, reste)."""
        name = " " + plain(text.replace("Bambu Lab", " ")) + " "
        for r, i in self.ranges:
            if f" {r} " in name:
                return i["material"], i["variant"], name.replace(f" {r} ", " ", 1).strip()
        return None

    @staticmethod
    def _material(text: str):
        """(matière, reste) : « PLA Silk » donne PLA et Silk, « PLA+ » donne PLA et Plus."""
        words = re.sub(r"\s*-\s*(?=(CF|GF|G)\b)", "-", text.strip(), flags=re.I)
        for known in [*MATERIALS, *SAME]:
            found = re.search(rf"(?<![A-Za-z0-9]){re.escape(known)}(?![A-Za-z0-9-])", words, re.I)
            if found:
                rest = (words[:found.start()] + " " + words[found.end():]).strip(" -_/,")
                return SAME.get(known, known), re.sub(r"\s+", " ", re.sub(r"^\+", "Plus ", rest)).strip()
        return None

    def _row(self, cells: dict, heads: dict, gross: bool = False) -> dict:
        v = {f: str(cells.get(f) or "").strip() for f in FIELDS}
        errors, notes = [], []

        def wrong(field, text):
            errors.append({"field": field, "text": text})
        said = " ".join(v[f] for f in ("color_code", "color_name", "label", "variant"))
        item = next((self.codes[c] for c in re.findall(r"(?<!\d)\d{5}(?!\d)", said) if c in self.codes), None)
        brand = "Bambu Lab" if re.search(r"\bbambu|\bbbl\b", f"{v['brand']} {'' if v['brand'] else v['label']}", re.I) else v["brand"]
        if item and brand not in ("", "Bambu Lab"):      # cinq chiffres d'une autre marque
            item = None
        material, variant, colour, left = v["material"], v["variant"], v["color_name"], ""
        if item:
            brand, material, variant, colour = "Bambu Lab", item["material"], item["variant"], item["name"]
        else:
            if not material and v["label"]:
                text = v["label"]
                for word in (v["brand"], "Bambu Lab", "Bambu"):
                    text = re.sub(rf"(?i)\b{re.escape(word)}\b", " ", text) if word else text
                material, left = text, "label"
            full = f"{material} {variant}".strip()
            known = self._range(full) if brand in ("", "Bambu Lab") else None
            if known and (brand or known[1]):
                material, variant, rest = known
                if left and not colour:
                    colour = rest
            else:
                parts = self._material(material)
                if parts:
                    material = parts[0]
                    if left:        # nom complet : ce qui suit la matière est la variante et la couleur, qu'on ne sait pas séparer
                        colour = colour or parts[1]
                    elif parts[1]:
                        variant = f"{parts[1]} {variant}".strip()
                elif left:
                    material = ""
                    wrong("material", f"Matière non reconnue dans « {v['label'][:60]} ».")
            if not material and not errors:
                wrong("material", "Indiquez la matière.")
        tint = item["colors"][0] if item else self._tint(v["color_code"], colour, material, variant, brand in ("", "Bambu Lab"))
        if isinstance(tint, dict):
            brand, colour, tint = "Bambu Lab", tint["name"], tint["colors"][0]
        elif tint is None:
            tint = "888888"
            notes.append("Couleur non reconnue, affichée en gris." if colour else "Couleur non indiquée, affichée en gris.")
        spool = {"brand": brand[:80], "material": material[:80], "variant": variant[:80], "color_name": colour[:80], "color_hex": tint, "location": v["location"][:80]}

        initial = self._weight(v["initial_g"], heads.get("initial_g", ""), 10)
        if v["initial_g"] and (initial is None or not 1 <= initial <= 100000):
            wrong("initial_g", f"Poids au départ incompris : « {v['initial_g'][:30]} ».")
        spool["initial_g"] = initial or 1000
        core = self._weight(v["core_g"], heads.get("core_g", ""), 0)
        if v["core_g"] and (core is None or not 0 <= core <= 100000):
            wrong("core_g", f"Poids de la bobine vide incompris : « {v['core_g'][:30]} ».")
        spool["core_g"] = default_core(spool) if core is None else core
        form = self._format(v["format"], heads.get("format", ""))
        remaining = None
        if v["remaining_g"]:
            number, light = amount(v["remaining_g"]), False
            if number and (number[1] == "%" or not number[1] and "%" in heads.get("remaining_g", "")):
                remaining = spool["initial_g"] * number[0] / 100
            else:       # « 0,4 » veut dire 400 g ; « 8 » seulement si le départ est aussi en kilos
                start = amount(v["initial_g"])
                remaining = self._weight(v["remaining_g"], heads.get("remaining_g", ""), 10 if start and start[0] <= 10 or number and number[0] % 1 else 0)
                if gross and remaining is not None and form != "refill":       # lu sur la balance, bobine comprise
                    remaining -= spool["core_g"]
                    light = remaining < 0
                    if spool["initial_g"] < remaining <= spool["initial_g"] * 1.05:      # une bobine neuve pèse souvent un peu plus
                        remaining = spool["initial_g"]
            if light:
                wrong("remaining_g", f"« {v['remaining_g'][:30]} » est inférieur au poids de la bobine vide ({spool['core_g']:g} g).")
            elif remaining is None or remaining < 0:
                wrong("remaining_g", f"Restant incompris : « {v['remaining_g'][:30]} ».")
            elif remaining > spool["initial_g"] + .5:
                wrong("remaining_g", f"Il reste {remaining:g} g pour {spool['initial_g']:g} g au départ.")
            else:
                remaining = round(remaining, 1)
        number = amount(v["count"]) if v["count"] else (1, "")
        count = int(number[0]) if number and number[0] % 1 == 0 and 0 <= number[0] <= 500 else None
        if count is None:
            wrong("count", f"Quantité incomprise : « {v['count'][:30]} ». Un nombre entier, 500 au plus.")
        elif count > 1 and remaining is not None and remaining < spool["initial_g"] - .5:
            wrong("remaining_g", f"{count} bobines entamées sur une seule ligne. Laissez le restant vide si elles sont neuves, ou mettez une ligne par bobine.")
        price = amount(v["price"]) if v["price"] else None
        if v["price"] and (not price or not 0 <= price[0] <= 100000):
            wrong("price", f"Prix incompris : « {v['price'][:30]} ».")
        spool["price"] = round(price[0], 2) if price else None
        spool["format"] = form
        if spool["format"] is None:
            spool["format"] = ""
            notes.append(f"Format non reconnu : « {v['format'][:30]} ».")
        spool["archived"] = int(plain(v["archived"]) in YES)
        return {"spool": spool, "remaining_g": remaining, "count": count or 0, "errors": errors, "notes": notes}

    @staticmethod
    def _weight(text: str, head: str, kilos: float):
        """Grammes. Sans unité, un nombre jusqu'à « kilos » est en kilogrammes."""
        number = amount(text) if text else None
        if not number or number[1] not in ("", "g", "gr", "gramme", "grammes", "kg", "kilo", "kilos"):
            return None
        unit = number[1] or ("kg" if re.search(r"\bkg\b", head, re.I) else "g" if re.search(r"\b(g|gr|grammes?)\b", head, re.I) else "")
        return round(number[0] * (1000 if unit.startswith("k") or not unit and 0 < number[0] <= kilos else 1), 2)

    @staticmethod
    def _format(text: str, head: str):
        name, title = plain(text), plain(head)
        if name in YES | NO and name:
            refill = bool(re.search("recharge|refill", title))
            spool = "bobine" in title or "spool" in title
            return ("refill" if name in YES else "spool") if refill else ("spool" if name in YES else "refill") if spool else None
        if re.search(r"recharge|refill|sans bobine", name):
            return "refill"
        return "spool" if re.search(r"bobine|spool|complet", name) else "" if not name else None

    def _tint(self, code: str, name: str, material: str, variant: str, bambu: bool):
        """Teinte RRGGBB, ou la fiche du catalogue Bambu Lab quand la gamme et le nom y sont."""
        want = plain(name)
        if bambu and want:
            same = [i for i in self.items if (i["material"], i["variant"]) == (material, variant) and want in (plain(i["name"]), plain(i.get("en", "")))]
            if len(same) == 1:
                return same[0]
        for text in (code, name):
            found = re.search(r"#([0-9a-f]{6})\b", text, re.I) or re.fullmatch(r"\s*([0-9a-f]{6})\s*", text, re.I)
            if found:
                return found[1].upper()
        if not want:
            return None
        exact = {i["colors"][0] for i in self.items if want in (plain(i["name"]), plain(i.get("en", "")))}
        words = [(len(w), h) for h, group in COLOURS.items() for w in group.split("|") if re.search(rf"\b{w}\b", want)]
        if want in {w for group in COLOURS.values() for w in group.split("|")} or len(exact) != 1:
            return max(words)[1] if words else None
        return exact.pop()

    # ---------------------------------------------------------------- tableau entier

    def check(self, heads: dict, rows: list[dict], gross: bool = False) -> list[dict]:
        """gross : les restants en grammes sont des poids lus sur la balance, bobine comprise, sauf pour les recharges."""
        self.items = self.catalog.current["items"]
        self.codes = {i["code"]: i for i in self.items}
        first = {}
        for i in self.items:
            first.setdefault(plain(i["range"]), i)
        self.ranges = sorted(first.items(), key=lambda r: -len(r[0]))
        stock: dict[tuple, int] = {}
        for s in self.db.spools():
            key = self._same(s, s["remaining_g"])
            stock[key] = stock.get(key, 0) + 1
        done = []
        for row in rows:
            r = self._row(row.get("cells") or {}, heads, gross)
            s = r["spool"]
            have = 0 if r["errors"] else stock.get(self._same(s, s["initial_g"] if r["remaining_g"] is None else r["remaining_g"]), 0)
            done.append({**r, "line": row.get("line"), "have": have})
        return done

    @staticmethod
    def _same(s: dict, remaining: float) -> tuple:
        return (*(plain(s[k]) for k in ("brand", "material", "variant", "color_name")), s["color_hex"], round(remaining))

    def save(self, heads: dict, rows: list[dict], gross: bool = False) -> int:
        """Enregistre toutes les lignes justes, ou aucune si l'une ne l'est pas."""
        checked = self.check(heads, rows, gross)
        if any(r["errors"] for r in checked):
            raise ValueError("Une ligne est encore à corriger.")
        total = sum(r["count"] for r in checked)
        if not 0 < total <= MOST:
            raise ValueError(f"Un import peut ajouter de 1 à {MOST} bobines, celui-ci en compte {total}.")
        with self.db:
            for r in checked:
                f = {**r["spool"], "created_at": now()}
                for _ in range(r["count"]):
                    spool_id = self.db.run(f"INSERT INTO spools ({', '.join(f)}) VALUES ({', '.join('?' * len(f))})", tuple(f.values())).lastrowid
                    if r["remaining_g"] is not None and r["remaining_g"] != f["initial_g"]:
                        self.db.run("INSERT INTO adjustments (spool_id, delta_g, created_at) VALUES (?, ?, ?)", (spool_id, r["remaining_g"] - f["initial_g"], now()))
                if r["count"]:
                    self.products.learn({**f, "tag": None})
        return total


def template() -> bytes:
    head = ["Marque", "Matière", "Variante", "Couleur", "Code couleur Bambu", "Poids au départ (g)", "Restant (g)", "Quantité", "Format", "Prix d'une bobine (€)", "Rangement"]
    widths = [16, 12, 16, 22, 20, 20, 13, 11, 14, 22, 20]
    lists = {1: ["PLA", "PLA-CF", "PETG", "PETG-CF", "TPU", "ABS", "ASA", "PC", "PA", "PVA"], 8: ["Avec bobine", "Recharge"]}
    return sheet.write([
        {"name": "Bobines", "rows": [head], "widths": widths, "lists": lists},
        {"name": "Exemple", "widths": widths, "rows": [
            head,
            ["Bambu Lab", "PLA", "Basic", "Noir", "", 1000, "", 6, "Recharge", 16.99, "Étagère 1"],
            ["Bambu Lab", "", "", "", 10300, 1000, 420, 1, "Avec bobine", 21.99, "Boîte 3"],
            ["R3D", "PETG", "", "Bleu", "", 1000, "80 %", 1, "", 13.5, ""]]},
        {"name": "Aide", "widths": [28, 95], "rows": [
            ["Colonne", "Comment la remplir"],
            ["Où écrire", "Dans la feuille « Bobines », une ligne par filament. La feuille « Exemple » n'est jamais importée."],
            ["Matière", "La seule colonne obligatoire, sauf si vous donnez le code couleur Bambu."],
            ["Code couleur Bambu", "Les 5 chiffres de l'étiquette. Il suffit à lui seul : la matière et la couleur sont remplies toutes seules."],
            ["Poids au départ (g)", "Vide pour 1000 g."],
            ["Restant (g)", "Vide pour une bobine neuve. En grammes ou en pourcentage, par exemple 80 %."],
            ["Quantité", "Vide pour 1. Pour des bobines entamées, mettez une ligne par bobine."],
            ["Prix d'une bobine (€)", "Le prix d'une seule bobine, pas du lot."]]},
    ])
