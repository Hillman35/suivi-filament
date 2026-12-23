"""Version Mac d'essai : démarre l'application sur ce Mac, avec une icône dans la barre des menus."""
from __future__ import annotations

import fcntl
import logging
import logging.handlers
import os
import socket
import subprocess
import sys
import threading

TITLE = "Suivi filament"
DATA = os.path.expanduser("~/Library/Application Support/SuiviFilament")
PORTS = range(8484, 8500)
BROWSERS = ("Google Chrome", "Microsoft Edge")      # ils savent ouvrir une page dans sa propre fenêtre

log = logging.getLogger("mac")


def show(port: int):
    url = f"http://127.0.0.1:{port}/"
    for name in BROWSERS:
        if os.path.isdir(f"/Applications/{name}.app"):
            if not subprocess.run(["open", "-na", name, "--args", f"--app={url}", "--window-size=1200,900"]).returncode:
                return
    subprocess.run(["open", url])


def alert(text: str):
    subprocess.run(["osascript", "-e", "on run argv", "-e", f'display alert "{TITLE}" message (item 1 of argv)', "-e", "end run", text])


def listener() -> socket.socket:
    for port in (*PORTS, 0):
        s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            s.bind(("127.0.0.1", port))
            s.listen(64)
            return s
        except OSError:
            s.close()
    raise OSError("aucun port libre")


def main():
    if "/AppTranslocation/" in sys.executable or sys.executable.startswith("/Volumes/"):
        return alert("Glissez d'abord Suivi filament dans le dossier Applications, puis ouvrez-le depuis ce dossier.")
    os.makedirs(DATA, exist_ok=True)
    handler = logging.handlers.RotatingFileHandler(os.path.join(DATA, "journal.log"), maxBytes=1_000_000, backupCount=1, encoding="utf-8")
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s : %(message)s", handlers=[handler])
    lock = open(os.path.join(DATA, "verrou"), "a+", encoding="ascii")       # gardé ouvert jusqu'à la fin
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        lock.seek(0)
        return show(int(lock.read() or PORTS[0]))

    import certifi
    os.environ.setdefault("SSL_CERT_FILE", certifi.where())      # le Python embarqué ne connaît pas les autorités du Mac
    server = listener()
    port = server.getsockname()[1]
    os.environ["PORT"] = str(port)      # lu par l'application à son chargement

    import AppKit
    import objc
    import pystray
    from PIL import Image
    from waitress import serve

    from app.main import parts
    from app.web import create_app
    app = create_app(*parts(DATA))
    threading.Thread(target=serve, args=(app,), kwargs={"sockets": [server], "threads": 8}, daemon=True).start()
    lock.truncate(0)
    lock.write(str(port))
    lock.flush()
    log.info("Application démarrée sur le port %s", port)

    class Delegate(AppKit.NSObject):
        """Ouvrir l'application alors qu'elle tourne déjà : macOS prévient celle-ci au lieu d'en lancer une autre."""
        @objc.typedSelector(b"Z@:@Z")
        def applicationShouldHandleReopen_hasVisibleWindows_(self, sender, visible):
            threading.Thread(target=show, args=(port,), daemon=True).start()
            return False

    delegate = Delegate.alloc().init()
    AppKit.NSApplication.sharedApplication().setDelegate_(delegate)
    icon = pystray.Icon("SuiviFilament", Image.open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "icone.png")), TITLE, pystray.Menu(
        pystray.MenuItem("Ouvrir", lambda: show(port), default=True),
        pystray.MenuItem("Quitter", lambda icon: icon.stop())))

    def ready(icon):
        icon.visible = True
        show(port)
    icon.run(setup=ready)
    log.info("Application arrêtée")
    logging.shutdown()
    os._exit(0)


if __name__ == "__main__":
    try:
        main()
    except Exception:
        log.exception("Démarrage impossible")
        alert(f"L'application n'a pas pu démarrer. Le détail est dans {DATA}/journal.log")
        sys.exit(1)
