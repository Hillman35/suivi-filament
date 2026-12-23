import base64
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


def project(path, plates=(), seed=0):
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("3D/3dmodel.model", f'<model><triangle v1="{seed}"/></model>')
        z.writestr("Metadata/model_settings.config", "<config>" + "".join(
            f'<plate><metadata key="plater_name" value="{p}"/></plate>' for p in plates) + "</config>")
    return str(path)


def test_original_follows_its_print(box, tmp_path, monkeypatch):
    db, t, add, count = box
    clock = [100]
    monkeypatch.setattr(archive, "now", lambda: clock[0])
    old = t.archive.add_project(project(tmp_path / "a", ["Tête"]), "Été n°1.3mf")
    clock[0] = 300
    new = t.archive.add_project(project(tmp_path / "b", seed=1), "Été n°1.3mf")
    cn = t.archive.add_project(project(tmp_path / "c", seed=2), "马里奥.3mf")
    cn2 = t.archive.add_project(project(tmp_path / "d", seed=3), "日本の家.3mf")

    def linked(name, at, status="done"):
        p = t.archive.attach([{"name": name, "started_at": at, "status": status, "project_id": None, "project_set": 0}])[0]["project"]
        return p and p["id"]
    assert linked("Été n°1", 200) == old and linked("Été n°1_plate_2", 400) == new
    assert linked("Été n°1_Tête", 400) == old and linked("Ete_n_1", 50) == old        # nom simplifié, vérifié après coup
    assert linked("Été n°12", 400) is None and linked("Été n°1", 400, "manual") is None
    from app.handoff import safe_name
    assert linked(safe_name("马里奥.3mf")[:-4] + "_plate_3", 400) == cn and linked("日本の家", 400) == cn2


def test_choose_and_download_original(box, tmp_path):
    db, t, add, count = box
    c = create_app(db, t, FakePrinter()).test_client()
    pid = add(1)
    raw = open(project(tmp_path / "a"), "rb").read()

    def send(name, data):
        token = c.post("/api/envoi", json={"name": name, "size": len(data)}).json["id"]
        return c.post(f"/api/envoi/{token}", json={"at": 0, "data": base64.b64encode(data).decode(), "keep": True, "name": name}).json
    r = send("Autre.3mf", raw)
    assert c.get(r["path"]).data == raw and send("Autre.3mf", raw)["project_id"] == r["project_id"]
    assert "déjà découpé" in send("x.3mf", (tmp_path / "in.3mf").read_bytes())["refused"]
    assert c.get("/api/prints").json["prints"][0]["project"] is None
    assert c.get(f"/api/prints/{pid}/file?kind=original").status_code == 400
    c.put(f"/api/prints/{pid}/project", json={"project_id": r["project_id"]})
    assert c.get(f"/api/prints/{pid}/file?kind=original&name=a.3mf").data == raw
    saved = backup.dump(db)
    backup.restore(db, saved)
    t.archive.tidy()
    assert c.get("/api/prints").json["prints"][0]["project"]["chosen"]
    c.put(f"/api/prints/{pid}/project", json={"project_id": None})
    assert c.get("/api/prints").json["prints"][0]["project"] is None and len(c.get("/api/projects").json) == 1
    c.put("/api/settings", json={"files_gb": 0})
    assert c.get("/api/projects").json == [] and count() == 0
    backup.restore(db, saved)                                  # le projet n'est plus là : pas de lien mort
    assert c.get("/api/prints").json["prints"][0]["project"] is None
