from app.barcodes import normal
from app.web import create_app
from tests.test_tracker import FakePrinter, env  # noqa: F401


def look(c, code):
    return c.post("/api/barcode", json={"barcode": code}).json


def test_normal():
    assert normal(" 0850076167455\n") == normal("850076167455") == "850076167455"
    assert normal("çé&à(çé&(è-_") == "921059215768"       # clavier français, lecteur réglé en américain
    assert normal("§ç") == "" and normal("<script>") == "" and normal(None) == ""


def test_known_label_then_own_choice(env):  # noqa: F811
    c = create_app(env[0], env[1], FakePrinter()).test_client()
    r = look(c, "6975337031178")
    assert r["source"] == "bambu"
    assert (r["fields"]["material"], r["fields"]["variant"], r["fields"]["color_name"]) == ("PLA", "Basic", "Noir")
    assert look(c, "10101")["fields"] == r["fields"] and look(c, "921059215768")["source"] == "bambu"
    assert look(c, "4006381333931")["source"] == ""
    assert c.post("/api/barcode", json={"barcode": "abc"}).status_code == 400
    spool = {"brand": "Autre", "material": "PETG", "color_name": "Bleu", "color_hex": "0000FF", "initial_g": 750, "price": "19,9"}
    before = len(c.get("/api/state").json["spools"])
    assert c.post("/api/spools", json={**spool, "barcode": "4006381333931"}).status_code == 201
    assert c.post("/api/spools", json={**spool, "barcode": "10101"}).status_code == 201     # code couleur : rien à retenir
    r = look(c, "04006381333931")
    assert r["source"] == "mine" and r["fields"]["initial_g"] == 750 and r["fields"]["price"] == 19.9
    assert look(c, "10101")["source"] == "bambu"
    assert len(c.get("/api/state").json["spools"]) == before + 2

    saved = c.get("/api/backup").json
    old = {**saved, "data": {k: v for k, v in saved["data"].items() if k != "barcodes"}}
    assert c.post("/api/restore", json=old).status_code == 200 and look(c, "4006381333931")["source"] == ""
    assert c.post("/api/restore", json=saved).status_code == 200 and look(c, "4006381333931")["source"] == "mine"


def test_scanner_setting(env):  # noqa: F811
    c = create_app(env[0], env[1], FakePrinter()).test_client()
    assert c.get("/api/state").json["scanner"] is False
    c.put("/api/settings", json={"scanner": True})
    assert c.get("/api/state").json["scanner"] is True
