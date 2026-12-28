"""Sauvegarde, restauration et purge de la base. La sauvegarde est un fichier JSON, sans le code d'accès, le même sur
toutes les machines : elle passe du NAS à Windows ou au Mac, et inversement."""
from __future__ import annotations

from .care import keep_wear
from .db import now
from .products import Products, correct_cores

TABLES = ("spools", "adjustments", "slots", "prints", "usages", "barcodes", "products", "minimums", "alerts", "care", "wear")   # dans l'ordre des dépendances

NEWER = ("barcodes", "products", "minimums", "alerts", "care", "wear")      # absentes des sauvegardes d'avant la 1.10, la 1.33, la 1.38 et la 1.40


def dump(db) -> dict:
    with db:
        data = {t: db.all(f"SELECT * FROM {t}") for t in TABLES}
        data["settings"] = [r for r in db.all("SELECT * FROM settings") if r["key"] not in ("access_code", "control_key", "mode", "scan_found", "products_ready")]
    return {"application": "suivi-filament", "format": 1, "date": now(), "data": data}


def restore(db, backup: dict) -> int:
    """Remplace tout le contenu, ou ne change rien si le fichier est invalide."""
    if backup.get("application") != "suivi-filament" or backup.get("format") != 1:
        raise ValueError("Ce fichier n'est pas une sauvegarde de MakerDesk.")
    data = backup.get("data")
    with db:
        projects = {p["id"] for p in db.all("SELECT id FROM projects")}      # restent sur le NAS, hors sauvegarde
        for table in reversed(TABLES):
            db.run(f"DELETE FROM {table}")
        for table in TABLES:
            known = {r["name"] for r in db.all(f"PRAGMA table_info({table})")}
            for row in data.get(table, []) if table in NEWER else data[table]:
                row = {k: v for k, v in row.items() if k in known}
                if table == "prints":
                    if row.get("project_id") not in projects:
                        row.update(project_id=None, project_set=0)
                    row["has_cover"] = 0          # les images ne sont pas dans la sauvegarde
                    if row.get("ended_at") is None:
                        row.update(ended_at=row["started_at"], status="unknown")
                if table == "alerts" and row.get("ended_at") is None:
                    row["ended_at"] = row["started_at"]
                db.run(f"INSERT INTO {table} ({', '.join(row)}) VALUES ({', '.join('?' * len(row))})", tuple(row.values()))
        if "products" not in data:
            Products(db).gather()
        if not any(r["key"] == "cores_ready" for r in data.get("settings", [])):      # sauvegarde d'avant la 1.46.1
            correct_cores(db)
        keys = {"low_g", "scanner", "files_gb", "care_hours", "kwh", "watts", "dry_days", "parts_ams", "parts_model"}
        if not db.settings()["access_code"]:    # sinon un fichier piégé enverrait le code d'accès à une autre adresse
            keys |= {"host", "serial", "verify_tls"}
        db.set_settings({"todo_from": "0", **{r["key"]: r["value"] for r in data.get("settings", []) if r["key"] in keys | {"todo_from"}}})
    return len(data["spools"])


PURGES = ("history", "spools", "all")


def purge(db, what: str) -> list[int]:
    """Efface l'historique, les bobines ou les deux. Les réglages restent, et l'impression en cours reste suivie.
    Renvoie les impressions effacées."""
    if what not in PURGES:
        raise ValueError("Choisissez ce qu'il faut effacer.")
    gone = []
    with db:
        if what in ("history", "all"):
            if what == "history":       # le poids restant tient compte des impressions : on garde ce qu'elles ont consommé
                for s in db.all("""SELECT u.spool_id id, SUM(u.used_g) grams FROM usages u JOIN prints p ON p.id = u.print_id
                                   WHERE p.ended_at IS NOT NULL AND u.spool_id IS NOT NULL GROUP BY u.spool_id"""):
                    if s["grams"]:
                        db.run("INSERT INTO adjustments (spool_id, delta_g, created_at) VALUES (?, ?, ?)", (s["id"], -s["grams"], now()))
                keep_wear(db)
            gone = [p["id"] for p in db.all("SELECT id FROM prints WHERE ended_at IS NOT NULL")]
            db.run("DELETE FROM usages WHERE print_id IN (SELECT id FROM prints WHERE ended_at IS NOT NULL)")
            db.run("DELETE FROM prints WHERE ended_at IS NOT NULL")
            db.run("DELETE FROM alerts WHERE ended_at IS NOT NULL")
        if what == "all":
            db.run("DELETE FROM care"), db.run("DELETE FROM wear"), db.run("DELETE FROM minimums")
        if what in ("spools", "all"):
            db.run("UPDATE usages SET spool_id = NULL")
            db.run("UPDATE prints SET slots_snapshot = '{}'")       # un numéro de bobine peut resservir
            for table in ("slots", "adjustments", "spools"):
                db.run(f"DELETE FROM {table}")
            db.set_settings({"todo_from": str(now())})
        if what == "all":
            db.run("UPDATE prints SET project_id = NULL, project_set = 0")
            db.run("DELETE FROM barcodes")
            db.run("DELETE FROM products")
            db.run("DELETE FROM projects WHERE file_key NOT IN (SELECT key FROM files WHERE pinned = 1)")      # rangés par la personne
    return gone
