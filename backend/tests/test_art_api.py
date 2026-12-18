"""Routes des illustrations : GET /api/art/{kind}/{id}/{variant} (session exigée) et état d'administration.
Vrai serveur uvicorn (tests/test_core_harness.py), transport factice : aucun appel réseau."""

from __future__ import annotations

import sqlite3
import unittest
import urllib.error
import urllib.request
from contextlib import closing
from typing import Any

from paddock.art import images
from paddock.core import accounts, throttle
from tests.test_art import SUPPORT, UMA, UNKNOWN, FakeTransport, image_reply, reply, webp
from tests.test_core_harness import Client, Server


async def _no_wait(_seconds: float) -> None:
    return None


def raw(client: Client, path: str, headers: dict[str, str] | None = None) -> tuple[int, bytes, Any]:
    request = urllib.request.Request(client.base + path, headers=headers or {})
    try:
        with client.opener.open(request) as resp:
            return resp.status, resp.read(), resp.headers
    except urllib.error.HTTPError as err:
        return err.code, err.read(), err.headers


class ArtApiTest(unittest.TestCase):
    def setUp(self) -> None:
        pause, sleep = accounts.FAIL_PAUSE, throttle.sleep
        accounts.FAIL_PAUSE, throttle.sleep = 0, _no_wait
        self.addCleanup(setattr, accounts, "FAIL_PAUSE", pause)
        self.addCleanup(setattr, throttle, "sleep", sleep)
        self.server = Server()
        self.addCleanup(self.server.stop)
        images.reset_runtime()
        self.transport = FakeTransport()
        previous = images.TRANSPORT
        images.TRANSPORT = self.transport
        self.addCleanup(setattr, images, "TRANSPORT", previous)
        with closing(sqlite3.connect(self.server.db_path)) as conn, conn:
            conn.execute("INSERT INTO ref_imports (id, source_sha256, source_size) VALUES (1, 'x', 1)")
            conn.execute("INSERT INTO ref_uma_cards (id, name, import_id, updated_at) VALUES (?, 'Uma', 1, 'x')",
                         (UMA,))
            conn.execute("INSERT INTO ref_support_cards (id, name, import_id, updated_at) VALUES (?, 'C', 1, 'x')",
                         (SUPPORT,))
        self.server.add_user("alice", "alice-mot-de-passe")
        self.alice = self.server.client()
        self.assertEqual(self.alice.login("alice", "alice-mot-de-passe"), 200)

    def outbound(self) -> int:
        with closing(sqlite3.connect(self.server.db_path)) as conn:
            return conn.execute("SELECT COUNT(*) FROM outbound_calls WHERE service = 'art'").fetchone()[0]

    def test_session_required(self) -> None:
        status, _body, _ = raw(Client(self.server.base), f"/api/art/uma/{UMA}/thumb")
        self.assertEqual(status, 401)
        self.assertEqual(self.transport.calls, [])

    def test_parameters(self) -> None:
        for path in ("/api/art/skill/1/thumb", "/api/art/uma/abc/thumb", "/api/art/uma/1/stand",
                     "/api/art/uma/-5/thumb", "/api/art/uma/0/thumb", "/api/art/uma/99999999999/thumb"):
            with self.subTest(path=path):
                status, body, _ = raw(self.alice, path)
                self.assertEqual(status, 400, body)
        status, body, _ = raw(self.alice, f"/api/art/uma/{UNKNOWN}/thumb")
        self.assertEqual(status, 404)
        self.assertIn("référentiel".encode(), body)
        status, _body, _ = raw(self.alice, "/api/art/uma/%2e%2e/thumb")
        self.assertIn(status, (400, 404))
        self.assertEqual(self.transport.calls, [])
        self.assertEqual(self.outbound(), 0)

    def test_serve_and_cache(self) -> None:
        self.transport.replies.append(image_reply())
        status, body, headers = raw(self.alice, f"/api/art/uma/{UMA}/thumb")
        self.assertEqual(status, 200)
        self.assertEqual(body, webp())
        self.assertEqual(headers["Content-Type"], "image/webp")
        self.assertIn("private", headers["Cache-Control"])
        self.assertIn("max-age=", headers["Cache-Control"])
        self.assertEqual(headers["X-Content-Type-Options"], "nosniff")
        etag = headers["ETag"]
        self.assertTrue(etag)
        self.assertNotIn("Set-Cookie", headers)
        # Second appel, autre compte : servi du cache, sans réseau.
        self.server.add_user("bob", "bob-mot-de-passe")
        bob = self.server.client()
        self.assertEqual(bob.login("bob", "bob-mot-de-passe"), 200)
        status, body, headers = raw(bob, f"/api/art/uma/{UMA}/thumb")
        self.assertEqual((status, body), (200, webp()))
        status, body, _ = raw(bob, f"/api/art/uma/{UMA}/thumb", {"If-None-Match": etag})
        self.assertEqual((status, body), (304, b""))
        self.assertEqual(len(self.transport.calls), 1)
        self.assertEqual(self.outbound(), 1)

    def test_missing_and_fallback(self) -> None:
        self.transport.replies.extend([reply(404), reply(404)])
        status, body, headers = raw(self.alice, f"/api/art/support_card/{SUPPORT}/full")
        self.assertEqual(status, 404)
        self.assertIn("absente".encode(), body)
        self.assertIn("private", headers["Cache-Control"])
        self.transport.replies.extend([reply(404), image_reply()])
        status, body, headers = raw(self.alice, f"/api/art/uma/{UMA}/full")
        self.assertEqual((status, body), (200, webp()))
        self.assertEqual(headers["X-Paddock-Art"], "thumb")

    def test_unavailable(self) -> None:
        self.transport.replies.append(reply(429, Retry_After="120"))
        status, body, headers = raw(self.alice, f"/api/art/uma/{UMA}/thumb")
        self.assertEqual(status, 503)
        self.assertIn("HTTP 429".encode(), body)
        self.assertTrue(headers["Retry-After"].isdigit())

    def test_admin_state_and_switch(self) -> None:
        self.assertEqual(self.alice.call("GET", "/api/admin/art")[0], 403)
        self.assertEqual(self.alice.call("PUT", "/api/admin/art", {"enabled": False})[0], 403)
        self.assertEqual(self.alice.call("POST", "/api/admin/art/reset", {})[0], 403)
        admin = self.server.admin
        status, state, _ = admin.call("GET", "/api/admin/art")
        self.assertEqual(status, 200, state)
        for key in ("enabled", "fetch_allowed", "cached", "missing", "failed", "disk_bytes", "last_error",
                    "paused_until", "degraded", "per_minute", "per_day", "allowed_hosts", "preload"):
            self.assertIn(key, state)
        # Requête modifiante sans Origin : refusée.
        self.assertEqual(admin.call("PUT", "/api/admin/art", {"enabled": False}, origin=None)[0], 403)
        status, state, _ = admin.call("PUT", "/api/admin/art", {"enabled": False})
        self.assertEqual((status, state["enabled"], state["fetch_allowed"]), (200, False, False))
        status, body, _ = raw(self.alice, f"/api/art/uma/{UMA}/thumb")
        self.assertEqual(status, 503)
        self.assertIn("coupée".encode(), body)
        self.assertEqual(self.transport.calls, [])
        status, state, _ = admin.call("PUT", "/api/admin/art", {"enabled": True})
        self.assertTrue(state["enabled"])
        status, state, _ = admin.call("POST", "/api/admin/art/reset", {"missing": True})
        self.assertEqual(status, 200, state)
        self.assertEqual(state["failed"], 0)


if __name__ == "__main__":
    unittest.main()
