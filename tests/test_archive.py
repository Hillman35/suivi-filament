import os
import zipfile

import pytest

from app import archive, backup
from app.web import create_app
from tests.test_tracker import FakePrinter, env  # noqa: F401


def make(path, seed, model=False, size=300):
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("Metadata/plate_1.gcode", bytes([seed]) * size)
        z.writestr("3D/3dmodel.model", '<model><triangle v1="0"/></model>' if model else "<model><resources/></model>")
    return str(path)


@pytest.fixture
def box(env, tmp_path):  # noqa: F811
    db, t, *_ = env

    def add(seed, **kw):
        pid = db.run("INSERT INTO prints (name, started_at, ended_at, status) VALUES (?, 1, 2, 'done')", (f"p{seed}",)).lastrowid
        t.archive.keep(pid, make(tmp_path / "in.3mf", seed, **kw))
        return pid
    return db, t, add, lambda: len(os.listdir(t.archive.root))


def test_keep_and_download(box, tmp_path):
    db, t, add, count = box
    c = create_app(db, t, FakePrinter()).test_client()
    a, b, m = add(1), add(1), add(2, model=True)
    assert count() == 2                                       # relancée : une seule copie
    rows = {p["id"]: p for p in c.get("/api/prints").json["prints"]}
    assert rows[a]["has_file"] and not rows[a]["file_model"] and rows[m]["file_model"]
    r = c.get(f"/api/prints/{m}/file", query_string={"name": "Été / 1.3mf"})
    assert r.data == (tmp_path / "in.3mf").read_bytes() and len(r.data) == rows[m]["file_size"]
    assert "filename*=UTF-8''%C3%89t%C3%A9" in r.headers["Content-Disposition"]
    c.delete(f"/api/prints/{a}", json={})
    assert count() == 2 and c.get(f"/api/prints/{b}/file").status_code == 200
    c.delete(f"/api/prints/{b}", json={})
    assert count() == 1


def test_limit_drops_oldest(box, monkeypatch):
    db, t, add, count = box
    monkeypatch.setattr(archive, "GB", 1000)
    monkeypatch.setattr(archive, "SPARE", 0)
    c = create_app(db, t, FakePrinter()).test_client()
    ids = [add(i, size=1000) for i in range(1, 6)]            # environ 1,3 ko chacun pour 5 ko
    kept = [i for i in ids if db.one("SELECT file_key FROM prints WHERE id = ?", (i,))["file_key"]]
    assert kept == ids[-count():] and 0 < count() < 5
    assert not db.one("SELECT file_key FROM prints WHERE id = ?", (add(9, size=9000),))["file_key"] and count() == len(kept)
    assert c.put("/api/settings", json={"files_gb": 3}).status_code == 400
    c.put("/api/settings", json={"files_gb": 0})
    assert count() == 0 and c.get("/api/settings").json["files"] == {"count": 0, "size": 0}
    add(1)
    assert count() == 0


def test_restore_cannot_reach_other_files(box):
    db, t, add, count = box
    pid = add(1)
    saved = backup.dump(db)
    saved["data"]["prints"][0]["file_key"] = "../filaments"
    backup.restore(db, saved)
    t.archive.tidy()
    assert not db.one("SELECT file_key FROM prints WHERE id = ?", (pid,))["file_key"] and count() == 0


def test_full_disk_and_bad_file(box, monkeypatch, tmp_path):
    db, t, add, count = box
    monkeypatch.setattr(archive, "SPARE", 1 << 60)
    add(1)
    (tmp_path / "x").write_bytes(b"abc")
    t.archive.keep(1, str(tmp_path / "x"))
    assert count() == 0
