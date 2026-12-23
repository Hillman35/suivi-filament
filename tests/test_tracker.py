import json
import zipfile

import pytest

from app import threemf
from app.db import DB
from app.system import MACHINE
from app.tracker import EXTERNAL, Tracker, flat_slot, packed_slot
from app.web import create_app

nas_only = pytest.mark.skipif(MACHINE != "NAS", reason="propre au NAS")
TAG = "A1B2C3D4E5F60718293A4B5C6D7E8F90"
BLUE, RED = "0A2989FF", "C12E1FFF"


def tray(i, kind="PLA", color=BLUE, tag="0" * 32):
    return {"id": str(i), "tray_type": kind, "tray_color": color, "tray_uuid": tag, "tray_weight": "1000"}


def full(state="IDLE", name="", job="0", percent=0, trays=None, bits="3", **extra):
    return {"command": "push_status", "msg": 0, "gcode_state": state, "subtask_name": name, "subtask_id": job,
            "mc_percent": percent, "gcode_file": f"{name}.3mf" if name else "",
            "ams": {"ams": [{"id": "0", "tray": trays or [tray(0), tray(1, color=RED), {"id": "2"}, {"id": "3"}]}],
                    "tray_exist_bits": bits, "tray_now": "255"}, "vt_tray": {"id": "254", "tray_type": ""}, **extra}


def start(name, mapping, **extra):
    return {"command": "project_file", "result": "success", "subtask_name": name, "use_ams": True,
            "param": "Metadata/plate_1.gcode", "ams_mapping": mapping, **extra}


def data(*grams, ambiguous=False):
    return {"plate": 1, "ambiguous": ambiguous, "cover": None, "filaments": [
        {"no": n, "material": "PLA", "color": c, "grams": g} for n, c, g in grams]}


@pytest.fixture
def env(tmp_path):
    db = DB(str(tmp_path / "t.db"))
    needed = []
    t = Tracker(db, str(tmp_path), needed.append)
    ids = [db.run("INSERT INTO spools (material, color_hex, initial_g, created_at) VALUES ('PLA', ?, 1000, 0)", (c,)).lastrowid
           for c in ("0A2989", "C12E1F", "FFFFFF")]
    return db, t, ids, needed


def left(db, i):
    return round(db.spool(i)["remaining_g"], 2)


def test_two_colours_done(env):
    db, t, (blue, red, _), needed = env
    t.handle(full())
    db.assign_slot(0, blue), db.assign_slot(1, red)
    t.handle(start("Vase", [1, -1, 0]))
    t.handle({"gcode_state": "PREPARE", "subtask_name": "Vase", "subtask_id": "77", "gcode_file": "Vase.3mf"})
    assert needed == []                      # le fichier n'est pas encore sur la carte
    t.handle({"gcode_state": "RUNNING"})
    assert needed == [1]
    t.set_file_data(1, data((1, "C12E1F", 30.5), (3, "0A2989", 12)))
    assert (left(db, blue), left(db, red)) == (1000, 1000)
    assert db.spool(red)["reserved_g"] == 30.5
    t.handle({"mc_percent": 60})
    t.handle({"gcode_state": "FINISH"})
    assert (left(db, blue), left(db, red)) == (988, 969.5)
    t.handle(full("FINISH", "Vase", "77", 100))   # état répété : rien de plus
    assert left(db, red) == 969.5 and len(db.all("SELECT * FROM prints")) == 1


def test_failed_is_proportional_and_ignores_old_percent(env):
    db, t, (blue, *_), _ = env
    t.handle(full("FINISH", "Ancien", "1", 100))
    db.assign_slot(0, blue)
    t.handle(start("Pot", [0]))
    t.handle({"gcode_state": "RUNNING", "subtask_name": "Pot", "subtask_id": "2"})
    t.set_file_data(1, data((1, "0A2989", 200)))
    assert t.current()["progress"] == 0
    t.handle({"mc_percent": 25})
    t.handle({"gcode_state": "FAILED", "mc_percent": 0})
    assert left(db, blue) == 950


def test_file_arrives_after_end(env):
    db, t, (blue, *_), needed = env
    t.handle(full())
    db.assign_slot(0, blue)
    t.handle(start("Clip", [0]))
    t.handle({"gcode_state": "RUNNING", "subtask_name": "Clip"})
    t.handle({"gcode_state": "FINISH"})
    db.assign_slot(0, None)
    t.set_file_data(1, data((1, "0A2989", 5)))
    t.set_file_data(1, data((1, "0A2989", 5)))
    assert left(db, blue) == 995


def test_other_print_during_disconnection(env):
    db, t, (blue, *_), _ = env
    t.handle(full())
    db.assign_slot(0, blue)
    t.handle(start("Un", [0]))
    t.handle({"gcode_state": "RUNNING", "subtask_name": "Un", "subtask_id": "10"})
    t.set_file_data(1, data((1, "0A2989", 100)))
    t.handle({"mc_percent": 40})
    t.disconnected()
    t.handle({"mc_percent": 3})              # incomplet : ne doit pas toucher à l'ancienne impression
    t.handle(full("RUNNING", "Deux", "11", 3))
    rows = db.all("SELECT name, status, progress FROM prints ORDER BY id")
    assert rows == [{"name": "Un", "status": "unknown", "progress": 40}, {"name": "Deux", "status": "printing", "progress": 3}]
    assert left(db, blue) == 960


def test_restart_during_print(env, tmp_path):
    db, t, (blue, *_), _ = env
    t.handle(full())
    db.assign_slot(0, blue)
    t.handle(start("Long", [0]))
    t.handle({"gcode_state": "RUNNING", "subtask_name": "Long", "subtask_id": "5"})
    t.set_file_data(1, data((1, "0A2989", 50)))
    t2 = Tracker(db, str(tmp_path))
    t2.handle(full("FINISH", "Long", "5", 100))
    assert left(db, blue) == 950 and len(db.all("SELECT * FROM prints")) == 1


def test_rfid_spool_recognised_and_removed(env):
    db, t, (blue, red, _), _ = env
    db.run("UPDATE spools SET tag = ? WHERE id = ?", (TAG, blue))
    t.handle(full(trays=[tray(0, tag=TAG), tray(1), {"id": "2"}, {"id": "3"}]))
    assert db.slots() == {0: blue}
    db.assign_slot(1, red)
    t.handle({"ams": {"tray_exist_bits": "1"}})
    assert db.slots() == {0: blue}
    t.handle({"ams": {"ams": [{"id": "0", "tray": [tray(0)]}], "tray_exist_bits": "1"}})
    assert db.slots() == {}                  # remplacée par une bobine sans puce


def test_slot_emptied_or_scanning(env):
    db, t, (blue, *_), _ = env
    t.handle(full())
    db.assign_slot(0, blue)
    t.handle({"ams": {"ams": [{"id": "0", "tray": [{"id": "0", "state": 3}]}]}})
    assert db.slots() == {0: blue}
    t.handle({"ams": {"ams": [{"id": "0", "tray": [{"id": "0"}]}], "tray_exist_bits": "2"}})
    assert db.slots() == {}


def test_without_ams_uses_external(env):
    db, t, (blue, *_), _ = env
    db.assign_slot(EXTERNAL, blue)
    msg = full()
    del msg["ams"]
    t.handle(msg)
    t.handle({"gcode_state": "RUNNING", "subtask_name": "Seul"})
    t.set_file_data(1, data((1, "0A2989", 20)))
    t.handle({"gcode_state": "FINISH"})
    assert left(db, blue) == 980


def test_reprint_without_mapping_uses_active_tray(env):
    db, t, (blue, red, _), _ = env
    t.handle(full())
    db.assign_slot(0, blue), db.assign_slot(1, red)
    t.handle({"gcode_state": "RUNNING", "subtask_name": "Encore", "ams": {"tray_now": "255"}})
    t.set_file_data(1, data((1, "00FF00", 10)))
    t.handle({"ams": {"tray_now": "1"}})
    t.handle({"gcode_state": "FINISH"})
    assert (left(db, blue), left(db, red)) == (1000, 990)


def test_spool_chosen_during_print(env):
    db, t, (blue, *_), _ = env
    t.handle(full())
    t.handle(start("Tard", [0]))
    t.handle({"gcode_state": "RUNNING", "subtask_name": "Tard"})
    t.set_file_data(1, data((1, "0A2989", 10)))
    db.assign_slot(0, blue)
    t.handle({"gcode_state": "FINISH"})
    assert left(db, blue) == 990


def test_calibration_is_ignored(env):
    db, t, *_ = env
    t.handle(full())
    t.handle({"gcode_state": "RUNNING", "gcode_file": "/usr/etc/print/auto_cali_for_user.gcode"})
    assert t.current() is None


def test_slot_codes():
    assert [flat_slot(v) for v in (-1, 0, 3, 254, 255, "x")] == [None, 0, 3, 254, 254, None]
    assert [packed_slot(v) for v in (0, 2, 0x0101, 0xFFFF, 0xFE00)] == [0, 2, 5, None, 254]


def make_3mf(path, plates):
    xml = "<config>" + "".join(
        f'<plate><metadata key="index" value="{i}"/>' + "".join(
            f'<filament id="{n}" type="PLA" color="#0a2989" used_m="1" used_g="{g}"/>' for n, g in fil) + "</plate>"
        for i, fil in plates) + "</config>"
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("Metadata/slice_info.config", xml)
        z.writestr("Metadata/plate_2.png", b"png")


def test_parse_plate(tmp_path):
    p = str(tmp_path / "x.3mf")
    make_3mf(p, [(1, [(1, 5)]), (2, [(2, 7.25)])])
    got = threemf.parse(p, 2)
    assert got["filaments"] == [{"no": 2, "material": "PLA", "color": "0A2989", "grams": 7.25}]
    assert got["cover"] == b"png" and not got["ambiguous"]
    assert threemf.parse(p, None)["ambiguous"]


def test_file_names():
    assert threemf._keys("Hase / Osterhase") & threemf._keys("Hase 2f Osterhase.gcode.3mf")
    assert threemf._keys("Mini Hase / Osterhase") & threemf._keys("Mini_Hase_Osterhase.3mf")
    assert not threemf._keys("Vase") & threemf._keys("Vase 2.3mf")


class FakePrinter:
    status, detail, files_ok = "online", "", None
    calls = 0

    last_message = None
    accepted, answer = None, {"result": "success"}
    sent = ()

    def command(self, message):
        self.sent = (*self.sent, message)
        return self.answer

    def model(self):
        return "A1"

    def disconnect(self):
        pass

    def action(self):
        return ""

    def configure(self):
        self.calls += 1


def test_web(env):
    db, t, (blue, *_), _ = env
    printer = FakePrinter()
    c = create_app(db, t, printer).test_client()
    t.handle(full(trays=[tray(0, tag=TAG), tray(1)]))
    r = c.post("/api/spools", json={"material": "PETG", "initial_g": "1000", "remaining_g": "412,5", "color_hex": "#ff8800", "tag": TAG, "slot": 0})
    assert r.status_code == 201 and r.json["remaining_g"] == 412.5
    sid = r.json["id"]
    assert db.slots()[0] == sid
    assert c.post("/api/spools", json={"material": "PLA", "initial_g": "nan"}).status_code == 400
    assert c.post("/api/spools", data="material=x").status_code == 415
    assert c.post("/api/prints", json={"used_g": 12.5, "spool_id": sid}).status_code == 201
    state = c.get("/api/state").json
    assert next(s for s in state["spools"] if s["id"] == sid)["remaining_g"] == 400
    assert state["month"]["grams"] == 12.5
    assert c.delete(f"/api/spools/{sid}", json={}).status_code == 400
    use = c.get("/api/prints").json["prints"][0]["usages"][0]["id"]
    c.patch(f"/api/usages/{use}", json={"used_g": 10})
    assert left(db, sid) == 402.5
    c.post(f"/api/spools/{sid}/adjust", json={"remaining_g": 380})
    assert left(db, sid) == 380
    c.put("/api/settings", json={"host": "10.0.0.5", "serial": "03919d000000001", "access_code": "12345678"})
    c.put("/api/settings", json={"host": "10.0.0.5", "access_code": "", "low_g": "100"})
    assert printer.calls == 1
    assert "12345678" not in c.get("/api/settings").text and db.settings()["access_code"] == "12345678"
    assert TAG not in c.get("/api/diagnostic").text
    assert "402,5" not in c.get("/api/export/bobines.csv").text and "380,0" in c.get("/api/export/bobines.csv").text
    assert c.get("/api/export/impressions.csv").status_code == 200


def test_password(env, monkeypatch):
    monkeypatch.setenv("APP_PASSWORD", "sésame")
    db, t, *_ = env
    c = create_app(db, t, FakePrinter()).test_client()
    assert c.get("/api/state").status_code == 401 and c.get("/healthz").status_code == 200
    assert c.get("/api/state", auth=("x", "sésame")).status_code == 200
