import json
import time

import pytest

from app.care import GUIDES, supplies
from app.parts import MENTIONS, Parts, devices, french, short, split


def page(title, *offers):
    return '<script type="application/ld+json">' + json.dumps({"@type": "ProductGroup", "name": title, "hasVariant": [
        {"name": f"{title} - {n}", "image": f"https://store.bblcdn.eu/{i}.png", "offers": {
            "url": f"https://x/products/y?id={i}", "price": p, "priceCurrency": "EUR", "availability": f"https://schema.org/{s}"}}
        for n, i, p, s in offers]}) + "</script>"


@pytest.mark.parametrize("text, expected", [
    ("A1", {"A1"}), ("A1 Exclusive", {"A1"}), ("A1 Series", {"A1", "A1 mini"}), ("A1 mini", {"A1 mini"}), ("A1/A2L", {"A1", "A2L"}),
    ("P1 Series and A1 mini", {"P1P", "P1S", "A1 mini"}), ("P2S/X2D", {"P2S", "X2D"}), ("X2D&P2S", {"P2S", "X2D"}),
    ("X1/P1/A1/P2/X2", {"X1", "X1 Carbon", "P1P", "P1S", "A1", "P2S", "X2D"}), ("X1 and X1C (not for X1E)", {"X1", "X1 Carbon"}),
    ("Bambu Lab H3C/P3C", {"H3C", "P3C"}), ("H2D and H2D Laser", {"H2D"}), ("All AMS Series", {"AMS lite", "AMS", "AMS 2 Pro", "AMS HT"}),
    ("6pin (AMS to AMS/Hub/Buffer)", set()), ("Default Title", set()), ("E1 Air Purifier", set()), ("", set()), ("AMS 3H", set())])
def test_devices(text, expected):
    assert devices(text) == expected


def test_all_series_means_every_printer():
    assert {"A1", "P2S", "H3C"} <= devices("All Series") and "AMS" not in devices("All Series")
    assert all(MENTIONS.values())


def test_split():
    assert split("PTFE Tubes", "PTFE Tubes - H2C / 900mm*1 (AMS 2 Pro to H2 Series)") == ("H2C", "900mm*1 (AMS 2 Pro to H2 Series)")
    assert split("Bambu Hotend - H2/P2S/X2D", "Bambu Hotend - H2/P2S/X2D - Standard Flow / P2S / 0.4mm Hardened Steel") == ("P2S", "Standard Flow / 0.4mm Hardened Steel")
    assert split("Feet", "Feet - X1 Series / P1 Series / Upgrade") == ("X1 Series / P1 Series", "Upgrade")
    assert split("Filament Sensor Base - A1 Series", "Filament Sensor Base - A1 Series - Default Title") == ("A1 Series", "")
    assert split("Pliers", "Pliers - Default Title") == ("", "")
    assert short("Toolhead Block - A1 Series") == "Toolhead Block" and short("X/Y-Axis pulley - A1 mini") == "X/Y-Axis pulley" and short("AC Board - HV - P2S") == "AC Board - HV"
    assert french("Standard Flow / 0.4mm Hardened Steel") == "débit standard / 0.4 mm acier trempé" and french("1 pc") == "1 pièce"


STORE = {
    "spare-parts-consumables-a1-series": ["lubricant-oil", "ptfe-tubes"], "spare-parts-consumables-ams-series": ["ptfe-tubes"],
    "accessories-for-a1-series": ["pliers", "lubricant-oil"], "spare-parts-for-a1-series": ["y-belt-a1", "z-motor-a1-mini", "ptfe-tubes", "panne"],
    "spare-parts-for-ams-lite": ["ams-lite-stand"],
}
GOODS = {
    "lubricant-oil": page("Lubricant Oil", ("All Series", 1, 6.99, "OutOfStock")), "pliers": page("Pliers", ("Pliers", 2, 9, "InStock")),
    "y-belt-a1": page("Y Belt - A1", ("A1 Exclusive", 3, 6.99, "InStock")), "z-motor-a1-mini": page("Z Motor - A1 mini", ("A1 mini", 4, 20.99, "InStock")),
    "ptfe-tubes": page("PTFE Tubes", ("P2S / 4000mm", 5, 10.99, "InStock"), ("A1 / 730mm", 6, 9.99, "InStock"), ("AMS HT / 263mm", 7, 3.99, "InStock")),
    "ams-lite-stand": page("AMS lite Stand", ("AMS lite Exclusive", 8, 20.99, "InStock")),
}


@pytest.fixture
def parts(tmp_path, monkeypatch):
    def get(self, path):
        kind, name = path.split("?")[0].split("/")[1:]
        if kind == "collections":
            return "".join(f'<h3 class="a"><a class="b" href="/products/{h}?x">nom</a></h3>' for h in STORE[name])
        return GOODS[name]
    monkeypatch.setattr(Parts, "_get", get)
    return Parts(str(tmp_path))


def read(parts, *who):
    for _ in range(200):
        out = parts.view(*who)
        if not out["loading"]:
            return out
        time.sleep(0.01)
    raise AssertionError("lecture trop longue")


def test_only_stated_compatible(parts, tmp_path):
    out = read(parts, "A1", ["AMS lite"])
    assert {i["key"]: i["group"] for i in out["items"]} == {"lubricant-oil": "use", "ptfe-tubes": "use", "y-belt-a1": "spare", "ams-lite-stand": "ams"}
    tubes = next(i for i in out["items"] if i["key"] == "ptfe-tubes")
    assert [o["id"] for o in tubes["offers"]] == ["6"] and tubes["name"] == "Tubes PTFE"
    assert tubes["offers"][0]["url"].endswith("/fr/products/ptfe-tubes?id=6&skr=yes")
    assert out["failed"]                                                    # une fiche illisible : la liste est dite incomplète
    assert parts.images(["6", "99"]) == {"6": "https://store.bblcdn.eu/6.png"}
    assert "ams-lite-stand" not in {i["key"] for i in read(parts, "A1", [])["items"]}
    assert len(json.loads((tmp_path / "pieces.json").read_text(encoding="utf-8"))["goods"]) == 6
    assert len(Parts(str(tmp_path)).goods) == 6                             # relu après un redémarrage


def test_store_down_keeps_old(parts, monkeypatch):
    read(parts, "A1", [])
    monkeypatch.setattr(Parts, "_get", lambda self, path: 1 / 0)
    for v in (*parts.lists.values(), *parts.goods.values()):
        v["at"] = 0
    parts.tried.clear()
    out = read(parts, "A1", [])
    assert out["failed"] and len(out["items"]) == 3


def test_unknown_model(parts):
    out = parts.view("", [])
    assert not out["known"] and out["items"] == [] and parts.work is None


def test_care_supplies():
    guide = GUIDES["A1"][0]
    assert {k: supplies(k, v[1]) for k, v in guide.items()} == {
        "x_rail": ["lubricant-oil"], "y_rail": ["lubricant-oil"], "screws": ["lubricant-grease"], "idlers": ["lubricant-oil"], "fans": [],
        "heater": [], "cutter": ["replacement-filament-cutter"], "ptfe": ["ptfe-tubes"]}
