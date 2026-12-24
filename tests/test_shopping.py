"""Liste de courses et ajout de plusieurs bobines."""
import json

import pytest

from app import backup
from app.db import DB
from app.web import create_app
from tests.test_tracker import FakePrinter, env  # noqa: F401

BLACK = {"brand": "Bambu Lab", "material": "PLA", "variant": "Basic", "color_name": "Noir", "color_hex": "000000"}
R3D = {"brand": "R3D", "material": "PETG", "variant": "", "color_name": "Bleu", "color_hex": "0A2989"}


@pytest.fixture
def app(env):  # noqa: F811
    db, t, *_ = env
    db.run("DELETE FROM spools"), db.run("DELETE FROM products")
    return db, create_app(db, t, FakePrinter()).test_client()


def rows(c):
    return [(m["brand"], m["code"], m["have"], m["nearly"], m["missing"]) for m in c.get("/api/state").json["shopping"]]


def add(c, fields, **more):
    return c.post("/api/spools", json={**fields, "initial_g": 1000, **more})


def test_minimum(app):
    db, c = app
    assert rows(c) == []
    assert c.post("/api/minimums", json={**BLACK, "minimum": 2, "format": "refill"}).status_code == 200
    assert rows(c) == [("Bambu Lab", "10101", 0, 0, 2)]
    add(c, BLACK), add(c, BLACK, remaining_g=90)
    assert rows(c) == [("Bambu Lab", "10101", 1, 1, 1)]                      # presque vide : à remplacer
    add(c, {**BLACK, "color_name": "", "brand": "Bambu Lab"})                 # lue par sa puce, sans nom : même code
    assert rows(c)[0][2:] == (2, 1, 0)
    c.post("/api/minimums", json={**BLACK, "minimum": 4})                    # remplace, sans doublon
    assert rows(c)[0][4] == 2 and len(rows(c)) == 1 and c.get("/api/state").json["shopping"][0]["format"] == ""
    first = db.spools()[0]["id"]
    c.patch(f"/api/spools/{first}", json={"archived": True})
    assert rows(c)[0][4] == 3
    c.post("/api/minimums", json={**BLACK, "minimum": 0})
    assert rows(c) == []
    for bad in ({**BLACK, "minimum": 99}, {**BLACK, "minimum": "x"}, {**BLACK, "minimum": 1, "material": ""}, {**BLACK}):
        assert c.post("/api/minimums", json=bad).status_code == 400


def test_other_brand_follows_its_reference(app):
    db, c = app
    ref = c.post("/api/products", json={**R3D, "initial_g": 1000, "price": 15}).json["id"]
    c.post("/api/minimums", json={**R3D, "minimum": 1})
    assert rows(c) == [("R3D", "", 0, 0, 1)] and c.get("/api/state").json["shopping"][0]["price"] == 15
    c.patch(f"/api/products/{ref}", json={"color_name": "Bleu nuit"})
    c.post(f"/api/products/{ref}/stock", json={})
    assert rows(c) == [("R3D", "", 1, 0, 0)]


def test_lot(app):
    db, c = app
    add(c, BLACK, count=3, price="50", slot=0)
    assert [s["price"] for s in db.spools()] == [16.67] * 3 and len(db.slots()) == 1
    add(c, R3D, count=1, price=20)
    assert db.spools()[-1]["price"] == 20 or 20 in [s["price"] for s in db.spools()]
    for bad in ({"count": 0.5}, {"count": 51}, {"count": 2, "remaining_g": 500}, {"count": 2, "tag": "ABCDEF"}):
        assert add(c, BLACK, **bad).status_code == 400, bad
    assert len(db.spools()) == 4


def test_backup(app, tmp_path):
    db, c = app
    c.post("/api/minimums", json={**BLACK, "minimum": 2})
    saved = json.loads(json.dumps(backup.dump(db)))
    new = DB(str(tmp_path / "n.db"))
    backup.restore(new, saved)
    assert new.one("SELECT minimum FROM minimums")["minimum"] == 2
    saved["data"].pop("minimums")
    backup.restore(new, saved)
    c.post("/api/purge", json={"what": "all", "confirm": "EFFACER"})
    assert new.all("SELECT * FROM minimums") == db.all("SELECT * FROM minimums") == []
