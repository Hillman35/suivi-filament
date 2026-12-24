import pytest

from app.web import create_app
from tests.test_tracker import FakePrinter, env  # noqa: F401


@pytest.fixture
def app(env):  # noqa: F811
    db, t, *_ = env
    return create_app(db, t, FakePrinter()).test_client()


def test_label_opens_the_page(app):
    r = app.get("/b/12345")
    assert r.status_code == 302 and r.headers["Location"] == "/?b=12345"
    assert app.get("/b/abc").status_code == 404


def test_label_address(app):
    assert app.get("/api/settings").json["label_hint"].startswith("http://")
    for good in ("http://192.168.1.20:8484", "https://nas.exemple.fr/filaments", ""):
        assert app.put("/api/settings", json={"label_base": good + "/" if good else ""}).status_code == 200
        assert app.get("/api/settings").json["label_base"] == good
    for bad in ("192.168.1.20", "javascript:alert(1)", "http://a b", "http://x/?q=1"):
        assert app.put("/api/settings", json={"label_base": bad}).status_code == 400
