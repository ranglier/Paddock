"""Comptes et sessions : connexion, déconnexion, limitation des tentatives, contrôle de l'origine, administration."""

from __future__ import annotations

import sqlite3
import unittest

from paddock.core import accounts, throttle
from tests.test_core_harness import ADMIN, Server


async def _no_wait(_seconds: float) -> None:
    return None


class AuthTest(unittest.TestCase):
    def setUp(self) -> None:
        self.server = Server()
        self.addCleanup(self.server.stop)
        pause, sleep = accounts.FAIL_PAUSE, throttle.sleep
        accounts.FAIL_PAUSE, throttle.sleep = 0, _no_wait
        self.addCleanup(setattr, accounts, "FAIL_PAUSE", pause)
        self.addCleanup(setattr, throttle, "sleep", sleep)

    def test_login_status_logout(self) -> None:
        self.server.add_user("alice", "alice-mot-de-passe")
        client = self.server.client()
        status, out, _ = client.call("GET", "/api/auth/status")
        self.assertEqual((status, out["authenticated"]), (200, False))
        self.assertNotIn("setup_required", out)
        self.assertEqual(client.login("alice", "alice-mot-de-passe"), 200)
        status, out, _ = client.call("GET", "/api/auth/status")
        self.assertEqual(out["user"]["username"], "alice")
        self.assertEqual(out["user"]["role"], "user")
        self.assertNotIn("password_hash", out["user"])
        self.assertEqual(client.call("GET", "/api/auth/me")[0], 200)
        self.assertEqual(client.call("POST", "/api/auth/logout", {})[0], 200)
        self.assertEqual(client.call("GET", "/api/auth/me")[0], 401)

    def test_wrong_password_and_unknown_user(self) -> None:
        client = self.server.client()
        status, out, _ = client.call("POST", "/api/auth/login", {"username": "admin", "password": "mauvais-mdp"})
        self.assertEqual(status, 401)
        self.assertEqual(out["detail"], "Identifiant ou mot de passe incorrect")
        self.assertEqual(client.call("POST", "/api/auth/login", {"username": "personne", "password": "x"})[0], 401)
        self.assertEqual(client.call("GET", "/api/auth/me")[0], 401)

    def test_inactive_account_cannot_login(self) -> None:
        uid = self.server.add_user("bob", "bob-mot-de-passe")
        self.server.admin.call("PATCH", f"/api/admin/users/{uid}", {"active": False})
        self.assertEqual(self.server.client().login("bob", "bob-mot-de-passe"), 401)

    def test_login_attempts_are_limited_per_address(self) -> None:
        client = self.server.client()
        codes = [client.call("POST", "/api/auth/login", {"username": f"inconnu{i}", "password": "x"})[0]
                 for i in range(throttle.MAX_PER_ADDRESS)]
        self.assertEqual(set(codes), {401})
        status, out, headers = client.call("POST", "/api/auth/login", {"username": "admin", "password": ADMIN[1]})
        self.assertEqual(status, 429)
        self.assertIn("Trop de tentatives", out["detail"])
        self.assertTrue(headers.get("Retry-After"))

    def test_password_change_closes_other_sessions(self) -> None:
        other = self.server.client()
        self.assertEqual(other.login(*ADMIN), 200)
        status, _, _ = self.server.admin.call("POST", "/api/auth/password", {
            "current_password": ADMIN[1], "new_password": "nouveau-mot-de-passe"})
        self.assertEqual(status, 200)
        self.assertEqual(self.server.admin.call("GET", "/api/auth/me")[0], 200)
        self.assertEqual(other.call("GET", "/api/auth/me")[0], 401)
        status, _, _ = self.server.admin.call("POST", "/api/auth/password", {
            "current_password": "faux-mot-de-passe", "new_password": "encore-un-autre"})
        self.assertEqual(status, 400)

    def test_security_headers(self) -> None:
        _, _, headers = self.server.client().call("GET", "/api/health")
        self.assertEqual(headers["X-Content-Type-Options"], "nosniff")
        self.assertEqual(headers["X-Frame-Options"], "DENY")
        self.assertIn("frame-ancestors 'none'", headers["Content-Security-Policy"])

    def test_body_size_limit(self) -> None:
        client = self.server.client()
        status, _, _ = client.call("POST", "/api/auth/login", {"username": "x" * 100_000, "password": "y"})
        self.assertEqual(status, 413)


class OriginTest(unittest.TestCase):
    def setUp(self) -> None:
        self.server = Server()
        self.addCleanup(self.server.stop)

    def test_modifying_request_without_valid_origin_is_refused(self) -> None:
        admin = self.server.admin
        body = {"username": "carol", "password": "carol-mot-de-passe"}
        for origin in (None, "https://site-tiers.example", "null"):
            status, out, _ = admin.call("POST", "/api/admin/users", body, origin=origin)
            self.assertEqual(status, 403, origin)
            self.assertIn("Origine", out["detail"])
            # Essai de bout en bout : ouvrir Paddock par localhost au lieu de l'adresse publique donnait un refus
            # sans explication, dès la connexion.
            self.assertIn(self.server.base, out["detail"])
        self.assertEqual(admin.call("POST", "/api/admin/users", body,
                                    headers={"Referer": self.server.base + "/#/admin"}, origin=None)[0], 201)
        # Lectures : aucun contrôle.
        self.assertEqual(admin.call("GET", "/api/admin/users", origin=None)[0], 200)

    def test_login_requires_origin(self) -> None:
        client = self.server.client()
        status, _, _ = client.call("POST", "/api/auth/login", {"username": ADMIN[0], "password": ADMIN[1]},
                                   origin="https://site-tiers.example")
        self.assertEqual(status, 403)


class AdminTest(unittest.TestCase):
    def setUp(self) -> None:
        self.server = Server()
        self.addCleanup(self.server.stop)

    def test_user_cannot_list_or_change_accounts(self) -> None:
        uid = self.server.add_user("alice", "alice-mot-de-passe")
        alice = self.server.client()
        alice.login("alice", "alice-mot-de-passe")
        admin_id = self.server.admin.call("GET", "/api/auth/me")[1]["id"]
        self.assertEqual(alice.call("GET", "/api/admin/users")[0], 403)
        self.assertEqual(alice.call("POST", "/api/admin/users", {"username": "x1", "password": "12345678"})[0], 403)
        self.assertEqual(alice.call("PATCH", f"/api/admin/users/{uid}", {"role": "admin"})[0], 403)
        self.assertEqual(alice.call("PATCH", f"/api/admin/users/{admin_id}", {"active": False})[0], 403)
        self.assertEqual(alice.call("DELETE", f"/api/admin/users/{admin_id}")[0], 403)
        self.assertEqual(alice.call("GET", "/api/admin/connector")[0], 403)
        self.assertEqual(alice.call("GET", "/api/auth/me")[1]["role"], "user")

    def test_admin_manages_accounts(self) -> None:
        admin = self.server.admin
        uid = self.server.add_user("dave", "dave-mot-de-passe")
        status, users, _ = admin.call("GET", "/api/admin/users")
        self.assertEqual(status, 200)
        self.assertEqual(sorted(u["username"] for u in users), ["admin", "dave"])
        self.assertTrue(all("password_hash" not in u for u in users))
        self.assertEqual(admin.call("POST", "/api/admin/users", {"username": "DAVE", "password": "12345678"})[0], 409)
        self.assertEqual(admin.call("POST", "/api/admin/users", {"username": "x", "password": "court"})[0], 422)
        status, out, _ = admin.call("PATCH", f"/api/admin/users/{uid}", {"display_name": "Dave", "role": "admin"})
        self.assertEqual((status, out["display_name"], out["role"]), (200, "Dave", "admin"))
        dave = self.server.client()
        self.assertEqual(dave.login("dave", "dave-mot-de-passe"), 200)
        admin.call("PATCH", f"/api/admin/users/{uid}", {"password": "autre-mot-de-passe"})
        self.assertEqual(dave.call("GET", "/api/auth/me")[0], 401)
        self.assertEqual(admin.call("DELETE", f"/api/admin/users/{uid}")[0], 204)
        self.assertEqual(admin.call("DELETE", f"/api/admin/users/{uid}")[0], 404)

    def test_last_admin_is_protected(self) -> None:
        admin = self.server.admin
        me = admin.call("GET", "/api/auth/me")[1]["id"]
        self.assertEqual(admin.call("PATCH", f"/api/admin/users/{me}", {"role": "user"})[0], 400)
        self.assertEqual(admin.call("PATCH", f"/api/admin/users/{me}", {"active": False})[0], 400)
        self.assertEqual(admin.call("DELETE", f"/api/admin/users/{me}")[0], 400)

    def test_deactivation_closes_sessions(self) -> None:
        uid = self.server.add_user("erin", "erin-mot-de-passe")
        erin = self.server.client()
        erin.login("erin", "erin-mot-de-passe")
        self.server.admin.call("PATCH", f"/api/admin/users/{uid}", {"active": False})
        self.assertEqual(erin.call("GET", "/api/auth/me")[0], 401)


class NoPublicAccountCreationTest(unittest.TestCase):
    def setUp(self) -> None:
        self.server = Server(with_admin=False)
        self.addCleanup(self.server.stop)

    def _count(self) -> int:
        with sqlite3.connect(self.server.db_path) as conn:
            return conn.execute("SELECT COUNT(*) FROM users").fetchone()[0]

    def test_no_route_creates_an_account_without_admin(self) -> None:
        client = self.server.client()
        body = {"username": "intrus", "password": "intrus-mot-de-passe", "role": "admin"}
        for path in ("/api/auth/setup", "/api/auth/register", "/api/admin/users", "/api/users", "/api/auth/login"):
            status, _, _ = client.call("POST", path, body)
            self.assertNotIn(status, (200, 201), path)
        status, out, _ = client.call("GET", "/api/auth/status")
        self.assertFalse(out["authenticated"])
        self.assertEqual(self._count(), 0)

    def test_routes_that_create_accounts_are_admin_only(self) -> None:
        creating = [r for r in self.server.app.routes if getattr(r, "endpoint", None) is accounts.create_user]
        self.assertEqual([r.path for r in creating], ["/api/admin/users"])


class StatusTest(unittest.TestCase):
    def test_health_and_spa(self) -> None:
        server = Server(with_admin=False)
        self.addCleanup(server.stop)
        client = server.client()
        self.assertEqual(client.call("GET", "/api/health")[:2], (200, {"status": "ok"}))
        status, page, headers = client.call("GET", "/admin")
        self.assertEqual(status, 200)
        self.assertIn("Paddock", page)
        self.assertEqual(client.call("GET", "/api/inconnue")[0], 401)


if __name__ == "__main__":
    unittest.main()
