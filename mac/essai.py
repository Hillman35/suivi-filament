"""Essai de la version Mac sur une machine d'essai : python mac/essai.py image.dmg dossier-des-preuves"""
import json
import os
import subprocess
import sys
import time
import urllib.request

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "windows"))
from fausse_imprimante import CODE, SERIAL, Printer, sliced  # noqa: E402

DMG, PROOF = sys.argv[1:]
APP = "/Applications/Suivi filament.app"
BASE = "http://127.0.0.1:8484"
os.makedirs(PROOF, exist_ok=True)


def api(method, path, body=None):
    request = urllib.request.Request(BASE + path, method=method, headers={"Content-Type": "application/json"},
                                     data=json.dumps(body or {}).encode() if method != "GET" else None)
    with urllib.request.urlopen(request, timeout=60) as reply:
        return json.loads(reply.read())


def wait(what, test, seconds=60):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        try:
            if test():
                return print("ok :", what, flush=True)
        except (OSError, ValueError, KeyError, TypeError):
            pass
        time.sleep(.5)
    raise SystemExit(f"ÉCHEC : {what}")


def count():
    return len(subprocess.run(["pgrep", "-f", "Suivi filament.app/Contents/MacOS"], capture_output=True, text=True).stdout.split())


tray = lambda i, kind, color: {"id": str(i), "tray_type": kind, "tray_color": color + "FF", "tray_uuid": "0" * 32}      # noqa: E731
printer = Printer({"/Vase.gcode.3mf": sliced((1, "PLA", "0A2989", 30.5), (2, "PETG", "C12E1F", 12))}, 18883, 10990)
printer.state = {"gcode_state": "IDLE", "subtask_name": "", "subtask_id": "0", "mc_percent": 0, "gcode_file": "",
                 "ams": {"ams": [{"id": "0", "tray": [tray(0, "PLA", "0A2989"), tray(1, "PETG", "C12E1F"), {"id": "2"}, {"id": "3"}]}],
                         "tray_exist_bits": "3", "tray_now": "255"}, "vt_tray": {"id": "254", "tray_type": ""}}

subprocess.run(["hdiutil", "attach", "-quiet", "-nobrowse", "-mountpoint", "/tmp/suivi", DMG], check=True)
subprocess.run(["ditto", "/tmp/suivi/Suivi filament.app", APP], check=True)
subprocess.run(["hdiutil", "detach", "-quiet", "/tmp/suivi"])
subprocess.run(["open", "--env", "PRINTER_MQTT_PORT=18883", "--env", "PRINTER_FTPS_PORT=10990", APP], check=True)
wait("l'application répond", lambda: api("GET", "/api/state")["machine"] == "Mac")
time.sleep(6)
subprocess.run(["screencapture", "-x", os.path.join(PROOF, "mac-bureau.png")])
subprocess.run(["open", APP], check=True)
time.sleep(3)
wait("une seule instance", lambda: count() == 1, 5)
for kind, name, color, slot in (("PLA", "Bleu", "0A2989", 0), ("PETG", "Rouge", "C12E1F", 1)):
    api("POST", "/api/spools", {"material": kind, "brand": "Bambu Lab", "color_name": name, "color_hex": color, "initial_g": 1000, "slot": slot})
api("PUT", "/api/settings", {"host": "127.0.0.1", "serial": SERIAL, "access_code": CODE, "verify_tls": False})
wait("connexion à l'imprimante simulée", lambda: api("GET", "/api/state")["printer"]["status"] == "online")
printer.send({"command": "project_file", "result": "success", "subtask_name": "Vase", "use_ams": True, "param": "Metadata/plate_1.gcode", "ams_mapping": [0, 1]})
printer.report(gcode_state="RUNNING", subtask_name="Vase", subtask_id="77", gcode_file="Vase.gcode.3mf", mc_percent=10)
wait("poids lu", lambda: api("GET", "/api/state")["active"]["has_data"])
printer.report(gcode_state="FINISH", mc_percent=100)
wait("poids déduits", lambda: sorted(round(s["remaining_g"], 1) for s in api("GET", "/api/state")["spools"]) == [969.5, 988.0])
wait("catalogue en ligne, donc certificats reconnus", lambda: api("POST", "/api/catalog/refresh"), 30)

from playwright.sync_api import sync_playwright  # noqa: E402
with sync_playwright() as p:
    browser = p.chromium.launch(channel="chrome")
    page = browser.new_page(viewport={"width": 1200, "height": 900}, device_scale_factor=2)
    problems = []
    page.on("pageerror", lambda e: problems.append(str(e)))
    page.goto(BASE)
    page.wait_for_selector("#cards")
    time.sleep(2)
    page.screenshot(path=os.path.join(PROOF, "mac-page-bobines.png"))
    page.click("#gear")
    text = ""
    for pane in ("printer", "spools", "files", "base", "update"):
        page.click(f"[data-pane={pane}]")
        if pane == "update":
            page.wait_for_selector("text=Version d'essai pour Mac")
        page.screenshot(path=os.path.join(PROOF, f"mac-page-reglages-{pane}.png"), full_page=True)
        text += page.inner_text("body")
    browser.close()
if problems or any(w in text for w in ("NAS", "DSM", "Windows")):
    raise SystemExit(f"ÉCHEC : page {problems}")
print("TOUT EST BON")
