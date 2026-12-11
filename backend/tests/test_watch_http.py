"""Transport sortant réel (watch/http.py) : aucune redirection suivie (constat A1 de la revue de sécurité).

Deux serveurs HTTP locaux : le premier répond par une redirection vers le second. Aucun accès au réseau extérieur.
"""

from __future__ import annotations

import http.server as httpserver
import threading
import unittest

from paddock.watch import http as outbound


class _Recorder(httpserver.BaseHTTPRequestHandler):
    seen: list[dict[str, str]] = []

    def _reply(self) -> None:
        type(self).seen.append(dict(self.headers.items()))
        self.send_response(200)
        self.send_header("Content-Length", "2")
        self.end_headers()
        self.wfile.write(b"ok")

    do_GET = do_POST = _reply

    def log_message(self, *args) -> None:  # noqa: D102
        pass


def _redirector(target: str, code: int):
    class Redirect(httpserver.BaseHTTPRequestHandler):
        def _reply(self) -> None:
            self.send_response(code)
            self.send_header("Location", target)
            self.send_header("Content-Length", "0")
            self.end_headers()

        do_GET = do_POST = _reply

        def log_message(self, *args) -> None:  # noqa: D102
            pass
    return Redirect


def _serve(handler) -> httpserver.ThreadingHTTPServer:
    server = httpserver.ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server


class NoRedirectTests(unittest.TestCase):
    def setUp(self) -> None:
        _Recorder.seen = []
        self.target = _serve(_Recorder)
        self.addCleanup(self.target.server_close)
        self.addCleanup(self.target.shutdown)

    def _redirect_server(self, code: int) -> str:
        server = _serve(_redirector(f"http://127.0.0.1:{self.target.server_port}/ailleurs", code))
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        return f"http://127.0.0.1:{server.server_port}/depart"

    def test_redirection_non_suivie_et_secrets_non_recopies(self) -> None:
        for code in (301, 302, 303, 307, 308):
            for method, body in (("GET", None), ("POST", b"x")):
                with self.subTest(code=code, method=method):
                    reply = outbound.urllib_transport(method, self._redirect_server(code),
                                                  {"X-API-Key": "secret", "Authorization": "Bearer secret"},
                                                  body, 5)
                    self.assertEqual(reply.status, code)
                    self.assertFalse(200 <= reply.status < 300)
        self.assertEqual(_Recorder.seen, [], "la redirection a été suivie")

    def test_requete_directe_toujours_servie(self) -> None:
        reply = outbound.urllib_transport("GET", f"http://127.0.0.1:{self.target.server_port}/", {}, None, 5)
        self.assertEqual((reply.status, reply.body), (200, b"ok"))


if __name__ == "__main__":
    unittest.main()
