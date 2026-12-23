"""Sauvegarde et restauration de toutes les données dans un fichier JSON, sans le code d'accès."""
from __future__ import annotations

from .db import now

TABLES = ("spools", "adjustments", "slots", "prints", "usages", "barcodes")   # dans l'ordre des dépendances


def dump(db) -> dict:
    with db:
        data = {t: db.all(f"SELECT * FROM {t}") for t in TABLES}
        data["settings"] = [r for r in db.all("SELECT * FROM settings") if r["key"] not in ("access_code", "control_key", "mode")]
    return {"application": "suivi-filament", "format": 1, "date": now(), "data": data}


def restore(db, backup: dict) -> int:
    """Remplace tout le contenu, ou ne change rien si le fichier est invalide."""
    if backup.get("application") != "suivi-filament" or backup.get("format") != 1:
        raise ValueError("Ce fichier n'est pas une sauvegarde de Suivi filament.")
    data = backup.get("data")
    with db:
        projects = {p["id"] for p in db.all("SELECT id FROM projects")}      # restent sur le NAS, hors sauvegarde
        for table in reversed(TABLES):
            db.run(f"DELETE FROM {table}")
        for table in TABLES:
            known = {r["name"] for r in db.all(f"PRAGMA table_info({table})")}
            for row in data.get(table, []) if table == "barcodes" else data[table]:   # absents des sauvegardes d'avant la 1.10
                row = {k: v for k, v in row.items() if k in known}
                if table == "prints":
                    if row.get("project_id") not in projects:
                        row.update(project_id=None, project_set=0)
                    row["has_cover"] = 0          # les images ne sont pas dans la sauvegarde
                    if row.get("ended_at") is None:
                        row.update(ended_at=row["started_at"], status="unknown")
                db.run(f"INSERT INTO {table} ({', '.join(row)}) VALUES ({', '.join('?' * len(row))})", tuple(row.values()))
        keys = {"low_g", "scanner", "files_gb"}
        if not db.settings()["access_code"]:    # sinon un fichier piégé enverrait le code d'accès à une autre adresse
            keys |= {"host", "serial", "verify_tls"}
        db.set_settings({r["key"]: r["value"] for r in data.get("settings", []) if r["key"] in keys})
    return len(data["spools"])
