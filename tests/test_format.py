import sqlite3

import pytest

from app import backup
from app.db import DB
from app.web import create_app
from tests.test_tracker import FakePrinter, env  # noqa: F401


@pytest.fixture
def app(env):  # noqa: F811
    db, t, *_ = env
    return db, create_app(db, t, FakePrinter()).test_client()


NEW = {"brand": "Bambu Lab", "material": "PLA", "variant": "Basic", "color_name": "Noir", "color_hex": "000000", "initial_g": 1000}


def test_format(app):
    db, c = app
    s = c.post("/api/spools", json={**NEW, "format": "refill", "barcode": "4006381333931"}).json
    assert s["format"] == "refill" and c.post("/api/spools", json=NEW).json["format"] == ""
    assert c.post("/api/barcode", json={"barcode": "4006381333931"}).json["fields"]["format"] == "refill"     # le même code repropose le format
    assert c.patch(f"/api/spools/{s['id']}", json={"format": "spool"}).json["format"] == "spool"
    assert c.patch(f"/api/spools/{s['id']}", json={"format": "autre"}).status_code == 400
    saved = backup.dump(db)
    backup.restore(db, saved)
    assert db.spool(s["id"])["format"] == "spool"
    for row in saved["data"]["spools"] + saved["data"]["barcodes"]:      # sauvegarde d'avant la 1.37
        del row["format"]
    backup.restore(db, saved)
    assert db.spool(s["id"])["format"] == ""


def test_old_database(tmp_path):
    path = str(tmp_path / "a.db")
    DB(path).conn.close()
    old = sqlite3.connect(path)
    old.execute("INSERT INTO spools (material, initial_g, created_at) VALUES ('PLA', 1000, 1)")
    for table in ("spools", "barcodes"):
        old.execute(f"ALTER TABLE {table} DROP COLUMN format")
    old.commit(), old.close()
    assert DB(path).spools()[0]["format"] == ""
