import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from app.dsm import Sessions


@pytest.fixture
def dsm():
    """DSM simulé : nom de l'utilisateur seulement avec le bon cookie et le bon jeton."""
    class Handler(BaseHTTPRequestHandler):
        calls = 0

        def do_GET(self):
            Handler.calls += 1
            if "id=bon" not in self.headers.get("Cookie", ""):
                out = {"success": False, "error": {"code": 119}}
            else:
                ok = self.headers.get("X-SYNO-TOKEN") == "jeton" and "SynoToken=jeton" in self.path
                out = {"success": True, "data": {"Session": {"user": "hillman"} if ok else {"is_admin": False}}}
            self.send_response(200)
            self.end_headers()
            self.wfile.write(json.dumps(out).encode())

        def log_message(self, *a):
            pass
    server = HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield Sessions(("http://127.0.0.1:1", f"http://127.0.0.1:{server.server_port}")), Handler
    server.shutdown()


def test_sessions(dsm):
    sessions, handler = dsm
    assert sessions.check("", "", "") == ("", "aucune session")
    assert sessions.check("id=faux", "jeton", "") == ("", "DSM erreur 119")
    assert sessions.check("id=bon", "", "") == ("", "session sans utilisateur")
    assert sessions.check("id=bon", "jeton", "1.2.3.4") == ("hillman", "")
    before = handler.calls
    assert sessions.check("id=bon", "jeton", "1.2.3.4")[0] == "hillman" and handler.calls == before
    assert sessions.check("id=bon", "autre", "")[0] == ""
