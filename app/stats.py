"""Statistiques : consommation par mois, filaments les plus utilisés, impressions réussies ou non."""
from __future__ import annotations

import time

from .care import duration
from .products import IDENTITY


def months(first: int, last: int) -> list[str]:
    """Tous les mois de first à last, même ceux sans impression."""
    a, b = time.localtime(first), time.localtime(last)
    span = range(a.tm_year * 12 + a.tm_mon - 1, b.tm_year * 12 + b.tm_mon)
    return [f"{n // 12}-{n % 12 + 1:02d}" for n in span]


def since(count: int, at: int) -> int:
    """Début du premier des « count » derniers mois, mois en cours compris."""
    t = time.localtime(at)
    n = t.tm_year * 12 + t.tm_mon - count
    return int(time.mktime((n // 12, n % 12 + 1, 1, 0, 0, 0, 0, 0, -1)))


def view(prints: list[dict], spools: dict, at: int, start: int) -> dict:
    """prints : terminées depuis « start », avec « usages » et « cost ». Le filament et le résultat comptent dans le mois de la fin."""
    rows = {m: {"month": m, "grams": 0.0, "cost": 0.0, "done": 0, "failed": 0, "unknown": 0} for m in months(min(start, at), at)}
    used, total = {}, {"grams": 0.0, "lost": 0.0, "cost": 0.0, "unpriced_g": 0.0, "hours": 0.0, "done": 0, "failed": 0, "unknown": 0}
    for p in prints:
        row = rows.get(time.strftime("%Y-%m", time.localtime(p["ended_at"])))
        if row is None:      # horloge de la machine reculée depuis
            continue
        grams = sum(u["used_g"] for u in p["usages"])
        for box in (row, total):
            box["grams"] += grams
            box["cost"] += p["cost"]["total"]
            if p["status"] in ("done", "failed", "unknown"):      # un ajout manuel n'est pas une impression suivie
                box[p["status"]] += 1
        total["unpriced_g"] += p["cost"]["unpriced_g"]
        if p["status"] != "manual":
            total["hours"] += duration(p) / 3600
        if p["status"] == "failed":
            total["lost"] += grams
        for u in p["usages"]:
            s = spools.get(u["spool_id"])
            key = tuple(s[k] if s else {"material": u["material"], "color_hex": u["color_hex"]}.get(k, "") for k in IDENTITY)
            f = used.setdefault(key, {**dict(zip(IDENTITY, key)), "known": bool(s), "grams": 0.0, "prints": set()})
            f["grams"] += u["used_g"]
            f["prints"].add(p["id"])
    filaments = sorted(({**f, "prints": len(f["prints"])} for f in used.values() if f["grams"] > 0), key=lambda f: -f["grams"])
    return {"months": list(rows.values()), "filaments": filaments, "total": total}
