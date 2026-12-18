"""Outil cm_data : CM Data de uma.moe (manifest et résumé d'un snapshot), lus par le client existant, gardés en
cache commun à l'instance. Réponses factices inventées ; faux transport, aucun appel réseau."""

from __future__ import annotations

import gzip
import json
import logging
import os
from datetime import timedelta
from unittest import mock

from paddock.core import db
from paddock.core.toolkit import TOOLS, ToolContext, ToolError
from paddock.knowledge.fetch import TooLarge
from paddock.settings import store
from paddock.umamoe import client as umamoe_client, cm_data
from paddock.umamoe.client import HourlyQuota, UsageGuard
from paddock.watch import http
from paddock.watch.http import Response, TransportError
from tests.support import DbTestCase
from tests.test_umamoe_client import KEY, T0
from tests.test_watch_versions import FakeTransport

NO_KEY_ENV = {"PADDOCK_UMAMOE_API_KEY": "", "PADDOCK_UMAMOE_API_KEY_FILE": ""}
CURRENT = "cm99-2026-11-30"
PREVIOUS = "cm99-2026-11-29"
PAST = "cm98-2026-10-20"


def snapshot(snapshot_id, cm_id, day):
    return {"schemaVersion": 1, "snapshotId": snapshot_id, "cmId": cm_id, "label": f"{cm_id.upper()} · {day}",
            "raceInstanceId": 990001, "sourceSha256": "0" * 64, "engineSha256": "",
            "meta": {"course": f"{cm_id.upper()} · Piste factice 2,000 m · Turf", "window": day,
                     "capturedThrough": day, "conditions": "Bon terrain · Factice", "courseSurface": "Turf",
                     "courseDistance": "Medium", "evaluatedTeams": 12, "evaluatedOwners": 10,
                     "populationOwners": 10, "populationRaces": 1000}}


def manifest_body(snapshots=None):
    if snapshots is None:
        snapshots = [snapshot(CURRENT, "cm99", "2026-11-30"), snapshot(PREVIOUS, "cm99", "2026-11-29"),
                     snapshot(PAST, "cm98", "2026-10-20")]
    return {"schemaVersion": 1, "snapshots": snapshots}


def answer(body, status=200, headers=None):
    raw = body if isinstance(body, bytes) else json.dumps(body).encode()
    return Response(status, headers or {"Content-Type": "application/json"}, raw)


def rate(value, low=None, high=None):
    return {"pop": value, "winShare": value, "individual": value / 2, "individualCI": [low or 0, high or 1],
            "team": value, "teamCI": [0, 1], "teamPop": value, "owners": 4, "runners": 5}


def summary_body(snapshot_id=CURRENT, **changes):
    styles = [{"style": s, "key": f"s:{s}", "name": f"Style {s}", **rate(p)}
              for s, p in zip(range(1, 7), (0.3, 0.3, 0.2, 0.1, 0.05, 0.05), strict=True)]
    pairs = [
        {"key": "900101:1", "card": 900101, "chara": 9001, "style": 1, "name": "Uma Factice A", "outfit": "Tenue A",
         "stylePop": 0.8, **rate(0.5)},
        {"key": "900101:2", "card": 900101, "chara": 9001, "style": 2, "name": "Uma Factice A", "outfit": "Tenue A",
         "stylePop": 0.4, **rate(0.3)},
        {"key": "900201:6", "card": 900201, "chara": 9002, "style": 6, "name": "Uma Factice B", "outfit": "Tenue B",
         "stylePop": 1.0, **rate(0.2)},
    ]
    body = {
        "snapshotId": snapshot_id,
        "meta": {**snapshot(snapshot_id, "cm99", "2026-11-30")["meta"], "cumulativeSimulations": 1000,
                 "debufferThreshold": 100, "analysisCorpus": "owner-weighted-competitive-mixture"},
        "cards": {"900101": {"chara": 9001, "name": "Uma Factice A", "outfit": "Tenue A"},
                  "900201": {"chara": 9002, "name": "Uma Factice B", "outfit": "Tenue B"}},
        "styles": styles,
        "pairs": pairs,
        "archetypes": [{"key": "1-2-6", "name": "Front / Pace / Debuffer", "teamPop": 1.0, "team": 0.4,
                        "teamCI": [0.39, 0.41], "owners": 3, "teamExposures": 100, "teamWins": 40}],
        "saturation": {}, "fieldSaturation": {}, "rooms": {"rows": [], "average": [], "noDisplayedFront": 0},
    }
    body.update(changes)
    return body


class ParserTest(DbTestCase):
    def test_manifest_fields_and_missing_ones(self):
        bare = {"snapshotId": "cm97-2026-09-01"}
        parsed = cm_data.parse_manifest(manifest_body([snapshot(CURRENT, "cm99", "2026-11-30"), bare]))
        first, second = parsed["snapshots"]
        self.assertEqual(first["snapshot_id"], CURRENT)
        self.assertEqual(first["cm_id"], "cm99")
        self.assertEqual(first["course"], "CM99 · Piste factice 2,000 m · Turf")
        self.assertEqual(first["captured_through"], "2026-11-30")
        self.assertEqual(first["evaluated_owners"], 10)
        self.assertEqual(second["snapshot_id"], "cm97-2026-09-01")
        self.assertIsNone(second["cm_id"])
        self.assertIsNone(second["course"])

    def test_manifest_structure_required(self):
        for body in ({}, [], {"snapshots": {}}, {"snapshots": [{"label": "sans identifiant"}]}, "texte"):
            with self.subTest(body=body):
                with self.assertRaises(cm_data.ShapeError):
                    cm_data.parse_manifest(body)

    def test_manifest_drops_invalid_ids_with_warning(self):
        parsed = cm_data.parse_manifest(manifest_body([snapshot(CURRENT, "cm99", "2026-11-30"),
                                                       {"snapshotId": "../../etc"}]))
        self.assertEqual([s["snapshot_id"] for s in parsed["snapshots"]], [CURRENT])
        self.assertTrue(parsed["warnings"])

    def test_summary_fields_in_source_order(self):
        parsed = cm_data.parse_summary(summary_body(), CURRENT)
        self.assertEqual([s["style"] for s in parsed["styles"]], [1, 2, 3, 4, 5, 6])
        self.assertEqual(parsed["styles"][5]["style_key"], "debuffer")
        self.assertEqual(parsed["styles"][0]["field_share"], 0.3)
        self.assertEqual(parsed["styles"][0]["win_rate_ci"], [0, 1])
        self.assertEqual([(u["card_id"], u["style"]) for u in parsed["umas"]],
                         [(900101, 1), (900101, 2), (900201, 6)])
        self.assertEqual(parsed["umas"][0]["share_within_style"], 0.8)
        self.assertEqual(parsed["meta"]["evaluated_owners"], 10)
        self.assertEqual(parsed["meta"]["analysis_corpus"], "owner-weighted-competitive-mixture")
        self.assertEqual(parsed["compositions"][0]["key"], "1-2-6")
        self.assertEqual(parsed["warnings"], [])

    def test_summary_missing_fields_are_null(self):
        body = summary_body(pairs=[{"card": 900101, "style": 1}], meta=None)
        parsed = cm_data.parse_summary(body, CURRENT)
        self.assertIsNone(parsed["umas"][0]["win_rate"])
        self.assertIsNone(parsed["umas"][0]["chara_id"])
        self.assertEqual(parsed["umas"][0]["name"], "Uma Factice A")  # repris de cards
        self.assertIsNone(parsed["meta"]["evaluated_owners"])

    def test_summary_structure_required(self):
        cases = [summary_body(snapshot_id=PREVIOUS), summary_body(styles=None), summary_body(pairs={}),
                 {"snapshotId": CURRENT}, []]
        for body in cases:
            with self.subTest(body=str(body)[:60]):
                with self.assertRaises(cm_data.ShapeError):
                    cm_data.parse_summary(body, CURRENT)

    def test_incoherent_values_are_flagged(self):
        styles = summary_body()["styles"]
        styles[0] = {**styles[0], "pop": 1.7, "individual": -0.2}
        parsed = cm_data.parse_summary(summary_body(styles=styles), CURRENT)
        self.assertIsNone(parsed["styles"][0]["field_share"])
        self.assertIsNone(parsed["styles"][0]["win_rate"])
        self.assertTrue(any("hors de [0, 1]" in w for w in parsed["warnings"]))
        shifted = [{**s, "pop": 0.5} for s in summary_body()["styles"]]
        parsed = cm_data.parse_summary(summary_body(styles=shifted), CURRENT)
        self.assertTrue(any("somme" in w for w in parsed["warnings"]))

    def test_empty_summary_is_flagged(self):
        parsed = cm_data.parse_summary(summary_body(styles=[], pairs=[]), CURRENT)
        self.assertTrue(any("vide" in w for w in parsed["warnings"]))


class CmDataTestCase(DbTestCase):
    def setUp(self):
        super().setUp()
        umamoe_client.QUOTA.reset()
        self.addCleanup(umamoe_client.QUOTA.reset)
        env = mock.patch.dict(os.environ, NO_KEY_ENV)
        env.start()
        self.addCleanup(env.stop)
        store.write_secret(self.data_dir, "umamoe_api_key", KEY, env={})
        self.quota = HourlyQuota(1000, 1000)
        self.now = T0

    def consult(self, args, transport, account=None, is_admin=False, now=None):
        return cm_data.consult(self.db_path, account or self.account_id, args, is_admin=is_admin,
                               transport=transport, quota=self.quota, clock=lambda: now or self.now)

    def calls(self):
        return [tuple(r) for r in self.conn().execute("SELECT route, status, error FROM outbound_calls")]

    def cached(self):
        return [tuple(r) for r in self.conn().execute("SELECT dataset, payload_json FROM umamoe_cm_data")]


class ListTest(CmDataTestCase):
    def test_list_reads_manifest_once_then_cache(self):
        transport = FakeTransport(answer(manifest_body()))
        result = self.consult({}, transport)
        self.assertEqual(transport.requests[0]["url"], "https://uma.moe/api/simdata/manifest")
        self.assertEqual(transport.requests[0]["headers"]["X-API-Key"], KEY)
        self.assertEqual([s["snapshot_id"] for s in result["items"]], [CURRENT, PREVIOUS, PAST])
        self.assertEqual(result["total"], 3)
        self.assertEqual({c["cm_id"]: c["latest_snapshot_id"] for c in result["cms"]},
                         {"cm99": CURRENT, "cm98": PAST})
        self.assertFalse(result["source"]["from_cache"])
        self.assertEqual(result["source"]["status"], "guide")
        self.assertIn("Room Match", result["warning"])
        again = self.consult({}, transport, now=T0 + timedelta(hours=11))
        self.assertTrue(again["source"]["from_cache"])
        self.assertEqual(again["source"]["fetched_at"], http.iso(T0))
        self.assertEqual(len(transport.requests), 1)
        self.assertEqual(self.calls(), [("/api/simdata/manifest", 200, None)])

    def test_manifest_expires_after_twelve_hours(self):
        transport = FakeTransport(answer(manifest_body()), answer(manifest_body()))
        self.consult({}, transport)
        result = self.consult({}, transport, now=T0 + timedelta(hours=12, minutes=1))
        self.assertFalse(result["source"]["from_cache"])
        self.assertEqual(len(transport.requests), 2)

    def test_list_is_bounded(self):
        many = [snapshot(f"cm99-2026-10-{d:02d}", "cm99", f"2026-10-{d:02d}") for d in range(1, 31)]
        transport = FakeTransport(answer(manifest_body(many)))
        result = self.consult({"limit": 5, "offset": 2}, transport)
        self.assertEqual(len(result["items"]), 5)
        self.assertEqual(result["items"][0]["snapshot_id"], "cm99-2026-10-03")
        self.assertEqual(result["total"], 30)

    def test_empty_manifest_signalled_not_cached(self):
        transport = FakeTransport(answer(manifest_body([])))
        result = self.consult({}, transport)
        self.assertEqual(result["items"], [])
        self.assertTrue(any("vide" in w for w in result["warnings"]))
        self.assertEqual(self.cached(), [])


class DetailTest(CmDataTestCase):
    def test_detail_by_snapshot(self):
        transport = FakeTransport(answer(summary_body()))
        result = self.consult({"snapshot_id": CURRENT}, transport)
        self.assertEqual(transport.requests[0]["url"],
                         f"https://uma.moe/api/simdata/snapshots/{CURRENT}/summary")
        self.assertEqual(result["snapshot_id"], CURRENT)
        self.assertEqual(len(result["styles"]), 6)
        self.assertEqual(result["umas"]["total"], 3)
        self.assertEqual(result["meta"]["captured_through"], "2026-11-30")
        self.assertEqual(result["source"]["status"], "guide")
        self.assertIn("simul", result["warning"])
        self.assertEqual(self.calls(), [("/api/simdata/snapshots/{snapshot_id}/summary", 200, None)])

    def test_detail_by_cm_id_uses_latest_snapshot(self):
        transport = FakeTransport(answer(manifest_body()), answer(summary_body()))
        result = self.consult({"cm_id": "cm99"}, transport)
        self.assertEqual(result["snapshot_id"], CURRENT)
        self.assertEqual(len(transport.requests), 2)
        with self.assertRaises(ToolError):
            self.consult({"cm_id": "cm12"}, transport)
        self.assertEqual(len(transport.requests), 2)

    def test_filters_and_pagination(self):
        transport = FakeTransport(answer(summary_body()))
        result = self.consult({"snapshot_id": CURRENT, "style": 6}, transport)
        self.assertEqual([u["card_id"] for u in result["umas"]["items"]], [900201])
        result = self.consult({"snapshot_id": CURRENT, "card_id": 900101, "limit": 1, "offset": 1}, transport)
        self.assertEqual(result["umas"]["total"], 2)
        self.assertEqual([u["style"] for u in result["umas"]["items"]], [2])
        self.assertEqual(len(transport.requests), 1)

    def test_invalid_arguments_rejected_without_call(self):
        transport = FakeTransport()
        for args in ({"snapshot_id": "../manifest"}, {"snapshot_id": CURRENT, "style": 9},
                     {"snapshot_id": CURRENT, "cm_id": "cm99"}, {"unknown": 1}, {"snapshot_id": "x" * 200}):
            with self.subTest(args=args):
                with self.assertRaises(ToolError):
                    self.consult(args, transport)
        self.assertEqual(transport.requests, [])

    def test_superseded_snapshot_kept_longer(self):
        store.update(self.data_dir, {"umamoe_max_per_minute": 5}, env={})
        transport = FakeTransport(answer(manifest_body()), answer(summary_body(PREVIOUS)), answer(summary_body()))
        self.consult({}, transport)
        self.consult({"snapshot_id": PREVIOUS}, transport)
        self.consult({"snapshot_id": CURRENT}, transport)
        later = T0 + timedelta(days=2)
        self.assertTrue(self.consult({"snapshot_id": PREVIOUS}, transport, now=later)["source"]["from_cache"])
        transport.answers.append(answer(summary_body()))
        self.assertFalse(self.consult({"snapshot_id": CURRENT}, transport, now=later)["source"]["from_cache"])
        self.assertEqual(len(transport.requests), 4)

    def test_refresh_forces_a_call(self):
        transport = FakeTransport(answer(summary_body()), answer(summary_body()))
        self.consult({"snapshot_id": CURRENT}, transport)
        result = self.consult({"snapshot_id": CURRENT, "refresh": True}, transport,
                              now=T0 + timedelta(minutes=5))
        self.assertFalse(result["source"]["from_cache"])
        self.assertEqual(result["source"]["fetched_at"], http.iso(T0 + timedelta(minutes=5)))
        self.assertEqual(len(transport.requests), 2)

    def test_gzip_body_is_read(self):
        transport = FakeTransport(answer(gzip.compress(json.dumps(summary_body()).encode())))
        self.assertEqual(self.consult({"snapshot_id": CURRENT}, transport)["umas"]["total"], 3)


class GuardrailTest(CmDataTestCase):
    def test_caps_reached_no_call(self):
        store.update(self.data_dir, {"umamoe_max_per_minute": 1}, env={})
        transport = FakeTransport(answer(manifest_body()))
        self.consult({}, transport)
        with self.assertRaises(ToolError) as caught:
            self.consult({"snapshot_id": CURRENT}, transport, now=T0 + timedelta(seconds=10))
        self.assertIn("minute", str(caught.exception))
        self.assertEqual(len(transport.requests), 1)

    def test_simdata_calls_count_in_daily_cap(self):
        with db.transaction(self.db_path) as conn:
            for i in range(3):
                http.log_call(conn, "uma.moe", "/api/simdata/manifest", 200, 5, T0 - timedelta(hours=i + 1))
        usage = UsageGuard(self.db_path, 30, 2).usage(T0)
        self.assertEqual(usage["last_24h"], 3)
        store.update(self.data_dir, {"umamoe_max_per_day": 3}, env={})
        transport = FakeTransport()
        with self.assertRaises(ToolError) as caught:
            self.consult({}, transport)
        self.assertIn("24 h", str(caught.exception))
        self.assertEqual(transport.requests, [])

    def test_switch_off(self):
        store.update(self.data_dir, {"umamoe_search_enabled": False}, env={})
        transport = FakeTransport()
        with self.assertRaises(ToolError) as caught:
            self.consult({}, transport)
        self.assertIn("Administration > Réglages", str(caught.exception))
        self.assertEqual(transport.requests, [])

    def test_missing_key(self):
        store.erase_secret(self.data_dir, "umamoe_api_key", env={})
        transport = FakeTransport()
        with self.assertRaises(ToolError) as caught:
            self.consult({}, transport)
        self.assertIn("clé", str(caught.exception))
        self.assertEqual(transport.requests, [])

    def test_refused_key(self):
        for status in (401, 403):
            with self.subTest(status=status):
                transport = FakeTransport(answer(b"", status))
                with self.assertRaises(ToolError) as caught:
                    self.consult({}, transport, now=T0 + timedelta(minutes=status))
                self.assertIn("refusé la clé", str(caught.exception))
                self.assertNotIn(KEY, str(caught.exception))
        self.assertEqual(self.cached(), [])

    def test_429_retry_after_respected(self):
        transport = FakeTransport(answer(b"", 429, {"Retry-After": "900"}))
        with self.assertRaises(ToolError) as caught:
            self.consult({}, transport)
        self.assertIn("attendre", str(caught.exception))
        with self.assertRaises(ToolError):
            self.consult({}, transport, now=T0 + timedelta(minutes=14))
        self.assertEqual(len(transport.requests), 1)
        self.quota = HourlyQuota(1000, 1000)  # l'arrêt gardé en base suffit, même après redémarrage
        transport.answers.append(answer(manifest_body()))
        self.consult({}, transport, now=T0 + timedelta(minutes=16))
        self.assertEqual(len(transport.requests), 2)

    def test_unexpected_shape_is_an_error_and_not_cached(self):
        for i, body in enumerate(({"items": []}, b"<html>", summary_body(snapshot_id=PREVIOUS))):
            with self.subTest(i=i):
                transport = FakeTransport(answer(body))
                with self.assertRaises(ToolError) as caught:
                    self.consult({"snapshot_id": CURRENT}, transport, now=T0 + timedelta(minutes=i))
                self.assertNotIn("aucune donnée", str(caught.exception))
                self.assertEqual(self.cached(), [])

    def test_too_large(self):
        big = answer(b"{" + b" " * (cm_data.MAX_BYTES + 1) + b"}")
        for i, response in enumerate((big, TooLarge("trop gros"))):
            with self.subTest(i=i):
                transport = FakeTransport(response)
                with self.assertRaises(ToolError) as caught:
                    self.consult({}, transport, now=T0 + timedelta(minutes=i))
                self.assertIn("volumineuse", str(caught.exception))
        self.assertEqual(self.cached(), [])

    def test_stale_cache_served_when_call_fails(self):
        transport = FakeTransport(answer(manifest_body()), TransportError("x"))
        self.consult({}, transport)
        result = self.consult({}, transport, now=T0 + timedelta(hours=13))
        self.assertTrue(result["source"]["from_cache"])
        self.assertTrue(result["source"]["stale"])
        self.assertIn("injoignable", result["source"]["fetch_error"])

    def test_cache_shared_by_the_instance(self):
        other = self.add_account("autre")
        transport = FakeTransport(answer(summary_body()))
        self.consult({"snapshot_id": CURRENT}, transport)
        result = self.consult({"snapshot_id": CURRENT}, transport, account=other)
        self.assertTrue(result["source"]["from_cache"])
        self.assertEqual(len(transport.requests), 1)
        columns = [r[1] for r in self.conn().execute("PRAGMA table_info(umamoe_cm_data)")]
        self.assertNotIn("account_id", columns)
        self.assertNotIn("jules", json.dumps(self.cached()))

    def test_key_never_in_journal_cache_errors_or_logs(self):
        store.update(self.data_dir, {"umamoe_max_per_minute": 5}, env={})
        transport = FakeTransport(answer(manifest_body()), answer(summary_body()), answer(b"", 403))
        with self.assertLogs("paddock", level="DEBUG") as logs:
            out = [self.consult({}, transport), self.consult({"snapshot_id": CURRENT}, transport)]
            try:
                self.consult({"snapshot_id": PAST}, transport)
            except ToolError as exc:
                out.append(str(exc))
            else:
                self.fail("403 attendu")
            logging.getLogger("paddock").info("fin")
        dump = json.dumps([out, self.cached(), self.calls(), logs.output])
        self.assertNotIn(KEY, dump)
        for request in transport.requests:
            self.assertNotIn(KEY, request["url"])


class DiagnosticTest(CmDataTestCase):
    def test_reserved_to_administrators(self):
        transport = FakeTransport()
        with self.assertRaises(ToolError) as caught:
            self.consult({"diagnostic": True}, transport)
        self.assertIn("administrateur", str(caught.exception))
        self.assertEqual(transport.requests, [])

    def test_shape_without_data(self):
        transport = FakeTransport(answer(summary_body()))
        result = self.consult({"diagnostic": True, "snapshot_id": CURRENT}, transport, is_admin=True)
        diag = result["diagnostic"]
        self.assertEqual(diag["status"], 200)
        self.assertEqual(diag["content_type"], "application/json")
        self.assertGreater(diag["size_bytes"], 100)
        self.assertIn("pairs", diag["top_level_keys"])
        self.assertEqual(diag["shape"]["fields"]["pairs"]["length"], 3)
        self.assertEqual(diag["shape"]["fields"]["styles"]["item"]["fields"]["pop"]["type"], "number")
        dump = json.dumps(result)
        for value in ("Uma Factice", "Tenue A", "900101", "0.3", "Piste factice", CURRENT + "\""):
            self.assertNotIn(value, dump.replace(f"snapshots/{CURRENT}/summary", ""))
        self.assertEqual(self.cached(), [])
        self.assertEqual(self.calls(), [("/api/simdata/snapshots/{snapshot_id}/summary", 200, None)])

    def test_reports_error_status_and_retry_after(self):
        transport = FakeTransport(answer(b"busy", 429, {"Retry-After": "120", "Content-Type": "text/plain"}))
        diag = self.consult({"diagnostic": True}, transport, is_admin=True)["diagnostic"]
        self.assertEqual(diag["status"], 429)
        self.assertEqual(diag["content_type"], "text/plain")
        self.assertEqual(diag["retry_after"], "120")
        self.assertFalse(diag["json"])
        with self.assertRaises(ToolError):
            self.consult({"diagnostic": True}, transport, is_admin=True, now=T0 + timedelta(seconds=60))
        self.assertEqual(len(transport.requests), 1)

    def test_network_failure_reported(self):
        transport = FakeTransport(TransportError("x"))
        diag = self.consult({"diagnostic": True}, transport, is_admin=True)["diagnostic"]
        self.assertIsNone(diag["status"])
        self.assertEqual(diag["error"], "network")


class ToolTest(CmDataTestCase):
    def call(self, args, transport, is_admin=False):
        tool = TOOLS["cm_data"]
        with mock.patch.object(cm_data, "TRANSPORT", transport):
            with db.transaction(self.db_path, write=False) as conn:
                return tool.handler(ToolContext(conn, self.account_id, db_path=self.db_path, is_admin=is_admin),
                                    args)

    def test_registration(self):
        tool = TOOLS["cm_data"]
        self.assertTrue(tool.outbound)
        self.assertFalse(tool.write)
        self.assertFalse(tool.admin_only)
        self.assertEqual(set(tool.input_schema["properties"]),
                         {"snapshot_id", "cm_id", "style", "card_id", "offset", "limit", "refresh", "diagnostic"})

    def test_handler_uses_module_transport(self):
        transport = FakeTransport(answer(manifest_body()))
        result = self.call({}, transport)
        self.assertEqual(result["total"], 3)
        self.assertEqual(len(transport.requests), 1)

    def test_cache_state(self):
        self.call({}, FakeTransport(answer(manifest_body())))
        state = cm_data.cache_state(self.db_path)
        self.assertEqual(state["datasets"], 1)
        self.assertEqual(state["snapshots"], 0)
        self.assertIsNotNone(state["last_fetched_at"])

    def test_settings_screen_state(self):
        from paddock.settings import api as settings_api
        self.call({}, FakeTransport(answer(manifest_body())))
        state = settings_api.state(self.db_path)["umamoe"]["cm_data"]
        self.assertEqual(state["datasets"], 1)
        self.assertIsNotNone(state["last_call_at"])
