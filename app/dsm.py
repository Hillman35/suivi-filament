"""Vérifie auprès de DSM qu'un visiteur a bien une session ouverte.

Sert à l'accès par la page de DSM (donc aussi par QuickConnect). DSM ne protège pas lui-même les
pages des paquets tiers : c'est à nous de demander à qui appartient la session."""
from __future__ import annotations

import hashlib
import json
import ssl
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

URLS = ("https://127.0.0.1:5001", "http://127.0.0.1:5000")
TTL = 600
MAX_REPLY = 4 * 1024 * 1024


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def _opener():
    # Boucle locale uniquement : le certificat de DSM y est rarement valable pour 127.0.0.1.
    ctx = ssl.create_default_context()
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE
    return urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect(),
                                       urllib.request.HTTPSHandler(context=ctx))


def _user(payload) -> str:
    """Nom de l'utilisateur, ou rien. « success » ne suffit pas : DSM répond aussi, sans nom,
    quand il ne fait pas confiance à la session."""
    data = payload.get("data") if isinstance(payload, dict) and payload.get("success") is True else None
    session = data.get("Session") if isinstance(data, dict) else None
    name = session.get("user") if isinstance(session, dict) else None
    return name.strip() if isinstance(name, str) else ""


class Sessions:
    def __init__(self, urls=URLS):
        self.urls = urls
        self.known: dict[str, tuple[str, float]] = {}
        self.lock = threading.Lock()

    def check(self, cookie: str, token: str, client_ip: str, port: int = 0) -> tuple[str, str]:
        """(utilisateur, raison du refus)"""
        if not cookie:
            return "", "aucune session"
        key = hashlib.sha256(f"{cookie}\0{token}".encode()).hexdigest()
        with self.lock:
            self.known = {k: v for k, v in self.known.items() if v[1] > time.monotonic()}
            if key in self.known:
                return self.known[key][0], ""
        user, reason = self._ask(cookie, token, client_ip, port)
        if user:
            with self.lock:
                self.known[key] = (user, time.monotonic() + TTL)
        return user, reason

    def _ask(self, cookie, token, client_ip, port) -> tuple[str, str]:
        params = {"api": "SYNO.Core.Desktop.Initdata", "version": "1", "method": "get"}
        headers = {"Cookie": cookie, "Accept": "application/json"}
        if token:
            params["SynoToken"] = token
            headers["X-SYNO-TOKEN"] = token
        if client_ip:
            headers["X-Forwarded-For"] = headers["X-Real-IP"] = client_ip
        reason = "DSM injoignable"
        urls = list(self.urls)
        if port:   # DSM peut utiliser d'autres ports que 5000 et 5001
            urls += [u for u in (f"https://127.0.0.1:{port}", f"http://127.0.0.1:{port}") if u not in urls]
        for base in urls:
            request = urllib.request.Request(f"{base}/webapi/entry.cgi?{urllib.parse.urlencode(params)}", headers=headers)
            try:
                with _opener().open(request, timeout=8) as reply:
                    payload = json.loads(reply.read(MAX_REPLY).decode("utf-8", "replace"))
            except urllib.error.HTTPError as error:
                reason = f"DSM http {error.code}"
                continue
            except (OSError, ValueError) as error:
                reason = f"DSM {type(error).__name__}"
                continue
            user = _user(payload)
            if user:
                return user, ""
            code = (payload.get("error") or {}).get("code") if isinstance(payload, dict) else None
            return "", f"DSM erreur {code}" if code else "session sans utilisateur"
        return "", reason
