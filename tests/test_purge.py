"""Purge, sauvegarde de sécurité et passage d'une sauvegarde d'une machine ou d'une version à l'autre."""
import json
import os

import pytest

from app import backup, safety
from app.db import DB
from app.web import create_app
from tests.test_tracker import FakePrinter, data, env, full, start  # noqa: F401


@pytest.fixture
def used(env, tmp_path):  # noqa: F811
    db, t, (blue, red, _), _ = env
    t.handle(full())
    db.assign_slot(0, blue), db.assign_slot(1, red)
    for n, percent in ((1, 100), (2, 50)):
        t.handle(start(f"Vase {n}", [0, 1]))
        t.handle({"gcode_state": "RUNNING", "subtask_name": f"Vase {n}", "subtask_id": str(n), "mc_percent": percent})
        t.set_file_data(n, data((1, "0A2989", 40), (2, "C12E1F", 10)))
        t.handle({"gcode_state": "FINISH" if percent == 100 else "FAILED"})
    db.run("INSERT INTO barcodes VALUES ('4006381333931', 'B', 'PLA', '', '', '000000', 1000, 250, NULL, '')")
    open(os.path.join(t.covers, "1.png"), "wb").close()
    c = create_app(db, t, FakePrinter()).test_client()

    def purge(what, confirm="effacer "):
        return c.post("/api/purge", json={"what": what, "confirm": confirm})
    return db, t, c, purge, blue


def left(db):
    return {s["id"]: s["remaining_g"] for s in db.spools()}


def test_history_keeps_weights(used):
    db, t, c, purge, blue = used
    before = left(db)
    assert before[blue] == 940
    assert purge("history", "").status_code == purge("rien").status_code == 400 and left(db) == before
    t.handle({"gcode_state": "RUNNING", "subtask_name": "En cours", "subtask_id": "9"})
    assert purge("history").status_code == 200
    assert left(db) == before and [p["name"] for p in db.all("SELECT name FROM prints")] == ["En cours"]
    assert t.current()["name"] == "En cours" and not os.path.exists(os.path.join(t.covers, "1.png")) and db.slots()[0] == blue


def test_spools_only(used):
    db, t, c, purge, _ = used
    t.handle(start("En cours", [0]))
    t.handle({"gcode_state": "RUNNING", "subtask_name": "En cours", "subtask_id": "9"})
    assert purge("spools").status_code == 200
    state = c.get("/api/state").json
    assert state["spools"] == [] and db.slots() == {} and state["todo"] == 0
    assert len(db.all("SELECT id FROM prints")) == 3 and len(db.all("SELECT * FROM barcodes")) == 1
    db.run("INSERT INTO spools (material, initial_g, created_at) VALUES ('PLA', 1000, 0)")      # reprend un ancien numéro
    t.set_file_data(3, data((1, "0A2989", 5)))
    assert db.one("SELECT spool_id FROM usages WHERE print_id = 3")["spool_id"] is None


def test_all_then_back(used):
    db, t, c, purge, blue = used
    db.set_settings({"host": "10.0.0.5", "access_code": "12345678"})
    before = left(db)
    name = purge("all").json["saved"]
    assert left(db) == {} and c.get("/api/prints").json["prints"] == [] and db.all("SELECT * FROM barcodes") == []
    assert db.settings()["host"] == "10.0.0.5" and db.settings()["access_code"] == "12345678"
    assert purge("all").json["saved"] == ""                     # base vide : rien à sauvegarder
    assert "12345678" not in c.get(f"/api/backup?name={name}").text
    assert [s["name"] for s in c.get("/api/settings").json["safeties"]] == [name]
    assert c.post("/api/restore", json={"safety": name}).json == {"spools": 3}
    assert left(db) == before and len(c.get("/api/prints").json["prints"]) == 2 and db.settings()["todo_from"] == "0"
    for wrong in ("../filaments.db", "avant-purge-2020-01-01-000000.json", None):
        assert c.post("/api/restore", json={"safety": wrong}).status_code == 400
    assert c.get("/api/backup?name=../filaments.db").status_code == 404


def test_nothing_erased_without_safety(used, monkeypatch):
    db, t, c, purge, _ = used

    def full_disk(*_):
        raise OSError("disque plein")
    monkeypatch.setattr(safety.Safety, "write", full_disk)
    before = left(db)
    assert purge("all").status_code == 400 and c.post("/api/restore", json=backup.dump(db)).status_code == 400 and left(db) == before


def test_old_safeties_are_removed(used):
    db, t, c, *_ = used
    saved = c.get("/api/backup").json
    for _ in range(safety.KEEP + 3):
        assert c.post("/api/restore", json=saved).status_code == 200
    kept = c.get("/api/settings").json["safeties"]
    assert len(kept) == safety.KEEP and {k["reason"] for k in kept} == {"import"}


def test_backup_from_another_machine_or_version(used, tmp_path):
    db, t, c, _, blue = used
    db.set_settings({"backup_dir": "C:\\Users\\Lea\\Documents", "files_dir": "/volume1/3mf"})
    saved = json.loads(c.get("/api/backup").text)
    for row in saved["data"]["prints"]:                         # avant la 1.14 ; et une colonne d'une version à venir
        for key in ("file_key", "file_size", "file_model", "project_id", "project_set"):
            del row[key]
        row["nouveau"] = 1
    del saved["data"]["barcodes"]
    other = DB(str(tmp_path / "autre.db"))
    assert backup.restore(other, saved) == 3 and left(other) == left(db) and other.slots() == db.slots()
    assert other.settings()["backup_dir"] == other.settings()["files_dir"] == ""
