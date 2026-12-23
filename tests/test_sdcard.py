import ftplib
import json
import sqlite3

import pytest

from app.db import DB
from app.printer import Printer
from app.web import create_app
from tests.test_tracker import data, env, full, start  # noqa: F401


class FakeFtp:
    """Carte SD simulée. broken : le canal des données chiffré ne répond pas, comme sur certaines A1."""
    def __init__(self, card, private, broken):
        self.card, self.stuck, self.folder = card, private and broken, "/"

    def cwd(self, folder):
        if folder == "/cache/" and not any(p.startswith(folder) for p in self.card):
            raise ftplib.error_perm("550 absent")
        self.folder = folder

    def retrlines(self, _, add):
        if self.stuck:
            raise TimeoutError("timed out")
        add("drwxr-xr-x   2 root root 0 Nov 30 10:15 timelapse")
        for path, size in self.card.items():
            folder, name = path.rsplit("/", 1)
            if folder + "/" == self.folder:
                add(f"-rw-rw-rw-   1 root root {size} Nov 30 10:15 {name}")

    def delete(self, path):
        del self.card[path]

    def close(self):
        pass


@pytest.fixture
def sd(env, monkeypatch):  # noqa: F811
    db, t, *_ = env
    printer = Printer(db, t)
    card = {"/Mon modèle.3mf": 5, "/Cube  bleu.gcode.3mf": 7, "/video.mp4": 9}
    monkeypatch.setattr("app.threemf.connect", lambda h, c, v, p, private: FakeFtp(card, private, sd.broken))
    db.set_settings({"host": "10.0.0.5", "access_code": "x"})
    printer.status, sd.broken = "online", False
    t.handle(full())
    return db, t, printer, card


def run(t, name, job, end="FINISH", path=None, weight=True):
    t.handle(start(name, [0]))
    t.handle({"gcode_state": "RUNNING", "subtask_name": name, "subtask_id": job, "mc_percent": 5})
    pid = t.current()["id"]
    if weight:
        t.set_file_data(pid, data((1, "0A2989", 10)), path or f"/{name}.gcode.3mf")
    t.handle({"gcode_state": end})
    return pid


def test_list_and_delete(sd):  # noqa: F811
    db, t, printer, card = sd
    c = create_app(db, t, printer).test_client()
    run(t, "Cube  bleu", "1")
    got = c.get("/api/sd").json
    assert [(f["path"], f["state"]) for f in got["files"]] == [("/Cube  bleu.gcode.3mf", "saved"), ("/Mon modèle.3mf", "unknown")]
    assert not got["busy"]
    assert c.post("/api/sd/delete", json={"paths": "x"}).status_code == 400
    r = c.post("/api/sd/delete", json={"paths": ["/Cube  bleu.gcode.3mf", "/video.mp4", "/../etc"]}).json
    assert r == {"deleted": 1, "failed": 0, "size": 7}
    assert set(card) == {"/Mon modèle.3mf", "/video.mp4"}
    assert db.one("SELECT has_data, file_path FROM prints") == {"has_data": 1, "file_path": ""}
    t.handle({"gcode_state": "RUNNING", "subtask_name": "Autre", "subtask_id": "2"})
    assert c.get("/api/sd").json["busy"] and c.post("/api/sd/delete", json={"paths": ["/Mon modèle.3mf"]}).status_code == 400
    printer.status = "offline"
    assert printer.sd.busy() and "/Mon modèle.3mf" in card


def test_auto_only_touches_new_finished_files(sd):
    db, t, printer, card = sd
    run(t, "Cube  bleu", "1")
    printer.sd.clean()
    assert len(card) == 3                                   # désactivé au départ
    printer.sd.set_auto(True)
    run(t, "Cube  bleu", "2")                               # déjà là à l'activation : conservé
    for name, job, end, weight in (("ok", "3", "FINISH", True), ("rate", "4", "FAILED", True), ("sans", "5", "FINISH", False)):
        card[f"/{name}.gcode.3mf"] = 1
        run(t, name, job, end, weight=weight)
    t.handle({"gcode_state": "RUNNING", "subtask_name": "suivante", "subtask_id": "6"})
    printer.sd.clean()
    assert "/ok.gcode.3mf" in card                          # jamais pendant une impression
    t.handle({"gcode_state": "FAILED"})
    printer.sd.clean()
    assert set(card) == {"/Mon modèle.3mf", "/Cube  bleu.gcode.3mf", "/video.mp4", "/rate.gcode.3mf", "/sans.gcode.3mf"}
    assert printer.sd.due() == set()


def test_reprint_that_failed_keeps_the_file(sd):
    db, t, printer, card = sd
    printer.sd.set_auto(True)
    card["/ok.gcode.3mf"] = 1
    run(t, "ok", "3")
    run(t, "ok", "4", "FAILED")
    printer.sd.clean()
    assert "/ok.gcode.3mf" in card


def test_plain_data_channel_and_other_printer(sd):
    db, t, printer, card = sd
    globals()["sd"].broken = True
    assert len(printer.sd.files()["files"]) == 2 and printer.private is False
    printer.sd.set_auto(True)
    assert len(json.loads(db.settings()["sd_keep"])) == 2
    printer.configure = lambda: None
    c = create_app(db, t, printer).test_client()
    assert "sd_keep" not in c.get("/api/settings").json
    c.put("/api/settings", json={"serial": "03919D000000009"})
    assert db.settings()["sd_auto"] == "0"


def test_old_database(tmp_path):
    path = str(tmp_path / "old.db")
    DB(path).conn.execute("ALTER TABLE prints DROP COLUMN file_path")
    db = DB(path)
    db.run("INSERT INTO prints (name, started_at, status) VALUES ('x', 0, 'done')")
    assert db.one("SELECT file_path FROM prints") == {"file_path": ""}
    assert sqlite3.connect(path).execute("SELECT COUNT(*) FROM prints").fetchone() == (1,)
