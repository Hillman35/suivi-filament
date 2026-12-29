"""Caméra et lumière : possibles en mode Cloud, jamais sans le code d'accès."""
import json
import socket
import struct
import threading
import time

import pytest

from app import camera as camera_module
from app.camera import Camera, CameraError
from app.printer import Printer
from app.web import create_app
from tests.test_tracker import FakePrinter, env, full  # noqa: F401

LIGHTS = [{"node": "chamber_light", "mode": "off"}, {"node": "work_light", "mode": "flashing"}]


def jpeg(n):
    return b"\xff\xd8\xff\xe0" + bytes([n]) * 70000 + b"\xff\xd9"


def packet(data):
    return struct.pack("<IIII", len(data), 0, 1, 0) + data


class Lamp(FakePrinter):
    def command(self, message, wait=8, section="print", done=None):
        self.sent = (*self.sent, {section: message})
        return self.answer


@pytest.fixture
def cloud(env):  # noqa: F811
    db, t, *_ = env
    db.set_settings({"host": "10.0.0.5", "serial": "03919A000000001", "access_code": "12345678", "seen": "1"})
    printer = Lamp()
    c = create_app(db, t, printer).test_client()
    return t, printer, c, c.post("/api/control/unlock", json={"code": "12345678"}).json["token"]


def test_light_in_cloud_mode(cloud):
    t, printer, c, token = cloud
    state = lambda: c.get("/api/state").json  # noqa: E731
    assert state()["light"] is None and c.post("/api/light", json={"on": True, "token": token}).status_code == 400
    t.handle(full("RUNNING", "Vase", "5", lights_report=LIGHTS))
    assert state()["light"] is False and state()["control"]["mode"] == "cloud"
    for wrong in (None, "", "0" * 64):
        assert c.post("/api/light", json={"on": True, "token": wrong}).status_code == 423
    assert c.post("/api/light", json={"on": "oui", "token": token}).status_code == 400 and printer.sent == ()
    assert c.post("/api/light", json={"on": True, "token": token}).status_code == 200
    (sent,) = printer.sent
    assert sent["system"]["led_node"] == "chamber_light" and sent["system"]["led_mode"] == "on" and state()["light"] is True
    printer.answer = {"result": "failed", "reason": "mqtt message verify failed"}
    r = c.post("/api/light", json={"on": False, "token": token})
    assert r.status_code == 400 and "refusé" in r.text and state()["light"] is True
    printer.answer = {}
    assert "pas confirmée" in c.post("/api/light", json={"on": False, "token": token}).json["message"] and state()["light"] is True
    assert c.post("/api/control", json={"action": "stop", "token": token}).status_code == 400       # le reste demande toujours le mode LAN
    printer.status = "offline"
    assert state()["light"] is None


def test_two_lamps_together(cloud):
    t, printer, c, token = cloud
    t.handle(full(lights_report=[{"node": "chamber_light", "mode": "on"}, {"node": "chamber_light2", "mode": "on"}]))
    c.post("/api/light", json={"on": False, "token": token})
    assert [m["system"]["led_node"] for m in printer.sent] == ["chamber_light", "chamber_light2"]
    assert c.get("/api/state").json["light"] is False


def test_command_waits_for_the_answer_or_its_effect(env):  # noqa: F811
    db, t, *_ = env
    printer = Printer(db, t)

    class Client:
        reply = None

        def is_connected(self):
            return True

        def publish(self, topic, payload, qos=0):
            sent = json.loads(payload)["system"]
            if self.reply:
                message = type("M", (), {"payload": json.dumps({"system": {**sent, **self.reply}}).encode()})
                printer._on_message(self, "x", message)
    printer.client, printer.status = Client(), "online"
    printer.client.reply = {"result": "success"}
    assert printer.command({"command": "ledctrl"}, 1, "system")["result"] == "success"
    printer.client.reply = {}                       # simple écho, sans résultat
    assert printer.command({"command": "ledctrl"}, .5, "system", lambda: False) == {}
    assert printer.command({"command": "ledctrl"}, 1, "system", lambda: True) == {"result": "success"}


@pytest.fixture
def stream(env, monkeypatch):  # noqa: F811
    db, *_ = env
    db.set_settings({"host": "10.0.0.5", "serial": "03919A000000001", "access_code": "12345678"})
    cam, ends = Camera(db, lambda: "A1"), []

    def connect(host, code, verify):
        ours, theirs = socket.socketpair()
        ours.settimeout(5)
        ends.append(theirs)
        return ours
    monkeypatch.setattr(cam, "_open", connect)
    monkeypatch.setattr(camera_module, "WAIT", 2)
    return db, cam, ends


def later(work):
    threading.Timer(.1, work).start()


def test_images_follow_each_other(stream, monkeypatch):
    db, cam, ends = stream
    later(lambda: ends[0].sendall(packet(jpeg(1))))
    n, image = cam.frame()
    assert image == jpeg(1)
    later(lambda: ends[0].sendall(packet(b"pas une image") + packet(jpeg(2))))
    n2, image = cam.frame(n)
    assert n2 != n and image == jpeg(2) and len(ends) == 1      # la même connexion sert
    monkeypatch.setattr(camera_module, "IDLE", -1)              # plus personne ne regarde
    ends[0].sendall(packet(jpeg(3)))
    for _ in range(50):
        if cam.session is None:
            break
        time.sleep(.05)
    assert cam.session is None and not cam.image and ends[0].recv(1) == b""


def test_refusal_and_new_try(stream):
    db, cam, ends = stream
    later(lambda: ends[0].close())
    with pytest.raises(CameraError, match="code d'accès"):
        cam.frame()
    later(lambda: ends[1].sendall(packet(jpeg(1))))
    assert cam.frame()[1] == jpeg(1)
    db.set_settings({"host": "10.0.0.6"})                       # une autre imprimante : jamais l'image de l'ancienne
    later(lambda: ends[2].sendall(packet(jpeg(9))))
    assert cam.frame()[1] == jpeg(9)


def test_silent_camera_and_other_models(stream):
    db, cam, ends = stream
    with pytest.raises(CameraError, match="pas encore"):
        cam.frame()
    cam.model = lambda: "H2D"
    assert not cam.supported()
    with pytest.raises(CameraError, match="ce modèle"):
        cam.frame()


def test_camera_needs_the_code(cloud, monkeypatch):
    t, printer, c, token = cloud
    monkeypatch.setattr(Camera, "frame", lambda self, after=0: (after + 1, b"abc"))
    assert c.get("/api/state").json["camera"] is True
    assert c.post("/api/camera", json={"token": ""}).status_code == 423
    assert c.post("/api/camera", json={"token": token, "after": 4}).json == {"number": 5, "data": "YWJj"}


def test_hello():
    raw = camera_module.hello("12345678")
    assert len(raw) == 80 and raw[:8] == b"\x40\0\0\0\0\x30\0\0" and raw[16:20] == b"bblp" and raw[48:56] == b"12345678" and raw[56:] == bytes(24)
