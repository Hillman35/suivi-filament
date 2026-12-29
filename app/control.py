"""Commandes de l'imprimante, seulement si la personne a choisi le mode LAN dans les réglages. Seule la lumière fait exception.

L'imprimante n'obéit à une autre application que Bambu Studio qu'avec son mode LAN et son mode développeur, tous deux
réglés sur son écran. La lumière est la seule commande qu'elle accepte aussi en mode Cloud. Le port de l'application étant ouvert à tout le
réseau, un appareil ne peut commander qu'après avoir donné le code d'accès de l'imprimante."""
from __future__ import annotations

import hashlib
import hmac
import logging
import secrets
import threading
import time

from .alerts import REFUSED
from .tracker import AMS_SLOTS, IDLE, to_int

log = logging.getLogger("control")

UNSIGNED = 0x20000000           # bit de « fun » : les commandes doivent être signées, donc refusées ici
REFILL = 1 << 10                # bit de « home_flag »
TRIES, PAUSE = 5, 300
NOT_ALLOWED = ("L'imprimante refuse les commandes. Sur son écran, activez le mode LAN, puis le mode développeur, "
               "et redémarrez-la.")
LOCKED = "Donnez le code d'accès de l'imprimante pour la commander et voir sa caméra depuis cet appareil."
NO_LIGHT = "L'imprimante a refusé de changer la lumière."


class Locked(ValueError):
    pass


class Control:
    def __init__(self, db, tracker, printer):
        self.db, self.tracker, self.printer = db, tracker, printer
        self.lock = threading.Lock()
        self.failures: list[float] = []

    # ---------------------------------------------------------------- droit de commander

    def _token(self) -> str:
        """Change avec le code d'accès : le modifier sur l'imprimante retire le droit à tous les appareils."""
        s = self.db.settings()
        if not s["access_code"]:
            return ""
        if not s["control_key"]:
            self.db.set_settings({"control_key": secrets.token_hex(32)})
            s = self.db.settings()
        return hmac.new(s["control_key"].encode(), f"{s['serial']}:{s['access_code']}".encode(), hashlib.sha256).hexdigest()

    def allowed(self, token) -> bool:
        wanted = self._token()
        return bool(wanted) and isinstance(token, str) and hmac.compare_digest(token.encode(), wanted.encode())

    def unlock(self, code) -> str:
        with self.lock:
            self.failures = [t for t in self.failures if time.monotonic() - t < PAUSE]
            if len(self.failures) >= TRIES:
                raise ValueError("Trop d'essais. Réessayez dans quelques minutes.")
            saved = self.db.settings()["access_code"]
            if not saved:
                raise ValueError("Enregistrez d'abord l'imprimante et son code d'accès.")
            if not hmac.compare_digest(str(code or "").strip().encode(), saved.encode()):
                self.failures.append(time.monotonic())
                raise ValueError("Ce n'est pas le code d'accès enregistré.")
            self.failures = []
        return self._token()

    # ---------------------------------------------------------------- état

    def accepted(self) -> bool | None:
        """L'imprimante accepte-t-elle les commandes ? None tant qu'on ne sait pas."""
        state = self.tracker.state
        for alert in state.get("hms") or []:     # même refus, annoncé comme une alerte par les modèles sans « fun »
            if isinstance(alert, dict) and (to_int(alert.get("attr")), to_int(alert.get("code"))) == REFUSED:
                return False
        try:
            return not int(str(state["fun"]), 16) & UNSIGNED
        except (KeyError, ValueError):
            return self.printer.accepted

    def _busy(self) -> bool:
        """Un changement de filament est en cours."""
        return (to_int(self.tracker.state.get("ams_status"), 0) >> 8 & 0xFF) == 1

    def view(self) -> dict:
        lan = self.db.settings()["mode"] == "lan"
        if not lan:
            return {"mode": "cloud", "accepted": None, "can": [], "load": [], "unload": [], "refill": None}
        with self.tracker.lock:
            t = self.tracker
            gs = t.state.get("gcode_state")
            can, load, unload, refill = [], [], [], None
            if self.printer.status == "online" and not t.need_sync:
                if gs == "RUNNING":
                    can = ["pause", "stop"]
                elif gs == "PAUSE":
                    can = ["resume", "stop"]
                elif gs in ("PREPARE", "SLICING"):
                    can = ["stop"]
                elif gs in IDLE and t.current() is None and not self._busy():
                    active = t.active()
                    # Chargement à la main sur H3C et P3C, et pour une bobine externe : c'est l'écran qui guide.
                    if not any(s >= 28 for s in t.trays if s < AMS_SLOTS):
                        unload = active
                        load = [s for s in sorted(t.trays) if s < AMS_SLOTS and t.tray_present(s) and s not in active
                                and not self._undirected(s)]
                    can = ["check"] + ["load"] * bool(load) + ["unload"] * bool(unload)
                flag = to_int(t.state.get("home_flag"))
                if t.has_ams and flag is not None:
                    refill, can = bool(flag & REFILL), can + ["refill"]
            return {"mode": "lan", "accepted": self.accepted(), "can": can, "load": load, "unload": unload,
                    "refill": refill, "busy": self._busy()}

    # ---------------------------------------------------------------- lumière

    def _lights(self) -> dict[str, bool]:
        """Lampes de la chambre et leur état. Les H2 en ont deux, commandées ensemble."""
        report = self.tracker.state.get("lights_report")
        return {x["node"]: x.get("mode") != "off" for x in (report if isinstance(report, list) else [])
                if isinstance(x, dict) and str(x.get("node")).startswith("chamber_light")}

    def light(self) -> bool | None:
        """Allumée ou éteinte ; None si l'imprimante est injoignable ou n'annonce pas de lampe."""
        with self.tracker.lock:
            lights = self._lights()
            return any(lights.values()) if lights and self.printer.status == "online" and not self.tracker.need_sync else None

    def set_light(self, on, token="") -> dict:
        if not self.allowed(token):
            raise Locked(LOCKED)
        if not isinstance(on, bool):
            raise ValueError("Requête invalide.")
        if not self.lock.acquire(blocking=False):
            raise ValueError("Une commande est déjà en cours.")
        try:
            if self.light() is None:
                raise ValueError("L'imprimante n'est pas connectée, ou n'annonce pas de lumière.")
            for node in self._lights():
                message = {"command": "ledctrl", "led_node": node, "led_mode": "on" if on else "off",
                           "led_on_time": 500, "led_off_time": 500, "loop_times": 0, "interval_time": 0}
                answer = self.printer.command(message, 6, "system", lambda n=node: self._lights().get(n) == on)
                result = str(answer.get("result", "")).lower()
                if not result:
                    return {"message": "Commande envoyée, mais l'imprimante ne l'a pas confirmée."}
                if result != "success":
                    log.warning("Lumière refusée : %s", str(answer.get("reason", ""))[:80])
                    raise ValueError(NO_LIGHT)
                with self.tracker.lock:         # sans attendre le prochain état envoyé par l'imprimante
                    self.tracker.state["lights_report"] = [
                        {**x, "mode": message["led_mode"]} if isinstance(x, dict) and x.get("node") == node else x
                        for x in self.tracker.state.get("lights_report") or []]
        finally:
            self.lock.release()
        return {"message": ""}

    def _undirected(self, slot) -> bool:
        """AMS relié aux deux buses : l'imprimante attend qu'on lui dise laquelle."""
        t = self.tracker
        return t.dual and t.units.get(self._address(slot)[0], {}).get("nozzle") is None

    # ---------------------------------------------------------------- commandes

    @staticmethod
    def _address(slot) -> tuple[int, int, int]:
        """Unité, position et cible, comme les écrit Bambu Studio."""
        if slot < 16:
            return slot // 4, slot % 4, slot
        if slot < 24:
            return 112 + slot, 0, 112 + slot
        return 16, slot - 24, 16

    def _heat(self, slot) -> int:
        """Milieu de la plage de température du filament, ou -1 pour laisser l'imprimante choisir."""
        tray = self.tracker.trays.get(slot, {})
        low, high = to_int(tray.get("nozzle_temp_min"), 0), to_int(tray.get("nozzle_temp_max"), 0)
        return (low + high) // 2 if low > 0 and high > 0 else -1

    def _message(self, action, slot, on) -> dict | None:
        if action in ("pause", "resume", "stop"):
            return {"command": action, "param": ""}
        if action == "refill":
            return {"command": "print_option", "auto_switch_filament": bool(on)}
        change = {"command": "ams_change_filament"}
        if action == "load":
            unit, tray, target = self._address(slot)
            now_in = next(iter(self.tracker.active()), None)
            return {**change, "curr_temp": -1 if now_in is None else self._heat(now_in), "tar_temp": self._heat(slot),
                    "ams_id": unit, "slot_id": tray, "target": target}
        if action == "unload":
            heat = max(210, self._heat(slot))
            return {**change, "curr_temp": heat, "tar_temp": heat, "slot_id": 255, "target": 255,
                    "ams_id": 255 if slot >= AMS_SLOTS else self._address(slot)[0]}
        # Vérification : on renvoie à l'imprimante la description de sa bobine externe, telle qu'elle est.
        tray = self.tracker.trays.get(254, {})
        fields = ("tray_info_idx", "tray_type", "tray_color", "nozzle_temp_min", "nozzle_temp_max")
        if any(f not in tray for f in fields) or self.tracker.dual:
            return None
        return {"command": "ams_filament_setting", "ams_id": 255, "tray_id": 0, "slot_id": 0, **{f: tray[f] for f in fields},
                **({"setting_id": tray["setting_id"]} if tray.get("setting_id") else {})}

    def run(self, action, slot=None, on=None, token="") -> dict:
        if self.db.settings()["mode"] != "lan":
            raise ValueError("Les commandes ne sont disponibles qu'en mode LAN.")
        if not self.allowed(token):
            raise Locked(LOCKED)
        if not self.lock.acquire(blocking=False):
            raise ValueError("Une commande est déjà en cours.")
        try:
            with self.tracker.lock:
                view = self.view()
                if action not in view["can"] or (action in ("load", "unload") and slot not in view[action]):
                    raise ValueError("Cette commande n'est pas possible dans l'état actuel de l'imprimante.")
                message = self._message(action, slot, on)
            if action == "check":
                known = self.accepted()
                if known is not None and "fun" in self.tracker.state:
                    return {"accepted": known, "message": "L'imprimante accepte les commandes." if known else NOT_ALLOWED}
                if message is None:
                    return {"accepted": None, "message": "Impossible à vérifier sans rien changer : la première commande le dira."}
            log.info("Commande envoyée à l'imprimante : %s %s", action, "" if slot is None else slot)
            answer = self.printer.command(message)
        finally:
            self.lock.release()
        result, reason = str(answer.get("result", "")).lower(), str(answer.get("reason", ""))
        if "verify failed" in reason.lower():
            self.printer.accepted = False
            if action == "check":
                return {"accepted": False, "message": NOT_ALLOWED}
            raise ValueError(NOT_ALLOWED)
        if result == "success":
            self.printer.accepted = True
            return {"accepted": True, "message": "L'imprimante accepte les commandes." if action == "check" else ""}
        if result:
            raise ValueError(f"L'imprimante a refusé cette commande{f' ({reason[:80]})' if reason else ''}.")
        return {"accepted": self.accepted(), "message": "Commande envoyée, mais l'imprimante ne l'a pas confirmée. Vérifiez sur son écran."}
