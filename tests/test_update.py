import json
import time

from app import update
from app.printer import Printer
from app.system import MACHINE
from app.update import Updates
from app.update_windows import WindowsUpdates
from app.web import create_app
from tests.test_tracker import FakePrinter, env, full, left  # noqa: F401


def publish(tmp_path, version):
    (tmp_path / "index.json").write_text(json.dumps({
        "version": version, "file": f"SuiviFilament-{version}.spk", "md5": "a" * 32, "size": 10, "changelog": "x"}))


def test_feed_and_versions(tmp_path, monkeypatch):
    monkeypatch.setattr(update, "installed", lambda: "1.4.0-0006")
    (tmp_path / "data").mkdir()
    u = Updates(str(tmp_path / "data"), tmp_path.as_uri() + "/")
    assert u.feed() == {"packages": []} and u.view()["error"]
    publish(tmp_path, "1.10.0-0007")
    assert u.view(force=True)["available"]
    assert u.feed()["packages"][0]["link"].endswith("/SuiviFilament-1.10.0-0007.spk")
    (tmp_path / "index.json").write_text("{}")
    assert u.view(force=True)["latest"] == "1.10.0-0007"      # panne : garde la dernière réponse
    publish(tmp_path, "1.4.0-0006")
    assert not u.view(force=True)["available"]
    again = Updates(str(tmp_path / "data"), (tmp_path / "absent").as_uri() + "/")      # GitHub injoignable au démarrage
    assert again.feed()["packages"][0]["version"] == "1.4.0-0006"


def test_feed_does_not_wait_for_github(tmp_path, monkeypatch):
    (tmp_path / "mise-a-jour.json").write_text(json.dumps({"version": "1.4.0-0006", "file": "SuiviFilament-1.4.0-0006.spk", "md5": "a" * 32, "size": 1}))
    u = Updates(str(tmp_path))
    monkeypatch.setattr(update, "PATIENCE", 0.1)
    monkeypatch.setattr(u, "_fetch", lambda: time.sleep(1.5))
    start = time.monotonic()
    assert u.feed()["packages"][0]["version"] == "1.4.0-0006"
    assert time.monotonic() - start < 1 and u.asked["version"] == "1.4.0-0006"


def test_backup(env):  # noqa: F811
    db, t, (blue, *_), _ = env
    c = create_app(db, t, FakePrinter()).test_client()
    assert c.post("/paquets", data={"arch": "r1000"}).status_code == (200 if MACHINE == "NAS" else 404)
    db.set_settings({"access_code": "12345678", "host": "10.0.0.5"})
    t.handle(full())
    db.assign_slot(0, blue)
    c.post("/api/prints", json={"used_g": 100, "spool_id": blue})
    saved = c.get("/api/backup")
    assert "12345678" not in saved.text
    c.post("/api/prints", json={"used_g": 300, "spool_id": blue})
    broken = json.loads(saved.text)
    broken["data"]["usages"][0]["print_id"] = 999
    assert c.post("/api/restore", json=broken).status_code == 400
    assert c.post("/api/restore", json={"a": 1}).status_code == 400
    assert left(db, blue) == 600
    assert c.post("/api/restore", json=saved.json).json == {"spools": 3}
    assert left(db, blue) == 900 and db.slots() == {0: blue} and db.settings()["access_code"] == "12345678"


def test_actions(env, monkeypatch):  # noqa: F811
    db, t, _, _ = env
    printer = Printer(db, t)
    for kind in (Updates, WindowsUpdates):
        monkeypatch.setattr(kind, "waiting", lambda self: "9.0.0-0099")
    c = create_app(db, t, printer).test_client()

    def actions(status, seen=False, files=None):
        printer.status, printer.detail, printer.seen, printer.files_ok = status, "détail", seen, files
        return [a["text"] for a in c.get("/api/state").json["actions"] if a["pane"] == "printer"]
    assert "Renseignez" in actions("unconfigured")[0]
    assert actions("offline") == ["détail"] and actions("offline", seen=True) == [] and actions("online") == []
    assert actions("refused", seen=True) == ["détail"] and "carte SD" in actions("online", files=False)[0]
    assert "9.0.0-0099" in c.get("/api/state").json["actions"][-1]["text"] and c.get("/api/state").json["actions"][-1]["pane"] == "update"
