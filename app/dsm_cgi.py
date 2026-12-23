"""Passerelle lancée par le serveur web de DSM : /webman/3rdparty/SuiviFilament/api.cgi?p=/api/...

Elle vérifie la session DSM puis transmet à l'application, qui écoute sur 127.0.0.1:8484.
Réponse toujours en HTTP 200 : DSM remplace les pages d'erreur par les siennes. L'erreur est dans le JSON."""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import urllib.error
import urllib.parse
import urllib.request

BACKEND = os.environ.get("SUIVI_BACKEND", "http://127.0.0.1:8484")
AUTHENTICATE = ("/usr/syno/synoman/webman/modules/authenticate.cgi", "/usr/syno/synoman/webman/authenticate.cgi")
METHODS = {"GET": {"GET"}, "POST": {"POST", "PUT", "PATCH", "DELETE"}}
MAX_BODY = 20 * 1024 * 1024


def reply(body: bytes, headers=()):
    out = sys.stdout.buffer
    for name, value in (("Status", "200 OK"), ("Cache-Control", "no-store"), ("X-Content-Type-Options", "nosniff"), *headers):
        out.write(f"{name}: {value}\r\n".encode("latin-1", "ignore"))
    out.write(b"\r\n" + body)
    out.flush()


def relay(answer):
    """Transmet la réponse au fur et à mesure : un fichier 3MF peut peser plusieurs centaines de Mo."""
    reply(b"", [(k, answer.headers[k]) for k in ("Content-Type", "Content-Disposition", "Content-Length") if answer.headers[k]])
    try:
        shutil.copyfileobj(answer, sys.stdout.buffer, 1 << 18)
        sys.stdout.buffer.flush()
    except OSError:
        os._exit(1)         # l'en-tête est parti : couper, plutôt que d'ajouter un message au fichier


def fail(status: int, message: str):
    reply(json.dumps({"_status": status, "_error": message}).encode(), [("Content-Type", "application/json")])
    sys.exit(0)


def call(path, method="GET", body=None):
    request = urllib.request.Request(BACKEND + path, data=body, method=method,
                                     headers={"Content-Type": "application/json"} if method != "GET" else {})
    return urllib.request.build_opener(urllib.request.ProxyHandler({})).open(request, timeout=40)


def dsm_authenticate() -> tuple[str, str]:
    env = {k: v for k, v in os.environ.items() if k not in ("CONTENT_LENGTH", "CONTENT_TYPE")}
    env["REQUEST_METHOD"] = "GET"
    reason = "absent"
    for path in AUTHENTICATE:
        if not os.access(path, os.X_OK):
            continue
        try:
            done = subprocess.run([path], env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                  stderr=subprocess.DEVNULL, timeout=8)
        except (OSError, subprocess.TimeoutExpired) as error:
            reason = type(error).__name__
            continue
        user = done.stdout.decode("utf-8", "replace").strip()
        if done.returncode == 0 and user and len(user) < 128 and not set(user) & set("<>{}\r\n"):
            return user, ""
        reason = str(done.returncode)
    return "", reason


def authenticate(token: str):
    cookie = os.environ.get("HTTP_COOKIE", "")
    if not cookie:
        fail(401, "aucune session")
    user, first = dsm_authenticate()
    if user:
        return
    # Certaines versions de DSM ne valident plus les sessions de navigateur avec authenticate.cgi.
    query = {"cookie": cookie, "token": token,
             "ip": os.environ.get("HTTP_X_FORWARDED_FOR") or os.environ.get("REMOTE_ADDR", ""),
             "port": os.environ.get("SERVER_PORT", "")}
    with call("/dsm-check", "POST", json.dumps(query).encode()) as answer:
        result = json.load(answer)
    if not result.get("user"):
        fail(401, f"authenticate {first}, {result.get('reason')}, jeton {'oui' if token else 'non'}")


def main():
    query = dict(urllib.parse.parse_qsl(os.environ.get("QUERY_STRING", ""), keep_blank_values=True))
    target = urllib.parse.urlsplit(query.get("p", ""))
    wanted = query.get("m") or os.environ.get("REQUEST_METHOD", "GET")
    if (target.scheme or target.netloc or not target.path.startswith(("/api/", "/covers/")) or ".." in target.path
            or not target.path.isascii() or any(c <= " " for c in target.path + target.query)):
        fail(404, "Page inconnue.")
    if wanted not in METHODS.get(os.environ.get("REQUEST_METHOD", "GET"), ()):
        fail(405, "Méthode refusée.")
    if os.environ.get("HTTP_SEC_FETCH_SITE", "same-origin") in ("cross-site", "same-site"):
        fail(403, "Requête venue d'un autre site.")
    try:
        authenticate(query.get("SynoToken") or os.environ.get("HTTP_X_SYNO_TOKEN", ""))
        body = None
        if wanted != "GET":
            if not os.environ.get("CONTENT_TYPE", "").startswith("application/json"):
                fail(415, "JSON attendu.")
            length = int(os.environ.get("CONTENT_LENGTH") or 0)
            if length > MAX_BODY:
                fail(413, "Requête trop grande.")
            body = sys.stdin.buffer.read(length)
        path = target.path + (f"?{target.query}" if target.query else "")
        with call(path, wanted, body) as answer:
            relay(answer)
    except urllib.error.HTTPError as error:
        text = error.read(400).decode("utf-8", "replace")
        fail(error.code, text if error.code in (400, 415, 423) else f"Erreur {error.code}")
    except (OSError, ValueError):
        fail(502, "L'application est arrêtée. Démarrez « Suivi filament » dans le Centre de paquets.")


if __name__ == "__main__":
    main()
