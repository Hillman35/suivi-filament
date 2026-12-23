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
