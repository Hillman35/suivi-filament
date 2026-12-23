"""Commandes : jamais en mode Cloud, jamais sans le code d'accès, jamais au mauvais moment."""
import pytest

from app import control, printer as printer_module
from app.web import create_app
from tests.test_tracker import FakePrinter, env, full, tray  # noqa: F401


@pytest.fixture
def lan(env):  # noqa: F811
    db, t, *_ = env
    db.set_settings({"host": "10.0.0.5", "serial": "03919A000000001", "access_code": "12345678", "seen": "1"})
    printer = FakePrinter()
    c = create_app(db, t, printer).test_client()
    token = c.post("/api/control/unlock", json={"code": "12345678"}).json["token"]
    assert c.put("/api/settings", json={"mode": "lan", "token": token}).status_code == 200

    def do(action, status=200, **more):
        r = c.post("/api/control", json={"action": action, "token": token, **more})
        assert r.status_code == status, r.text
        return r
    return db, t, printer, c, do


def test_cloud_mode_never_commands(env):  # noqa: F811
    db, t, *_ = env
    db.set_settings({"access_code": "12345678"})
    printer = FakePrinter()
    c = create_app(db, t, printer).test_client()
    t.handle(full("RUNNING", "Vase", "5"))
    assert c.get("/api/state").json["control"]["mode"] == "cloud"
    token = c.post("/api/control/unlock", json={"code": "12345678"}).json["token"]
    assert c.post("/api/control", json={"action": "stop", "token": token}).status_code == 400
    assert c.put("/api/settings", json={"mode": "lan"}).status_code == 423
    assert printer.sent == ()


def test_code_is_required(lan):
    db, t, printer, c, do = lan
    t.handle(full("RUNNING", "Vase", "5"))
    for token in (None, "", "é", "0" * 64):
        assert c.post("/api/control", json={"action": "stop", "token": token}).status_code == 423
    for _ in range(control.TRIES):
        assert c.post("/api/control/unlock", json={"code": "0"}).status_code == 400
    assert "Trop d'essais" in c.post("/api/control/unlock", json={"code": "12345678"}).text
    do("pause")                                                 # un appareil déjà autorisé le reste
    db.set_settings({"access_code": "87654321"})
    do("pause", 423)                                            # sauf si le code change
    assert "control_key" not in c.get("/api/settings").json and "control_key" not in c.get("/api/backup").text


def test_actions_follow_the_state(lan):
    db, t, printer, c, do = lan
    assert c.get("/api/state").json["control"]["can"] == []     # rien reçu : on ne commande pas à l'aveugle
    t.handle(full(home_flag=1 << 10))
    v = c.get("/api/state").json["control"]
    assert v["load"] == [0, 1] and v["unload"] == [] and v["refill"] is True and "stop" not in v["can"]
    do("load", 400, slot=2), do("load", 400, slot=254), do("load", 400), do("unload", 400, slot=0), do("pause", 400)
    t.trays[1].update(nozzle_temp_min="190", nozzle_temp_max="230")
    do("load", slot=1)
    assert printer.sent[-1] == {"command": "ams_change_filament", "ams_id": 0, "slot_id": 1, "target": 1, "curr_temp": -1, "tar_temp": 210}
    t.handle({"ams": {"tray_now": "1"}})
    do("load", 400, slot=1)
    do("unload", slot=1)
    assert printer.sent[-1] == {"command": "ams_change_filament", "ams_id": 0, "slot_id": 255, "target": 255, "curr_temp": 210, "tar_temp": 210}
    t.handle({"ams_status": 0x0103})                            # changement de filament en cours
    do("unload", 400, slot=1)
    t.handle({"ams_status": 0, "gcode_state": "RUNNING", "subtask_name": "Vase", "subtask_id": "5"})
    do("unload", 400, slot=1), do("resume", 400)
    do("pause")
    t.handle({"gcode_state": "PAUSE"})
    do("load", 400, slot=0), do("resume"), do("stop"), do("refill", on=False)
    assert [m["command"] for m in printer.sent[-4:]] == ["pause", "resume", "stop", "print_option"]
    printer.status = "offline"
    do("stop", 400)


def test_refusal_is_explained(lan):
    db, t, printer, c, do = lan
    t.handle(full())
    accepted = lambda: c.get("/api/state").json["control"]["accepted"]  # noqa: E731
    assert accepted() is None
    printer.answer = {"result": "failed", "reason": "mqtt message verify failed"}
    assert "mode développeur" in do("load", 400, slot=0).text and accepted() is False
    printer.answer = {"result": "success"}
    do("load", slot=0)
    assert accepted() is True
    printer.answer = {}
    assert "pas confirmée" in do("load", slot=0).json["message"]
    t.handle({"hms": [{"attr": 0x05000500, "code": 0x00010007}]})
    assert accepted() is False
    t.handle({"hms": [], "fun": "3EC1AFFF9CFF"})
    assert accepted() is False
    t.handle({"fun": "3EC18FFF9CFF"})
    assert accepted() is True


def test_check_changes_nothing(lan):
    db, t, printer, c, do = lan
    t.handle(full())
    assert do("check").json["accepted"] is None and printer.sent == ()      # description incomplète : rien n'est envoyé
    ext = {"id": "254", "tray_type": "PLA", "tray_info_idx": "GFL99", "tray_color": "FFFFFFFF", "nozzle_temp_min": "190", "nozzle_temp_max": "240"}
    t.handle({"vt_tray": ext})
    assert do("check").json["accepted"] is True
    assert {k: v for k, v in printer.sent[-1].items() if k in ext} == {k: v for k, v in ext.items() if k != "id"}


def test_ht_a2l_and_built_in_addresses(lan):
    db, t, printer, c, do = lan
    msg = full(bits="301000f")
    msg["ams"]["ams"] += [{"id": "128", "tray": [tray(0)]}, {"id": "16", "tray": [tray(i) for i in range(4)]}]
    t.handle(msg)
    do("load", slot=16), do("load", slot=25)
    assert [(m["ams_id"], m["slot_id"], m["target"]) for m in printer.sent] == [(128, 0, 128), (16, 1, 16)]
    msg["ams"] = {"ams": [{"id": "32", "tray": [tray(i) for i in range(9)]}], "tray_exist_bits": f"{0x1ff << 28:x}"}
    t.reset(), t.handle(msg)
    assert c.get("/api/state").json["control"]["load"] == []


def test_access_code_cannot_be_sent_elsewhere(lan):
    db, t, printer, c, do = lan
    for change in ({"host": "10.0.0.66"}, {"verify_tls": False}):
        assert c.put("/api/settings", json=change).status_code == 400
    saved = c.get("/api/backup").json
    for row in saved["data"]["settings"]:
        if row["key"] == "host":
            row["value"] = "10.0.0.66"
    assert c.post("/api/restore", json=saved).status_code == 200 and db.settings()["host"] == "10.0.0.5"
    assert c.put("/api/settings", json={"host": "10.0.0.6", "access_code": "new"}).status_code == 200
    assert c.put("/api/settings", json={"serial": "01P00A000000001", "host": "10.0.0.9", "access_code": "b"}).status_code == 200
    db.set_settings({"seen": "1"})


def test_reread(env, monkeypatch):  # noqa: F811
    db, t, *_ = env
    p = printer_module.Printer(db, t)
    c = create_app(db, t, p).test_client()
    assert c.post("/api/refresh", json={}).status_code == 400

    class Client:
        up, sent = True, ()

        def is_connected(self):
            return self.up

        def publish(self, topic, payload, **_):
            self.sent += (payload,)
            p.last_full = len(self.sent)
    p.client = client = Client()
    p.status = "online"
    assert "à jour" in c.post("/api/refresh", json={}).json["message"] and "pushall" in client.sent[0]
    count = len(client.sent)
    assert "vient d'être" in c.post("/api/refresh", json={}).json["message"] and len(client.sent) == count
    p.asked, client.up = float("-inf"), False
    monkeypatch.setattr(p, "configure", lambda: setattr(p, "status", "connecting"))
    assert "connexion" in c.post("/api/refresh", json={}).json["message"] and p.status == "connecting"
