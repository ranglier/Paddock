"""Client de l'API de uma.moe et outil parent_search (faux transport, aucun appel réseau)."""

from __future__ import annotations

import json
import logging
import os
from datetime import datetime, timedelta, timezone
from unittest import mock
from urllib.parse import parse_qs, urlsplit

from paddock.core import db
from paddock.core.toolkit import TOOLS, ToolContext, ToolError
from paddock.umamoe import client as umamoe_client, tools as umamoe_tools
from paddock.umamoe.client import HourlyQuota, UmamoeClient, UmamoeError
from paddock.watch.http import Response, TransportError
from tests.support import DbTestCase
from tests.test_watch_versions import FakeTransport

KEY = "cle-factice-0123456789"
T0 = datetime(2026, 12, 1, 3, 0, tzinfo=timezone.utc)


def search_answer(n=2, status=200, headers=None):
    items = [{
        "account_id": f"10000000{i}", "trainer_name": f"Prêteur {i}", "follower_num": 3,
        "borrow_view_count": 1, "borrow_copy_count": 0, "last_updated": "2026-11-30T00:00:00Z",
        "inheritance": {"inheritance_id": i, "account_id": f"10000000{i}", "main_parent_id": 1001,
                        "parent_left_id": 1002, "parent_right_id": 1003, "parent_rank": 1, "parent_rarity": 3,
                        "blue_sparks": [10], "pink_sparks": [20], "green_sparks": [], "white_sparks": [30, 31],
                        "win_count": 5, "white_count": 2, "main_blue_factors": 3, "main_pink_factors": 1,
                        "main_green_factors": 0, "main_white_factors": [30], "main_white_count": 1,
                        "affinity_score": 120},
        "support_card": {"account_id": f"10000000{i}", "support_card_id": 30001, "limit_break_count": 4,
                         "experience": 0},
    } for i in range(n)]
    body = json.dumps({"items": items, "total": str(n), "page": 0, "limit": 20, "total_pages": 1}).encode()
    return Response(status=status, headers=headers or {}, body=body)


class ClientTest(DbTestCase):
    def make(self, transport, quota=None, journal=None):
        return UmamoeClient(KEY, transport, quota or HourlyQuota(), journal=journal, clock=lambda: T0)

    def test_search_request(self):
        transport = FakeTransport(search_answer())
        result = self.make(transport).search({"main_parent_id": [1001, 1002], "blue_sparks_9star": True,
                                              "search_type": "inheritance", "limit": 5})
        self.assertEqual(len(result["items"]), 2)
        request = transport.requests[0]
        parts = urlsplit(request["url"])
        self.assertEqual((parts.scheme, parts.netloc, parts.path), ("https", "uma.moe", "/api/v3/search"))
        query = parse_qs(parts.query)
        self.assertEqual(query["main_parent_id"], ["1001", "1002"])
        self.assertEqual(query["blue_sparks_9star"], ["true"])
        self.assertEqual(request["headers"]["X-API-Key"], KEY)
        self.assertNotIn(KEY, request["url"])
        self.assertTrue(request["headers"]["User-Agent"].startswith("Paddock/"))
        self.assertLessEqual(request["timeout"], 15)

    def test_unknown_or_invalid_parameter_refused(self):
        transport = FakeTransport()
        with self.assertRaises(UmamoeError):
            self.make(transport).search({"viewer_id": 1})
        with self.assertRaises(UmamoeError):
            self.make(transport).search({"search_type": "everything"})
        with self.assertRaises(UmamoeError):
            self.make(transport).search({"limit": 500})
        with self.assertRaises(UmamoeError):
            self.make(transport).search({"main_parent_id": ["abc"]})
        self.assertEqual(transport.requests, [])

    def test_count_uses_documented_parameters_only(self):
        transport = FakeTransport(Response(200, {}, b'{"count": 42}'))
        self.assertEqual(self.make(transport).count({"search_type": "inheritance"}), 42)
        self.assertEqual(urlsplit(transport.requests[0]["url"]).path, "/api/v3/count")
        with self.assertRaises(UmamoeError):
            self.make(FakeTransport()).count({"main_parent_id": [1]})

    def test_hourly_cap(self):
        quota = HourlyQuota()
        transport = FakeTransport(*[search_answer(0) for _ in range(umamoe_client.MAX_CALLS_PER_HOUR)])
        api = self.make(transport, quota)
        for _ in range(umamoe_client.MAX_CALLS_PER_HOUR):
            api.search({})
        with self.assertRaises(UmamoeError) as caught:
            api.search({})
        self.assertIn("plafond", str(caught.exception).lower())
        self.assertEqual(len(transport.requests), umamoe_client.MAX_CALLS_PER_HOUR)
        later = UmamoeClient(KEY, FakeTransport(search_answer(0)), quota, clock=lambda: T0 + timedelta(hours=1))
        later.search({})

    def test_per_account_cap(self):
        """Revue de sécurité, B5 : un compte ne peut pas épuiser seul le plafond de l'instance."""
        quota = HourlyQuota()
        per = umamoe_client.MAX_CALLS_PER_ACCOUNT_PER_HOUR
        self.assertLess(per, umamoe_client.MAX_CALLS_PER_HOUR)
        transport = FakeTransport(*[search_answer(0) for _ in range(per + 1)])
        alice = UmamoeClient(KEY, transport, quota, clock=lambda: T0, account_id=1)
        for _ in range(per):
            alice.search({})
        with self.assertRaises(UmamoeError) as caught:
            alice.search({})
        self.assertIn("ce compte", str(caught.exception))
        self.assertEqual(quota.remaining(T0, 1), 0)
        self.assertEqual(quota.remaining(T0, 2), per)
        bob = UmamoeClient(KEY, transport, quota, clock=lambda: T0, account_id=2)
        bob.search({})
        self.assertEqual(len(transport.requests), per + 1)

    def test_429_stops_until_retry_after(self):
        quota = HourlyQuota()
        transport = FakeTransport(Response(429, {"Retry-After": "600"}))
        with self.assertRaises(UmamoeError):
            self.make(transport, quota).search({})
        with self.assertRaises(UmamoeError) as caught:
            self.make(transport, quota).search({})
        self.assertIn("suspendue", str(caught.exception))
        self.assertEqual(len(transport.requests), 1)
        later = UmamoeClient(KEY, FakeTransport(search_answer(0)), quota,
                             clock=lambda: T0 + timedelta(minutes=11))
        later.search({})

    def test_429_without_retry_after_blocks_one_hour(self):
        quota = HourlyQuota()
        with self.assertRaises(UmamoeError):
            self.make(FakeTransport(Response(429)), quota).search({})
        self.assertEqual(quota.blocked_until, T0 + timedelta(hours=1))

    def test_key_never_in_errors_journal_or_repr(self):
        journal: list[tuple] = []
        failures = [TransportError(f"échec {KEY}"), Response(500, {}, KEY.encode()), Response(403, {}, b""),
                    Response(200, {}, b"<html>" + KEY.encode())]
        for failure in failures:
            api = self.make(FakeTransport(failure), journal=lambda *a: journal.append(a))
            with self.assertRaises(UmamoeError) as caught:
                api.search({})
            self.assertNotIn(KEY, str(caught.exception))
            self.assertNotIn(KEY, repr(caught.exception))
        self.assertNotIn(KEY, repr(journal))
        self.assertEqual({entry[1] for entry in journal}, {"/api/v3/search"})
        self.assertNotIn(KEY, repr(self.make(FakeTransport())))

    def test_invalid_key_refused(self):
        with self.assertRaises(ValueError):
            UmamoeClient("cle avec\nretour", FakeTransport(), HourlyQuota())

    def test_load_api_key(self):
        key_file = self.data_dir / "umamoe.key"
        key_file.write_text(KEY + "\n", encoding="utf-8")
        self.assertEqual(umamoe_client.load_api_key({"PADDOCK_UMAMOE_API_KEY_FILE": str(key_file)}), KEY)
        self.assertEqual(umamoe_client.load_api_key({"PADDOCK_UMAMOE_API_KEY": KEY}), KEY)
        self.assertIsNone(umamoe_client.load_api_key({}))
        self.assertIsNone(umamoe_client.load_api_key({"PADDOCK_UMAMOE_API_KEY_FILE": str(self.data_dir / "x")}))


class ParentSearchToolTest(DbTestCase):
    def setUp(self):
        super().setUp()
        umamoe_client.QUOTA.reset()
        self.addCleanup(umamoe_client.QUOTA.reset)

    def call(self, args, transport, env=None):
        env = {"PADDOCK_UMAMOE_API_KEY": KEY} if env is None else env
        tool = TOOLS["parent_search"]
        with mock.patch.dict(os.environ, env, clear=False), \
                mock.patch.object(umamoe_tools, "TRANSPORT", transport):
            if not env:
                os.environ.pop("PADDOCK_UMAMOE_API_KEY", None)
                os.environ.pop("PADDOCK_UMAMOE_API_KEY_FILE", None)
            with db.transaction(self.db_path, write=tool.write) as conn:
                return tool.handler(ToolContext(conn, self.account_id, db_path=self.db_path), args)

    def test_registered_read_only(self):
        self.assertFalse(TOOLS["parent_search"].write)
        properties = TOOLS["parent_search"].input_schema["properties"]
        self.assertNotIn("trainer_id", properties)
        self.assertNotIn("trainer_name", properties)

    def test_not_configured(self):
        transport = FakeTransport()
        with self.assertRaises(ToolError) as caught:
            self.call({}, transport, env={})
        self.assertIn("non configurée", str(caught.exception))
        self.assertIn("Administration > Réglages", str(caught.exception))
        self.assertEqual(transport.requests, [])

    def test_results_bounded_with_source_and_date(self):
        transport = FakeTransport(search_answer(30))
        with self.assertLogs("paddock", level="INFO") as logs:
            result = self.call({"main_parent_id": [1001], "limit": 50}, transport)
            logging.getLogger("paddock").info("fin de l'appel")  # assertLogs exige au moins une ligne
        self.assertTrue(result["configured"])
        self.assertEqual(parse_qs(urlsplit(transport.requests[0]["url"]).query)["limit"],
                         [str(umamoe_tools.MAX_RESULTS)])
        self.assertLessEqual(len(result["items"]), umamoe_tools.MAX_RESULTS)
        self.assertTrue(result["truncated"])
        self.assertTrue(result["source"]["url"].startswith("https://uma.moe/api/v3/search?"))
        self.assertNotIn(KEY, json.dumps(result))
        self.assertIn("requested_at", result)
        item = result["items"][0]
        self.assertEqual(item["trainer_id"], "100000000")
        self.assertEqual(item["inheritance"]["main_parent_id"], 1001)
        self.assertNotIn(KEY, "\n".join(logs.output))
        rows = self.conn().execute("SELECT service, route, status FROM outbound_calls").fetchall()
        self.assertEqual([tuple(r) for r in rows], [("uma.moe", "/api/v3/search", 200)])

    def test_error_reported_without_key(self):
        transport = FakeTransport(TransportError(KEY))
        with self.assertRaises(ToolError) as caught:
            self.call({}, transport)
        self.assertNotIn(KEY, str(caught.exception))
        row = self.conn().execute("SELECT * FROM outbound_calls").fetchone()
        self.assertNotIn(KEY, repr(tuple(row)))

    def test_trainer_filters_refused(self):
        with self.assertRaises(ToolError):
            self.call({"trainer_id": "123456789"}, FakeTransport())
