import json

from app.shop import Shop, page_of, variants

NAMES = [("PLA Basic - Orange (10300) / Refill / 1kg", "111", "InStock"),
         ("PLA Basic - Orange (10300) / Filament with spool / 1 kg", "222", "OutOfStock"),
         ("PLA Basic - Sans code / Refill / 1kg", "333", "InStock")]
PAGE = '<script type="application/ld+json">{abîmé</script><script type="application/ld+json">' + json.dumps({
    "@type": "ProductGroup", "hasVariant": [
        {"name": n, "offers": {"url": f"https://x/products/pla-basic-filament?id={i}", "price": 19.99, "priceCurrency": "EUR",
                               "availability": f"https://schema.org/{s}"}} for n, i, s in NAMES]}) + "</script>"
ORANGE = {"code": "10300", "range": "PLA Basic", "colors": ["FF6A13"]}


def test_variants():
    found = variants(PAGE)
    assert list(found) == ["10300"]
    assert [(o["id"], o["refill"], o["stock"], o["price"]) for o in found["10300"]] == [("111", True, True, 19.99), ("222", False, False, 19.99)]
    assert variants("<html>") == {}


def test_offers_and_fallback(tmp_path):
    (tmp_path / "products").mkdir()
    (tmp_path / "products" / "pla-basic-filament").write_text(PAGE, encoding="utf-8")
    shop = Shop(tmp_path.as_uri())
    other = {"code": "99999", "range": "PLA Lite", "colors": ["000000"]}
    out = shop.offers([ORANGE, other])
    assert out["10300"]["offers"][0]["url"].endswith("/fr/products/pla-basic-filament?id=111&skr=yes")
    assert out["99999"] == {"url": shop.store + "/fr/search?q=PLA+Lite&skr=yes", "read": False, "offers": []}
    down = Shop((tmp_path / "absent").as_uri()).offers([ORANGE])["10300"]
    assert down["offers"] == [] and down["url"].endswith("/fr/products/pla-basic-filament?skr=yes")
    assert page_of({**ORANGE, "colors": ["FF6A13", "000000"]}) == "pla-basic-gradient"
