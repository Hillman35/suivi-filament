"""Autres modèles que l'A1, et recherche sur le réseau. Messages repris des formats relevés par ha-bambulab et bambuddy."""
import socket
import struct
import threading

import pytest

from app import discovery
from app.printer import Printer
from app.tracker import flat_slot, packed_slot
from app.web import create_app
from tests.test_tracker import FakePrinter, data, env, full, start, tray  # noqa: F401

NOTIFY = ("NOTIFY * HTTP/1.1\r\nHOST: 239.255.255.250:1990\r\nServer: UPnP/1.0\r\nLocation: {ip}\r\n"
          "NT: urn:bambulab-com:device:3dprinter:1\r\nUSN: 03919A000000001\r\nCache-Control: max-age=1800\r\n"
          "DevModel.bambu.com: N2S\r\nDevName.bambu.com: Atelier <b>\r\nDevConnect.bambu.com: lan\r\n\r\n")


def test_slot_numbers():
    assert [flat_slot(v) for v in (0, 15, 16, 26, 28, 128, 129, 516, 254, 255, -1)] == [0, 15, 16, 26, None, 16, 17, 17, 254, 254, None]
    assert flat_slot(-1, {"ams_id": 255, "slot_id": 0}) == 254 and flat_slot(-1, {"ams_id": 255, "slot_id": 255}) is None
    assert flat_slot(-1, {"ams_id": 255, "slot_id": 0}, dual=True) == 255 and flat_slot(2, {"ams_id": 16, "slot_id": 2}) == 26
    assert [packed_slot(v) for v in (0x0102, 0x8100, 0x1002, 0xFFFF, 0xFF00, 0x2103)] == [6, 17, 26, None, 254, None]
    assert packed_slot(0xFE00, True) == 254 and packed_slot(0xFF00, True) == 255


def test_ams_ht(env):  # noqa: F811
    db, t, (blue, *_), _ = env
    msg = full(bits="10003")
    msg["ams"]["ams"].append({"id": "128", "tray": [tray(0, "PETG")]})
    t.handle(msg)
    assert [s["slot"] for s in t.view()["slots"]] == [0, 1, 2, 3, 16, 254]
    assert t.tray_present(16)
    db.assign_slot(16, blue)
    t.handle(start("Vase", [-1, 16]))
    t.handle({"gcode_state": "RUNNING", "subtask_name": "Vase", "subtask_id": "5"})
    t.set_file_data(1, data((2, "0A2989", 12)))
    assert db.one("SELECT spool_id, slot FROM usages") == {"spool_id": blue, "slot": 16}
    t.handle({"gcode_state": "FINISH"})
    t.handle({"ams": {"tray_exist_bits": "3"}})                 # bobine retirée de l'AMS HT
    assert 16 not in db.slots()


def test_two_nozzles(env):  # noqa: F811
    db, t, (blue, red, _), _ = env
    t.handle(full(device={"extruder": {"info": [{"id": 0, "snow": 3}, {"id": 1, "snow": 65535}]}},
                  vir_slot=[{"id": "254", "tray_type": "PLA"}, {"id": "255", "tray_type": "PETG"}]))
    assert t.view()["dual"] and [s["slot"] for s in t.view()["slots"]][-2:] == [254, 255]
    db.assign_slot(254, blue), db.assign_slot(255, red)
    t.handle(start("Duo", [-1, -1], ams_mapping2=[{"ams_id": 254, "slot_id": 0}, {"ams_id": 255, "slot_id": 0}], use_ams=False))
    t.handle({"gcode_state": "RUNNING", "subtask_name": "Duo", "subtask_id": "5"})
    t.set_file_data(1, data((1, "0A2989", 12), (2, "C12E1F", 7)))
    assert [u["spool_id"] for u in db.all("SELECT spool_id FROM usages ORDER BY filament_no")] == [blue, red]


def test_single_nozzle_external_named_255(env):  # noqa: F811
    db, t, (blue, *_), _ = env
    t.handle(full(vir_slot=[{"id": "255", "tray_type": "PLA"}]))
    t.handle({"vt_tray": {"id": "255", "tray_type": ""}})
    assert t.tray_present(254) and not t.view()["dual"]
    assert [s["slot"] for s in t.view()["slots"]].count(254) == 1


def test_replace_printer_keeps_history(env):  # noqa: F811
    db, t, (blue, *_), _ = env
    c = create_app(db, t, FakePrinter()).test_client()
    c.put("/api/settings", json={"host": "10.0.0.5", "serial": "03919A000000001", "access_code": "a"})
    t.handle(full())
    db.assign_slot(0, blue)
    c.put("/api/settings", json={"serial": "03919A000000002"})                        # faute de frappe, rien n'a servi
    assert db.slots() == {0: blue}
    t.handle(full())
    t.handle({"gcode_state": "RUNNING", "subtask_name": "Vase", "subtask_id": "5"})
    assert c.put("/api/settings", json={"serial": "01P00A000000001"}).status_code == 400   # sans nouveau code
    assert c.put("/api/settings", json={"serial": "01P00A000000001", "host": "10.0.0.9", "access_code": "b"}).status_code == 200
    assert db.slots() == {} and t.trays == {} and t.current() is None
    assert len(c.get("/api/prints").json["prints"]) == 1 and len(db.spools()) == 3


def test_model_names():
    assert discovery.model([{"name": "ota", "product_name": "Bambu Lab P2S"}]) == "P2S"
    assert discovery.model([{"name": "esp32", "project_name": "N2S"}]) == "A1" and discovery.model([{"name": "x"}]) == ""


def test_announcement():
    p = discovery.parse(NOTIFY.format(ip="192.168.1.50").encode(), "10.0.0.1")
    assert p == {"serial": "03919A000000001", "ip": "192.168.1.50", "name": "Atelier <b>", "model": "A1"}
    assert discovery.parse(NOTIFY.format(ip="?").encode(), "10.0.0.1")["ip"] == "10.0.0.1"
    assert discovery.parse(b"NOTIFY * HTTP/1.1\r\nUSN: uuid:tv\r\n", "10.0.0.1") is None


def test_listen_stops_when_found(monkeypatch):
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    monkeypatch.setattr(discovery, "PORTS", (port,))
    monkeypatch.setattr(discovery, "networks", lambda: [])
    out = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    timer = threading.Timer(.3, out.sendto, (NOTIFY.format(ip="192.168.1.50").encode(), ("127.0.0.1", port)))
    timer.start()
    assert "03919A000000001" in discovery.listen(5, "03919A000000001")
    out.close()


def test_networks(tmp_path, monkeypatch):
    def hexa(ip):
        return f"{struct.unpack('=L', socket.inet_aton(ip))[0]:08X}"
    rows = [("eth0", "0.0.0.0", "192.168.1.1", "0.0.0.0"), ("eth0", "192.168.1.0", "0.0.0.0", "255.255.255.0"),
            ("docker0", "172.17.0.0", "0.0.0.0", "255.255.0.0"), ("eth1", "10.0.0.0", "0.0.0.0", "255.0.0.0"), ("eth2", "8.8.8.0", "0.0.0.0", "255.255.255.0")]
    table = tmp_path / "route"
    table.write_text("Iface Destination Gateway Flags RefCnt Use Metric Mask\n" + "".join(
        f"{i}\t{hexa(d)}\t{hexa(g)}\t0001\t0\t0\t0\t{hexa(m)}\t0\t0\t0\n" for i, d, g, m in rows))
    monkeypatch.setattr(discovery, "_own_address", lambda toward: toward.rsplit(".", 1)[0] + ".9")
    assert [(ip, str(n)) for ip, n in discovery.networks(str(table))] == [("192.168.1.9", "192.168.1.0/24"), ("10.0.0.9", "10.0.0.0/24")]


@pytest.mark.parametrize("proved,expected", [("03919A000000001", "10.0.0.77"), ("", "10.0.0.5")])
def test_new_address_needs_a_valid_certificate(env, monkeypatch, proved, expected):  # noqa: F811
    db, t, *_ = env
    p = Printer(db, t)
    db.set_settings({"host": "10.0.0.5", "serial": "03919A000000001", "access_code": "a"})
    p.status, p.seen = "offline", True
    monkeypatch.setattr(p, "configure", lambda: None)
    monkeypatch.setattr(discovery, "listen", lambda s, w: {w: {"ip": "10.0.0.77"}})
    monkeypatch.setattr(discovery, "certificate", lambda ip, verify: proved if verify else "03919A000000001")
    p.follow()
    assert db.settings()["host"] == expected
