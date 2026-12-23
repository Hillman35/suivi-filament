"""Écran d'installation du paquet NAS : liste des dossiers partagés et nom libre."""
import json
import os
import re
import subprocess

import pytest

pytestmark = pytest.mark.skipif(os.name == "nt", reason="paquet NAS")
HERE = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "synology", "assistant")


@pytest.fixture
def ask(tmp_path):
    def run():
        with open(os.path.join(HERE, "dossier_uifile.sh"), encoding="utf-8") as script, open(os.path.join(HERE, "page.json"), encoding="utf-8") as page:
            (tmp_path / "page.sh").write_text(script.read().replace("@PAGE@", page.read()), encoding="utf-8")
        subprocess.run(["sh", str(tmp_path / "page.sh")], check=True, env={"PATH": os.environ["PATH"], "SUIVI_RACINE": str(tmp_path), "SYNOPKG_TEMP_LOGFILE": str(tmp_path / "out")})
        field = json.loads((tmp_path / "out").read_text(encoding="utf-8"))[0]["items"][0]["subitems"][0]
        return field["defaultValue"], [row[0] for row in field["store"]["data"]], field["validator"]["regex"]["expr"]
    return run


def test_lists_shares(ask, tmp_path):
    assert ask()[:2] == ("SuiviFilament", ["SuiviFilament"])                       # rien de lisible : le nom d'office reste
    for name in ("volume1/Médias", "volume2/Impression 3D", "volume1/homes", "volume1/@appstore", "volume1/#recycle", "volume1/a&b", 'volume1/a"b', "volumeUSB1/cle"):
        (tmp_path / name).mkdir(parents=True)
    assert ask()[:2] == ("SuiviFilament", ["SuiviFilament", "Impression 3D", "Médias"])
    saved = tmp_path / "var/packages/SuiviFilament/var"
    saved.mkdir(parents=True), (saved / "partage").write_text("Médias\n", encoding="utf-8")
    assert ask()[:2] == ("Médias", ["Médias", "Impression 3D"])


def test_names(ask):
    rule = re.compile(ask()[2].strip("/"))
    for good in ("SuiviFilament", "Impression 3D", "Médias", "a", "_x-", "v1.2", "x" * 32):
        assert rule.match(good), good
    for bad in ("", "home", "Homes", "a/b", "../x", " a", "a ", "a.", ".a", "@a", "#a", 'a"b', "a&b", "a\\b", "{{x}}", "x" * 33):
        assert not rule.match(bad), bad
