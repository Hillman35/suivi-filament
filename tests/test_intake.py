"""Import de bobines depuis un tableau."""
import base64
import io
import zipfile

import pytest

from app import sheet
from app.intake import amount, guess, template
from app.web import create_app
from tests.test_tracker import FakePrinter, env  # noqa: F401


@pytest.fixture
def app(env):  # noqa: F811
    db, t, *_ = env
    db.run("DELETE FROM spools"), db.run("DELETE FROM products")
    return db, create_app(db, t, FakePrinter()).test_client()


def opened(c, raw, name="stock.xlsx"):
    raw = raw.encode() if isinstance(raw, str) else raw
    return c.post("/api/intake/read", json={"name": name, "data": base64.b64encode(raw).decode()})


def payload(t):
    return {"heads": {f: t["columns"][i] for f, i in t["map"].items()},
            "rows": [{"line": r["line"], "cells": {f: r["cells"][i] for f, i in t["map"].items()}} for r in t["rows"]]}


def checked(c, raw, name="stock.csv"):
    t = opened(c, raw, name).json
    return c.post("/api/intake/check", json=payload(t)).json["rows"]


def test_amount():
    for text, value in {"1 000 g": (1000, "g"), "1,5 kg": (1.5, "kg"), "1.234,50 €": (1234.5, "eur"), "1,234.50": (1234.5, ""), "80 %": (80, "%"), "16.99": (16.99, ""), "1\u202f000": (1000, "")}.items():
        assert amount(text) == value, text
    assert amount("beaucoup") is None and amount("") is None and amount("12/03") is None


def test_titles():
    assert guess(["Fabricant", "Type", "Coloris", "Poids restant (g)", "Qté", "Prix unitaire", "Emplacement"]) == {
        "brand": 0, "material": 1, "color_name": 2, "remaining_g": 3, "count": 4, "price": 5, "location": 6}
    assert guess(["Brand", "Material", "Color", "Weight", "Remaining", "Qty"]) == {"brand": 0, "material": 1, "color_name": 2, "initial_g": 3, "remaining_g": 4, "count": 5}
    export = guess(["Marque", "Matière", "Variante", "Couleur", "Code Bambu", "Hex", "Départ (g)", "Restant (g)", "Prix", "Rangement", "Archivée"])
    assert export["color_code"] == 4 and export["initial_g"] == 6 and export["archived"] == 10


def test_template(app):
    _, c = app
    reply = c.get("/api/intake/modele.xlsx")
    assert reply.status_code == 200 and reply.data[:2] == b"PK"
    assert opened(c, reply.data).status_code == 400                    # modèle vide : l'exemple n'est jamais importé
    names = dict(sheet.read("x.xlsx", template()))
    assert list(names) == ["Bobines", "Exemple", "Aide"] and len(guess(names["Bobines"][0])) == len(names["Bobines"][0]) == 11
    raw = sheet.write([{"name": "Stock", "widths": [], "rows": names["Exemple"]}])
    rows = checked(c, raw, "a.xlsx")
    assert not any(r["errors"] or r["notes"] for r in rows)
    assert [(r["spool"]["brand"], r["spool"]["material"], r["spool"]["variant"], r["spool"]["color_name"], r["remaining_g"], r["count"], r["spool"]["format"]) for r in rows] == [
        ("Bambu Lab", "PLA", "Basic", "Noir", None, 6, "refill"), ("Bambu Lab", "PLA", "Basic", "Orange", 420, 1, "spool"), ("R3D", "PETG", "", "Bleu", 800, 1, "")]


def test_own_table(app):
    """Un tableau personnel : ligne de titre décorative, noms complets, anglais, kilos."""
    _, c = app
    rows = checked(c, "Mon stock;;;\r\n;;;\r\nFilament;Poids;Reste;Qté\r\nBambu PLA Matte Charcoal;1 kg;0,25;1\r\nBambu Lab PETG HF Noir;1;;3\r\nSunlu PLA+ Red;1000;50 %;1\r\nrésine grise;1000;;1\r\n")
    a, b, d, e = rows
    assert [r["line"] for r in rows] == [4, 5, 6, 7]
    assert (a["spool"]["brand"], a["spool"]["variant"], a["remaining_g"], a["errors"]) == ("Bambu Lab", "Matte", 250, [])
    assert a["spool"]["color_hex"] != "888888"
    assert (b["spool"]["material"], b["spool"]["variant"], b["spool"]["color_name"], b["spool"]["initial_g"], b["count"]) == ("PETG", "HF", "Noir", 1000, 3)
    assert (d["spool"]["material"], d["spool"]["color_hex"], d["remaining_g"]) == ("PLA", "C12E1F", 500)
    assert e["errors"][0]["field"] == "material"


def test_problems(app):
    db, c = app
    raw = "Marque;Matière;Couleur;Départ (g);Restant (g);Quantité;Prix\nR3D;PLA;Noir;1000;1200;1;15\nR3D;PLA;Noir;1000;500;2;15\nR3D;;Noir;1000;;1;15\nR3D;PLA;Zibeline;;;;x\nR3D;PLA;Noir;abc;;1,5;\nR3D;PLA;Noir;1000;;0;"
    rows = checked(c, raw)
    assert [[e["field"] for e in r["errors"]] for r in rows] == [["remaining_g"], ["remaining_g"], ["material"], ["price"], ["initial_g", "count"], []]
    assert rows[3]["notes"] and rows[5]["count"] == 0
    t = opened(c, raw, "a.csv").json
    assert c.post("/api/intake/save", json=payload(t)).status_code == 400 and db.spools() == []
    for name, data in (("a.xls", b"\xd0\xcf\x11\xe0abc"), ("a.pdf", b"%PDF"), ("a.xlsx", b"PK\x03\x04zz"), ("a.csv", b""), ("a.csv", b"Marque;Couleur\n")):
        r = opened(c, data, name)
        assert r.status_code == 400 and r.get_data(as_text=True).endswith("."), name


def test_save(app):
    db, c = app
    raw = "Marque;Matière;Variante;Couleur;Départ (g);Restant (g);Quantité;Prix;Recharge\nBambu Lab;PLA;Basic;Noir;1000;;200;17,5;oui\nR3D;PETG;;Bleu;1000;300;;;non\n".encode("cp1252")
    t = opened(c, raw, "a.csv").json
    assert c.post("/api/intake/save", json=payload(t)).json == {"count": 201}
    s = db.spools()
    assert len(s) == 201 and sum(x["price"] or 0 for x in s) == 3500 and {x["format"] for x in s if x["brand"] == "Bambu Lab"} == {"refill"}
    assert [x["remaining_g"] for x in s if x["brand"] == "R3D"] == [300] and len(db.all("SELECT * FROM products")) == 1
    assert [r["have"] for r in checked(c, raw)] == [200, 1]                    # second import du même tableau
    back = c.get("/api/export/bobines.csv").data                                    # l'export se relit tel quel
    again = checked(c, back)
    assert len(again) == 201 and not any(r["errors"] or r["notes"] for r in again) and all(r["have"] for r in again)


def test_excel_file():
    """Écrit comme le fait Excel : textes partagés, cellules vides omises, pourcentage, feuille masquée."""
    ns = 'xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"'
    parts = {
        "xl/workbook.xml": f'<workbook {ns}><sheets><sheet name="Secret" sheetId="1" state="hidden" r:id="rId1"/><sheet name="Stock" sheetId="2" r:id="rId2"/></sheets></workbook>',
        "xl/_rels/workbook.xml.rels": '<Relationships xmlns="x"><Relationship Id="rId1" Target="worksheets/sheet1.xml"/><Relationship Id="rId2" Target="/xl/worksheets/sheet2.xml"/></Relationships>',
        "xl/sharedStrings.xml": f"<sst {ns}><si><t>Matière</t></si><si><r><t>PL</t></r><r><t>A</t></r><rPh><t>zz</t></rPh></si></sst>",
        "xl/styles.xml": f'<styleSheet {ns}><numFmts><numFmt numFmtId="170" formatCode="0.0%"/></numFmts><cellStyleXfs><xf numFmtId="9"/></cellStyleXfs><cellXfs><xf numFmtId="0"/><xf numFmtId="170"/></cellXfs></styleSheet>',
        "xl/worksheets/sheet1.xml": f"<worksheet {ns}><sheetData/></worksheet>",
        "xl/worksheets/sheet2.xml": f'<worksheet {ns}><sheetData><row r="2"><c r="B2" t="s"><v>0</v></c></row><row r="4"><c r="B4" t="s"><v>1</v></c><c r="D4" s="1"><v>0.8</v></c><c r="E4"><v>1000</v></c></row></sheetData></worksheet>'}
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        for name, text in parts.items():
            z.writestr(name, text)
    assert sheet.read("a.xlsx", out.getvalue()) == [("Stock", [[""] * 5, ["", "Matière", "", "", ""], [""] * 5, ["", "PLA", "", "80 %", "1000"]])]
    assert sheet.letter(27) == "AB" and sheet.column("AB") == 27


def test_sliced_file(app):
    """Fichier découpé joint à une impression dont l'imprimante ne donne pas le fichier."""
    db, c = app
    spool = c.post("/api/spools", json={"brand": "Bambu Lab", "material": "PLA", "initial_g": 1000}).json["id"]
    pid = db.run("INSERT INTO prints (name, started_at, ended_at, status, progress, plate, mapping, slots_snapshot) VALUES ('Vase', 1, 2, 'failed', 50, 2, '[0]', ?)", (f'{{"0": {spool}}}',)).lastrowid

    def give(parts):
        out = io.BytesIO()
        with zipfile.ZipFile(out, "w") as z:
            for name, text in parts.items():
                z.writestr(name, text)
        raw = out.getvalue()
        token = c.post("/api/envoi", json={"name": "Vase.gcode.3mf", "size": len(raw)}).json["id"]
        c.post(f"/api/envoi/{token}", json={"at": 0, "data": base64.b64encode(raw).decode()})
        return c.post(f"/api/prints/{pid}/sliced", json={"token": token})

    def cut(no):
        return {"Metadata/slice_info.config": f'<config><plate><metadata key="index" value="{no}"/><filament id="1" type="PLA" color="#000000" used_g="80"/></plate></config>'}
    assert give({"3D/3dmodel.model": "<model/>"}).status_code == 400 and give(cut(1)).status_code == 400
    assert c.post(f"/api/prints/{pid}/sliced", json={"token": "x"}).status_code == 400
    assert give(cut(2)).status_code == 200
    p = c.get("/api/prints").json["prints"][0]
    assert p["has_data"] and p["has_file"] and [(u["used_g"], u["spool_id"]) for u in p["usages"]] == [(40, spool)]
    assert give(cut(2)).status_code == 400 and db.spools()[0]["remaining_g"] == 960
