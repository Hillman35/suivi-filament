"""Filaments demandés par un fichier 3MF, lus par le serveur pour la pastille de l'onglet Fichiers."""
import json
import os
import zipfile

import pytest

from app import needs
from tests.test_archive import box  # noqa: F401
from tests.test_library import lib  # noqa: F401
from tests.test_tracker import env  # noqa: F401

SETTINGS = {"filament_type": ["PLA", "PETG", "PLA"], "filament_colour": ["#ffffff", "#0A2989FF", "#00000000"],
            "filament_settings_id": ["Bambu PLA Basic @BBL A1", "Generic PETG", "Bambu PLA Matte @BBL A1"], "enable_support": "1", "support_filament": "0"}
MODEL = """<config><object id="2"><metadata key="name" value="x"/><metadata key="extruder" value="1"/><part id="1"/><part id="2"><metadata key="extruder" value="2"/></part></object>
<object id="4"><metadata key="extruder" value="1"/></object>
<plate><metadata key="plater_id" value="1"/><metadata key="plater_name" value="Corps"/><model_instance><metadata key="object_id" value="2"/></model_instance></plate>
<plate><metadata key="plater_id" value="2"/><model_instance><metadata key="object_id" value="4"/></model_instance></plate><plate><metadata key="plater_id" value="3"/></plate></config>"""
SLICE = """<config><plate><metadata key="index" value="2"/><filament id="1" type="PLA" color="#FFFFFF" used_g="12.5"/><filament id="2" type="PETG" color="#0A2989" used_g="0"/></plate>
<plate><metadata key="index" value="1"/><filament id="2" color="" used_g="3"/></plate></config>"""


def make(path, **parts):
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        for name, text in parts.items():
            z.writestr({"settings": "Metadata/project_settings.config", "model": "Metadata/model_settings.config", "cut": "Metadata/slice_info.config",
                        "layers": "Metadata/custom_gcode_per_layer.xml", "shape": "3D/Objects/a.model"}[name], json.dumps(text) if isinstance(text, dict) else text)
    return str(path)


CASES = {
    "project": dict(settings=SETTINGS, model=MODEL),
    "painted": dict(settings=SETTINGS, model=MODEL, shape="<triangle " + "x" * 3000000 + ' paint_color="8"/>'),
    "layers": dict(settings=SETTINGS, model=MODEL, layers='<c><plate><plate_info id="2"/><layer type="2" extruder="3"/><layer type="1" extruder="2"/></plate></c>'),
    "sliced": dict(settings=SETTINGS, model=MODEL, cut=SLICE),
    "nomodel": dict(settings=SETTINGS),
}


def short(plates):
    return [(p["no"], p["name"], [(n["slot"], n["material"], n["color"], n["label"], n["grams"], n.get("maybe")) for n in p["needs"]]) for p in plates]


WHITE, BLUE, CLEAR = (1, "PLA", "FFFFFF", "Bambu PLA Basic"), (2, "PETG", "0A2989", "Generic PETG"), (3, "PLA", "E8E8E8", "Bambu PLA Matte")


@pytest.mark.parametrize("case, expected", [
    ("project", [("1", "Corps", [(*WHITE, None, False), (*BLUE, None, False)]), ("2", "", [(*WHITE, None, False)])]),
    ("painted", [("1", "Corps", [(*WHITE, None, False), (*BLUE, None, False), (*CLEAR, None, True)]), ("2", "", [(*WHITE, None, False), (*BLUE, None, True), (*CLEAR, None, True)])]),
    ("layers", [("1", "Corps", [(*WHITE, None, False), (*BLUE, None, False)]), ("2", "", [(*WHITE, None, False), (*CLEAR, None, False)])]),
    ("sliced", [("2", "", [(*WHITE, 12.5, None)]), ("1", "Corps", [(*BLUE, 3.0, None)])]),
    ("nomodel", [("1", "", [(*WHITE, None, False), (*BLUE, None, False), (*CLEAR, None, False)])]),
])
def test_read(tmp_path, case, expected):
    assert short(needs.read(make(tmp_path / "a.3mf", **CASES[case]))) == expected


def test_endpoint(lib, monkeypatch):  # noqa: F811
    db, t, c, send, new, root = lib
    new("Bureau")

    def ask(**what):
        return c.post("/api/library/needs", json=what)
    make(os.path.join(root, "Bureau", "a.3mf"), **CASES["sliced"]), make(os.path.join(root, "Bureau", "b.3mf"), cut="<abîmé")
    with open(os.path.join(root, "Bureau", "c.3mf"), "w") as file:
        file.write("pas un zip")
    r = ask(folder="Bureau").json
    assert r["more"] is False and r["files"]["b.3mf"] is r["files"]["c.3mf"] is None and r["files"]["a.3mf"][0]["needs"][0]["grams"] == 12.5
    monkeypatch.setattr(needs, "read", lambda path: pytest.fail("déjà lu"))
    assert ask(folder="Bureau").json == r and ask(folder="Bureau", name="a.3mf").json["files"] == {"a.3mf": r["files"]["a.3mf"]}
    monkeypatch.undo()
    make(os.path.join(root, "Bureau", "a.3mf"), **CASES["nomodel"]), os.unlink(os.path.join(root, "Bureau", "b.3mf"))      # remplacé : relu ; effacé : oublié
    assert ask(folder="Bureau").json["files"]["a.3mf"][0]["needs"][0]["grams"] is None
    assert db.one("SELECT COUNT(*) n FROM file_needs")["n"] == 2
    monkeypatch.setattr(needs, "SECONDS", -1), db.run("DELETE FROM file_needs")
    assert [ask(folder="Bureau").json["more"] for _ in range(2)] == [True, False]
    assert ask(folder="Bureau", name="../x.3mf").status_code == 400 and ask(folder="..").json["files"] == {}
