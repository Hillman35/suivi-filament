"""« Tout supprimer » à la désinstallation : tout ce qui vient de l'application, rien d'autre."""
import os

import pytest

from app import uninstall
from app.archive import Archive
from app.db import DB
from tests.test_archive import make

pytestmark = pytest.mark.skipif(os.name == "nt", reason="paquet NAS")


def tree(root):
    return sorted(os.path.relpath(os.path.join(d, n), root) for d, dirs, files in os.walk(root) for n in dirs + files)


@pytest.fixture
def nas(tmp_path):
    var, share = tmp_path / "var", tmp_path / "volume1" / "Impression 3D"
    (var / "data").mkdir(parents=True), share.mkdir(parents=True), (tmp_path / "tmp").mkdir()
    (var / "suivi.log").write_text("x")
    db = DB(str(var / "data" / "filaments.db"))
    archive = Archive(db, str(var / "data"))

    def add(seed, folder, name):
        archive.add_import(make(tmp_path / "in.3mf", seed, model=True), name, folder)
    return db, archive, var, share, str(tmp_path / "tmp"), add


def test_removes_only_ours(nas, tmp_path):
    db, archive, var, share, tmp, add = nas
    db.set_settings({"files_dir": str(share)})
    archive.library.create("Bureau"), archive.library.create("Vide"), archive.library.create("Garage")
    add(1, "Bureau", "a.3mf"), add(2, "", "b.3mf"), add(3, "Garage", "retouche.3mf")
    (share / "Garage" / "retouche.3mf").write_bytes(b"travail de la personne")
    (share / "photo.jpg").write_text("x"), (share / "Bureau" / "@eaDir").mkdir()
    (share / "Vacances").mkdir(), (share / "Vacances" / "plage.jpg").write_text("x")
    (share / "Base de données").mkdir()
    for name in ("filaments-2026-12-23.json", "ma copie.json"):
        (share / "Base de données" / name).write_text("{}")
    outside = tmp_path / "ailleurs"
    outside.mkdir(), (outside / "filaments-2026-12-23.json").write_text("{}")
    os.symlink(outside, share / "lien")
    db.conn.close()
    uninstall.clean(str(var), tmp, [str(share), "/n/existe/pas"])
    assert tree(share) == ["Base de données", "Base de données/ma copie.json", "Garage", "Garage/retouche.3mf", "Vacances", "Vacances/plage.jpg", "lien", "photo.jpg"]
    assert os.listdir(outside) and os.listdir(var) == []


def test_everything_goes_when_all_is_ours(nas):
    db, archive, var, share, tmp, add = nas
    db.set_settings({"files_dir": str(share)})
    archive.library.create("Bureau")
    add(1, "Bureau", "a.3mf"), add(2, "", "b.3mf")
    (share / "Base de données").mkdir(), (share / "Base de données" / "filaments-2026-12-23.json").write_text("{}")
    db.conn.close()
    uninstall.clean(str(var), tmp, [str(share)])
    assert tree(share) == [] and share.is_dir() and os.listdir(var) == []


def test_folder_chosen_elsewhere(nas, tmp_path):
    """Dossier choisi dans l'application, hors du dossier partagé du paquet : il reste, sans nos copies ni leurs dossiers."""
    db, archive, var, share, tmp, add = nas
    other = tmp_path / "volume1" / "documents" / "3MF"
    (other / "Vide à moi").mkdir(parents=True)
    db.set_settings({"files_dir": str(other)})
    archive.library.create("Bureau")
    add(1, "Bureau", "a.3mf"), add(2, "", "b.3mf")
    db.conn.close()
    uninstall.clean(str(var), tmp, [str(share)])
    assert tree(other) == ["Vide à moi"]


def test_broken_database(nas):
    db, archive, var, share, tmp, add = nas
    db.conn.close()
    (var / "data" / "filaments.db").write_text("abimée")
    (share / "à moi.3mf").write_text("x")
    uninstall.clean(str(var), tmp, [str(share)])
    assert tree(share) == ["à moi.3mf"] and os.listdir(var) == []


def test_existing_folder_is_left_as_it_was(nas, tmp_path):
    """Dossier partagé déjà utilisé par la personne, scanné par l'application, où elle a aussi importé un fichier."""
    db, archive, var, share, tmp, add = nas
    (share / "Vide").mkdir(), (share / "Figurines" / "Mario").mkdir(parents=True), (share / "Atelier").mkdir()
    for path in ("racine.3mf", "Figurines/a.3mf", "Figurines/Mario/b.3mf"):
        make(share / path, 7)
    before = tree(share)
    db.set_settings({"files_dir": str(share)})
    assert archive.library.scan()["found"] == 3
    add(1, "Figurines", "importé.3mf"), add(2, "Atelier", "autre.3mf"), archive.library.create("Neuf"), add(3, "Neuf", "x.3mf")
    archive.library.rename("Neuf", "Encore neuf")
    archive.library.move("", "racine.3mf", "Atelier"), archive.library.move("Atelier", "racine.3mf", "")
    db.conn.close()
    uninstall.clean(str(var), tmp, [str(share)])
    assert tree(share) == before
