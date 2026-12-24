"""Essai complet sur un vrai Windows, avec une X1 Carbon simulée. Modifie ce PC : réservé aux machines d'essai.

    python windows/essai.py installateur.exe installateur-suivant.exe version-suivante dossier-des-preuves"""
from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
import winreg
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer

sys.path[:0] = [os.path.dirname(os.path.abspath(__file__)), os.path.dirname(os.path.dirname(os.path.abspath(__file__)))]
from app import sheet  # noqa: E402
from fausse_imprimante import CODE, SERIAL, Printer, sliced  # noqa: E402

FIRST, NEXT, NEXT_VERSION, PROOF = sys.argv[1:]
LOCAL = os.environ["LOCALAPPDATA"]
DATA, HOME = os.path.join(LOCAL, "SuiviFilament"), os.path.join(LOCAL, "Programs", "SuiviFilament")
EXE = os.path.join(HOME, "SuiviFilament.exe")
RUN = r"Software\Microsoft\Windows\CurrentVersion\Run"
os.makedirs(PROOF, exist_ok=True)
port = 0


def step(text):
    print(f"[{time.strftime('%H:%M:%S')}] {text}", flush=True)


def wait(what, test, seconds=60):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        try:
            result = test()
            if result:
                return result
        except (OSError, ValueError, KeyError, TypeError):
            pass
        time.sleep(.5)
    raise SystemExit(f"ÉCHEC : {what}")


def check(what, ok):
    if not ok:
        raise SystemExit(f"ÉCHEC : {what}")
    step(f"ok : {what}")


def api(method, path, body=None):
    request = urllib.request.Request(f"http://127.0.0.1:{port}{path}", method=method, headers={"Content-Type": "application/json"},
                                     data=json.dumps(body or {}).encode() if method != "GET" else None)
    try:
        with urllib.request.urlopen(request, timeout=120) as reply:
            return json.loads(reply.read())
    except urllib.error.HTTPError as error:
        raise ValueError(error.read().decode()) from None


def saved_port():
    global port
    with open(os.path.join(DATA, "port.txt")) as src:
        port = int(src.read())
    return api("GET", "/api/version")["version"]


def count() -> int:
    out = subprocess.run(["tasklist", "/FI", "IMAGENAME eq SuiviFilament.exe", "/FO", "CSV", "/NH"], capture_output=True, text=True).stdout
    return out.count("SuiviFilament.exe")


def autostart():
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN) as key:
            return winreg.QueryValueEx(key, "SuiviFilament")[0]
    except OSError:
        return ""


def picture(name):
    try:
        from PIL import ImageGrab
        ImageGrab.grab().save(os.path.join(PROOF, name))
    except Exception as error:
        step(f"capture impossible : {error}")


# Fausse publication sur GitHub
site = os.path.dirname(os.path.abspath(NEXT))
server = ThreadingHTTPServer(("127.0.0.1", 0), partial(SimpleHTTPRequestHandler, directory=site))
threading.Thread(target=server.serve_forever, daemon=True).start()
with open(NEXT, "rb") as src:
    raw = src.read()
with open(os.path.join(site, "releases.json"), "w") as out:
    json.dump([{"tag_name": f"windows-{NEXT_VERSION}", "body": "Essai", "assets": [{
        "name": f"SuiviFilament-Windows-{NEXT_VERSION}.exe", "size": len(raw), "digest": "sha256:" + hashlib.sha256(raw).hexdigest(),
        "browser_download_url": f"http://127.0.0.1:{server.server_port}/{os.path.basename(NEXT)}"}]}], out)
os.environ.update(PRINTER_MQTT_PORT="18883", PRINTER_FTPS_PORT="10990", SUIVI_MISES_A_JOUR=f"http://127.0.0.1:{server.server_port}/releases.json")

tray = lambda i, kind, color: {"id": str(i), "tray_type": kind, "tray_color": color + "FF", "tray_uuid": "0" * 32}      # noqa: E731
printer = Printer({"/Vase.gcode.3mf": sliced((1, "PLA", "0A2989", 30.5), (2, "PETG", "C12E1F", 12))}, 18883, 10990)
printer.state = {"gcode_state": "IDLE", "subtask_name": "", "subtask_id": "0", "mc_percent": 0, "gcode_file": "",
                 "ams": {"ams": [{"id": "0", "tray": [tray(0, "PLA", "0A2989"), tray(1, "PETG", "C12E1F"), {"id": "2"}, {"id": "3"}]}],
                         "tray_exist_bits": "3", "tray_now": "255"}, "vt_tray": {"id": "254", "tray_type": ""}}

step("installation")
MENU, DESKTOP = os.path.join(os.environ["APPDATA"], r"Microsoft\Windows\Start Menu\Programs"), os.path.join(os.environ["USERPROFILE"], "Desktop")
for place in (MENU, DESKTOP):           # raccourcis d'une version d'avant la 1.39
    open(os.path.join(place, "Suivi filament.lnk"), "w").close()
subprocess.run([FIRST, "/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART", f"/LOG={os.path.join(PROOF, 'installation.log')}"], check=True, timeout=300)
check("programme installé sans droits d'administrateur", os.path.isfile(EXE))
check("raccourcis au nouveau nom, anciens retirés", all(os.path.isfile(os.path.join(p, "MakerDesk.lnk")) and not os.path.exists(os.path.join(p, "Suivi filament.lnk")) for p in (MENU, DESKTOP)))
check("démarrage avec Windows", autostart() == f'"{EXE}" --fond')
subprocess.Popen([EXE])
version = wait("l'application répond", saved_port)
check(f"version {version}, une seule instance", count() == 1)
listening = subprocess.run(["netstat", "-ano", "-p", "TCP"], capture_output=True, text=True).stdout
check("ouverte à ce PC seulement", f"127.0.0.1:{port}" in listening and f"0.0.0.0:{port}" not in listening)
time.sleep(8)
picture("bureau-premier-lancement.png")
subprocess.run([EXE], timeout=60)
check("un deuxième lancement ouvre la même application", count() == 1)

step("imprimante simulée")
state = api("GET", "/api/state")
check("textes pour le PC", state["machine"] == "PC")
for fields in ({"material": "PLA", "brand": "Bambu Lab", "variant": "Basic", "color_name": "Bleu", "color_hex": "0A2989", "initial_g": 1000, "slot": 0},
               {"material": "PETG", "brand": "Bambu Lab", "variant": "HF", "color_name": "Rouge", "color_hex": "C12E1F", "initial_g": 1000, "slot": 1}):
    api("POST", "/api/spools", fields)
api("PUT", "/api/settings", {"host": "127.0.0.1", "serial": SERIAL, "access_code": CODE, "verify_tls": False})
wait("connexion à l'imprimante", lambda: api("GET", "/api/state")["printer"]["status"] == "online")
check("modèle reconnu", api("GET", "/api/state")["printer"]["model"] == "X1 Carbon")
check("accès aux fichiers de la carte SD", api("POST", "/api/test-files")["ok"])
printer.send({"command": "project_file", "result": "success", "subtask_name": "Vase", "use_ams": True, "param": "Metadata/plate_1.gcode", "ams_mapping": [0, 1]})
printer.report(gcode_state="RUNNING", subtask_name="Vase", subtask_id="77", gcode_file="Vase.gcode.3mf", mc_percent=10)
wait("poids lu dans le fichier de l'imprimante", lambda: api("GET", "/api/state")["active"]["has_data"])
time.sleep(22)
power = subprocess.run(["powercfg", "/requests"], capture_output=True, text=True, errors="replace").stdout
with open(os.path.join(PROOF, "veille.txt"), "w", encoding="utf-8") as out:
    out.write(power)
check("PC gardé éveillé pendant l'impression", "SuiviFilament.exe" in power)
printer.report(gcode_state="FINISH", mc_percent=100)
wait("fin de l'impression", lambda: not api("GET", "/api/state")["active"])
left = {s["color_name"]: round(s["remaining_g"], 1) for s in api("GET", "/api/state")["spools"]}
check(f"poids déduits : {left}", left == {"Bleu": 969.5, "Rouge": 988.0})

step("sauvegarde automatique")
target = os.path.join(os.path.expanduser("~"), "Mes sauvegardes d'été")
os.makedirs(target, exist_ok=True)
places = api("POST", "/api/folders")["folders"]
check(f"dossiers proposés : {[p['name'] for p in places]}", any(p["name"].startswith("Disque C") for p in places))
check("dossier choisi", api("PUT", "/api/backup-dir", {"path": target})["ok"] and len(os.listdir(target)) == 1)

step("pages")
from playwright.sync_api import sync_playwright  # noqa: E402
with sync_playwright() as p:
    browser = p.chromium.launch(channel="msedge")
    page = browser.new_page(viewport={"width": 1200, "height": 900}, device_scale_factor=2)
    problems = []
    page.on("pageerror", lambda e: problems.append(str(e)))
    page.goto(f"http://127.0.0.1:{port}/")
    page.wait_for_selector("#cards")
    time.sleep(2)
    page.screenshot(path=os.path.join(PROOF, "page-bobines.png"))
    page.click("[data-tab=history]")
    page.wait_for_selector("article.print")
    page.screenshot(path=os.path.join(PROOF, "page-historique.png"))
    step("import d'un tableau Excel")
    page.click("[data-group=filaments]")
    page.click("[data-tab=add]")
    with page.expect_download() as download:
        page.click("a[href*='modele.xlsx']")
    model = os.path.join(PROOF, "modele.xlsx")
    download.value.save_as(model)
    with open(model, "rb") as src:
        head = sheet.read("modele.xlsx", src.read())[0][1][0]
    table = os.path.join(PROOF, "stock.xlsx")
    rows = [["Bambu Lab", "PETG", "HF", f"Teinte {i}", "", 1000, "", 5, "Recharge", 19.99, f"Étagère {i}"] for i in range(1, 41)]
    with open(table, "wb") as out:
        out.write(sheet.write([{"name": "Bobines", "rows": [head, *rows], "widths": [16] * len(head)}]))
    with page.expect_file_chooser() as chooser:
        page.click("[data-act=pick-table]")
    chooser.value.set_files(table)
    page.wait_for_selector("[data-act=take-save]:enabled")
    page.screenshot(path=os.path.join(PROOF, "page-import.png"))
    page.click("[data-act=take-save]")
    wait("200 bobines importées", lambda: len(api("GET", "/api/state")["spools"]) == 202)
    page.wait_for_selector("#cards")
    left = {s["color_name"]: round(s["remaining_g"], 1) for s in api("GET", "/api/state")["spools"]}
    page.click("#gear")
    text = ""
    for pane in ("printer", "spools", "files", "update", "machine", "base"):
        page.click(f"[data-pane={pane}]")
        if pane == "update":
            page.wait_for_selector("[data-act=install-update]")
        page.screenshot(path=os.path.join(PROOF, f"page-reglages-{pane}.png"), full_page=True)
        text += page.inner_text("body")
    check("aucune mention du NAS dans les réglages", not any(w in text for w in ("NAS", "DSM", "Centre de paquets")))
    page.click("[data-act=backup-folder]")
    page.wait_for_selector("#dialog [data-path]")
    page.screenshot(path=os.path.join(PROOF, "page-dossier.png"))
    page.keyboard.press("Escape")
    step("mise à jour depuis la page")
    page.click("[data-pane=update]")
    page.click("[data-act=install-update]")
    wait("nouvelle version démarrée", lambda: saved_port() == NEXT_VERSION, 180)
    page.wait_for_function("v => window.S !== undefined || document.body.innerText.length > 50", arg=0)
    time.sleep(5)
    check(f"aucune erreur dans la page {problems}", not problems)
    page.screenshot(path=os.path.join(PROOF, "page-apres-mise-a-jour.png"))
    browser.close()
check("une seule instance après la mise à jour", count() == 1)
after = {s["color_name"]: round(s["remaining_g"], 1) for s in api("GET", "/api/state")["spools"]}
check("données gardées après la mise à jour", after == left)
wait("reconnexion à l'imprimante", lambda: api("GET", "/api/state")["printer"]["status"] == "online")

step("désinstallation")
subprocess.run([os.path.join(HOME, "unins000.exe"), "/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART"], check=True, timeout=120)
wait("programme arrêté et retiré", lambda: count() == 0 and not os.path.exists(EXE))
wait("démarrage automatique retiré", lambda: not autostart(), 20)
check("données gardées après la désinstallation", os.path.isfile(os.path.join(DATA, "filaments.db")))
step("TOUT EST BON")
