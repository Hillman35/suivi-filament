"""Version Windows : démarre l'application sur ce PC, avec une icône près de l'horloge et une fenêtre à la demande.

    SuiviFilament.exe             ouvre la fenêtre, et démarre le suivi s'il ne tourne pas
    SuiviFilament.exe --fond      démarre le suivi sans fenêtre (démarrage avec Windows, mise à jour)
    SuiviFilament.exe --quitter   arrête l'application en cours (installateur)"""
from __future__ import annotations

import ctypes
import logging
import logging.handlers
import mimetypes
import os
import socket
import subprocess
import sys
import threading
import time
import webbrowser
import winreg

NAME = "SuiviFilament"
TITLE = "Suivi filament"
DATA = os.path.join(os.environ.get("LOCALAPPDATA") or os.path.expanduser("~"), NAME)
PORT_FILE = os.path.join(DATA, "port.txt")
RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
PORTS = range(8484, 8500)

kernel = ctypes.WinDLL("kernel32", use_last_error=True)
kernel.CreateMutexW.restype = kernel.OpenMutexW.restype = ctypes.c_void_p
kernel.CreateEventW.restype = kernel.OpenEventW.restype = ctypes.c_void_p
for function in (kernel.SetEvent, kernel.CloseHandle):
    function.argtypes = [ctypes.c_void_p]
kernel.WaitForSingleObject.argtypes = [ctypes.c_void_p, ctypes.c_uint32]
SYNCHRONIZE, EVENT_MODIFY = 0x00100000, 0x0002
ALREADY_EXISTS = 183
ES_CONTINUOUS, ES_SYSTEM_REQUIRED = 0x80000000, 0x00000001

log = logging.getLogger("windows")


# ---------------------------------------------------------------- une seule application à la fois

def first() -> bool:
    kernel.CreateMutexW(None, False, NAME)          # gardé jusqu'à la fin du programme
    return ctypes.get_last_error() != ALREADY_EXISTS


def running() -> bool:
    handle = kernel.OpenMutexW(SYNCHRONIZE, False, NAME)
    if handle:
        kernel.CloseHandle(handle)
    return bool(handle)


def quit_running():
    event = kernel.OpenEventW(EVENT_MODIFY, False, NAME + "Quitter")
    if event:
        kernel.SetEvent(event)
        kernel.CloseHandle(event)
    for _ in range(75):
        if not running():
            return
        time.sleep(.2)


# ---------------------------------------------------------------- fenêtre

def saved_port() -> int:
    try:
        with open(PORT_FILE, encoding="ascii") as src:
            return int(src.read())
    except (OSError, ValueError):
        return 0


def answers(port: int) -> bool:
    try:
        socket.create_connection(("127.0.0.1", port), 1).close()
        return True
    except OSError:
        return False


def browser() -> str:
    """Edge, présent sur tous les Windows récents, ou Chrome : ils savent ouvrir une page dans sa propre fenêtre."""
    for exe in ("msedge.exe", "chrome.exe"):
        for root in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
            try:
                path = winreg.QueryValue(root, rf"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\{exe}").strip('"')
            except OSError:
                continue
            if os.path.isfile(path):
                return path
    return ""


def show(port: int):
    url, exe = f"http://127.0.0.1:{port}/", browser()
    try:
        if exe:
            subprocess.Popen([exe, f"--app={url}", "--window-size=1200,900"], close_fds=True)
            return
    except OSError as error:
        log.warning("Fenêtre impossible à ouvrir avec %s : %s", exe, error)
    webbrowser.open(url)


# ---------------------------------------------------------------- démarrage avec Windows

def command() -> str:
    return f'"{sys.executable}" --fond'


def autostart() -> bool:
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as key:
            return bool(winreg.QueryValueEx(key, NAME)[0])
    except OSError:
        return False


def toggle_autostart():
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as key:
        if autostart():
            winreg.DeleteValue(key, NAME)
        else:
            winreg.SetValueEx(key, NAME, 0, winreg.REG_SZ, command())


# ---------------------------------------------------------------- programme

def listener() -> socket.socket:
    """Port libre, réservé à ce PC. Garde celui de la dernière fois si possible."""
    for port in dict.fromkeys([saved_port() or PORTS[0], *PORTS, 0]):
        s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        s.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        try:
            s.bind(("127.0.0.1", port))
            return s
        except OSError:
            s.close()
    raise OSError("aucun port libre")


def keep_awake(db, printer):
    """Empêche la mise en veille tant qu'une impression suivie est en cours et que l'imprimante répond."""
    was = False
    while True:
        try:
            on = (printer.status == "online" and db.settings()["awake"] == "1"
                  and bool(db.one("SELECT 1 FROM prints WHERE ended_at IS NULL")))
        except Exception:
            log.exception("Veille")
            on = False
        if on != was:
            log.info("Mise en veille %s", "retenue pendant l'impression" if on else "de nouveau permise")
            was = on
        # L'état vaut pour ce fil d'exécution, qui dure autant que l'application.
        kernel.SetThreadExecutionState(ctypes.c_uint32(ES_CONTINUOUS | (ES_SYSTEM_REQUIRED if on else 0)))
        time.sleep(20)


def tray(port: int, welcome: bool):
    import pystray
    from PIL import Image
    icon = pystray.Icon(NAME, Image.open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "icone.png")), TITLE, pystray.Menu(
        pystray.MenuItem("Ouvrir", lambda: show(port), default=True),
        pystray.MenuItem("Démarrer avec Windows", lambda: toggle_autostart(), checked=lambda item: autostart()),
        pystray.Menu.SEPARATOR,
        pystray.MenuItem("Quitter", lambda icon: icon.stop())))

    def ready(icon):
        icon.visible = True
        if welcome:
            icon.notify("Le suivi continue ici quand la fenêtre est fermée.", TITLE)
    return icon, ready


def main():
    if "--quitter" in sys.argv:
        return quit_running()
    background = "--fond" in sys.argv
    os.makedirs(DATA, exist_ok=True)
    if not first():
        for _ in range(60):             # l'autre vient peut-être de démarrer
            if answers(saved_port()):
                break
            time.sleep(.5)
        return None if background else show(saved_port())

    handler = logging.handlers.RotatingFileHandler(os.path.join(DATA, "journal.log"), maxBytes=1_000_000, backupCount=1, encoding="utf-8")
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s : %(message)s", handlers=[handler])
    # Sur certains PC, le registre associe .js à du texte : le navigateur refuserait alors la page.
    for kind, end in (("text/javascript", ".js"), ("text/css", ".css"), ("image/svg+xml", ".svg"), ("text/html", ".html")):
        mimetypes.add_type(kind, end)

    welcome = not os.path.exists(os.path.join(DATA, "filaments.db"))
    server = listener()
    port = server.getsockname()[1]
    os.environ["PORT"] = str(port)      # lu par l'application à son chargement

    from waitress import serve

    from app.main import parts
    from app.web import create_app
    db, tracker, printer = parts(DATA)
    app = create_app(db, tracker, printer)
    app.extensions["sauvegarde"].start()
    server.listen(64)
    threading.Thread(target=serve, args=(app,), kwargs={"sockets": [server], "threads": 8}, daemon=True).start()
    with open(PORT_FILE, "w", encoding="ascii") as out:
        out.write(str(port))
    log.info("Application démarrée sur le port %s", port)
    threading.Thread(target=keep_awake, args=(db, printer), daemon=True).start()

    icon, ready = tray(port, welcome)
    event = kernel.CreateEventW(None, True, False, NAME + "Quitter")

    def wait_quit():
        kernel.WaitForSingleObject(event, 0xFFFFFFFF)
        log.info("Arrêt demandé")
        # L'icône peut être bloquée par un menu ouvert : l'arrêt ne dépend pas d'elle.
        threading.Thread(target=icon.stop, daemon=True).start()
        time.sleep(2)
        finish(db)
    threading.Thread(target=wait_quit, daemon=True).start()

    if not background:
        show(port)
    icon.run(setup=ready)
    finish(db)


def finish(db):
    with db.lock:                       # laisse finir l'écriture en cours
        log.info("Application arrêtée")
        logging.shutdown()
        os._exit(0)


if __name__ == "__main__":
    try:
        main()
    except Exception:
        log.exception("Démarrage impossible")
        ctypes.windll.user32.MessageBoxW(None, f"L'application n'a pas pu démarrer.\n\nLe détail est dans :\n{os.path.join(DATA, 'journal.log')}", TITLE, 0x10)
        sys.exit(1)
