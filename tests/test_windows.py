"""Version Windows : ce qui se vérifie sans Windows. L'installateur lui-même est essayé par windows/essai.py."""
import hashlib
import json
import os
import threading
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer

import pytest

from app import autobackup, folders_pc, update_windows, web
from app.autobackup import AutoBackup
from app.update_windows import WindowsUpdates
from tests.test_tracker import FakePrinter, env  # noqa: F401


class Quiet(SimpleHTTPRequestHandler):
    def log_message(self, *args):
        pass


@pytest.fixture
def feed(tmp_path, monkeypatch):
    site = tmp_path / "site"
    site.mkdir()
    server = ThreadingHTTPServer(("127.0.0.1", 0), partial(Quiet, directory=str(site)))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{server.server_port}/"
    raw = b"MZ installateur"
    (site / "a.exe").write_bytes(raw)

    def release(version, **kw):
        return {"tag_name": f"windows-{version}", "body": "Mieux", "assets": [{
            "name": f"SuiviFilament-Windows-{version}.exe", "browser_download_url": base + "a.exe", "size": len(raw),
            "digest": "sha256:" + hashlib.sha256(raw).hexdigest()}], **kw}

    def publish(*releases):
        (site / "r").write_text(json.dumps(releases))
        return WindowsUpdates(str(tmp_path / "data"), base + "r")
    monkeypatch.setattr(update_windows, "installed", lambda: "1.19.0")
    yield publish, release
    server.shutdown()
    server.server_close()


def test_update_choice(feed):
    publish, release = feed
    u = publish({"tag_name": "autre"}, release("1.9.9"), release("1.20.0"), release("2.0.0", draft=True), release("3.0.0", prerelease=True))
    assert u.view()["latest"] == "1.20.0" and u.view()["available"] and u.waiting() == "1.20.0"
    assert not publish(release("1.19.0")).view()["available"]
    empty = publish()
    assert empty.view()["error"].startswith("Aucune") and not empty.waiting()
    with pytest.raises(ValueError, match="déjà"):
        empty.install()


def test_update_install(feed, monkeypatch):
    publish, release = feed
    ran = []
    monkeypatch.setattr(WindowsUpdates, "_launch", lambda self, path: ran.append(open(path, "rb").read()))
    u = publish(release("1.20.0"))
    assert u.install() == "1.20.0" and ran == [b"MZ installateur"]
    with pytest.raises(ValueError, match="en cours"):
        u.install()
    bad = release("1.20.0")
    bad["assets"][0]["digest"] = "sha256:" + "0" * 64
    u = publish(bad)
    with pytest.raises(ValueError, match="abîmé"):
        u.install()
    assert len(ran) == 1 and os.listdir(u.folder) == [] and not u.installing


def test_autobackup(env, tmp_path, monkeypatch):  # noqa: F811
    db, *_ = env
    monkeypatch.setattr(folders_pc, "known", lambda name: str(tmp_path / "docs"))
    auto = AutoBackup(db)
    folder = tmp_path / "docs" / "Suivi filament" / "Sauvegardes"
    db.set_settings({"access_code": "SECRET12"})
    assert auto.run() and auto.run() and auto.view()["last"]
    (name,) = os.listdir(folder)
    text = (folder / name).read_text(encoding="utf-8")
    assert "SECRET12" not in text and len(json.loads(text)["data"]["spools"]) == 3
    monkeypatch.setattr(autobackup, "KEEP", 2)
    for day in ("01", "02"):
        (folder / f"filaments-2020-01-{day}.json").write_text("{}")
    (folder / "notes.json").write_text("à moi")
    auto.run()
    assert sorted(os.listdir(folder)) == ["filaments-2020-01-02.json", name, "notes.json"]
    db.run("DELETE FROM spools")
    assert not auto.run() and (folder / name).read_text(encoding="utf-8") == text        # base vide : rien n'est écrasé


def test_web(env, tmp_path, monkeypatch):  # noqa: F811
    db, t, *_ = env
    monkeypatch.setattr(web, "WINDOWS", True)
    monkeypatch.setattr(web, "PERSONAL", True)
    monkeypatch.setattr(folders_pc, "known", lambda name: str(tmp_path / "docs"))
    monkeypatch.setattr(WindowsUpdates, "latest", lambda self, force=False: None)
    c = web.create_app(db, t, FakePrinter()).test_client()
    assert c.get("/api/version").status_code == 200
    assert c.get("/api/version", headers={"Host": "piege.example:8484"}).status_code == 403
    assert c.get("/paquets").status_code == 404
    (tmp_path / "ici").mkdir()
    assert c.put("/api/backup-dir", json={"path": str(tmp_path / "ici")}).json["ok"]
    assert len(os.listdir(tmp_path / "ici")) == 1
    s = c.get("/api/settings").json
    assert s["backups"]["folder"] == str(tmp_path / "ici") and s["awake"] == "1" and "backup_dir" not in s


def test_folders(tmp_path, monkeypatch):
    (tmp_path / "b" / "c").mkdir(parents=True)
    (tmp_path / "A").mkdir()
    (tmp_path / ".cache").mkdir()
    r = folders_pc.listing(str(tmp_path))
    assert [f["name"] for f in r["folders"]] == ["A", "b"] and r["parent"] == str(tmp_path.parent)
    monkeypatch.setattr(folders_pc, "MAC", False)
    monkeypatch.setenv("ProgramFiles", str(tmp_path / "b"))
    for path in ("", "b", str(tmp_path / "rien"), str(tmp_path / "b"), str(tmp_path / "b" / "c")):
        with pytest.raises(ValueError):
            folders_pc.check(path)
