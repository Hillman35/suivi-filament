"""Image de la caméra, lue directement sur l'imprimante : une suite de photos JPEG sur le port 6000 des A1, A2L et P1.

Les autres modèles diffusent une vidéo (RTSP), que l'application ne sait pas lire. La connexion n'est ouverte que pendant
qu'un appareil regarde. Protocole relevé dans l'intégration libre ha-bambulab ; il ne demande ni mode LAN ni mode développeur."""
from __future__ import annotations

import logging
import os
import socket
import struct
import threading
import time

from . import threemf
from .printer import explain

log = logging.getLogger("camera")

PORT = int(os.environ.get("PRINTER_CAMERA_PORT", 6000))
MODELS = ("A1", "A1 mini", "A2L", "P1P", "P1S")
IDLE = 12               # secondes sans demande avant de raccrocher
STALL = 20
WAIT = 9
VIEWERS = 4             # chaque attente occupe un des fils du serveur
MAX_IMAGE = 8 * 1024 * 1024
REFUSED = ("L'imprimante a coupé l'image de sa caméra. Fermez les autres applications qui la regardent, puis réessayez. "
           "Si cela continue, vérifiez le code d'accès dans les réglages.")


class CameraError(ValueError):
    pass


def hello(code: str) -> bytes:
    return struct.pack("<IIII32s32s", 0x40, 0x3000, 0, 0, b"bblp", code.encode())


def _read(conn, size: int) -> bytes:
    data = bytearray()
    while len(data) < size:
        part = conn.recv(min(size - len(data), 65536))
        if not part:
            raise CameraError(REFUSED)
        data += part
    return bytes(data)


def read_image(conn) -> bytes | None:
    """Une image : seize octets d'en-tête, dont la taille, puis le JPEG. None si le contenu n'en est pas un."""
    size = struct.unpack("<I", _read(conn, 16)[:4])[0]
    if not 0 < size <= MAX_IMAGE:
        raise CameraError("La caméra a envoyé une image illisible.")
    data = _read(conn, size)
    return data if data[:2] == b"\xff\xd8" and data[-2:] == b"\xff\xd9" else None


class Camera:
    def __init__(self, db, model):
        self.db, self.model = db, model
        self.ready = threading.Condition()
        self.places = threading.BoundedSemaphore(VIEWERS)
        self.session = None             # réglages de la connexion ouverte ; un nouvel objet à chaque connexion
        self.number, self.image, self.error, self.asked = 0, b"", "", 0.0

    def supported(self) -> bool:
        return self.model() in MODELS

    def _open(self, host, code, verify):
        raw = socket.create_connection((host, PORT), timeout=8)
        try:
            conn = threemf.tls_context(verify).wrap_socket(raw, server_hostname=host)
        except BaseException:
            raw.close()
            raise
        conn.settimeout(STALL)
        conn.sendall(hello(code))
        return conn

    def frame(self, after: int = 0) -> tuple[int, bytes]:
        """Première image dont le numéro diffère de « after ». L'attend un moment si elle n'est pas arrivée."""
        if not self.supported():
            raise CameraError("L'application ne sait pas lire la caméra de ce modèle.")
        s = self.db.settings()
        if not (s["host"] and s["access_code"]):
            raise CameraError("Renseignez d'abord l'imprimante dans les réglages.")
        wanted = [s["host"], s["access_code"], s["verify_tls"] == "1"]
        if not self.places.acquire(blocking=False):
            raise CameraError("Trop d'appareils regardent la caméra en même temps.")
        try:
            with self.ready:
                self.asked = time.monotonic()
                if self.session != wanted:          # rien d'ouvert, ou une autre imprimante
                    self.session, self.image, self.error = wanted, b"", ""
                    threading.Thread(target=self._run, args=(wanted,), daemon=True).start()
                self.ready.wait_for(lambda: self.session is not wanted and self.error or self.image and self.number != after, WAIT)
                if self.image and self.number != after:
                    return self.number, self.image
                raise CameraError(self.error or "La caméra n'a pas encore envoyé d'image. Réessayez dans un instant.")
        finally:
            self.places.release()

    def _run(self, session):
        error, conn = "", None
        try:
            conn = self._open(*session)
            while True:
                image = read_image(conn)
                with self.ready:
                    if self.session is not session or time.monotonic() - self.asked > IDLE:
                        break
                    if image:
                        self.number, self.image = self.number + 1, image
                        self.ready.notify_all()
        except CameraError as problem:
            error = str(problem)
        except Exception as problem:  # réseau, TLS
            error = explain(problem)
        finally:
            if conn:
                conn.close()
            if error:
                log.warning("Caméra : %s", error)
            with self.ready:
                if self.session is session:
                    self.session, self.image, self.error = None, b"", error
                    self.ready.notify_all()
