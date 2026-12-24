"""Statistiques, séchage noté et humidité envoyée par l'AMS."""
import json
import time

import pytest

from app import backup, stats
from app.db import DB
from app.web import create_app
from tests.test_tracker import FakePrinter, env, full  # noqa: F401


@pytest.fixture
def app(env):  # noqa: F811
    db, t, *_ = env
    db.run("DELETE FROM spools")
    c = create_app(db, t, FakePrinter()).test_client()
    c.post("/api/spools", json={"brand": "Bambu Lab", "material": "PETG", "variant": "HF", "color_name": "Noir", "color_hex": "000000", "initial_g": 1000, "price": 20})
    return db, t, c, db.spools()[0]["id"]


def when(*day):
    return int(time.mktime((*day, 12, 0, 0, 0, 0, -1)))


def add(db, end, grams, status="done", spool=None, hours=2):
    pid = db.run("INSERT INTO prints (name, started_at, ended_at, status) VALUES ('x', ?, ?, ?)", (end - hours * 3600, end, status)).lastrowid
    db.run("INSERT INTO usages (print_id, material, color_hex, used_g, spool_id) VALUES (?, 'PLA', 'FFFFFF', ?, ?)", (pid, grams, spool))


def test_months():
    assert stats.months(when(2026, 11, 30), when(2027, 2, 1)) == ["2026-11", "2026-12", "2027-01", "2027-02"]
    assert time.localtime(stats.since(12, when(2026, 12, 24)))[:3] == (2026, 1, 1)
    assert time.localtime(stats.since(1, when(2026, 12, 24)))[:3] == (2026, 12, 1)
    assert time.localtime(stats.since(3, when(2027, 1, 5)))[:3] == (2026, 11, 1)


def test_stats(app):
    db, _, c, spool = app
    empty = c.get("/api/stats?months=0").json
    assert empty["filaments"] == [] and len(empty["months"]) == 1 and empty["total"]["done"] == 0
    at = int(time.time())
    old = stats.since(4, at) + 86400
    add(db, at, 100, spool=spool), add(db, at, 50, "failed", spool=spool), add(db, at, 10, "unknown", hours=400), add(db, at, 5, "manual", spool=spool)
    add(db, old, 1000, spool=spool)
    s = c.get("/api/stats?months=3").json
    assert len(s["months"]) == 3 and [m["grams"] for m in s["months"]] == [0, 0, 165]
    t = s["total"]
    assert (t["done"], t["failed"], t["unknown"], t["lost"], t["unpriced_g"]) == (1, 1, 1, 50, 10) and t["hours"] == 4      # fin non observée : durée inconnue
    assert [(f["material"], f["grams"], f["prints"], f["known"]) for f in s["filaments"]] == [("PETG", 155, 3, True), ("PLA", 10, 1, False)]
    s = c.get("/api/stats?months=0").json
    assert len(s["months"]) == 4 and s["months"][0]["grams"] == 1000 and s["filaments"][0]["grams"] == 1155
    assert len(c.get("/api/stats").json["months"]) == 4


def test_dried(app, tmp_path):
    db, _, c, spool = app
    url, seen = f"/api/spools/{spool}", lambda: c.get("/api/state").json["spools"][0]["dried_at"]
    assert seen() is None
    assert c.patch(url, json={"dried": "2026-11-02"}).status_code == 200
    assert time.localtime(seen())[:3] == (2026, 11, 2)
    assert c.patch(url, json={"dried": "2999-01-01"}).status_code == c.patch(url, json={"dried": "hier"}).status_code == 400
    c.put("/api/settings", json={"dry_days": "30"})
    assert c.get("/api/state").json["dry_days"] == 30 and c.put("/api/settings", json={"dry_days": -1}).status_code == 400
    saved = json.loads(json.dumps(backup.dump(db)))
    new = DB(str(tmp_path / "n.db"))
    backup.restore(new, saved)
    assert new.spools()[0]["dried_at"] == seen() and new.settings()["dry_days"] == "30"
    for s in saved["data"]["spools"]:      # sauvegarde d'avant la 1.43
        del s["dried_at"]
    backup.restore(new, saved)
    assert new.spools()[0]["dried_at"] is None
    c.patch(url, json={"dried": ""})
    assert seen() is None


def test_air(app):
    _, t, *_ = app
    t.handle(full())
    air = lambda: t.view()["units"][0]["air"]      # noqa: E731
    assert air() == {}
    t.handle({"ams": {"ams": [{"id": "0", "humidity": "3", "humidity_raw": "27", "dry_time": 90}]}})
    t.handle({"ams": {"ams": [{"id": "0", "humidity": "0", "humidity_raw": "0"}]}})      # valeurs absurdes : ignorées
    assert air() == {"level": 3, "percent": 27, "dry_min": 90}
    t.handle({"ams": {"ams": [{"id": "0", "zone_info": [{"humidity": "4", "humidity_raw": "27", "dry_time": 0}, {"humidity": "2", "humidity_raw": "41", "dry_time": 0}]}]}})
    assert air() == {"level": 2, "percent": 41, "dry_min": 0}
    t.reset()
    t.handle(full())
    assert air() == {}
