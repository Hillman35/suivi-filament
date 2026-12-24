"""Sauvegarde quotidienne dans le dossier partagé du NAS."""
import json
import os

import pytest

from app import autobackup
from app.web import create_app
from tests.test_tracker import FakePrinter, env  # noqa: F401


pytestmark = pytest.mark.skipif(os.name == "nt", reason="dossier partagé du NAS")


@pytest.fixture
def nas(env, tmp_path):  # noqa: F811
    db, t, *_ = env
    share = tmp_path / "SuiviFilament"
    app = create_app(db, t, FakePrinter(), share=str(share))
    return db, share, app.extensions["sauvegarde"], app.test_client()


def test_daily_copy_and_import(nas):
    db, share, auto, c = nas
    assert not auto.run() and not share.exists() and "DSM" in c.get("/api/settings").json["backups"]["error"]     # partage absent : jamais créé à sa place
    share.mkdir()
    (share / "vase.3mf").write_bytes(b"3mf")
    assert auto.run()
    folder = share / autobackup.SUBFOLDER
    (name,) = os.listdir(folder)
    before = (folder / name).stat().st_mtime_ns
    assert auto.run() and (folder / name).stat().st_mtime_ns == before                  # sans changement, les disques peuvent dormir
    view = c.get("/api/settings").json["backups"]
    assert view["folder"] == "SuiviFilament/Base de données" and view["error"] == "" and [f["name"] for f in view["files"]] == [name]
    spools = len(db.spools())
    db.run("DELETE FROM slots"), db.run("DELETE FROM spools")
    assert c.post("/api/restore", json={"copy": name}).json == {"spools": spools} and len(db.spools()) == spools
    db.run("UPDATE spools SET location = 'étagère'")
    assert auto.run() and "étagère" in (folder / name).read_text(encoding="utf-8")
    os.unlink(folder / name)
    assert auto.run() and (folder / name).exists()                                      # effacée par erreur : réécrite


def test_deposited_files(nas, tmp_path):
    db, share, auto, c = nas
    folder = share / autobackup.SUBFOLDER
    folder.mkdir(parents=True)
    (folder / "du PC.json").write_text(json.dumps(c.get("/api/backup").json), encoding="utf-8")
    (folder / "abime.json").write_text("{")
    (folder / "liste.json").write_text("[]")
    (tmp_path / "secret.json").write_text("{}")
    os.symlink(tmp_path / "secret.json", folder / "lien.json")
    assert {f["name"] for f in c.get("/api/settings").json["backups"]["files"]} == {"du PC.json", "abime.json", "liste.json"}
    assert c.post("/api/restore", json={"copy": "du PC.json"}).status_code == 200
    spools = len(db.spools())
    for wrong in ("abime.json", "liste.json", "lien.json", "../vase.json", "", None, ["x"]):
        assert c.post("/api/restore", json={"copy": wrong}).status_code == 400
    assert len(db.spools()) == spools
    assert c.put("/api/backup-dir", json={"path": ""}).status_code == 404                # le nom se choisit dans l'assistant


def test_folder_is_there_from_the_start(nas):
    db, share, auto, c = nas
    share.mkdir()
    db.run("DELETE FROM slots"), db.run("DELETE FROM spools"), db.run("DELETE FROM products")
    assert not auto.run() and os.listdir(share) == [autobackup.SUBFOLDER] and os.listdir(share / autobackup.SUBFOLDER) == []
