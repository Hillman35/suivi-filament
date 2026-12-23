import base64
import os
import zipfile

import pytest

from app import archive, backup
from app.web import create_app
from tests.test_tracker import FakePrinter, env, nas_only  # noqa: F401


def make(path, seed, model=False, size=300):
    with zipfile.ZipFile(path, "w") as z:
        fixed = zipfile.ZipInfo       # date fixe : le même contenu donne le même fichier
        z.writestr(fixed("Metadata/plate_1.gcode"), bytes([seed]) * size)
        z.writestr(fixed("3D/3dmodel.model"), '<model><triangle v1="0"/></model>' if model else "<model><resources/></model>")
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
    assert count() == 0 and c.get("/api/settings").json["files"]["size"] == 0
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


@pytest.fixture
def nas(box, tmp_path, monkeypatch):
    """Volumes simulés, avec un dossier partagé qui contient déjà un fichier de la personne."""
    from app import folders
    share = tmp_path / "nas" / "volume1" / "docs" / "3MF"
    share.mkdir(parents=True)
    (tmp_path / "nas" / "volume1" / "@appstore").mkdir()
    (share / "p1.gcode.3mf").write_bytes(b"a moi")
    monkeypatch.setattr(folders, "ROOT", str(tmp_path / "nas"))
    db, t, *_ = box
    return share, create_app(db, t, FakePrinter()).test_client()


def wait(t):
    while (mover := t.archive.mover):
        mover.join()


@nas_only
def test_move_to_shared_folder(box, nas):
    db, t, add, count = box
    share, c = nas
    a, b = add(1), add(2)
    raw = c.get(f"/api/prints/{a}/file").data
    assert [f["name"] for f in c.post("/api/folders", json={}).json["folders"]] == ["docs"]
    sub = c.post("/api/folders", json={"path": str(share.parent)}).json
    assert sub["label"] == "docs" and sub["parent"] == "" and sub["folders"][0]["name"] == "3MF"
    assert c.put("/api/files-dir", json={"path": str(share)}).json["ok"]
    wait(t)
    assert sorted(os.listdir(share)) == ["p1 (2).gcode.3mf", "p1.gcode.3mf", "p2.gcode.3mf"] and count() == 0
    assert c.get(f"/api/prints/{a}/file").data == raw and (share / "p1.gcode.3mf").read_bytes() == b"a moi"
    add(3)
    assert c.get("/api/files").json["folder"] == "docs/3MF" and c.get("/api/files").json["count"] == 3
    (share / "p2.gcode.3mf").write_bytes(b"retravaille")                   # modifiée par la personne
    c.put("/api/settings", json={"files_gb": 0})
    assert sorted(os.listdir(share)) == ["p1.gcode.3mf", "p2.gcode.3mf"]


@nas_only
def test_folder_must_be_a_share(nas, tmp_path):
    share, c = nas
    os.symlink("/etc", share / "lien")
    for path in ("/etc", str(share / ".." / ".." / ".." / ".."), str(tmp_path / "nas" / "volume1"),
                 str(tmp_path / "nas" / "volume1" / "@appstore"), str(share / "lien")):
        assert c.put("/api/files-dir", json={"path": path}).status_code == 400
        assert c.post("/api/folders", json={"path": path}).status_code == 400
    assert c.put("/api/files-dir", json={"path": str(share / "absent")}).json["ok"] is False


def test_unplugged_folder_forgets_nothing(box, nas):
    db, t, add, _ = box
    share, c = nas
    c.put("/api/files-dir", json={"path": str(share)})
    pid = add(1)
    os.rename(share, str(share) + "-debranche")
    t.archive.tidy()
    add(2)
    assert not c.get("/api/files").json["ready"] and c.get(f"/api/prints/{pid}/file").status_code == 400
    os.rename(str(share) + "-debranche", share)
    t.archive.tidy()
    assert c.get(f"/api/prints/{pid}/file").status_code == 200
    os.unlink(share / "p1 (2).gcode.3mf")                                  # enlevée par la personne
    t.archive.tidy()
    assert not c.get("/api/prints").json["prints"][-1]["has_file"]


@nas_only
def test_package_share(box, nas, tmp_path):
    """Dossier partagé créé par DSM avec le paquet, vu à travers le lien que DSM pose."""
    db, t, add, count = box
    docs, c = nas
    share, link = tmp_path / "nas" / "volume1" / "SuiviFilament", str(tmp_path / "lien")
    add(1)
    t.archive.adopt(link)                                   # DSM ne l'a pas encore créé : rien ne change
    assert count() == 1 and db.settings()["share_seen"] == "0"
    share.mkdir()
    os.symlink(share, link)
    t.archive.adopt(link)
    wait(t)
    assert os.listdir(share) == ["p1.gcode.3mf"] and count() == 0 and c.get("/api/files").json["folder"] == "SuiviFilament"
    c.put("/api/files-dir", json={"path": ""})              # retour voulu au dossier interne : respecté ensuite
    wait(t)
    t.archive.adopt(link)
    assert db.settings()["files_dir"] == "" and count() == 1
    for seen in ("0", "1", str(share)):                     # mise à jour avec un dossier déjà choisi, même nom gardé
        db.set_settings({"share_seen": seen, "files_dir": str(docs)})
        t.archive.adopt(link)
        assert db.settings()["files_dir"] == str(docs) and db.settings()["share_seen"] == str(share)
    other = tmp_path / "nas" / "volume1" / "Impression 3D"
    other.mkdir()
    for seen in ("0", "1", str(share)):                     # autre nom donné à la mise à jour : c'est le nouveau choix
        db.set_settings({"share_seen": seen, "files_dir": str(docs)})
        t.archive.adopt(str(other))
        assert db.settings()["files_dir"] == str(other)
    wait(t)
    assert os.listdir(other) == ["p1.gcode.3mf"] and "p1.gcode.3mf" in os.listdir(docs)      # le fichier de la personne reste
    assert "share_seen" not in c.get("/api/settings").json


@nas_only
def test_package_share_without_rights(box, nas, tmp_path, monkeypatch):
    from app import folders
    db, t, *_ = box
    share = tmp_path / "nas" / "volume1" / "SuiviFilament"
    share.mkdir()
    monkeypatch.setattr(folders, "writable", lambda _: False)
    t.archive.adopt(str(share))
    assert db.settings()["files_dir"] == "" and db.settings()["share_seen"] == "0"      # nouvel essai au prochain démarrage
