"""Autres modèles que l'A1, et recherche sur le réseau. Messages repris des formats relevés par ha-bambulab et bambuddy."""
import socket
import struct
import threading
import time

import pytest

from app import discovery, models
from app.printer import Printer
from app.tracker import flat_slot, packed_slot, unit_slot
from app.web import create_app
from tests.test_tracker import FakePrinter, data, env, full, start, tray  # noqa: F401

NOTIFY = ("NOTIFY * HTTP/1.1\r\nHOST: 239.255.255.250:1990\r\nServer: UPnP/1.0\r\nLocation: {ip}\r\n"
          "NT: urn:bambulab-com:device:3dprinter:1\r\nUSN: 03919A000000001\r\nCache-Control: max-age=1800\r\n"
          "DevModel.bambu.com: N2S\r\nDevName.bambu.com: Atelier <b>\r\nDevConnect.bambu.com: lan\r\n\r\n")


def test_slot_numbers():
    assert [flat_slot(v) for v in (0, 15, 16, 26, 44, 128, 129, 516, 254, 255, -1)] == [0, 15, 16, 26, None, 16, 17, 17, 254, 254, None]
    assert flat_slot(-1, {"ams_id": 255, "slot_id": 0}) == 254 and flat_slot(-1, {"ams_id": 255, "slot_id": 255}) is None
    assert flat_slot(-1, {"ams_id": 255, "slot_id": 0}, dual=True) == 255 and flat_slot(2, {"ams_id": 16, "slot_id": 2}) == 26
    assert [packed_slot(v) for v in (0x0102, 0x8100, 0x1002, 0xFFFF, 0xFF00, 0x2103)] == [6, 17, 26, None, 254, 40]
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
    monkeypatch.setattr(discovery, "sweep", lambda: {"03919A000000001": {"ip": "10.0.0.77"}})
    monkeypatch.setattr(discovery, "certificate", lambda ip, verify: proved if verify else "03919A000000001")
    p.follow()
    assert db.settings()["host"] == expected


def test_slots_never_collide():
    units = [(u, t) for u in range(4) for t in range(4)] + [(u, 0) for u in range(128, 136)] + [(16, t) for t in range(4)] \
        + [(32, t) for t in range(9)] + [(33, t) for t in range(7)]
    assert sorted(unit_slot(*u) for u in units) == list(range(44))


@pytest.mark.parametrize("unit,count,first", [(32, 9, 28), (33, 7, 37)])
def test_built_in_ams(env, unit, count, first):  # noqa: F811
    """H3C et P3C : un AMS intégré, une entrée externe par buse, et un AMS ordinaire branché en plus."""
    db, t, (blue, red, white), _ = env
    bits = f"{(1 << first) | (1 << first + 2) | 1:x}"
    msg = full(bits=bits, vir_slot=[{"id": str(i), "tray_type": "PETG" if i == 253 else ""} for i in range(256 - count, 256)])
    msg["ams"]["ams"].append({"id": str(unit), "tray": [tray(i) for i in range(count)]})
    t.handle(msg)
    assert [s["slot"] for s in t.view()["slots"]] == [0, 1, 2, 3, *range(first, first + count), 253]
    assert [s for s in range(first, first + count) if t.tray_present(s)] == [first, first + 2]
    for slot, spool in ((first + 2, blue), (253, red), (0, white)):
        db.assign_slot(slot, spool)
    t.handle(start("Trio", [first + 2, -1, 0], ams_mapping2=[
        {"ams_id": unit, "slot_id": 2}, {"ams_id": 253, "slot_id": 0}, {"ams_id": 0, "slot_id": 0}]))
    t.handle({"gcode_state": "RUNNING", "subtask_name": "Trio", "subtask_id": "5"})
    t.set_file_data(1, data((1, "0A2989", 12), (2, "C12E1F", 7), (3, "FFFFFF", 3)))
    assert [u["spool_id"] for u in db.all("SELECT spool_id FROM usages ORDER BY filament_no")] == [blue, red, white]


def test_printer_switched_off_keeps_spools(env, monkeypatch):  # noqa: F811
    db, t, (blue, *_), _ = env
    t.handle(full())
    db.assign_slot(0, blue)
    off = {"ams": {"ams": [{"id": "0", "tray": [{"id": str(i)} for i in range(4)]}], "tray_exist_bits": "0", "power_on_flag": False}}
    t.handle(off)
    t.disconnected()
    t.handle(full())
    assert db.slots() == {0: blue}
    t.handle(off)                                               # vraiment vidé : l'imprimante continue à parler
    assert db.slots() == {0: blue}
    clock = time.monotonic()
    monkeypatch.setattr("app.tracker.time.monotonic", lambda: clock + 60)
    t.handle({"nozzle_temper": 25})
    assert db.slots() == {}


def test_every_model_has_its_settings(env):  # noqa: F811
    db, t, *_ = env
    printer = FakePrinter()
    c = create_app(db, t, printer).test_client()
    seen = {}
    for prefix, name in models.PREFIXES.items():
        assert discovery.model([{"product_name": f"Bambu Lab {name}"}]) == name
        printer.model = lambda name=name: name
        seen[name] = c.get("/api/state").json["printer"]
    assert len(seen) == 16
    assert seen["A1"]["support"] == "carte SD" and "sans réglage" in seen["A1"]["need"] and "option" not in models.check("A1")
    assert seen["H2D"]["support"] == "clé USB" and "Envoyer, puis Externe" in seen["H2D"]["need"] and "Store sent" in seen["X1"]["need"] and "Envoyer" in models.check("P2S")
    assert seen["X2D"]["nozzles"]["254"] == "principale" and seen["H2C"]["nozzles"]["255"] == "droite"
    printer.model = lambda: "Z9"                                # modèle à venir : textes généraux
    assert c.get("/api/state").json["printer"]["support"] == "mémoire externe"


def test_loaded_spool(env):  # noqa: F811
    """Bobine engagée dans la buse, type d'AMS et buse qu'il alimente."""
    db, t, *_ = env
    t.handle(full())
    assert t.view()["active"] == [] and [(u["id"], u["type"]) for u in t.view()["units"]] == [(0, None)]
    t.handle({"ams": {"tray_now": "1"}})
    assert t.view()["active"] == [1]
    t.handle({"ams": {"tray_now": "254"}})
    assert t.view()["active"] == [254]
    t.reset()
    msg = full(bits="1000f", device={"extruder": {"info": [{"id": 0, "snow": 0x8000}, {"id": 1, "snow": 0xFFFF}]}},
               vir_slot=[{"id": "254"}, {"id": "255"}])
    msg["ams"]["ams"][0]["info"] = "2103"
    msg["ams"]["ams"].append({"id": "128", "info": "2004", "tray": [tray(0)]})
    t.handle(msg)
    t.handle({"device": {"fan": 1}, "ams": {"tray_now": "0"}})                        # message partiel : rien n'est oublié
    assert t.view()["active"] == [16]
    assert [(u["id"], u["type"], u["nozzle"], u["slots"]) for u in t.view()["units"]] == [(0, 3, 1, [0, 1, 2, 3]), (128, 4, 0, [16])]
