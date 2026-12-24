import json
import time

from app.shop import FRESH, SMALL, Shop, page_of, variants

NAMES = [("PLA Basic - Orange (10300) / Refill / 1kg", "111", "InStock"),
         ("PLA Basic - Orange (10300) / Filament with spool / 1 kg", "222", "OutOfStock"),
         ("PLA Basic - Sans code / Refill / 1kg", "333", "InStock")]
PAGE = '<script type="application/ld+json">{abîmé</script><script type="application/ld+json">' + json.dumps({
    "@type": "ProductGroup", "hasVariant": [
        {"name": n, "offers": {"url": f"https://x/products/pla-basic-filament?id={i}", "price": 19.99, "priceCurrency": "EUR",
                               "availability": f"https://schema.org/{s}"}} for n, i, s in NAMES]}) + "</script>"
ORANGE = {"code": "10300", "range": "PLA Basic", "colors": ["FF6A13"]}


def test_format_and_weight():
    names = ["PETG-CF - Black (31100) / Refill / 1 kg", "PVA - Filament with spool / 0.5 kg / Clear (66400)",
             "TPU 85A / TPU 90A - TPU 90A / 1 kg / White (51105)"]
    page = '<script type="application/ld+json">' + json.dumps({"hasVariant": [
        {"name": n, "offers": {"url": f"https://x/?id={i}"}} for i, n in enumerate(names)]}) + "</script>"
    assert [(o[0]["refill"], o[0]["weight"]) for o in variants(page).values()] == [(True, "1 kg"), (False, "0.5 kg"), (None, "1 kg")]


def test_variants():
    found = variants(PAGE)
    assert list(found) == ["10300"]
    assert [(o["id"], o["refill"], o["stock"], o["price"]) for o in found["10300"]] == [("111", True, True, 19.99), ("222", False, False, 19.99)]
    assert variants("<html>") == {}
    inner = r'{\"id\":\"222\",\"price\":1,\"x\":[],\"isSold"])</script><script>self.__next_f.push([1,"Out\":true,\"eta\":\"1798473599000\",'
    assert [o["back"] for o in variants(PAGE + inner)["10300"]] == [None, 1798473599]


def test_check_again(tmp_path, monkeypatch):
    (tmp_path / "products").mkdir()
    page = tmp_path / "products" / "pla-basic-filament"
    page.write_text(PAGE, encoding="utf-8")
    shop = Shop(str(tmp_path), tmp_path.as_uri())
    read = lambda age: shop.offers([ORANGE], age)["10300"]["offers"][0]["stock"]  # noqa: E731
    assert read(FRESH)
    page.write_text(PAGE.replace("InStock", "OutOfStock"), encoding="utf-8")
    assert read(0)                                                      # lue il y a moins d'une minute
    shop.pages["pla-basic-filament"] = (time.time() - 100, shop.pages["pla-basic-filament"][1])
    assert read(FRESH) and not read(50)
    shop.pages["pla-basic-filament"] = (time.time() - 100, shop.pages["pla-basic-filament"][1])
    page.unlink()
    out = shop.offers([ORANGE], 0)["10300"]                              # panne : garde la lecture précédente et son heure
    assert out["read"] and time.time() - out["at"] > 90


def test_offers_and_fallback(tmp_path):
    (tmp_path / "products").mkdir()
    (tmp_path / "products" / "pla-basic-filament").write_text(PAGE, encoding="utf-8")
    shop = Shop(str(tmp_path), tmp_path.as_uri())
    other = {"code": "99999", "range": "PLA Lite", "colors": ["000000"]}
    out = shop.offers([ORANGE, other])
    assert out["10300"]["offers"][0]["url"].endswith("/fr/products/pla-basic-filament?id=111&skr=yes")
    assert out["99999"] == {"url": shop.store + "/fr/search?q=PLA+Lite&skr=yes", "read": False, "at": 0, "offers": []}
    down = Shop(str(tmp_path), (tmp_path / "absent").as_uri()).offers([ORANGE])["10300"]
    assert down["offers"] == [] and down["url"].endswith("/fr/products/pla-basic-filament?skr=yes")
    assert page_of({**ORANGE, "colors": ["FF6A13", "000000"]}) == "pla-basic-gradient"


def test_photos_are_kept(tmp_path, monkeypatch):
    jpeg = b"\xff\xd8\xff" + b"0" * 50
    shop = Shop(str(tmp_path), tmp_path.as_uri())
    (tmp_path / "products").mkdir()
    image = tmp_path / "photo.jpg"
    monkeypatch.setattr("app.shop.IMAGES", "file:")
    page = tmp_path / "products" / "pla-basic-filament"
    page.write_text(PAGE.replace('{"name": "PLA Basic - Orange', f'{{"image": "{image.as_uri()}", "name": "PLA Basic - Orange'), encoding="utf-8")
    small = tmp_path / ("photo.jpg" + SMALL)
    small.write_text("<html>", encoding="utf-8")
    assert shop.photos([ORANGE]) == {"10300": None}                      # pas une image
    small.write_bytes(jpeg)
    assert shop.photos([ORANGE]) == {"10300": jpeg}
    small.unlink()
    page.unlink()
    assert Shop(str(tmp_path), (tmp_path / "absent").as_uri()).photos([ORANGE]) == {"10300": jpeg}
    monkeypatch.undo()
    assert shop._download("1", "http://192.168.1.1/x") is None
