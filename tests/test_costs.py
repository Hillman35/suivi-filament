"""Coût des impressions."""
import pytest

from app import care, costs
from app.web import create_app
from tests.test_tracker import FakePrinter, data, env, full, start  # noqa: F401


@pytest.fixture
def app(env):  # noqa: F811
    db, t, (blue, red, _), _ = env
    return db, t, blue, red, create_app(db, t, FakePrinter()).test_client()


def add_print(db, status="done", hours=2, usages=()):
    pid = db.run("INSERT INTO prints (name, started_at, ended_at, status) VALUES ('x', 1000, ?, ?)", (1000 + hours * 3600, status)).lastrowid
    for material, used, spool in usages:
        db.run("INSERT INTO usages (print_id, material, used_g, spool_id) VALUES (?, ?, ?, ?)", (pid, material, used, spool))


def cost(c):
    return c.get("/api/prints").json["prints"][0]["cost"]


def test_cost(app):
    db, t, blue, red, c = app
    db.run("UPDATE spools SET price = 20 WHERE id = ?", (blue,))
    add_print(db, usages=[("PLA", 50, blue)])
    assert cost(c) == {"filament": 1.0, "power": round(2 * .095 * .2001, 4), "unpriced_g": 0, "total": round(1 + 2 * .095 * .2001, 4)}
    add_print(db, usages=[("PLA", 50, blue), ("ABS", 30, red), ("PLA", 5, None)])
    assert cost(c)["unpriced_g"] == 35 and cost(c)["power"] == round(2 * .2 * .2001, 4)          # le plus gourmand des deux
    c.put("/api/settings", json={"kwh": "0,25", "watts": "120"})
    assert cost(c)["power"] == round(2 * .12 * .25, 4)
    c.put("/api/settings", json={"kwh": "", "watts": ""})
    s = c.get("/api/settings").json["costs"]
    assert (s["kwh"], s["watts"], s["like"], s["measured"]["PLA"]) == (.2001, None, "", 95) and "kwh" not in c.get("/api/settings").json
    for bad in ({"kwh": "x"}, {"kwh": 20}, {"watts": -1}):
        assert c.put("/api/settings", json=bad).status_code == 400
    # une fin non observée ne dit rien de la durée, ni pour le coût ni pour le carnet d'entretien
    add_print(db, "unknown", 100, [("PLA", 50, blue)])
    assert cost(c)["power"] is None and cost(c)["total"] == 1
    add_print(db, "manual", 0, [("PLA", 50, blue)])
    assert cost(c)["power"] is None
    assert sum(w[1] for w in care.prints(db)) == 4


def test_live(app):
    db, t, blue, red, c = app
    db.run("UPDATE spools SET price = 20 WHERE id = ?", (blue,))
    t.handle(full())
    db.assign_slot(0, blue)
    t.handle(start("Vase", [0]))
    t.handle({"gcode_state": "RUNNING", "subtask_name": "Vase", "subtask_id": "7"})
    t.set_file_data(1, data((1, "0A2989", 100)))
    t.handle({"mc_remaining_time": 60})
    a = c.get("/api/state").json["active"]["cost"]
    assert a["filament"] == 2 and abs(a["power"] - .095 * .2001) < .001


def test_watts():
    assert costs.watts("A1", ["PETG"]) == 95 and costs.watts("A1 mini", ["PETG"]) == 75 and costs.watts("A1 mini", ["ABS"]) == 80
    assert costs.watts("H2D", ["ABS"]) == 395 and costs.watts("P2S", ["PLA", "ASA"]) == 140 and costs.watts("", []) == 95
    assert [costs.family(m) for m in ("PLA-CF", "PETG-CF", "PET-CF", "PA6-GF", "PCTG", "ASA-AERO", "TPU", "PVA")] == ["PLA", "PETG", "PC", "PC", "PETG", "ABS", "PLA", "PLA"]
    from app.models import _TABLE
    assert all(m in costs.WATTS or m in costs.CLOSE for m in _TABLE)


def test_shop_price():
    offer = lambda refill, price, weight="1kg", currency="EUR": {"refill": refill, "price": price, "weight": weight, "currency": currency}      # noqa: E731
    offers = [offer(True, 17), offer(False, 20), offer(False, 12, "0.5kg")]
    spool = {"initial_g": 1000, "format": ""}
    assert costs.shop_price(offers, spool) == 20 and costs.shop_price(offers, {**spool, "format": "refill"}) == 17
    assert costs.shop_price(offers, {**spool, "initial_g": 500}) == 12 and costs.shop_price(offers, {**spool, "initial_g": 750}) is None
    assert costs.shop_price([offer(None, 30)], spool) == 30 and costs.shop_price([offer(None, 30)], {**spool, "format": "refill"}) is None
    assert [costs.weight(t) for t in ("1kg", "0.5 kg", "750g", "")] == [1000, 500, 750, None]


def test_fill(app, monkeypatch):
    db, t, blue, red, c = app
    db.run("DELETE FROM spools")
    black = {"brand": "Bambu Lab", "material": "PLA", "variant": "Basic", "color_name": "Noir", "color_hex": "000000", "initial_g": 1000}
    c.post("/api/spools", json=black), c.post("/api/spools", json={**black, "price": 12}), c.post("/api/spools", json={**black, "brand": "R3D"})
    monkeypatch.setattr("app.shop.Shop.offers", lambda self, items, *a: {i["code"]: {"offers": [{"refill": False, "price": 19.99, "weight": "1kg", "currency": "EUR"}]} for i in items})
    assert c.get("/api/settings").json["costs"]["unpriced"] == 1
    assert c.post("/api/prices", json={}).json == {"done": 1, "left": 0}
    assert sorted((s["brand"], s["price"]) for s in db.spools() if s["price"]) == [("Bambu Lab", 12), ("Bambu Lab", 19.99)]
    assert "Filament (€)" in c.get("/api/export/impressions.csv").get_data(as_text=True)
