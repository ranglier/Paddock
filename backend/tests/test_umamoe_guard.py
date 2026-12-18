"""Usage restreint de uma.moe : plafonds par 24 h et par minute (journal des appels), maxima durs, un seul appel à
la fois, arrêt sur 429/503 gardé en base, essai de la clé, clé et activation réglées dans l'administration.
Faux transport : aucun appel réseau."""

from __future__ import annotations

import json
import logging
import os
from datetime import timedelta
from unittest import mock

from paddock.core import db
from paddock.core.toolkit import TOOLS, ToolContext, ToolError
from paddock.settings import store
from paddock.umamoe import client as umamoe_client, tools as umamoe_tools
from paddock.umamoe.client import HourlyQuota, UmamoeClient, UmamoeError, UsageGuard
from paddock.watch import http
from paddock.watch.http import Response, TransportError
from tests.support import DbTestCase
from tests.test_umamoe_client import KEY, T0, search_answer
from tests.test_watch_versions import FakeTransport

NO_KEY_ENV = {"PADDOCK_UMAMOE_API_KEY": "", "PADDOCK_UMAMOE_API_KEY_FILE": ""}


class GuardTestCase(DbTestCase):
    def make(self, transport, now=T0, per_day=30, per_minute=2, quota=None):
        guard = UsageGuard(self.db_path, per_day=per_day, per_minute=per_minute)
        return UmamoeClient(KEY, transport, quota or HourlyQuota(1000, 1000), clock=lambda: now, guard=guard)

    def calls(self):
        return [tuple(r) for r in self.conn().execute("SELECT called_at, route, status, error FROM outbound_calls")]


class CapsTest(GuardTestCase):
    def test_daily_cap_counts_logged_calls(self):
        transport = FakeTransport(*[search_answer(0) for _ in range(3)])
        for i in range(3):
            self.make(transport, now=T0 + timedelta(minutes=2 * i), per_day=3).search({})
        with self.assertRaises(UmamoeError) as caught:
            self.make(transport, now=T0 + timedelta(hours=1), per_day=3).search({})
        self.assertEqual(caught.exception.kind, "cap")
        self.assertIn("24 h", str(caught.exception))
        self.assertEqual(len(transport.requests), 3)
        # Fenêtre glissante : 24 h après le premier appel, une place se libère.
        self.make(FakeTransport(search_answer(0)), now=T0 + timedelta(hours=24, minutes=1), per_day=3).search({})
        self.assertEqual(len(self.calls()), 4)

    def test_per_minute_cap(self):
        transport = FakeTransport(*[search_answer(0) for _ in range(2)])
        self.make(transport, per_minute=2).search({})
        self.make(transport, now=T0 + timedelta(seconds=10), per_minute=2).search({})
        with self.assertRaises(UmamoeError) as caught:
            self.make(transport, now=T0 + timedelta(seconds=20), per_minute=2).search({})
        self.assertIn("minute", str(caught.exception))
        self.assertEqual(len(transport.requests), 2)

    def test_hard_maxima_cannot_be_exceeded(self):
        guard = UsageGuard(self.db_path, per_day=10_000, per_minute=500)
        self.assertEqual(guard.per_day, umamoe_client.HARD_MAX_PER_DAY)
        self.assertEqual(guard.per_minute, umamoe_client.HARD_MAX_PER_MINUTE)
        self.assertLessEqual(store.FIELDS["umamoe_max_per_day"].maximum, umamoe_client.HARD_MAX_PER_DAY)
        self.assertLessEqual(store.FIELDS["umamoe_max_per_minute"].maximum, umamoe_client.HARD_MAX_PER_MINUTE)
        self.assertEqual(UsageGuard(self.db_path, per_day=0, per_minute=-3).per_day, 1)

    def test_version_calls_do_not_count(self):
        with db.transaction(self.db_path) as conn:
            for i in range(5):
                http.log_call(conn, "uma.moe", "/api/ver", 200, 5, T0 - timedelta(minutes=i))
        self.make(FakeTransport(search_answer(0)), per_day=1).search({})

    def test_usage_counts(self):
        with db.transaction(self.db_path) as conn:
            http.log_call(conn, "uma.moe", "/api/v3/search", 200, 5, T0 - timedelta(hours=1))
            http.log_call(conn, "uma.moe", "/api/v3/count", 200, 5, T0 - timedelta(days=3))
            http.log_call(conn, "uma.moe", "/api/v3/search", 200, 5, T0 - timedelta(days=8))
            http.log_call(conn, "uma.moe", "/api/ver", 200, 5, T0 - timedelta(hours=1))
        usage = UsageGuard(self.db_path, 30, 2).usage(T0)
        self.assertEqual((usage["last_24h"], usage["last_7d"], usage["version_7d"]), (1, 2, 1))


class StopTest(GuardTestCase):
    def test_429_and_503_block_persisted_in_database(self):
        for status in (429, 503):
            with self.subTest(status=status):
                self.conn().execute("DELETE FROM watch_schedule")
                self.conn().execute("DELETE FROM outbound_calls")
                transport = FakeTransport(Response(status, {"Retry-After": "900"}))
                with self.assertRaises(UmamoeError) as caught:
                    self.make(transport).search({})
                self.assertEqual(caught.exception.kind, "limited")
                # Nouveau client, nouveau quota (comme après un redémarrage) : toujours bloqué, sans appel.
                with self.assertRaises(UmamoeError) as caught:
                    self.make(transport, now=T0 + timedelta(minutes=14)).search({})
                self.assertEqual(caught.exception.kind, "limited")
                self.assertEqual(len(transport.requests), 1)
                self.make(FakeTransport(search_answer(0)), now=T0 + timedelta(minutes=16)).search({})

    def test_503_without_retry_after_blocks_one_hour(self):
        quota = HourlyQuota()
        with self.assertRaises(UmamoeError):
            UmamoeClient(KEY, FakeTransport(Response(503)), quota, clock=lambda: T0).search({})
        self.assertEqual(quota.blocked_until, T0 + timedelta(hours=1))

    def test_one_call_at_a_time(self):
        transport = FakeTransport(search_answer(0))
        self.assertTrue(umamoe_client.CALL_LOCK.acquire(blocking=False))
        try:
            with self.assertRaises(UmamoeError) as caught:
                self.make(transport).search({})
        finally:
            umamoe_client.CALL_LOCK.release()
        self.assertEqual(caught.exception.kind, "busy")
        self.assertEqual(transport.requests, [])
        self.make(transport).search({})

    def test_no_retry_after_failure(self):
        transport = FakeTransport(TransportError("x"))
        with self.assertRaises(UmamoeError) as caught:
            self.make(transport).search({})
        self.assertEqual(caught.exception.kind, "unreachable")
        self.assertEqual(len(transport.requests), 1)
        state = self.conn().execute("SELECT last_error FROM watch_schedule WHERE task = ?",
                                    (UsageGuard.TASK,)).fetchone()
        self.assertEqual(state[0], "network")


class KeyTestTest(GuardTestCase):
    def test_outcomes(self):
        cases = [
            (search_answer(1), "ok", "acceptée"),
            (Response(401), "refused", "refusé"),
            (Response(403), "refused", "refusé"),
            (Response(429, {"Retry-After": "60"}), "limited", "attendre"),
            (TransportError("x"), "unreachable", "injoignable"),
            (Response(500), "error", "500"),
            (Response(200, {}, b"<html>"), "error", "illisible"),
        ]
        for i, (answer, outcome, words) in enumerate(cases):
            with self.subTest(outcome=outcome, i=i):
                self.conn().execute("DELETE FROM watch_schedule")
                transport = FakeTransport(answer)
                result = self.make(transport, now=T0 + timedelta(minutes=5 * i)).test_key()
                self.assertEqual(result["outcome"], outcome)
                self.assertIn(words, result["message"])
                self.assertNotIn(KEY, json.dumps(result))
                self.assertEqual(len(transport.requests), 1)
                url = transport.requests[0]["url"]
                self.assertIn("limit=1", url)
                self.assertNotIn(KEY, url)

    def test_cap_reported_without_call(self):
        transport = FakeTransport()
        with db.transaction(self.db_path) as conn:
            http.log_call(conn, "uma.moe", "/api/v3/search", 200, 5, T0 - timedelta(seconds=5))
        result = self.make(transport, per_minute=1).test_key()
        self.assertEqual(result["outcome"], "cap")
        self.assertEqual(transport.requests, [])


class ParentSearchSettingsTest(DbTestCase):
    def setUp(self):
        super().setUp()
        umamoe_client.QUOTA.reset()
        self.addCleanup(umamoe_client.QUOTA.reset)
        env = mock.patch.dict(os.environ, NO_KEY_ENV)
        env.start()
        self.addCleanup(env.stop)

    def call(self, args, transport):
        tool = TOOLS["parent_search"]
        with mock.patch.object(umamoe_tools, "TRANSPORT", transport):
            with db.transaction(self.db_path, write=tool.write) as conn:
                return tool.handler(ToolContext(conn, self.account_id, db_path=self.db_path), args)

    def test_missing_key_is_a_clear_error(self):
        with self.assertRaises(ToolError) as caught:
            self.call({}, FakeTransport())
        self.assertIn("Administration > Réglages", str(caught.exception))

    def test_key_from_administration(self):
        store.write_secret(self.data_dir, "umamoe_api_key", KEY, env={})
        transport = FakeTransport(search_answer(2))
        with self.assertLogs("paddock", level="DEBUG") as logs:
            result = self.call({"main_parent_id": [1001]}, transport)
            logging.getLogger("paddock").info("fin")
        self.assertEqual(transport.requests[0]["headers"]["X-API-Key"], KEY)
        self.assertEqual(result["source"]["status"], "guide")
        self.assertIn("requested_at", result)
        self.assertEqual(result["quota"]["max_per_day"], store.FIELDS["umamoe_max_per_day"].default)
        self.assertEqual(result["quota"]["remaining_today"], store.FIELDS["umamoe_max_per_day"].default - 1)
        self.assertNotIn(KEY, json.dumps(result))
        self.assertNotIn(KEY, "\n".join(logs.output))
        self.assertEqual(len(self.conn().execute("SELECT * FROM outbound_calls").fetchall()), 1)

    def test_disabled_by_administration(self):
        store.write_secret(self.data_dir, "umamoe_api_key", KEY, env={})
        store.update(self.data_dir, {"umamoe_search_enabled": False}, env={})
        transport = FakeTransport()
        with self.assertRaises(ToolError) as caught:
            self.call({}, transport)
        self.assertIn("coupée", str(caught.exception))
        self.assertIn("Administration > Réglages", str(caught.exception))
        self.assertEqual(transport.requests, [])

    def test_admin_caps_apply_to_the_tool(self):
        store.write_secret(self.data_dir, "umamoe_api_key", KEY, env={})
        store.update(self.data_dir, {"umamoe_max_per_minute": 1}, env={})
        transport = FakeTransport(search_answer(1), search_answer(1))
        self.call({}, transport)
        with self.assertRaises(ToolError) as caught:
            self.call({}, transport)
        self.assertIn("minute", str(caught.exception))
        self.assertEqual(len(transport.requests), 1)

    def test_environment_key_wins(self):
        store.write_secret(self.data_dir, "umamoe_api_key", KEY, env={})
        transport = FakeTransport(search_answer(1))
        with mock.patch.dict(os.environ, {"PADDOCK_UMAMOE_API_KEY": "cle-du-serveur-42"}):
            self.call({}, transport)
        self.assertEqual(transport.requests[0]["headers"]["X-API-Key"], "cle-du-serveur-42")
