"""Liste de courses : le nombre minimum de bobines voulu pour un filament, et ce qu'il manque pour l'atteindre.

Une bobine presque vide, sous la limite « bientôt vide » des réglages, ne compte pas : il est temps de la remplacer."""
from __future__ import annotations

from .db import DB
from .products import IDENTITY, identity, is_bambu

MOST = 50


class Shopping:
    def __init__(self, db: DB, catalog):
        self.db, self.catalog = db, catalog

    def _key(self, row: dict):
        """Une couleur Bambu est reconnue par son code, même si une bobine lue par l'imprimante est nommée autrement."""
        return self.catalog.code({"tag": None, **row}) or identity(row)

    def view(self, spools: list[dict]) -> list[dict]:
        low, stock = float(self.db.settings()["low_g"]), {}
        for s in spools:
            if not s["archived"]:
                have = stock.setdefault(self._key(s), [0, 0])
                have[s["remaining_g"] < low] += 1
        prices = {identity(p): p["price"] for p in self.db.all("SELECT * FROM products")}
        rows = []
        for m in self.db.all("SELECT * FROM minimums"):
            key = self._key(m)
            good, nearly = stock.get(key, (0, 0))
            rows.append({**m, "code": key if isinstance(key, str) else "", "bambu": is_bambu(m), "have": good, "nearly": nearly,
                         "missing": max(m["minimum"] - good, 0), "price": prices.get(identity(m))})
        return sorted(rows, key=lambda r: (not r["missing"], *identity(r)))

    def set(self, fields: dict, minimum: int) -> None:
        """Fixe le minimum d'un filament. Zéro : il quitte la liste."""
        if not 0 <= minimum <= MOST:
            raise ValueError(f"Minimum : entre 0 et {MOST} bobines.")
        row = {"brand": "", "variant": "", "color_name": "", "color_hex": "888888", **{k: v for k, v in fields.items() if k in IDENTITY}}
        with self.db:
            for m in self.db.all("SELECT * FROM minimums"):
                if self._key(m) == self._key(row):
                    self.db.run("DELETE FROM minimums WHERE id = ?", (m["id"],))
            if minimum:
                row.update(minimum=minimum, format=fields.get("format") or "")
                self.db.run(f"INSERT INTO minimums ({', '.join(row)}) VALUES ({', '.join('?' * len(row))})", tuple(row.values()))
