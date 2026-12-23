"""Recherche des imprimantes Bambu Lab sur le réseau local, à la demande de la personne.

Deux moyens, menés en même temps :
- écouter leurs annonces (proches de SSDP), qui donnent adresse, numéro de série, modèle et nom ;
- essayer le port MQTT des adresses du réseau du NAS, car un pare-feu peut bloquer les annonces. Le certificat
  de l'imprimante porte son numéro de série.
Le code d'accès n'est jamais annoncé, et aucun identifiant n'est envoyé ici."""
from __future__ import annotations

import ipaddress
import os
import re
import select
import socket
import struct
import threading
import time
from concurrent.futures import ThreadPoolExecutor

from . import threemf
from .models import CODES, PREFIXES
from .system import PERSONAL

GROUP = "239.255.255.250"
PORTS = (2021, 1990)
MQTT_PORT = int(os.environ.get("PRINTER_MQTT_PORT", 8883))
TARGET = "urn:bambulab-com:device:3dprinter:1"
SERIAL = re.compile(r"[0-9A-Z]{15}")


def model(modules) -> str:
    """Modèle d'après la réponse à « get_version », ou rien."""
    modules = [m for m in modules or [] if isinstance(m, dict)]
    for m in modules:
        name = str(m.get("product_name") or "")
        if name.startswith("Bambu Lab "):
            return name[10:50]
    return next((CODES[m["project_name"]] for m in modules if m.get("project_name") in CODES), "")


VIRTUAL = re.compile(r"lo$|docker|br-|veth|virbr|tun|tap|wg")
LOCK = threading.Lock()


def parse(packet: bytes, sender: str) -> dict | None:
    text = packet.decode("utf-8", "replace")
    if TARGET not in text:
        return None
    fields = {k.strip().lower(): v.strip() for k, _, v in (line.partition(":") for line in text.splitlines()[1:])}
    serial = fields.get("usn", "").upper()
    if not SERIAL.fullmatch(serial):
        return None
    try:            # une annonce relayée d'un autre réseau garde la bonne adresse dans Location
        ip = str(ipaddress.IPv4Address(fields.get("location", "")))
    except ValueError:
        ip = sender
    return {"serial": serial, "ip": ip, "name": fields.get("devname.bambu.com", "")[:60],
            "model": CODES.get(fields.get("devmodel.bambu.com", "")) or PREFIXES.get(serial[:3], "")}


def networks(table: str = "/proc/net/route") -> list[tuple[str, ipaddress.IPv4Network]]:
    """Réseaux privés directement reliés au NAS : [(adresse du NAS, réseau)], sans ceux des conteneurs."""
    try:
        with open(table) as file:
            rows = [line.split() for line in file.readlines()[1:]]
    except OSError:
        return []
    found = {}
    for row in rows:
        dest, gateway, mask = (socket.inet_ntoa(struct.pack("=L", int(row[i], 16))) for i in (1, 2, 7))
        if VIRTUAL.match(row[0]) or gateway != "0.0.0.0" or mask == "0.0.0.0":
            continue
        network = ipaddress.IPv4Network(f"{dest}/{mask}")
        if not network.is_private or network.is_link_local or network.prefixlen > 30:
            continue
        own = _own_address(str(network.network_address + 1))
        if not own:
            continue
        if network.prefixlen < 23:         # un très grand réseau : seulement les adresses voisines
            network = ipaddress.IPv4Network(f"{own}/24", strict=False)
        found[str(network)] = (own, network)
    return list(found.values())


def networks_pc() -> list[tuple[str, ipaddress.IPv4Network]]:
    """Même chose sur un PC, qui a souvent des cartes virtuelles : celle qui mène à Internet d'abord, quatre au plus."""
    try:
        known = socket.gethostbyname_ex(socket.gethostname())[2]
    except OSError:
        known = []
    found = {}
    for own in dict.fromkeys([_own_address("192.0.2.1"), *known]):
        if own and ipaddress.IPv4Address(own).is_private and not own.startswith(("127.", "169.254.")):
            network = ipaddress.IPv4Network(f"{own}/24", strict=False)
            found.setdefault(str(network), (own, network))
    return list(found.values())[:4]


def _own_address(toward: str) -> str:
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        try:
            s.connect((toward, 9))         # choisit la route, n'envoie rien
            return s.getsockname()[0]
        except OSError:
            return ""


def listen(seconds: float, wanted: str = "") -> dict[str, dict]:
    """Annonces reçues, par numéro de série. S'arrête dès que « wanted » est vu."""
    found: dict[str, dict] = {}
    sockets = []
    own = [ip for ip, _ in networks()]
    try:
        for port in PORTS:
            s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            try:
                s.bind(("", port))
            except OSError:
                s.close()
                continue
            for ip in own:
                try:
                    s.setsockopt(socket.IPPROTO_IP, socket.IP_ADD_MEMBERSHIP, socket.inet_aton(GROUP) + socket.inet_aton(ip))
                except OSError:
                    pass
            sockets.append(s)
        end = time.monotonic() + seconds
        while sockets and wanted not in found and (left := end - time.monotonic()) > 0:
            for s in select.select(sockets, [], [], left)[0]:
                packet, sender = s.recvfrom(4096)
                printer = parse(packet, sender[0])
                if printer:
                    found[printer["serial"]] = printer
    finally:
        for s in sockets:
            s.close()
    return found


def certificate(ip: str, verify: bool, timeout: float = 4) -> str:
    """Numéro de série écrit dans le certificat de l'appareil à cette adresse, ou rien."""
    try:
        with socket.create_connection((ip, MQTT_PORT), timeout) as raw, \
                threemf.tls_context(verify).wrap_socket(raw, server_hostname=ip) as tls:
            der = tls.getpeercert(True) or b""
    except (OSError, ValueError):
        return ""
    # Le nom (CN, 2.5.4.3) du titulaire vient après celui de l'autorité.
    names = [der[m.end() + 2:m.end() + 2 + der[m.end() + 1]] for m in re.finditer(rb"\x06\x03\x55\x04\x03", der) if m.end() + 1 < len(der)]
    serial = names[-1].decode("ascii", "replace") if names else ""
    return serial if SERIAL.fullmatch(serial) else ""


def _open(ip: str) -> bool:
    try:
        socket.create_connection((ip, MQTT_PORT), 0.8).close()
        return True
    except OSError:
        return False


def sweep() -> dict[str, dict]:
    """Adresses du réseau du NAS qui répondent comme une imprimante Bambu Lab."""
    reach = networks_pc() if PERSONAL else networks()
    own = {ip for ip, _ in reach}
    hosts = [str(h) for _, network in reach for h in network.hosts() if str(h) not in own][:1024]
    found = {}
    with ThreadPoolExecutor(64) as pool:
        answering = [ip for ip, ok in zip(hosts, pool.map(_open, hosts)) if ok]
        for ip, serial in zip(answering, pool.map(lambda ip: certificate(ip, False), answering)):
            if serial:
                found[serial] = {"serial": serial, "ip": ip, "name": "", "model": PREFIXES.get(serial[:3], "")}
    return found


def search(seconds: float = 12) -> list[dict]:
    with LOCK, ThreadPoolExecutor(1) as pool:
        swept = pool.submit(sweep)
        # Attendre des annonces ferait surgir une alerte du pare-feu sur un PC ou un Mac : là, le balayage suffit.
        heard = {} if PERSONAL else listen(seconds)
        found = {**swept.result(), **heard}
    return sorted(found.values(), key=lambda p: (p["model"] != "A1", p["name"], p["ip"]))


def relocate(serial: str, old: str) -> str:
    """Nouvelle adresse d'une imprimante connue, d'après ses annonces seulement. Une annonce peut être imitée : le code
    d'accès n'y sera envoyé que si l'appareil présente un certificat Bambu Lab valide portant ce numéro de série.
    Sur un PC ou un Mac, le balayage du réseau remplace les annonces."""
    if not LOCK.acquire(blocking=False):
        return ""
    try:
        printer = (sweep() if PERSONAL else listen(12, serial)).get(serial)
    finally:
        LOCK.release()
    return printer["ip"] if printer and printer["ip"] != old and certificate(printer["ip"], True) == serial else ""
