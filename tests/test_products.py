"""Catalogue « Autres marques »."""
import json

import pytest

from app import backup
from app.db import DB
from app.products import Products
from app.web import create_app
from tests.test_tracker import FakePrinter, env  # noqa: F401

R3D = {"brand": "R3D", "material": "PETG", "variant": "", "color_name": "Bleu", "color_hex": "#0a2989", "initial_g": "1000", "price": "14,90"}


@pytest.fixture
def app(env):  # noqa: F811
    db, t, *_ = env
    return db, create_app(db, t, FakePrinter()).test_client()


def refs(c):
    return [(p["brand"], p["material"], p["color_name"], p["count"]) for p in c.get("/api/products").json]


def test_catalogue(app):
    db, c = app
    db.run("DELETE FROM spools"), db.run("DELETE FROM products")
    r = c.post("/api/products", json=R3D)
    assert r.status_code == 201 and refs(c) == [("R3D", "PETG", "Bleu", 0)]
    one = r.json["id"]
    assert c.post("/api/products", json={**R3D, "brand": " r3d "}).status_code == 400                          # déjà là
    assert c.post("/api/products", json={**R3D, "brand": ""}).status_code == c.post("/api/products", json={**R3D, "brand": "Bambu Lab"}).status_code == 400
    s = c.post(f"/api/products/{one}/stock", json={}).json
    assert (s["brand"], s["color_hex"], s["remaining_g"], s["price"]) == ("R3D", "0A2989", 1000, 14.9)
    c.post(f"/api/products/{one}/stock", json={})
    assert refs(c)[0][3] == 2 and c.get("/api/products").json[0]["grams"] == 2000
    # corriger la référence corrige ses bobines, sans toucher aux autres
    c.post("/api/spools", json={"brand": "eSUN", "material": "PLA", "color_name": "Noir", "color_hex": "000000", "initial_g": 1000})
    c.post("/api/spools", json={"brand": "Bambu Lab", "material": "PLA", "variant": "Basic", "color_name": "Noir", "color_hex": "000000", "initial_g": 1000})
    assert refs(c) == [("eSUN", "PLA", "Noir", 1), ("R3D", "PETG", "Bleu", 2)]                                  # Bambu n'entre pas ici
    assert c.patch(f"/api/products/{one}", json={"color_name": "Bleu nuit", "price": ""}).json == {"spools": 2}
    assert [s["color_name"] for s in db.spools() if s["brand"] == "R3D"] == ["Bleu nuit"] * 2 and refs(c)[1] == ("R3D", "PETG", "Bleu nuit", 2)
    assert c.patch(f"/api/products/{one}", json={"brand": "esun", "material": "PLA", "color_name": "noir", "color_hex": "000000"}).status_code == 400
    # une référence supprimée ne touche pas au stock et ne revient pas quand on modifie autre chose
    c.delete(f"/api/products/{one}", json={})
    c.patch(f"/api/spools/{s['id']}", json={"brand": "R3D", "location": "Étagère"})
    assert len(refs(c)) == 1 and len(db.spools()) == 4
    c.patch(f"/api/spools/{s['id']}", json={"color_name": "Bleu ciel"})
    assert ("R3D", "PETG", "Bleu ciel", 1) in refs(c)
    assert c.post("/api/products/999/stock", json={}).status_code == 404


def test_old_stock_and_backup(tmp_path):
    db = DB(str(tmp_path / "a.db"))
    add = "INSERT INTO spools (brand, material, color_name, color_hex, initial_g, created_at) VALUES (?, 'PLA', ?, '112233', 1000, 1)"
    for brand, name in (("R3D", "Gris"), ("R3D", "Gris"), ("Bambu Lab", "Gris"), ("", "Vert")):
        db.run(add, (brand, name))
    p = Products(db)
    assert [(x["brand"], x["color_name"], x["count"]) for x in p.view()] == [("R3D", "Gris", 2), ("", "Vert", 1)]
    db.run("DELETE FROM products")
    assert Products(db).view() == []                                  # repris une seule fois
    old = json.loads(json.dumps(backup.dump(db)))
    p.add({"brand": "eSUN", "material": "PLA", "initial_g": 1000})
    new = json.loads(json.dumps(backup.dump(db)))
    del old["data"]["products"]
    backup.restore(db, old)
    assert len(p.view()) == 2                                         # sauvegarde d'avant la 1.33 : repris des bobines
    backup.restore(db, new)
    assert [x["brand"] for x in p.view()] == ["eSUN"]
    backup.purge(db, "spools")
    assert len(p.view()) == 1
    backup.purge(db, "all")
    assert p.view() == []
