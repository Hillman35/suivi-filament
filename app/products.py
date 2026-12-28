"""Catalogue « Autres marques » : les références non Bambu Lab de la personne. Une bobine d'une autre marque ajoutée
au stock y entre d'office. Une référence et ses bobines ont la même marque, matière et couleur : c'est ce qui les relie."""
from __future__ import annotations

from .db import now

IDENTITY = ("brand", "material", "variant", "color_name", "color_hex")
FIELDS = (*IDENTITY, "initial_g", "core_g", "price")
BAMBU_CORE = 211        # Bambu Reusable Spool, poids mesuré ; la boutique annonce 250 g
OTHER_CORE = 250


def identity(row: dict) -> tuple:
    return tuple(str(row[k]).strip().casefold() for k in IDENTITY)


def is_bambu(row: dict) -> bool:
    return bool(row.get("tag")) or "bambu" in row["brand"].lower()


def default_core(row: dict) -> int:
    """Poids d'une bobine vide, quand la personne ne l'a pas donné."""
    return BAMBU_CORE if is_bambu({"brand": "", **row}) else OTHER_CORE


def correct_cores(db):
    """Avant la 1.46.1, une bobine Bambu Lab vide comptait 250 g d'office. Un poids saisi à la main est gardé.
    Une seule fois : 250 g saisi ensuite est un choix de la personne. Le filament restant ne change pas."""
    with db:
        for table, bambu in (("spools", "brand LIKE '%bambu%' OR COALESCE(tag, '') != ''"), ("barcodes", "brand LIKE '%bambu%'")):
            db.run(f"UPDATE {table} SET core_g = ? WHERE core_g = 250 AND ({bambu})", (BAMBU_CORE,))
        db.run("INSERT OR REPLACE INTO settings VALUES ('cores_ready', '1')")


class Products:
    def __init__(self, db):
        self.db = db
        if not db.one("SELECT 1 FROM settings WHERE key = 'products_ready'"):       # avant la 1.33
            self.gather()
        if not db.one("SELECT 1 FROM settings WHERE key = 'cores_ready'"):          # avant la 1.46.1
            correct_cores(db)

    def gather(self):
        """Reprend les références des bobines déjà enregistrées."""
        with self.db:
            for spool in self.db.all("SELECT * FROM spools ORDER BY id"):
                self.learn(spool)
            self.db.run("INSERT OR REPLACE INTO settings VALUES ('products_ready', '1')")

    def _all(self) -> list[dict]:
        return self.db.all("SELECT * FROM products")

    def _spools(self, key: tuple) -> list[dict]:
        return [s for s in self.db.spools() if not is_bambu(s) and identity(s) == key]

    def view(self) -> list[dict]:
        """Références, avec les bobines en stock. Triées par marque, matière puis couleur."""
        stock = {}
        for s in self.db.spools():
            if not s["archived"] and not is_bambu(s):
                have = stock.setdefault(identity(s), {"count": 0, "grams": 0})
                have["count"] += 1
                have["grams"] += max(s["remaining_g"], 0)
        rows = [{**p, **stock.get(identity(p), {"count": 0, "grams": 0})} for p in self._all()]
        return sorted(rows, key=lambda p: (not p["brand"], *identity(p)))

    def learn(self, spool: dict):
        if not is_bambu(spool) and not any(identity(p) == identity(spool) for p in self._all()):
            self._insert({k: spool[k] for k in FIELDS})

    def _insert(self, fields: dict) -> int:
        fields = {**fields, "created_at": now()}
        return self.db.run(f"INSERT INTO products ({', '.join(fields)}) VALUES ({', '.join('?' * len(fields))})", tuple(fields.values())).lastrowid

    def _checked(self, fields: dict, but: int = 0) -> dict:
        fields = {"variant": "", "color_name": "", "color_hex": "888888", "core_g": OTHER_CORE, "price": None, **{k: v for k, v in fields.items() if k in FIELDS}}
        if not fields.get("brand"):
            raise ValueError("Indiquez la marque.")
        if is_bambu(fields):
            raise ValueError("Les filaments Bambu Lab sont dans l'onglet Catalogue Bambu Lab.")
        if any(identity(p) == identity(fields) and p["id"] != but for p in self._all()):
            raise ValueError("Cette référence existe déjà.")
        return fields

    def add(self, fields: dict) -> int:
        with self.db:
            return self._insert(self._checked(fields))

    def edit(self, product: dict, fields: dict) -> int:
        """Corrige une référence, et l'identité de ses bobines pour qu'elles y restent reliées. Renvoie leur nombre."""
        with self.db:
            fields = self._checked({**product, **fields}, but=product["id"])
            spools = self._spools(identity(product))
            minimums = [m for m in self.db.all("SELECT * FROM minimums") if identity(m) == identity(product)]
            for table, rows, keys in (("spools", spools, IDENTITY), ("minimums", minimums, IDENTITY), ("products", [product], FIELDS)):
                for row in rows:
                    self.db.run(f"UPDATE {table} SET {', '.join(k + ' = ?' for k in keys)} WHERE id = ?", (*(fields[k] for k in keys), row["id"]))
            return len(spools)

    def stock(self, product: dict) -> int:
        """Ajoute au stock une bobine neuve de cette référence."""
        fields = {**{k: product[k] for k in FIELDS}, "created_at": now()}
        return self.db.run(f"INSERT INTO spools ({', '.join(fields)}) VALUES ({', '.join('?' * len(fields))})", tuple(fields.values())).lastrowid
