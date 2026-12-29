"""Connexion locale à l'imprimante : état par MQTT (8883), fichiers par FTPS (990). La seule écriture est la suppression de fichiers
d'impression, dans sdcard.py."""
from __future__ import annotations

import ftplib
import ipaddress
import json
import logging
import os
import queue
import ssl
import threading
import time

import paho.mqtt.client as mqtt

from . import discovery, models, threemf
from .sdcard import SdCard
from .system import MAC

log = logging.getLogger("printer")

PUSH_ALL = json.dumps({"pushing": {"sequence_id": "0", "command": "pushall"}})
GET_VERSION = json.dumps({"info": {"sequence_id": "0", "command": "get_version"}})
ASK_EVERY = 10          # secondes
RETRIES = (5, 30, 120, 300)
MQTT_PORT = int(os.environ.get("PRINTER_MQTT_PORT", 8883))
FTPS_PORT = int(os.environ.get("PRINTER_FTPS_PORT", 990))


def explain(error: Exception) -> str:
    text = str(error)
    if isinstance(error, ssl.SSLCertVerificationError):
        return "Le certificat de l'imprimante n'est pas reconnu. Vérifiez l'adresse IP, ou décochez la vérification du certificat."
    if isinstance(error, TimeoutError) or "timed out" in text:
        return "L'imprimante ne répond pas. Est-elle allumée, et l'adresse IP est-elle la bonne ?"
    if isinstance(error, ConnectionRefusedError):
        return "Cette adresse refuse la connexion. L'adresse IP est-elle bien celle de l'imprimante ?"
    if MAC and getattr(error, "errno", None) == 65:       # refus du réseau local, ou imprimante éteinte
        return ("L'imprimante est injoignable. Est-elle allumée ? Vérifiez aussi que MakerDesk est autorisé dans Réglages Système, "
                "Confidentialité et sécurité, Réseau local.")
    if text.startswith("530"):
        return "Code d'accès refusé."
    return f"Erreur de connexion : {text or type(error).__name__}"


class Printer:
    def __init__(self, db, tracker):
        self.db, self.tracker = db, tracker
        self.client = None
        self.status, self.detail, self.last_message = "unconfigured", "", None
        self.files_ok = None
        self.accepted: bool | None = None       # dernière réponse à une commande
        self.asked, self.last_full = float("-inf"), None
        self.answers: dict[str, queue.Queue] = {}
        self.sequence = int(time.time()) % 1000000
        self.seen = False
        self.jobs: queue.Queue = queue.Queue()
        self.queued: set[int] = set()
        self.ftp_lock = threading.Lock()
        self.private = True        # canal des données chiffré, tant que l'imprimante le supporte
        self.sd = SdCard(db, tracker, self)
        tracker.on_need_file = self.need_file
        threading.Thread(target=self._file_worker, daemon=True).start()
        threading.Thread(target=self._watch, daemon=True).start()

    def disconnect(self):
        old, self.client = self.client, None
        if old:
            old.disconnect()
            old.loop_stop()

    def configure(self):
        """(Re)démarre la connexion avec les réglages enregistrés."""
        self.disconnect()
        self.tracker.disconnected()
        self.last_message, self.files_ok, self.private = None, None, True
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

    def model(self) -> str:
        s = self.db.settings()
        return s["model"] or models.PREFIXES.get(s["serial"][:3], "")

    def action(self) -> str:
        """Ce que la personne doit faire pour l'imprimante, ou rien. Une imprimante connue et éteinte ne demande rien."""
        if self.status == "unconfigured":
            return "Renseignez l'imprimante ci-dessous pour suivre les impressions automatiquement."
        if self.status == "refused" or (self.status == "offline" and not self.seen):
            return self.detail
        if self.status == "online" and self.files_ok is False:
            return f"Le poids des impressions n'a pas pu être lu sur l'imprimante. {models.check(self.model())}"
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
        self.accepted = None
        client.subscribe(f"device/{serial}/report")
        client.publish(f"device/{serial}/request", PUSH_ALL)
        client.publish(f"device/{serial}/request", GET_VERSION)

    def refresh(self) -> str:
        """À la demande : redemande l'état complet, ou relance la connexion si elle est coupée."""
        if self.status == "unconfigured":
            raise ValueError("Renseignez d'abord l'imprimante dans les réglages.")
        if time.monotonic() - self.asked < ASK_EVERY:       # une A1 supporte mal les demandes rapprochées
            return "Une lecture vient d'être demandée."
        self.asked = time.monotonic()
        client = self.client
        if not client or not client.is_connected():
            self.configure()
            return "Nouvelle tentative de connexion…"
        before = self.last_full
        serial = self.db.settings()["serial"]
        client.publish(f"device/{serial}/request", PUSH_ALL)
        client.publish(f"device/{serial}/request", GET_VERSION)
        for _ in range(25):
            if self.last_full != before:
                return "État de l'imprimante à jour"
            time.sleep(.2)
        return "L'imprimante n'a pas encore répondu."

    def command(self, message: dict, wait: float = 8, section: str = "print", done=None) -> dict:
        """Envoie une commande et attend la réponse qui porte son numéro, ou que done() constate son effet.
        Voir control.py pour les conditions."""
        client, serial = self.client, self.db.settings()["serial"]
        if not client or self.status != "online" or not client.is_connected():
            raise ValueError("L'imprimante n'est pas connectée.")
        self.sequence += 1
        number = str(self.sequence)
        answer = self.answers[number] = queue.Queue()
        try:
            client.publish(f"device/{serial}/request", json.dumps({section: {**message, "sequence_id": number}}), qos=1)
            end = time.monotonic() + wait
            while time.monotonic() < end:
                try:
                    return answer.get(timeout=.2 if done else wait)
                except queue.Empty:
                    if done and done():
                        return {"result": "success"}
            return {}
        finally:
            del self.answers[number]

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
            info = data.get("info")
            if isinstance(info, dict) and info.get("command") == "get_version":
                model = discovery.model(info.get("module"))
                if model:
                    self.db.set_settings({"model": model})
            system = data.get("system")
            if isinstance(system, dict):
                waiting = self.answers.get(str(system.get("sequence_id")))
                if waiting and "result" in system:
                    waiting.put(system)
            if isinstance(data.get("print"), dict):
                if "gcode_state" in data["print"] and "subtask_name" in data["print"]:
                    self.last_full = time.monotonic()
                waiting = self.answers.get(str(data["print"].get("sequence_id")))
                if waiting and data["print"].get("command") != "push_status":
                    waiting.put(data["print"])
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
            try:
                self.follow()
            except Exception:
                log.exception("Recherche de l'imprimante impossible")
            try:
                self.sd.clean()
            except Exception as error:      # nouvel essai au tour suivant
                log.warning("Nettoyage des fichiers de l'imprimante impossible : %s", error)

    def follow(self):
        """La box a pu donner une autre adresse à l'imprimante : on la retrouve par son numéro de série."""
        s = self.db.settings()
        if self.status != "offline" or not self.seen or s["verify_tls"] != "1":
            return
        try:
            ipaddress.IPv4Address(s["host"])
        except ValueError:
            return              # un nom d'hôte suit l'adresse tout seul
        found = discovery.relocate(s["serial"], s["host"])
        if found and self.status == "offline" and self.db.settings()["host"] == s["host"]:
            log.info("L'imprimante a changé d'adresse : %s", found)
            self.db.set_settings({"host": found})
            self.configure()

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
        found = self.files(lambda ftp: threemf.fetch(ftp, row["name"], row["gcode_file"]))
        self.files_ok = True
        if found is None:
            self.tracker.set_file_error(print_id, f"Fichier introuvable. {models.check(self.model())} "
                                        "Vous pouvez aussi joindre le fichier découpé, ou saisir le poids à la main.")
            return False
        path, origin = found
        try:
            self.tracker.archive.keep(print_id, path)
            data = threemf.parse(path, row["plate"])
        finally:
            os.unlink(path)
        self.tracker.set_file_data(print_id, data, origin)
        return True

    def files(self, work):
        """Ouvre l'accès aux fichiers et y exécute work(ftp), une demande à la fois.

        Selon leur micrologiciel, des A1 bloquent quand le contenu est chiffré : on recommence alors sans
        chiffrer le contenu. Le code d'accès, lui, passe toujours par la connexion chiffrée."""
        s = self.db.settings()
        if not (s["host"] and s["access_code"]):
            raise ValueError("Renseignez d'abord l'imprimante dans les réglages.")
        with self.ftp_lock:
            for private in dict.fromkeys((self.private, False)):
                ftp = threemf.connect(s["host"], s["access_code"], s["verify_tls"] == "1", FTPS_PORT, private)
                try:
                    result = work(ftp)
                    self.private = private
                    return result
                except (OSError, EOFError, ftplib.error_temp):
                    if not private:
                        raise
                finally:
                    ftp.close()

    def test_files(self) -> dict:
        try:
            names = self.files(lambda ftp: {n for folder in threemf.DIRS for n in threemf._listing(ftp, folder)})
            count = sum(n.lower().endswith(".3mf") for n in names)
            self.files_ok = True
            return {"ok": True, "message": f"Accès aux fichiers réussi : {count} fichier(s) .3mf trouvé(s)."
                    + ("" if count else " Lancez une impression pour vérifier.")}
        except Exception as error:
            self.files_ok = False
            return {"ok": False, "message": explain(error)}
