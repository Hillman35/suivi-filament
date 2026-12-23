import json

import pytest

from app.catalog import Catalog, convert, visible_color


def raw(n=120, **over):
    row = {"fila_color_code": "10300", "fila_type": "PLA Basic", "fila_color": ["#FF6A13FF"],
           "fila_color_name": {"fr": "Orange", "en": "Orange"}}
    return {"data": [{**row, **over} for _ in range(n)]}


def test_convert():
    assert convert(raw())[0] == {"code": "10300", "range": "PLA Basic", "material": "PLA", "variant": "Basic",
                                 "name": "Orange", "colors": ["FF6A13"]}
    aero = convert(raw(fila_type="PLA Aero", fila_color_name={"fr": "", "en": "Black"}))[0]
    assert (aero["material"], aero["variant"], aero["name"]) == ("PLA-AERO", "", "Black")
    assert visible_color("#00000000") == "E8E8E8" and visible_color("000000FF") == "000000"
    with pytest.raises(ValueError):
        convert(raw(3))


def test_refresh_keeps_old_copy_when_it_fails(tmp_path):
    src = tmp_path / "src.json"
    src.write_text(json.dumps(raw()), encoding="utf-8")
    c = Catalog(str(tmp_path), src.as_uri())
    bundled = c.current
    assert len(bundled["items"]) > 300
    assert len(c.refresh()["items"]) == 120
    assert len(Catalog(str(tmp_path)).current["items"]) == 120
    src.write_text("<html>", encoding="utf-8")
    with pytest.raises(ValueError):
        c.refresh()
    assert len(c.current["items"]) == 120


def test_code_of_spool(tmp_path):
    c = Catalog(str(tmp_path))

    def code(**over):
        return c.code({"brand": "Bambu Lab", "tag": None, "material": "PLA", "variant": "Basic",
                       "color_name": "Noir", "color_hex": "000000", **over})
    assert code() == "10101"
    assert code(color_name="mon noir") == "10101"                      # retrouvé par la teinte
    assert code(color_hex="0A0A0A") == "10101"                         # retrouvé par le nom
    assert code(color_name="", color_hex="123456") == ""
    assert code(brand="Autre") == "" and code(brand="", tag="AB12") == "10101"
    silk = dict(variant="Silk", color_hex="0047BB")                    # deux bicolores commencent par la même teinte
    assert code(color_name="Ville de Néon", **silk) == "13903" and code(color_name="", **silk) == ""
