"""Poids de la bobine vide : 211 g pour Bambu Lab, 250 g pour les autres marques."""
import pytest

from app import backup
from app.products import Products
from app.web import create_app
from tests.test_tracker import FakePrinter, env  # noqa: F401


@pytest.fixture
def app(env):  # noqa: F811
    db, t, *_ = env
    return db, create_app(db, t, FakePrinter()).test_client()


def new(c, **more):
    return c.post("/api/spools", json={"brand": "Bambu Lab", "material": "PLA", "initial_g": 1000, **more}).json


def test_default(app):
    _, c = app
    assert new(c)["core_g"] == 211 and new(c, brand="R3D")["core_g"] == 250
    assert new(c, core_g=180)["core_g"] == 180 and new(c, core_g=250)["core_g"] == 250
    table = {"heads": {"brand": "Marque", "material": "Matière", "core_g": "Bobine vide"}, "rows": [
        {"cells": {"brand": brand, "material": "PLA", "core_g": core}} for brand, core in (("Bambu Lab", ""), ("R3D", ""), ("Bambu Lab", "230"))]}
    assert [r["spool"]["core_g"] for r in c.post("/api/intake/check", json=table).json["rows"]] == [211, 250, 230]


def cores(db):
    return [s["core_g"] for s in db.all("SELECT core_g FROM spools ORDER BY id")][-4:]


def test_older_spools(app):
    db, c = app
    first = new(c, core_g=250, remaining_g=400, barcode="4006381333931")
    new(c, core_g=230), new(c, brand="R3D", core_g=250), new(c, brand="", tag="ABC123", core_g=250)
    db.run("DELETE FROM settings WHERE key = 'cores_ready'")
    old = backup.dump(db)
    Products(db)
    assert cores(db) == [211, 230, 250, 211] and db.spool(first["id"])["remaining_g"] == 400
    assert db.one("SELECT core_g FROM barcodes")["core_g"] == 211
    c.patch(f"/api/spools/{first['id']}", json={"core_g": 250})      # choisi après la mise à jour : gardé
    Products(db)
    backup.restore(db, backup.dump(db))
    assert cores(db)[0] == 250
    backup.restore(db, old)      # sauvegarde d'avant la 1.46.1
    assert cores(db) == [211, 230, 250, 211]
