"""Correctifs de la revue de sécurité indépendante (socle) : un test par constat, vrai serveur uvicorn."""

from __future__ import annotations

import sqlite3
import unittest
from contextlib import closing

from paddock.core import accounts, throttle
from tests.test_core_harness import Client, Server, call_tool, oauth_tokens
from tests.test_roster_api import send
from tests.test_roster_support import base_export


async def _no_wait(_seconds: float) -> None:
    return None


class ServerTestCase(unittest.TestCase):
    def setUp(self) -> None:
        self.server = Server()
        self.addCleanup(self.server.stop)
        pause, sleep = accounts.FAIL_PAUSE, throttle.sleep
        accounts.FAIL_PAUSE, throttle.sleep = 0, _no_wait
        self.addCleanup(setattr, accounts, "FAIL_PAUSE", pause)
        self.addCleanup(setattr, throttle, "sleep", sleep)

    def query(self, sql: str, params: tuple = ()) -> list:
        with closing(sqlite3.connect(self.server.db_path)) as conn:
            return conn.execute(sql, params).fetchall()

    def login_user(self, name: str, role: str = "user") -> Client:
        self.server.add_user(name, f"{name}-mot-de-passe", role)
        browser = self.server.client()
        self.assertEqual(browser.login(name, f"{name}-mot-de-passe"), 200)
        return browser


def _session_cookie(client: Client) -> str:
    jar = client.opener.handlers
    for handler in jar:
        cookiejar = getattr(handler, "cookiejar", None)
        if cookiejar is not None:
            return "; ".join(f"{c.name}={c.value}" for c in cookiejar)
    raise AssertionError("pas de cookie")


class LogoutTest(ServerTestCase):
    """A2 : la déconnexion ferme toutes les sessions du compte, sans couper Claude ni le jeton d'envoi."""

    def test_logout_closes_copied_cookie(self) -> None:
        alice = self.login_user("alice")
        stolen = {"Cookie": _session_cookie(alice)}
        thief = Client(self.server.base)
        self.assertEqual(thief.call("GET", "/api/auth/me", headers=stolen)[0], 200)
        other = self.server.client()
        self.assertEqual(other.login("alice", "alice-mot-de-passe"), 200)
        self.assertEqual(alice.call("POST", "/api/auth/logout", {})[0], 200)
        self.assertEqual(thief.call("GET", "/api/auth/me", headers=stolen)[0], 401)
        self.assertEqual(other.call("GET", "/api/auth/me")[0], 401)
        self.assertEqual(alice.login("alice", "alice-mot-de-passe"), 200)
        self.assertEqual(alice.call("GET", "/api/auth/me")[0], 200)

    def test_logout_keeps_connector_and_upload_token(self) -> None:
        alice = self.login_user("alice")
        status, out, _ = self.server.admin.call("PUT", "/api/admin/connector", {"enabled": True})
        self.assertEqual(status, 200, out)
        tokens = oauth_tokens(self.server, alice, "alice", "alice-mot-de-passe")
        status, out, _ = alice.call("POST", "/api/roster/token", {})
        self.assertEqual(status, 201, out)
        upload_token = out["token"]
        self.assertEqual(alice.call("POST", "/api/auth/logout", {})[0], 200)
        is_error, data = call_tool(self.server, tokens["access_token"], "ping")
        self.assertFalse(is_error, data)
        self.assertEqual(data["account"], "alice")
        status, out = send(Client(self.server.base), "/api/roster/upload", base_export(), token=upload_token)
        self.assertEqual(status, 200, out)
        status, refreshed, _ = Client(self.server.base).call("POST", "/oauth/token", origin=None, form={
            "grant_type": "refresh_token", "refresh_token": tokens["refresh_token"],
            "client_id": tokens["client_id"], "client_secret": tokens["client_secret"]})
        self.assertEqual(status, 200, refreshed)

    def test_logout_without_session_is_harmless(self) -> None:
        self.assertEqual(Client(self.server.base).call("POST", "/api/auth/logout", {})[0], 200)


if __name__ == "__main__":
    unittest.main()


class AdminJournalTest(ServerTestCase):
    """A3 : l'administrateur voit compte, outil, réussite et date ; la cible et le détail restent au compte."""

    def test_admin_does_not_see_queries_or_errors(self) -> None:
        alice = self.login_user("alice")
        self.server.admin.call("PUT", "/api/admin/connector", {"enabled": True})
        token = oauth_tokens(self.server, alice, "alice", "alice-mot-de-passe")["access_token"]
        call_tool(self.server, token, "search", {"query": "recherche-privee-alice"})
        call_tool(self.server, token, "get", {"kind": "kind-inconnu-alice", "id": 1})
        status, state, _ = self.server.admin.call("GET", "/api/admin/connector")
        self.assertEqual(status, 200)
        entries = [e for e in state["log"] if e["username"] == "alice"]
        self.assertEqual(len(entries), 2)
        for entry in entries:
            self.assertEqual(set(entry), {"id", "at", "tool", "ok", "username"})
        self.assertNotIn("recherche-privee-alice", str(state))
        self.assertNotIn("kind-inconnu-alice", str(state))
        own = alice.call("GET", "/api/connector")[1]["log"]
        self.assertIn("recherche-privee-alice", str(own))
        self.assertIn("kind-inconnu-alice", str(own))
