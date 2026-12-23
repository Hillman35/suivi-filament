"""Connexion locale à l'imprimante : état par MQTT (8883), fichiers par FTPS (990). Lecture seule."""
from __future__ import annotations

import json
import logging
import os
import queue
import ssl
import threading
import time

import paho.mqtt.client as mqtt

from . import threemf

log = logging.getLogger("printer")

PUSH_ALL = json.dumps({"pushing": {"sequence_id": "0", "command": "pushall"}})
RETRIES = (5, 30, 120, 300)
MQTT_PORT = int(os.environ.get("PRINTER_MQTT_PORT", 8883))
FTPS_PORT = int(os.environ.get("PRINTER_FTPS_PORT", 990))
NO_FILE = ("Fichier introuvable sur la carte SD. Vérifiez que l'option « Store sent files on external "
           "storage » est activée, puis saisissez le poids à la main pour cette impression.")


def explain(error: Exception) -> str:
    text = str(error)
    if isinstance(error, ssl.SSLCertVerificationError):
        return "Le certificat de l'imprimante n'est pas reconnu. Vérifiez l'adresse IP, ou décochez la vérification du certificat."
    if isinstance(error, TimeoutError) or "timed out" in text:
        return "L'imprimante ne répond pas. Est-elle allumée, et l'adresse IP est-elle la bonne ?"
    if isinstance(error, ConnectionRefusedError):
        return "Cette adresse refuse la connexion. L'adresse IP est-elle bien celle de l'imprimante ?"
    if text.startswith("530"):
        return "Code d'accès refusé."
    return f"Erreur de connexion : {text or type(error).__name__}"


class Printer:
    def __init__(self, db, tracker):
        self.db, self.tracker = db, tracker
        self.client = None
        self.status, self.detail, self.last_message = "unconfigured", "", None
        self.files_ok = None
        self.seen = False
        self.jobs: queue.Queue = queue.Queue()
        self.queued: set[int] = set()
        tracker.on_need_file = self.need_file
        threading.Thread(target=self._file_worker, daemon=True).start()
        threading.Thread(target=self._watch, daemon=True).start()

    def configure(self):
        """(Re)démarre la connexion avec les réglages enregistrés."""
        old, self.client = self.client, None
        if old:
            old.disconnect()
            old.loop_stop()
        self.tracker.disconnected()
        self.last_message, self.files_ok = None, None
        s = self.db.settings()
        self.seen = bool(s["seen"])
        if not (s["host"] and s["serial"] and s["access_code"]):
            self.status, self.detail = "unconfigured", ""
            return
        self.status, self.detail = "connecting", ""
        client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2)
        client.tls_set_context(threemf.tls_context(s["verify_tls"] == "1"))
        client.username_pw_set("bblp", s["access_code"])
        client.reconnect_delay_set(2, 60)
        client.on_connect = self._on_connect
        client.on_disconnect = self._on_disconnect
        client.on_message = self._on_message
        client.user_data_set(s["serial"])
        self.client = client
        threading.Thread(target=self._run, args=(client, s["host"]), daemon=True).start()

    def action(self) -> str:
        """Ce que la personne doit faire pour l'imprimante, ou rien. Une imprimante connue et éteinte ne demande rien."""
        if self.status == "unconfigured":
            return "Renseignez l'imprimante ci-dessous pour suivre les impressions automatiquement."
        if self.status == "refused" or (self.status == "offline" and not self.seen):
            return self.detail
        if self.status == "online" and self.files_ok is False:
            return ("Le poids des impressions n'a pas pu être lu sur l'imprimante. Vérifiez la carte SD et l'option "
                    "« Store sent files on external storage ».")
        return ""

    def _run(self, client, host):
        """loop_forever n'indique pas pourquoi une connexion échoue ; on le note pour l'utilisateur."""
        delay = 2
        while client is self.client:
            try:
                client.connect(host, MQTT_PORT, keepalive=30)
                delay = 2
                client.loop_forever(retry_first_connection=False)
            except Exception as error:  # réseau, TLS, nom d'hôte
                if client is self.client:
                    self.status, self.detail = "offline", explain(error)
            time.sleep(delay)
            delay = min(delay * 2, 60)

    def _on_connect(self, client, serial, flags, reason, props):
        if client is not self.client:
            return
        if reason.is_failure:
            self.status, self.detail = "refused", "Code d'accès refusé par l'imprimante."
            return
        self.status, self.detail = "waiting", "Connecté, en attente des données. Vérifiez le numéro de série si cela dure."
        client.subscribe(f"device/{serial}/report")
        client.publish(f"device/{serial}/request", PUSH_ALL)

    def _on_disconnect(self, client, serial, flags, reason, props):
        if client is self.client:
            self.tracker.disconnected()
            if self.status != "refused":
                self.status, self.detail = "offline", "Connexion perdue. Nouvelle tentative en cours."

    def _on_message(self, client, serial, message):
        if client is not self.client:
            return
        try:
            data = json.loads(message.payload)
            self.last_message = time.time()
            self.status, self.detail = "online", ""
            if not self.seen:
                self.seen = True
                self.db.set_settings({"seen": "1"})
            if isinstance(data.get("print"), dict):
                self.tracker.handle(data["print"])
        except Exception:
            log.exception("Message illisible")

    def _watch(self):
        """Redemande un état complet s'il n'est pas arrivé. L'A1 supporte mal les demandes fréquentes."""
        while True:
            time.sleep(300)
            client = self.client
            if client and client.is_connected() and self.tracker.need_sync:
                client.publish(f"device/{self.db.settings()['serial']}/request", PUSH_ALL)

    # ---------------------------------------------------------------- fichiers

    def need_file(self, print_id):
        if print_id not in self.queued:
            self.queued.add(print_id)
            self.jobs.put((print_id, 0))

    def _file_worker(self):
        while True:
            print_id, attempt = self.jobs.get()
            try:
                done = self._load_file(print_id)
            except Exception as error:
                log.warning("Lecture du fichier impossible : %s", error)
                self.files_ok = False
                self.tracker.set_file_error(print_id, explain(error))
                done = False
            if done or attempt >= len(RETRIES):
                self.queued.discard(print_id)
            else:
                timer = threading.Timer(RETRIES[attempt], self.jobs.put, ((print_id, attempt + 1),))
                timer.daemon = True
                timer.start()

    def _load_file(self, print_id) -> bool:
        row = self.db.one("SELECT * FROM prints WHERE id = ?", (print_id,))
        if row is None or row["has_data"]:
            return True
        ftp = self._ftp()
        try:
            path = threemf.fetch(ftp, row["name"], row["gcode_file"])
        finally:
            ftp.close()
        self.files_ok = True
        if path is None:
            self.tracker.set_file_error(print_id, NO_FILE)
            return False
        try:
            data = threemf.parse(path, row["plate"])
        finally:
            os.unlink(path)
        self.tracker.set_file_data(print_id, data)
        return True

    def _ftp(self):
        s = self.db.settings()
        return threemf.connect(s["host"], s["access_code"], s["verify_tls"] == "1", FTPS_PORT)

    def test_files(self) -> dict:
        try:
            ftp = self._ftp()
            try:
                names = {n for folder in threemf.DIRS for n in threemf._listing(ftp, folder)}
            finally:
                ftp.close()
            count = sum(n.lower().endswith(".3mf") for n in names)
            self.files_ok = True
            return {"ok": True, "message": f"Accès aux fichiers réussi : {count} fichier(s) .3mf sur la carte SD."
                    + ("" if count else " Lancez une impression avec l'option de stockage activée pour vérifier.")}
        except Exception as error:
            self.files_ok = False
            return {"ok": False, "message": explain(error)}
