"""Réglages de l'instance dans l'administration : droits, secrets jamais renvoyés ni journalisés, priorité de la
configuration du serveur, prise d'effet sans redémarrage, boutons d'essai, sauvegarde, connecteur sans outil de
réglage. Vrai serveur uvicorn ; transports factices (aucun appel réseau)."""

from __future__ import annotations

import json
import logging
import os
import shutil
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from paddock.core import accounts, backup, throttle
from paddock.core.config import load_settings
from paddock.ref import event_skills
from paddock.settings import api as settings_api, store
from paddock.umamoe import client as umamoe_client, tools as umamoe_tools
from paddock.watch import http, versions
from paddock.watch.http import Response, TransportError
from tests.test_core_harness import Server, call_tool, mcp, oauth_tokens
from tests.test_knowledge_fetch import FakeTransport as knowledge_transport
from tests.test_umamoe_client import search_answer
from tests.test_watch_versions import FakeTransport, version_answer

KEY = "cle-umamoe-secrete-7f3a9c2e51"
TOKEN = "jeton-notif-secret-4b8d1e6a"
CLEAN_ENV = {name: "" for name in (
    "PADDOCK_WATCH_ENABLED", "PADDOCK_WATCH_INTERVAL_HOURS", "PADDOCK_NOTIFY_URL", "PADDOCK_NOTIFY_TOKEN_FILE",
    "PADDOCK_UMAMOE_API_KEY_FILE", "PADDOCK_UMAMOE_API_KEY")}
PASSWORD = "alice-mot-de-passe"


async def _no_wait(_seconds: float) -> None:
    return None


class SettingsApiTestCase(unittest.TestCase):
    extra_env: dict[str, str] = {}
    poll: float | None = None

    def setUp(self) -> None:
        pause, sleep = accounts.FAIL_PAUSE, throttle.sleep
        accounts.FAIL_PAUSE, throttle.sleep = 0, _no_wait
        self.addCleanup(setattr, accounts, "FAIL_PAUSE", pause)
        self.addCleanup(setattr, throttle, "sleep", sleep)
        env = mock.patch.dict(os.environ, {**CLEAN_ENV, **self.extra_env})
        env.start()
        self.addCleanup(env.stop)
        # Veille activée par l'environnement : la boucle de fond fait un relevé dès le démarrage.
        self.version_transport = FakeTransport(*([version_answer()] if self.extra_env.get("PADDOCK_WATCH_ENABLED")
                                                 else []))
        self.umamoe_transport = FakeTransport()
        self.notify_transport = FakeTransport()
        for target, name, value in ((versions, "TRANSPORT", self.version_transport),
                                    (umamoe_tools, "TRANSPORT", self.umamoe_transport),
                                    (settings_api, "NOTIFY_TRANSPORT", self.notify_transport)):
            patcher = mock.patch.object(target, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        umamoe_client.QUOTA.reset()
        self.addCleanup(umamoe_client.QUOTA.reset)
        settings_api.reset_test_spacing()
        if self.poll is not None:
            patcher = mock.patch.object(versions, "DISABLED_POLL_SECONDS", self.poll)
            patcher.start()
            self.addCleanup(patcher.stop)
        self.server = Server()
        self.addCleanup(self.server.stop)
        self.server.add_user("alice", PASSWORD)
        self.alice = self.server.client()
        self.assertEqual(self.alice.login("alice", PASSWORD), 200)
        self.admin = self.server.admin
        self.data_dir = self.server.cfg.data_dir

    def get(self):
        status, out, headers = self.admin.call("GET", "/api/admin/settings")
        self.assertEqual(status, 200, out)
        return out

    def patch(self, body, client=None, **kw):
        return (client or self.admin).call("PATCH", "/api/admin/settings", body, **kw)


class RightsTest(SettingsApiTestCase):
    ROUTES = [("GET", "/api/admin/settings", None), ("PATCH", "/api/admin/settings", {"watch_enabled": True}),
              ("PUT", "/api/admin/settings/secrets/umamoe_api_key", {"value": KEY}),
              ("DELETE", "/api/admin/settings/secrets/umamoe_api_key", None),
              ("POST", "/api/admin/settings/watch/check", {}), ("POST", "/api/admin/settings/notify/test", {}),
              ("POST", "/api/admin/settings/umamoe/test", {}),
              ("POST", "/api/admin/settings/event-skills/check", {})]

    def test_ordinary_account_refused(self):
        for method, path, body in self.ROUTES:
            with self.subTest(method=method, path=path):
                self.assertEqual(self.alice.call(method, path, body)[0], 403)
                self.assertEqual(self.server.client().call(method, path, body)[0], 401)
        self.assertFalse(store.secret_path(self.data_dir, "umamoe_api_key").exists())
        self.assertFalse(store.resolve(self.data_dir)["watch_enabled"]["value"])
        self.assertEqual(self.version_transport.requests + self.umamoe_transport.requests, [])

    def test_origin_checked(self):
        for method, path, body in self.ROUTES[1:]:
            with self.subTest(path=path):
                self.assertEqual(self.admin.call(method, path, body, origin=None)[0], 403)
                self.assertEqual(self.admin.call(method, path, body, origin="https://evil.example")[0], 403)
        self.assertFalse(store.secret_path(self.data_dir, "umamoe_api_key").exists())


class ValuesTest(SettingsApiTestCase):
    def test_state_and_update(self):
        out = self.get()
        self.assertEqual(out["sections"], ["watch", "notify", "umamoe", "event_skills"])
        self.assertFalse(out["watch"]["enabled"]["value"])
        self.assertEqual(out["watch"]["interval_hours"]["min"], 1)
        self.assertEqual(out["umamoe"]["max_per_day"]["max"], 100)
        self.assertFalse(out["umamoe"]["api_key"]["defined"])
        status, out, _ = self.patch({"watch_enabled": True, "watch_interval_hours": 12,
                                     "notify_url": "https://ntfy.example/sujet", "umamoe_max_per_day": 20})
        self.assertEqual(status, 200, out)
        self.assertTrue(out["watch"]["enabled"]["value"])
        self.assertEqual(out["watch"]["enabled"]["source"], "admin")
        self.assertEqual(out["watch"]["interval_hours"]["value"], 12)
        self.assertEqual(out["umamoe"]["max_per_day"]["value"], 20)

    def test_limits_refused_atomically(self):
        for body in ({"umamoe_max_per_day": 101}, {"umamoe_max_per_minute": 6}, {"watch_interval_hours": 0.5},
                     {"watch_enabled": True, "umamoe_max_per_day": 1000}, {"inconnu": 1}, [], {},
                     {"notify_url": "https://u:motdepasse@ntfy.example/x"}):
            with self.subTest(body=body):
                status, out, _ = self.patch(body)
                self.assertEqual(status, 400, out)
                self.assertNotIn("motdepasse", json.dumps(out))
        self.assertFalse(self.get()["watch"]["enabled"]["value"])

    def test_interval_change_reschedules(self):
        self.version_transport.answers.append(version_answer())
        self.assertEqual(self.admin.call("POST", "/api/admin/settings/watch/check", {})[0], 200)
        before = self.get()["watch"]["status"]["next_due_at"]
        self.patch({"watch_interval_hours": 2})
        after = self.get()["watch"]["status"]["next_due_at"]
        self.assertLess(after, before)


class EnvironmentTest(SettingsApiTestCase):
    extra_env = {"PADDOCK_WATCH_ENABLED": "true", "PADDOCK_UMAMOE_API_KEY": "cle-du-serveur-123456"}

    def test_environment_wins_and_is_shown(self):
        out = self.get()
        self.assertTrue(out["watch"]["enabled"]["value"])
        self.assertTrue(out["watch"]["enabled"]["locked"])
        self.assertEqual(out["watch"]["enabled"]["env"], "PADDOCK_WATCH_ENABLED")
        key = out["umamoe"]["api_key"]
        self.assertEqual((key["defined"], key["locked"], key["source"]), (True, True, "env"))
        self.assertNotIn("cle-du-serveur-123456", json.dumps(out))
        status, out, _ = self.patch({"watch_enabled": False})
        self.assertEqual(status, 409, out)
        self.assertIn("configuration du serveur", out["detail"])
        self.assertEqual(self.admin.call("PUT", "/api/admin/settings/secrets/umamoe_api_key", {"value": KEY})[0],
                         409)
        self.assertEqual(self.admin.call("DELETE", "/api/admin/settings/secrets/umamoe_api_key")[0], 409)
        # Les autres réglages restent modifiables.
        self.assertEqual(self.patch({"umamoe_max_per_day": 10})[0], 200)


class SecretsTest(SettingsApiTestCase):
    def test_secret_never_returned_logged_or_in_database(self):
        root = logging.getLogger()
        with self.assertLogs(root, level="DEBUG") as logs:
            status, out, _ = self.admin.call("PUT", "/api/admin/settings/secrets/umamoe_api_key", {"value": KEY})
            self.assertEqual(status, 200, out)
            status, out2, _ = self.admin.call("PUT", "/api/admin/settings/secrets/notify_token", {"value": TOKEN})
            self.assertEqual(status, 200, out2)
            self.patch({"notify_url": "https://ntfy.example/sujet"})
            # Clé mal formée : refusée sans être répétée.
            status, bad, _ = self.admin.call("PUT", "/api/admin/settings/secrets/umamoe_api_key",
                                             {"value": "mauvaise cle-secrete"})
            self.assertEqual(status, 400)
            self.assertNotIn("mauvaise", json.dumps(bad))
            self.assertEqual(self.admin.call("PUT", "/api/admin/settings/secrets/autre", {"value": "x"})[0], 404)
            self.umamoe_transport.answers.append(search_answer(1))
            status, tested, _ = self.admin.call("POST", "/api/admin/settings/umamoe/test", {})
            self.assertEqual(status, 200, tested)
            self.notify_transport.answers.append(Response(200))
            status, notified, _ = self.admin.call("POST", "/api/admin/settings/notify/test", {})
            self.assertEqual(status, 200, notified)
            state = self.get()
            logging.getLogger("paddock").info("fin")
        self.assertEqual(self.umamoe_transport.requests[0]["headers"]["X-API-Key"], KEY)
        self.assertEqual(self.notify_transport.requests[0]["headers"]["Authorization"], f"Bearer {TOKEN}")
        self.assertEqual(tested["test"]["outcome"], "ok")
        self.assertEqual(notified["test"]["outcome"], "ok")
        self.assertTrue(state["umamoe"]["api_key"]["defined"])
        self.assertIsNotNone(state["umamoe"]["api_key"]["set_at"])
        self.assertTrue(state["notify"]["token"]["defined"])
        for payload in (out, out2, tested, notified, state, logs.output):
            text = json.dumps(payload)
            self.assertNotIn(KEY, text)
            self.assertNotIn(TOKEN, text)
        for request in self.umamoe_transport.requests:
            self.assertNotIn(KEY, request["url"])
        # Ni dans la base (journal des appels compris), ni dans son journal WAL.
        for path in self.data_dir.glob("paddock.db*"):
            content = path.read_bytes()
            self.assertNotIn(KEY.encode(), content, path.name)
            self.assertNotIn(TOKEN.encode(), content, path.name)
        values_file = (self.data_dir / store.DIRNAME / store.VALUES_FILE).read_text(encoding="utf-8")
        self.assertNotIn(KEY, values_file)
        self.assertEqual(oct(store.secret_path(self.data_dir, "umamoe_api_key").stat().st_mode & 0o777), "0o600")

    def test_erase(self):
        self.admin.call("PUT", "/api/admin/settings/secrets/umamoe_api_key", {"value": KEY})
        path = store.secret_path(self.data_dir, "umamoe_api_key")
        self.assertTrue(path.exists())
        status, out, _ = self.admin.call("DELETE", "/api/admin/settings/secrets/umamoe_api_key")
        self.assertEqual(status, 200, out)
        self.assertFalse(out["umamoe"]["api_key"]["defined"])
        self.assertFalse(path.exists())
        self.assertEqual(list(path.parent.iterdir()), [])
        status, tested, _ = self.admin.call("POST", "/api/admin/settings/umamoe/test", {})
        self.assertEqual(tested["test"]["outcome"], "missing")
        self.assertEqual(self.umamoe_transport.requests, [])

    def test_backup_excludes_secrets_and_restore_says_what_to_reenter(self):
        self.admin.call("PUT", "/api/admin/settings/secrets/umamoe_api_key", {"value": KEY})
        self.patch({"watch_enabled": True})
        archive = backup.backup(self.server.cfg)
        self.assertNotIn(KEY.encode(), archive.read_bytes())
        self.assertNotIn(KEY.encode(), b"".join(p.read_bytes() for p in archive.parent.iterdir()))
        # Restauration dans un dossier de données vide : base restaurée, secrets et réglages à ressaisir.
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp)
            shutil.copy(archive, target / "paddock.db")
            cfg = load_settings({"PADDOCK_DATA_DIR": str(target), "PADDOCK_TEST_MODE": "1"})
            from paddock.core import db
            db.migrate(cfg.db_path)
            restored = settings_api.state(cfg.db_path)
            self.assertFalse(restored["umamoe"]["api_key"]["defined"])
            self.assertFalse(restored["watch"]["enabled"]["value"])


class ButtonsTest(SettingsApiTestCase):
    def test_umamoe_test_outcomes(self):
        self.admin.call("PUT", "/api/admin/settings/secrets/umamoe_api_key", {"value": KEY})
        self.umamoe_transport.answers.append(Response(401))
        out = self.admin.call("POST", "/api/admin/settings/umamoe/test", {})[1]
        self.assertEqual(out["test"]["outcome"], "refused")
        self.assertEqual(out["umamoe"]["usage"]["last_24h"], 1)
        self.assertEqual(out["umamoe"]["status"]["last_error"], "http_401")
        self.umamoe_transport.answers.append(TransportError("x"))
        out = self.admin.call("POST", "/api/admin/settings/umamoe/test", {})[1]
        self.assertEqual(out["test"]["outcome"], "unreachable")
        # Plafond par minute (2 par défaut) : troisième essai refusé sans appel.
        out = self.admin.call("POST", "/api/admin/settings/umamoe/test", {})[1]
        self.assertEqual(out["test"]["outcome"], "cap")
        self.assertEqual(len(self.umamoe_transport.requests), 2)

    def test_umamoe_test_429_blocks(self):
        self.admin.call("PUT", "/api/admin/settings/secrets/umamoe_api_key", {"value": KEY})
        self.umamoe_transport.answers.append(Response(429, {"Retry-After": "3600"}))
        out = self.admin.call("POST", "/api/admin/settings/umamoe/test", {})[1]
        self.assertEqual(out["test"]["outcome"], "limited")
        self.assertIsNotNone(out["umamoe"]["status"]["retry_after_until"])
        umamoe_client.QUOTA.reset()   # comme après un redémarrage : le blocage est gardé en base
        out = self.admin.call("POST", "/api/admin/settings/umamoe/test", {})[1]
        self.assertEqual(out["test"]["outcome"], "limited")
        self.assertEqual(len(self.umamoe_transport.requests), 1)

    def test_notify_test(self):
        status, out, _ = self.admin.call("POST", "/api/admin/settings/notify/test", {})
        self.assertEqual(out["test"]["outcome"], "no_url")
        settings_api.reset_test_spacing()
        self.patch({"notify_url": "https://ntfy.example/sujet"})
        self.notify_transport.answers.append(Response(403))
        out = self.admin.call("POST", "/api/admin/settings/notify/test", {})[1]
        self.assertEqual(out["test"]["outcome"], "refused")
        self.assertEqual(self.admin.call("POST", "/api/admin/settings/notify/test", {})[0], 429)
        self.assertEqual(len(self.notify_transport.requests), 1)

    def test_watch_check_now_with_spacing(self):
        self.version_transport.answers.append(version_answer())
        out = self.admin.call("POST", "/api/admin/settings/watch/check", {})[1]
        self.assertEqual(out["check"]["status"], "ok")
        self.assertEqual(out["watch"]["status"]["version"]["app_version"], "1.0.0")
        self.assertIsNotNone(out["watch"]["status"]["last_success_at"])
        out = self.admin.call("POST", "/api/admin/settings/watch/check", {})[1]
        self.assertEqual(out["check"]["status"], "deferred")
        self.assertEqual(len(self.version_transport.requests), 1)

    def test_watch_check_error_readable(self):
        self.version_transport.answers.append(TransportError("x"))
        out = self.admin.call("POST", "/api/admin/settings/watch/check", {})[1]
        self.assertEqual(out["check"]["status"], "error")
        self.assertIn("injoignable", out["check"]["message"])
        self.assertEqual(out["watch"]["status"]["last_error"], "network")


class EventSkillsSettingsTest(SettingsApiTestCase):
    def test_off_by_default_then_enabled(self):
        section = self.get()["event_skills"]
        self.assertEqual((section["enabled"]["value"], section["enabled"]["source"]), (False, "default"))
        self.assertEqual((section["interval_days"], section["manual_spacing_hours"]), (7, 24))
        self.assertIsNone(section["status"]["read_at"])
        out = self.patch({"event_skills_enabled": True})[1]
        self.assertTrue(out["event_skills"]["enabled"]["value"])

    def test_refresh_now_once_a_day(self):
        transport = knowledge_transport(http.Response(500))
        with mock.patch.object(event_skills, "TRANSPORT", transport):
            status, out, _ = self.admin.call("POST", "/api/admin/settings/event-skills/check", {})
            self.assertEqual((status, out["check"]["status"]), (200, "error"))
            self.assertIn("500", out["event_skills"]["status"]["last_error"])
            out = self.admin.call("POST", "/api/admin/settings/event-skills/check", {})[1]
            self.assertEqual(out["check"]["status"], "deferred")
            self.assertEqual(self.alice.call("POST", "/api/admin/settings/event-skills/check", {})[0], 403)
        self.assertEqual(len(transport.calls), 1)


class ConnectorTest(SettingsApiTestCase):
    def tokens(self):
        self.assertEqual(self.admin.call("PUT", "/api/admin/connector", {"enabled": True})[0], 200)
        admin = oauth_tokens(self.server, self.admin, "admin", "admin-mot-de-passe")["access_token"]
        user = oauth_tokens(self.server, self.alice, "alice", PASSWORD)["access_token"]
        return admin, user

    def test_no_settings_tool_and_status_reflects_settings(self):
        admin, user = self.tokens()
        for token in (admin, user):
            _status, listed = mcp(self.server, token, "tools/list")
            names = [t["name"] for t in listed["result"]["tools"]]
            for word in ("setting", "secret", "config", "reglage", "key"):
                self.assertFalse([n for n in names if word in n], (word, names))
        status, registry, _ = self.admin.call("GET", "/api/registry")
        self.assertFalse([t for t in registry["tools"] if "setting" in t["name"] or "secret" in t["name"]])
        self.assertEqual(self.admin.call("POST", "/api/t/settings", {})[0], 404)
        error, out = call_tool(self.server, user, "watch_status")
        self.assertFalse(error)
        self.assertFalse(out["enabled"])
        self.patch({"watch_enabled": True})
        error, out = call_tool(self.server, user, "watch_status")
        self.assertTrue(out["enabled"])
        self.assertEqual(out["enabled_by"], "Administration > Réglages")
        error, overview = call_tool(self.server, user, "overview")
        self.assertTrue(overview["status"]["watch"]["enabled"])

    def test_parent_search_errors_point_to_settings(self):
        _admin, user = self.tokens()
        error, out = call_tool(self.server, user, "parent_search", {})
        self.assertTrue(error)
        self.assertIn("Administration > Réglages", out)
        self.admin.call("PUT", "/api/admin/settings/secrets/umamoe_api_key", {"value": KEY})
        self.patch({"umamoe_search_enabled": False})
        error, out = call_tool(self.server, user, "parent_search", {})
        self.assertTrue(error)
        self.assertIn("coupée", out)
        self.patch({"umamoe_search_enabled": True})
        self.umamoe_transport.answers.append(search_answer(2))
        error, out = call_tool(self.server, user, "parent_search", {"main_parent_id": [1001]})
        self.assertFalse(error, out)
        self.assertEqual(out["source"]["status"], "guide")
        self.assertNotIn(KEY, json.dumps(out))


class BackgroundTest(SettingsApiTestCase):
    poll = 0.05

    def test_enable_without_restart_and_clean_stop(self):
        self.version_transport.answers.extend([version_answer()] * 3)
        # La boucle lancée au démarrage relit le réglage : rien tant que la veille est coupée.
        time.sleep(0.3)
        self.assertEqual(self.version_transport.requests, [])
        self.patch({"watch_enabled": True})
        for _ in range(100):
            if self.version_transport.requests:
                break
            time.sleep(0.05)
        self.assertEqual(len(self.version_transport.requests), 1)
        tasks = self.server.app.state.background_tasks
        self.server.server.should_exit = True
        self.server.thread.join(10)
        self.assertFalse(self.server.thread.is_alive())
        self.assertTrue(all(task.done() for task in tasks.values()))
