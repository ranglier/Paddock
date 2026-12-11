"""Correctifs de la revue de sécurité indépendante (socle) : un test par constat, vrai serveur uvicorn."""

from __future__ import annotations

import os
import sqlite3
import stat
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

from paddock.core import accounts, throttle
from paddock.core.config import ConfigError, load_settings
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


class PublicUrlTest(unittest.TestCase):
    """A4 : sans PADDOCK_PUBLIC_URL, le serveur refuse de démarrer (sauf mode de test explicite) ; avec elle, ni
    l'origine attendue ni les adresses OAuth ne dépendent de l'en-tête Host."""

    def env(self, **extra: str) -> dict[str, str]:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        return {"PADDOCK_DATA_DIR": str(Path(tmp.name) / "donnees"), "PADDOCK_STATIC_DIR": tmp.name, **extra}

    def test_refused_without_public_url(self) -> None:
        from paddock.app import create_app
        with self.assertRaises(ConfigError) as caught:
            create_app(load_settings(self.env()))
        self.assertIn("PADDOCK_PUBLIC_URL", str(caught.exception))

    def test_invalid_public_url_refused(self) -> None:
        for value in ("paddock.example", "ftp://paddock.example", "https://", "https://paddock.example/x?y=1"):
            with self.subTest(value=value), self.assertRaises(ConfigError):
                load_settings(self.env(PADDOCK_PUBLIC_URL=value))

    def test_test_mode_allows_start(self) -> None:
        from paddock.app import create_app
        app = create_app(load_settings(self.env(PADDOCK_TEST_MODE="1")))
        app.state.data_lock.close()


class HostHeaderTest(ServerTestCase):
    def test_host_header_ignored(self) -> None:
        status, meta, _ = Client(self.server.base).call(
            "GET", "/.well-known/oauth-authorization-server", headers={"Host": "attaquant.example"})
        self.assertEqual(status, 200, meta)
        self.assertEqual(meta["issuer"], self.server.base)
        self.assertNotIn("attaquant", str(meta))
        attacker = Client("http://attaquant.example")
        status, _, _ = self.server.admin.call("POST", "/api/connector/credentials", {},
                                              headers={"Host": "attaquant.example"}, origin=attacker.base)
        self.assertEqual(status, 403)


class RefreshReplayTest(ServerTestCase):
    """A5 : le rejeu d'un jeton de rafraîchissement déjà consommé révoque tous les jetons du client du compte."""

    def refresh(self, tokens: dict, refresh: str) -> tuple[int, dict]:
        status, out, _ = Client(self.server.base).call("POST", "/oauth/token", origin=None, form={
            "grant_type": "refresh_token", "refresh_token": refresh,
            "client_id": tokens["client_id"], "client_secret": tokens["client_secret"]})
        return status, out

    def test_replay_revokes_the_family(self) -> None:
        alice = self.login_user("alice")
        bob = self.login_user("bob")
        self.server.admin.call("PUT", "/api/admin/connector", {"enabled": True})
        first = oauth_tokens(self.server, alice, "alice", "alice-mot-de-passe")
        bob_tokens = oauth_tokens(self.server, bob, "bob", "bob-mot-de-passe")
        status, second = self.refresh(first, first["refresh_token"])
        self.assertEqual(status, 200, second)
        self.assertFalse(call_tool(self.server, second["access_token"], "ping")[0])
        status, out = self.refresh(first, first["refresh_token"])
        self.assertEqual((status, out["error"]), (400, "invalid_grant"))
        from tests.test_core_harness import mcp
        self.assertEqual(mcp(self.server, second["access_token"], "tools/list")[0], 401)
        self.assertEqual(self.refresh(first, second["refresh_token"])[0], 400)
        self.assertFalse(call_tool(self.server, bob_tokens["access_token"], "ping")[0])

    def test_unknown_refresh_token_revokes_nothing(self) -> None:
        alice = self.login_user("alice")
        self.server.admin.call("PUT", "/api/admin/connector", {"enabled": True})
        tokens = oauth_tokens(self.server, alice, "alice", "alice-mot-de-passe")
        self.assertEqual(self.refresh(tokens, "inconnu")[0], 400)
        self.assertFalse(call_tool(self.server, tokens["access_token"], "ping")[0])


class WriteResultSizeTest(ServerTestCase):
    """A7 : un outil d'écriture dont le résultat dépasse la taille maximale n'écrit rien."""

    def test_oversized_write_is_rolled_back(self) -> None:
        from paddock.core import mcp as core_mcp, toolkit

        def handler(ctx, args):
            ctx.conn.execute("UPDATE users SET display_name = 'modifie' WHERE id = ?", (ctx.account_id,))
            return {"blob": "x" * (core_mcp.RESULT_MAX + 10)}
        toolkit.TOOLS["essai_ecriture_volumineuse"] = toolkit.Tool(
            "essai_ecriture_volumineuse", "essai", {"type": "object", "properties": {}}, handler, write=True)
        self.addCleanup(toolkit.TOOLS.pop, "essai_ecriture_volumineuse", None)
        alice = self.login_user("alice")
        self.server.admin.call("PUT", "/api/admin/connector", {"enabled": True})
        token = oauth_tokens(self.server, alice, "alice", "alice-mot-de-passe")["access_token"]
        is_error, message = call_tool(self.server, token, "essai_ecriture_volumineuse")
        self.assertTrue(is_error)
        self.assertIn("trop volumineux", message)
        self.assertIn("rien n'a été écrit", message)
        self.assertEqual(self.query("SELECT display_name FROM users WHERE username = 'alice'"), [("alice",)])


class ProxyWarningTest(unittest.TestCase):
    """B4 : requête HTTPS relayée par un proxy absent de FORWARDED_ALLOW_IPS, signalée une fois (repris de Maze)."""

    def test_warning_once(self) -> None:
        import asyncio
        from types import SimpleNamespace

        from paddock.core import middleware

        calls = []

        async def app(scope, receive, send):
            calls.append(scope["path"])
        state = SimpleNamespace(untrusted_proxy=None)
        checker = middleware.ProxyCheckMiddleware(app)
        scope = {"type": "http", "scheme": "http", "path": "/", "client": ("10.1.2.3", 5000),
                 "headers": [(b"x-forwarded-proto", b"https")], "app": SimpleNamespace(state=state)}
        with self.assertLogs("paddock", "WARNING") as logs:
            asyncio.run(checker(scope, None, None))
        self.assertIn("FORWARDED_ALLOW_IPS=10.1.2.3", logs.output[0])
        self.assertEqual(state.untrusted_proxy, "10.1.2.3")
        with self.assertNoLogs("paddock", "WARNING"):
            asyncio.run(checker(scope, None, None))
            asyncio.run(checker({**scope, "scheme": "https"}, None, None))
        self.assertEqual(calls, ["/", "/", "/"])


class HardeningTest(unittest.TestCase):
    """B6 : cookie Secure par défaut, base et sauvegardes en 0600."""

    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        old = os.umask(0o022)
        self.addCleanup(os.umask, old)

    def test_cookie_secure_by_default(self) -> None:
        cfg = load_settings({"PADDOCK_DATA_DIR": str(self.dir / "d")})
        self.assertTrue(cfg.cookie_secure)
        self.assertFalse(load_settings({"PADDOCK_DATA_DIR": str(self.dir / "d"),
                                        "PADDOCK_COOKIE_SECURE": "false"}).cookie_secure)
        from paddock.app import create_app
        app = create_app(load_settings({"PADDOCK_DATA_DIR": str(self.dir / "d"), "PADDOCK_TEST_MODE": "1"}))
        app.state.data_lock.close()
        sessions = [m for m in app.user_middleware if m.cls.__name__ == "SessionMiddleware"]
        self.assertTrue(sessions[0].kwargs["https_only"])

    def test_database_and_backups_private(self) -> None:
        from paddock.core import backup, db
        cfg = load_settings({"PADDOCK_DATA_DIR": str(self.dir / "d")})
        db.migrate(cfg.db_path)
        self.assertEqual(stat.S_IMODE(cfg.db_path.stat().st_mode), 0o600)
        archive = backup.backup(cfg)
        self.assertEqual(stat.S_IMODE(archive.stat().st_mode), 0o600)
        self.assertEqual(stat.S_IMODE(cfg.backup_dir.stat().st_mode), 0o700)
        cfg.db_path.chmod(0o644)
        db.migrate(cfg.db_path)
        self.assertEqual(stat.S_IMODE(cfg.db_path.stat().st_mode), 0o600)
        for suffix in ("-wal", "-shm"):
            side = cfg.db_path.with_name(cfg.db_path.name + suffix)
            if side.exists():
                self.assertEqual(stat.S_IMODE(side.stat().st_mode), 0o600)


class PasswordChangeThrottleTest(ServerTestCase):
    """B6 : le changement de mot de passe est limité comme la connexion."""

    def test_wrong_current_password_is_limited(self) -> None:
        alice = self.login_user("alice")
        codes = [alice.call("POST", "/api/auth/password", {"current_password": f"faux-{i}",
                                                           "new_password": "nouveau-mot-de-passe"})[0]
                 for i in range(throttle.MAX_PER_ADDRESS + 1)]
        self.assertEqual(set(codes[:-1]) | {codes[-1]}, {400, 429})
        self.assertEqual(codes[-1], 429)
