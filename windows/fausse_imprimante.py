"""X1 Carbon simulée pour les essais : MQTT chiffré et FTPS implicite, réduits à ce que l'application utilise."""
from __future__ import annotations

import datetime
import io
import json
import os
import socket
import ssl
import struct
import tempfile
import threading
import zipfile

SERIAL, CODE = "00M09A000000001", "12345678"


def certificate(folder: str) -> str:
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import rsa
    from cryptography.x509.oid import NameOID
    key = rsa.generate_private_key(65537, 2048)
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, SERIAL)])
    now = datetime.datetime.now(datetime.timezone.utc)
    cert = (x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(key.public_key()).serial_number(1)
            .not_valid_before(now - datetime.timedelta(days=1)).not_valid_after(now + datetime.timedelta(days=9)).sign(key, hashes.SHA256()))
    path = os.path.join(folder, "imprimante.pem")
    with open(path, "wb") as out:
        out.write(key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))
        out.write(cert.public_bytes(serialization.Encoding.PEM))
    return path


def sliced(*filaments) -> bytes:
    out = io.BytesIO()
    rows = "".join(f'<filament id="{i}" type="{kind}" color="#{color}" used_g="{grams}"/>' for i, kind, color, grams in filaments)
    with zipfile.ZipFile(out, "w") as z:
        z.writestr("Metadata/slice_info.config", f'<config><plate><metadata key="index" value="1"/>{rows}</plate></config>')
        z.writestr("Metadata/plate_1.gcode", "G28\n" * 1000)
    return out.getvalue()


class Printer:
    def __init__(self, files: dict[str, bytes], mqtt_port: int, ftps_port: int):
        self.files, self.clients, self.state = files, [], {}
        self.tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        self.tls.load_cert_chain(certificate(tempfile.mkdtemp()))
        for port, serve in ((mqtt_port, self.mqtt), (ftps_port, self.ftps)):
            server = socket.create_server(("127.0.0.1", port))
            threading.Thread(target=self.accept, args=(server, serve), daemon=True).start()

    def accept(self, server, serve):
        while True:
            raw, _ = server.accept()
            threading.Thread(target=self.session, args=(raw, serve), daemon=True).start()

    def session(self, raw, serve):
        try:
            with self.tls.wrap_socket(raw, server_side=True) as conn:
                serve(conn)
        except (OSError, EOFError):
            pass

    # ---------------------------------------------------------------- MQTT

    def send(self, message: dict, only=None):
        topic, data = f"device/{SERIAL}/report".encode(), json.dumps({"print": message}).encode()
        size, head = 2 + len(topic) + len(data), b"\x30"
        while True:
            size, digit = size >> 7, size & 127
            head += bytes([digit | (128 if size else 0)])
            if not size:
                break
        for conn in [only] if only else list(self.clients):
            try:
                conn.sendall(head + struct.pack("!H", len(topic)) + topic + data)
            except OSError:
                self.clients.remove(conn)

    def report(self, **changes):
        self.state.update(changes)
        self.send({"command": "push_status", "msg": 0, **self.state})

    def mqtt(self, conn):
        stream = conn.makefile("rb")

        def read(n):
            data = stream.read(n)
            if len(data) != n:
                raise EOFError
            return data
        while True:
            kind, size, shift = read(1)[0], 0, 0
            while True:
                digit = read(1)[0]
                size |= (digit & 127) << shift
                shift += 7
                if digit < 128:
                    break
            body = read(size)
            if kind >> 4 == 1:
                conn.sendall(b"\x20\x02\x00" + (b"\x00" if CODE.encode() in body else b"\x05"))
            elif kind >> 4 == 8:
                conn.sendall(b"\x90\x03" + body[:2] + b"\x00")
                self.clients.append(conn)
            elif kind >> 4 == 3 and b"pushall" in body:
                self.send({"command": "push_status", "msg": 0, **self.state}, conn)
            elif kind >> 4 == 12:
                conn.sendall(b"\xd0\x00")

    # ---------------------------------------------------------------- FTPS

    def ftps(self, conn):
        say = lambda text: conn.sendall((text + "\r\n").encode())       # noqa: E731
        data = None
        say("220 pret")
        for line in conn.makefile("r", encoding="utf-8", newline="\r\n"):
            word, _, arg = line.strip().partition(" ")
            word = word.upper()
            if word == "USER":
                say("331 code")
            elif word == "PASS":
                say("230 ok" if arg == CODE else "530 refus")
            elif word in ("PASV", "EPSV"):
                data = socket.create_server(("127.0.0.1", 0))
                port = data.getsockname()[1]
                say(f"227 ok (127,0,0,1,{port >> 8},{port & 255})" if word == "PASV" else f"229 ok (|||{port}|)")
            elif word in ("NLST", "RETR"):
                if word == "NLST":
                    folder = (arg or "/").rstrip("/") + "/"
                    content = "".join(p[len(folder):] + "\r\n" for p in self.files if p.rpartition("/")[0] + "/" == folder).encode()
                else:
                    content = self.files.get(arg)
                if content is None:
                    say("550 absent")
                    continue
                say("150 envoi")
                raw, _ = data.accept()
                with self.tls.wrap_socket(raw, server_side=True) as out:
                    out.sendall(content)
                    try:
                        out.unwrap()
                    except OSError:
                        pass
                data.close()
                say("226 fini")
            elif word == "QUIT":
                return say("221 fin")
            else:
                say("200 ok")
