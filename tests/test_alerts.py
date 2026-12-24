"""Messages de l'imprimante, journal et carnet d'entretien."""
import json
import time

import pytest

from app import alerts, backup, care
from app.db import DB
from app.web import create_app
from tests.test_tracker import FakePrinter, data, env, full, start  # noqa: F401

GREASE = {"attr": 0x05010400, "code": 0x00030002}
NOZZLE = {"attr": 0x03000200, "code": 0x00010001}
CLOG, CANCEL, UNKNOWN = 0x03004006, 0x0300400C, 0x0300FFFF


@pytest.fixture
def app(env):  # noqa: F811
    db, t, *_ = env
    db.set_settings({"serial": "03900TEST", "model": "A1"})
    t.handle(full())
    p = FakePrinter()
    return db, t, p, create_app(db, t, p).test_client()


def live(c):
    return [(a["code"], a["level"]) for a in c.get("/api/state").json["alerts"]]


def test_live_and_journal(app):
    db, t, p, c = app
    assert live(c) == [] and c.get("/api/alerts").json == {"alerts": [], "more": False}
    t.handle(start("Vase", [0]))
    t.handle({"gcode_state": "RUNNING", "subtask_name": "Vase", "subtask_id": "7"})
    for _ in range(3):                                                      # l'imprimante se répète
        t.handle({"hms": [GREASE], "print_error": 0})
        t.handle({"mc_percent": 12})
    assert live(c) == [("0501_0400_0003_0002", "care")]
    a = c.get("/api/state").json["alerts"][0]
    assert "tiges filetées" in a["text"] and a["print"] == "Vase" and a["ended_at"] is None
    assert a["link"] == {"url": "https://e.bambulab.com/index.php?e=0501040000030002&s=device_hms&lang=fr", "exact": False}
    t.handle({"gcode_state": "FAILED", "print_error": CLOG})                # la fin et l'erreur ensemble
    assert live(c) == [("0300_4006", "error"), ("0501_0400_0003_0002", "care")]
    first = c.get("/api/alerts").json["alerts"][0]
    assert first["text"] == "La buse est bouchée." and first["print"] == "Vase" and first["link"]["url"].endswith("/hms/error-code")
    p.status = "offline"
    assert live(c) == []
    p.status = "online"
    t.handle({"hms": [], "print_error": 0})
    assert live(c) == [] and all(a["ended_at"] for a in c.get("/api/alerts").json["alerts"])
    t.handle({"hms": [GREASE]})                                             # revient aussitôt : pendant une autre impression ou aucune
    t.handle({"hms": []}), t.handle({"hms": [GREASE]})
    assert len(db.all("SELECT * FROM alerts")) == 2


def test_not_errors(app):
    db, t, p, c = app
    refused = {"attr": alerts.REFUSED[0], "code": alerts.REFUSED[1]}
    for message in ({"print_error": CANCEL}, {"print_error": UNKNOWN}, {"print_error": "x"}, {"hms": [refused, {"attr": 1}, 3, None]},
                    {"hms": [{"attr": 0x0C000300, "code": 0x0003000B}]}, {"hms": None}):
        t.handle(message)
        assert live(c) == [], message
    t.handle({"hms": [{"attr": 0x7F000000, "code": 0x00020001}]})           # code encore inconnu : affiché quand même
    assert live(c) == [("7F00_0000_0002_0001", "warning")] and c.get("/api/state").json["alerts"][0]["text"] == ""


def test_pages_and_texts():
    d = alerts.data()
    assert alerts.link("0300010000010007", "P2S")["url"] == "https://wiki.bambulab.com/en/p2s/troubleshooting/hmscode/0300_0100_0001_0007"
    assert alerts.link("0300010000010007", "A1")["url"] == "https://wiki.bambulab.com/en/x1/troubleshooting/hmscode/0300_0100_0001_0007"
    assert alerts.link("0300010000010007", "H2D Pro")["url"].startswith("https://wiki.bambulab.com/en/h2/")
    assert "extrudeur droit" in alerts.text("0300020000010001", "H2D") and "extrudeur" not in alerts.text("0300020000010001", "A1")
    known = {m for part in d.values() for choices in part.values() for _, models in choices for m in models}
    from app.models import _TABLE
    assert known <= {alerts.short(m) for m in _TABLE}
    assert all(value.startswith("/en/") for choices in d["pages"].values() for value, _ in choices)


def test_care(app, monkeypatch):
    db, t, p, c = app
    tasks = lambda: {x["key"]: x for x in c.get("/api/care").json["tasks"]}      # noqa: E731
    assert set(tasks()) == set(care.A1) and not any(x["due"] for x in tasks().values()) and c.get("/api/state").json["care"] == 0
    base, clock = int(time.time()), [0]
    for module in (care, alerts):
        monkeypatch.setattr(module, "now", lambda: base + clock[0])
    clock[0] = 8 * 86400
    assert [k for k, x in tasks().items() if x["due"]] == ["fans"] and c.get("/api/state").json["care"] == 1
    assert c.post("/api/care/fans", json={}).status_code == 201 and not tasks()["fans"]["due"]
    # bobines : 5 kg de PLA et 0,4 kg de PLA-CF, soit 5/6 + 0,4/2 des tubes PTFE
    pid = db.run("INSERT INTO prints (name, started_at, ended_at, status) VALUES ('x', ?, ?, 'done')", (base + 60, base + 60 + 7200)).lastrowid
    for material, used in (("PLA", 5000), ("PLA-CF", 400)):
        db.run("INSERT INTO usages (print_id, material, used_g) VALUES (?, ?, ?)", (pid, material, used))
    assert tasks()["ptfe"]["due"] and tasks()["cutter"]["due"] and tasks()["ptfe"]["hours"] == 2 and tasks()["fans"]["hours"] == 0
    # l'historique purgé ne remet pas le carnet à zéro
    before = tasks()
    c.post("/api/purge", json={"what": "history", "confirm": "EFFACER"})
    assert db.all("SELECT * FROM prints") == [] and tasks() == before
    row = c.post("/api/care/ptfe", json={}).json["id"]
    assert not tasks()["ptfe"]["due"]
    c.delete(f"/api/care/{row}", json={})
    assert tasks()["ptfe"]["due"]
    # limite en heures, choisie par la personne
    assert not tasks()["x_rail"]["due"]
    c.put("/api/care/x_rail", json={"hours": "2"})
    assert tasks()["x_rail"]["due"] and tasks()["x_rail"]["unit"] == "hours"
    c.put("/api/care/x_rail", json={"hours": ""})
    assert not tasks()["x_rail"]["due"] and "care_hours" not in c.get("/api/settings").json
    # demandé par l'imprimante
    t.handle({"hms": [GREASE]})
    assert tasks()["screws"]["asked"] and tasks()["screws"]["due"]
    for path, body, code in (("fans", {"date": "2999-01-01"}, 400), ("fans", {"date": "hier"}, 400), ("rien", {}, 404), ("fans", {"date": "2026-01-05"}, 201)):
        assert c.post(f"/api/care/{path}", json=body).status_code == code
    assert not tasks()["fans"]["due"]            # la date la plus récente compte
    start_row = db.one("SELECT id FROM care WHERE task = ''")["id"]
    assert c.delete(f"/api/care/{start_row}", json={}).status_code == 404


def test_other_models(app):
    db, t, p, c = app
    for model in care.GUIDES:
        p.model = lambda m=model: m
        v = c.get("/api/care").json
        assert v["source"].startswith("https://wiki.bambulab.com/en/") and len(v["tasks"]) == len(care.GUIDES[model][0])
    p.model = lambda: ""
    assert c.get("/api/care").json["tasks"] == []
    db.set_settings({"serial": ""})
    assert c.get("/api/care").json["ready"] is False
    assert [bool(care.ABRASIVE.search(m)) for m in ("PLA-CF", "PA6-GF", "PAHT-CF", "PETG", "TPU", "PA-CF15")] == [True, True, True, False, False, True]


def test_backup(app, tmp_path):
    db, t, p, c = app
    t.handle({"hms": [NOZZLE]})
    c.get("/api/care")
    c.post("/api/care/fans", json={})
    c.put("/api/care/fans", json={"hours": 50})
    saved = json.loads(json.dumps(backup.dump(db)))
    new = DB(str(tmp_path / "new.db"))
    backup.restore(new, saved)
    assert new.one("SELECT code, ended_at FROM alerts")["ended_at"] and len(new.all("SELECT * FROM care")) == 2
    assert json.loads(new.settings()["care_hours"]) == {"fans": 50}
    for table in ("alerts", "care", "wear"):        # sauvegarde d'avant la 1.38
        saved["data"].pop(table)
    backup.restore(new, saved)
    assert new.all("SELECT * FROM alerts") == []
    c.post("/api/purge", json={"what": "all", "confirm": "EFFACER"})
    assert db.all("SELECT * FROM care") == []


def test_replaced(app):
    db, t, p, c = app
    t.handle({"hms": [NOZZLE]})
    t.replaced()
    assert live(c) == []
