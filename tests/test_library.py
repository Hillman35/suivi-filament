"""Rangement des fichiers 3MF par dossier."""
import base64
import os

import pytest

from app import archive
from app.db import DB
from app.web import create_app
from tests.test_archive import box, make, wait  # noqa: F401
from tests.test_tracker import FakePrinter, env  # noqa: F401


@pytest.fixture
def lib(box, tmp_path):  # noqa: F811
    db, t, add, _ = box
    c = create_app(db, t, FakePrinter()).test_client()

    def send(seed, folder=None, model=True, name=None):
        with open(make(tmp_path / "envoi.3mf", seed, model=model), "rb") as file:
            raw = file.read()
        name = name or f"Objet {seed}.3mf"
        token = c.post("/api/envoi", json={"name": name, "size": len(raw)}).json["id"]
        return c.post(f"/api/envoi/{token}", json={"at": 0, "data": base64.b64encode(raw).decode(), "keep": True, "name": name, **({} if folder is None else {"folder": folder})}).json

    def new(name):
        return c.post("/api/library/folder", json={"name": name})
    return db, t, c, send, new, t.archive.root


def where(c):
    return sorted((f["folder"], f["name"]) for f in c.get("/api/library").json["files"])


def test_import_into_folder(lib):
    db, t, c, send, new, root = lib
    assert new("Bureau").json["name"] == "Bureau" and new("Été 2027").status_code == 200
    r = send(1, "Bureau")
    assert r["project_id"] and r["file"] == {"folder": "Bureau", "name": "Objet 1.3mf"} and os.listdir(os.path.join(root, "Bureau")) == ["Objet 1.3mf"]
    r = send(2)                                                      # gardé d'office, puis rangé
    assert r["file"]["folder"] == ""
    assert c.patch("/api/library/file", json={**r["file"], "to": "Bureau"}).json == {"folder": "Bureau", "name": "Objet 2.3mf"}
    assert send(2, "Été 2027")["file"]["folder"] == "Été 2027"       # réimporté ailleurs : déplacé, pas copié
    r = send(3, "Bureau", model=False, name="Pot.gcode.3mf")         # déjà découpé : rangé, mais pas un original
    assert r["project_id"] is None and r["file"] == {"folder": "Bureau", "name": "Pot.gcode.3mf"}
    assert "refused" in send(4, model=False) and "refused" in send(5, "Absent") and "refused" in send(5, "../x")
    assert where(c) == [("Bureau", "Objet 1.3mf"), ("Bureau", "Pot.gcode.3mf"), ("Été 2027", "Objet 2.3mf")]
    got = c.get("/api/library/file", query_string={"folder": "Bureau", "name": "Objet 1.3mf", "as": "Vase.3mf"})
    assert got.data[:2] == b"PK" and "Vase.3mf" in got.headers["Content-Disposition"]
    got.close()


def test_filed_files_are_never_dropped(lib, monkeypatch):
    db, t, c, send, new, root = lib
    new("Garage")
    monkeypatch.setattr(archive, "GB", 1000), monkeypatch.setattr(archive, "SPARE", 0)
    for seed in range(1, 12):
        send(seed, "Garage")
    assert len(where(c)) == 11 and c.get("/api/settings").json["files"]["count"] == 0
    c.put("/api/settings", json={"files_gb": 0})
    assert send(12, "Garage")["file"] and "refused" in send(13)
    assert c.post("/api/purge", json={"what": "all", "confirm": "EFFACER"}).status_code == 200
    assert len(where(c)) == 12 and len(c.get("/api/projects").json) == 12
    assert c.delete("/api/library/file", json={"folder": "Garage", "name": "Objet 3.3mf"}).status_code == 200
    assert len(where(c)) == len(c.get("/api/projects").json) == 11


def test_names_chosen_at_import(lib):
    db, t, c, send, new, root = lib
    new("Bureau")
    c.put("/api/settings", json={"files_gb": 0})                     # demandé par la personne : gardé quand même, avec ou sans dossier
    assert send(1, "", name="Mon vase.3mf")["file"] == {"folder": "", "name": "Mon vase.3mf"}
    assert send(1, "Bureau", name="Vase bleu.3mf")["file"] == {"folder": "Bureau", "name": "Vase bleu.3mf"}      # réimporté sous un autre nom
    assert send(2, "Bureau", name="Vase bleu.3mf")["file"]["name"] == "Vase bleu (2).3mf"
    assert send(2, "", model=False, name="Pot.gcode.3mf")["file"] == {"folder": "", "name": "Pot.gcode.3mf"}

    def rename(name, title, to="Bureau", folder="Bureau"):
        return c.patch("/api/library/file", json={"folder": folder, "name": name, "to": to, "as": title})
    assert rename("Vase bleu.3mf", "VASE BLEU").json["name"] == "VASE BLEU.3mf"
    assert rename("VASE BLEU.3mf", "a/b:c").json["name"] == "a b c.3mf"
    assert rename("Pot.gcode.3mf", "Pot rouge", folder="").json == {"folder": "Bureau", "name": "Pot rouge.gcode.3mf"}
    assert rename("a b c.3mf", " .3mf").status_code == 400
    assert len(where(c)) == 3 and len(c.get("/api/projects").json) == 3


def test_manage_folders(lib):
    db, t, c, send, new, root = lib
    new("bureau"), send(1, "bureau")
    for wrong in ("", "  ", ".x", "@eaDir", "a/b", "..", "a\\b", "fin.", "NUL", "x" * 51, "Bureau", "BASE DE DONNÉES", None):
        assert new(wrong).status_code == 400, wrong
    assert c.patch("/api/library/folder", json={"name": "bureau", "to": "Bureau"}).json["name"] == "Bureau"      # seulement la casse
    assert c.patch("/api/library/folder", json={"name": "Bureau", "to": "Maison"}).status_code == 200
    assert where(c) == [("Maison", "Objet 1.3mf")] and len(c.get("/api/projects").json) == 1
    maison = os.path.join(root, "Maison")
    open(os.path.join(maison, "notes.txt"), "w").close()
    assert c.delete("/api/library/folder", json={"name": "Maison"}).status_code == 400 and where(c) == [("Maison", "Objet 1.3mf")]
    os.unlink(os.path.join(maison, "notes.txt"))
    os.makedirs(os.path.join(maison, "@eaDir", "x"))
    send(2), new("Vide")
    make(os.path.join(root, "a.3mf"), 9), make(os.path.join(maison, "a.3mf"), 8)
    assert c.delete("/api/library/folder", json={"name": "Maison"}).json["moved"] == 2
    assert where(c) == [("", "Objet 1.3mf"), ("", "Objet 2.3mf"), ("", "a (2).3mf"), ("", "a.3mf")] and c.get("/api/library").json["folders"] == ["Vide"]
    c.put("/api/settings", json={"files_gb": 0})                     # rangé une fois : gardé ; les fichiers de la personne aussi
    assert where(c) == [("", "Objet 1.3mf"), ("", "a (2).3mf"), ("", "a.3mf")]
    for wrong in ({"folder": "", "name": "../filaments.db"}, {"folder": "..", "name": "a.3mf"}, {"folder": "", "name": "Vide"}, {}):
        assert c.delete("/api/library/file", json=wrong).status_code == 400
        assert c.get("/api/library/file", query_string=wrong).status_code == 400


def test_changes_made_outside(lib):
    """La personne crée, renomme et déplace dans File Station : l'application suit."""
    db, t, c, send, new, root = lib
    os.mkdir(os.path.join(root, "Figurines"))
    os.mkdir(os.path.join(root, "Sauvegardes"))
    a = send(1)["project_id"]
    os.rename(os.path.join(root, "Objet 1.3mf"), os.path.join(root, "Figurines", "Dragon.3mf"))
    assert where(c) == [("Figurines", "Dragon.3mf")] and c.get("/api/library").json["folders"] == ["Figurines"]
    os.rename(os.path.join(root, "Figurines"), os.path.join(root, "Jeux"))
    t.archive.tidy()
    row = db.one("SELECT * FROM files")
    assert row["category"] == "Jeux" and row["pinned"] == 1 and c.get("/api/projects").json[0]["id"] == a


def test_other_place_keeps_folders(lib, tmp_path):
    db, t, c, send, new, root = lib
    new("Bureau"), send(1, "Bureau"), send(2)
    other = tmp_path / "ailleurs"
    other.mkdir()
    db.set_settings({"files_dir": str(other)})
    t.archive.move()
    wait(t)
    assert where(c) == [("", "Objet 2.3mf"), ("Bureau", "Objet 1.3mf")] and os.listdir(root) == ["Bureau"] and os.listdir(os.path.join(root, "Bureau")) == []


def test_older_database(tmp_path):
    path = str(tmp_path / "vieille.db")
    db = DB(path)
    db.run("DROP TABLE files")
    db.run("CREATE TABLE files (key TEXT PRIMARY KEY, folder TEXT NOT NULL, name TEXT NOT NULL, size INTEGER NOT NULL, mtime INTEGER NOT NULL)")
    db.run("INSERT INTO files VALUES ('k', '/x', 'a.3mf', 1, 2)")
    db.conn.close()
    assert DB(path).one("SELECT * FROM files")["pinned"] == 0


def test_pictures(lib, tmp_path):
    import zipfile
    db, t, c, send, new, root = lib
    png = lambda n: b"\x89PNG\r\n\x1a\n" + bytes([n]) * 200      # noqa: E731

    def drop(name, **parts):
        with zipfile.ZipFile(os.path.join(root, name), "w") as z:
            for part, data in parts.items():
                z.writestr(part.replace("__", "/"), data)
        r = c.get("/api/library/picture", query_string={"folder": "", "name": name})
        return r.status_code, r.data, r.mimetype
    whole = "Auxiliaries/.thumbnails/thumbnail_3mf.png"
    assert drop("a.3mf", **{"Metadata/plate_1.png": png(1), whole: png(2)}) == (200, png(2), "image/png")
    assert drop("b.3mf", **{"Metadata/plate_10.png": png(1), "Metadata/plate_2.png": png(2), whole: b""})[1] == png(2)
    assert drop("c.3mf", x="rien")[0] == drop("d.3mf", **{whole: "<svg onload=alert(1)>" * 20})[0] == 404
    small, middle = "Auxiliaries/.thumbnails/thumbnail_3mf.png", "Auxiliaries/.thumbnails/thumbnail_middle.png"
    drop("f.3mf", **{small: png(1), middle: png(2), "Auxiliaries/Model Pictures/a.webp": b"RIFF0000WEBP" + b"x" * 200, "Auxiliaries/Profile Pictures/b.svg": b"<svg>"})
    ask = lambda **q: c.get("/api/library/picture", query_string={"name": "f.3mf", **q})      # noqa: E731
    assert ask().data == png(1) and ask(large=1).data == png(2) and ask(photo=0).mimetype == "image/webp" and ask(photo=1).status_code == 404
    assert c.get("/api/library/photos", query_string={"name": "f.3mf"}).json == {"count": 1}
    assert c.get("/api/library/photos", query_string={"name": "a.3mf"}).json == {"count": 0}
    open(os.path.join(root, "e.3mf"), "w").close()
    assert c.get("/api/library/photos", query_string={"name": "e.3mf"}).json == {"count": 0}
    assert c.get("/api/library/picture", query_string={"name": "e.3mf"}).status_code == 404
    assert c.get("/api/library/picture", query_string={"name": "../e.3mf"}).status_code == 400


def test_scan(lib, tmp_path):
    db, t, c, send, new, root = lib
    new("Figurines")
    for path in ("a.3mf", "Figurines/b.3mf", "Figurines/Mario/Grand/c.3mf", "Perso/d.3mf", "Perso/@eaDir/x.3mf", "Base de données/x.3mf", "Perso/note.txt"):
        os.makedirs(os.path.dirname(os.path.join(root, path)), exist_ok=True)
        make(os.path.join(root, path), 1)
    shown = [("", "a.3mf"), ("Figurines", "b.3mf"), ("Perso", "d.3mf")]
    assert where(c) == shown                                         # le premier niveau se lit sans scan
    r = c.post("/api/library/scan", json={}).json
    assert (r["found"], r["below"], r["denied"], r["complete"], r["deep"]) == (4, 1, 0, True, ["Figurines/Mario/Grand"])
    deep = {"folder": "Figurines/Mario/Grand", "name": "c.3mf"}
    assert where(c) == sorted([*shown, tuple(deep.values())])
    assert db.all("SELECT * FROM files") == []                       # trouvés, mais jamais considérés comme les nôtres
    got = c.get("/api/library/file", query_string=deep)
    assert got.status_code == 200
    got.close()
    for folder in ("Figurines/../Perso", "Figurines//Mario", "../3mf/Perso", "Perso/@eaDir", "Base de données/x", "Figurines/Mario/Grand/.."):
        assert c.get("/api/library/file", query_string={"folder": folder, "name": "c.3mf"}).status_code == 400
    assert c.patch("/api/library/file", json={**deep, "to": deep["folder"], "as": "Nouveau"}).json == {"folder": deep["folder"], "name": "Nouveau.3mf"}
    assert c.patch("/api/library/file", json={"folder": "", "name": "a.3mf", "to": deep["folder"]}).status_code == 400
    assert c.patch("/api/library/file", json={"folder": deep["folder"], "name": "Nouveau.3mf", "to": "Perso"}).json["folder"] == "Perso"
    assert c.get("/api/library").json["deep"] == [] and "scan_found" not in c.get("/api/settings").json


@pytest.mark.skipif(os.name == "nt", reason="liens symboliques")
def test_scan_ignores_links(lib, tmp_path):
    db, t, c, send, new, root = lib
    out = tmp_path / "ailleurs" / "x"
    out.mkdir(parents=True), make(out / "secret.3mf", 1), new("Bureau")
    os.symlink(out.parent, os.path.join(root, "Bureau", "lien")), os.symlink(out.parent, os.path.join(root, "lien"))
    assert c.post("/api/library/scan", json={}).json["found"] == 0
    assert c.get("/api/library/file", query_string={"folder": "Bureau/lien/x", "name": "secret.3mf"}).status_code == 400


def test_open_in_studio(lib):
    """Un fichier rangé est servi à Bambu Studio sans repasser par le navigateur ; l'original ne bouge pas."""
    db, t, c, send, new, root = lib
    new("Été")
    f = send(1, "Été", name="Vase é.3mf")["file"]
    r = c.post("/api/library/open", json=f)
    assert r.status_code == 200 and r.json["path"].endswith("/Vase_e.3mf")
    with open(os.path.join(root, "Été", "Vase é.3mf"), "rb") as file:
        original = file.read()
    c.delete("/api/library/file", json=f)
    got = c.get(r.json["path"])
    assert got.data == original and where(c) == []
    got.close()
    assert c.post("/api/library/open", json=f).status_code == 400
    assert c.post("/api/library/open", json={"folder": "..", "name": "x.3mf"}).status_code == 400
