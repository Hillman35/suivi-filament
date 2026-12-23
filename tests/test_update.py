import json

from app import update
from app.update import Updates
from app.web import create_app
from tests.test_tracker import FakePrinter, env, full, left  # noqa: F401


def publish(tmp_path, version):
    (tmp_path / "index.json").write_text(json.dumps({
        "version": version, "file": f"SuiviFilament-{version}.spk", "md5": "a" * 32, "size": 10, "changelog": "x"}))


def test_feed_and_versions(tmp_path, monkeypatch):
    monkeypatch.setattr(update, "installed", lambda: "1.4.0-0006")
    u = Updates(tmp_path.as_uri() + "/")
    assert u.feed() == {"packages": []} and u.view()["error"]
    publish(tmp_path, "1.10.0-0007")
    assert u.view(force=True)["available"]
    assert u.feed()["packages"][0]["link"].endswith("/SuiviFilament-1.10.0-0007.spk")
    (tmp_path / "index.json").write_text("{}")
    assert u.view(force=True)["latest"] == "1.10.0-0007"      # panne : garde la dernière réponse
    publish(tmp_path, "1.4.0-0006")
    assert not u.view(force=True)["available"]


def test_backup(env):  # noqa: F811
    db, t, (blue, *_), _ = env
    c = create_app(db, t, FakePrinter()).test_client()
    assert c.post("/paquets", data={"arch": "r1000"}).status_code == 200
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
