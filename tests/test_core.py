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


def test_table_weighed(app):
    """Restants lus sur la balance : la bobine vide est retirée, sauf pour une recharge ou un pourcentage."""
    db, c = app
    line = lambda brand, left, form="", core="": {"cells": {"brand": brand, "material": "PLA", "remaining_g": left, "format": form, "core_g": core}}      # noqa: E731
    rows = [line("Bambu Lab", "711", "Avec bobine"), line("R3D", "750"), line("Bambu Lab", "400", "Recharge"), line("Bambu Lab", "80 %"),
            line("Bambu Lab", "1225"), line("R3D", "0,68 kg", "", "180"), line("Bambu Lab", "")]
    table = {"heads": {"format": "Format"}, "rows": rows}
    left = lambda **more: [r["remaining_g"] for r in c.post("/api/intake/check", json={**table, **more}).json["rows"]]      # noqa: E731
    assert left(gross=True) == [500, 500, 400, 800, 1000, 500, None]
    assert left()[:4] == [711, 750, 400, 800]
    bad = c.post("/api/intake/check", json={"heads": {}, "rows": [line("Bambu Lab", "150")], "gross": True}).json["rows"][0]
    assert "inférieur au poids de la bobine vide" in bad["errors"][0]["text"]
    assert c.post("/api/intake/save", json={**table, "gross": True}).status_code == 201
    assert [s["remaining_g"] for s in db.spools() if s["brand"] == "R3D"] == [500, 500]
