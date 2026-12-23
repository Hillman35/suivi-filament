import base64
import time

import pytest

from app import handoff
from app.handoff import Handoff, lan_address, safe_name
from app.web import create_app
from tests.test_tracker import FakePrinter, env  # noqa: F401


def test_names():
    assert safe_name("Hase / Été \"1\".gcode.3mf") == "Hase_Ete_1_.gcode.3mf"
    assert safe_name("../../é") == "e.3mf" and safe_name("日本.3mf").startswith("projet_")
    assert safe_name("龙v2.3mf") != safe_name("马v2.3mf") and safe_name("龙v2.3mf").startswith("v2_")


def test_upload_then_download_without_session(env, monkeypatch):  # noqa: F811
    monkeypatch.setenv("APP_PASSWORD", "x")
    db, t, *_ = env
    c = create_app(db, t, FakePrinter()).test_client()
    auth = {"auth": ("moi", "x")}
    raw = b"PK" + bytes(range(256)) * 40
    assert c.post("/api/envoi", json={"name": "a", "size": 5}).status_code == 401
    token = c.post("/api/envoi", json={"name": "Mon cube.3mf", "size": len(raw)}, **auth).json["id"]

    def send(at, data):
        return c.post(f"/api/envoi/{token}", json={"at": at, "data": base64.b64encode(data).decode()}, **auth)
    assert send(0, raw[:5000]).json["path"] == ""
    assert c.get(f"/envoi/{token}/Mon_cube.3mf").status_code == 404            # incomplet
    assert send(0, raw[:5000]).status_code == 400 and send(5000, raw).status_code == 400
    path = send(5000, raw[5000:]).json["path"]
    assert path == f"/envoi/{token}/Mon_cube.3mf"
    assert c.get(path).data == raw and c.get(path).data == raw                 # Bambu Studio peut réessayer
    assert c.get(f"/envoi/{'0' * 32}/Mon_cube.3mf").status_code == 404
    assert c.get("/api/state").status_code == 401


def test_limits_and_expiry(tmp_path, monkeypatch):
    h = Handoff(str(tmp_path))
    for size in (0, 501 * 1024 * 1024):
        with pytest.raises(ValueError):
            h.create("x", size)
    token = h.create("x", 4)
    with pytest.raises(ValueError):
        h.add(token, 0, b"<htm")
    h.add(token, 0, b"PK34")
    assert h.file(token, "x.3mf")
    now = time.time()
    monkeypatch.setattr(handoff.time, "time", lambda: now + handoff.KEEP + 1)
    assert h.file(token, "x.3mf") is None and not list((tmp_path / "envois").iterdir())


def test_lan_address():
    assert not lan_address("127.0.0.1").startswith("127.")
