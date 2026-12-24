"""Skills d'événements des cartes support (paddock.ref.event_skills) : relevé du jeu de données « support-cards » de
GameTora, rapprochement avec le référentiel, bornes réseau, échéances, alerte, et lecture par les kinds.
JSON factices, identifiants et noms inventés ; aucun test n'appelle le réseau (transports factices)."""

from __future__ import annotations

import json
import sqlite3
import threading
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from unittest import mock

from paddock.core import db
from paddock.core.toolkit import KINDS, ToolContext
from paddock.knowledge import fetch
from paddock.ref import event_skills, pipeline, queries, tools  # noqa: F401  (tools déclare les kinds)
from paddock.ref.importer import import_master
from paddock.settings import store
from paddock.watch import http
from paddock.watch.settings import WatchSettings
from tests.support import DbTestCase
from tests.test_knowledge_fetch import FakeTransport, reply
from tests.test_ref_fixtures import master_data, write_master

NOW = datetime(2026, 12, 24, 18, 0, tzinfo=timezone.utc)
DAY = timedelta(days=1)
DATA_URL = "https://gametora.com/data/umamusume/support-cards.{}.json"
CARDS: list[dict[str, Any]] = [
    # event_skills_en absent : event_skills sert. 299999 : skill inconnu du référentiel ; 290001 en double.
    {"support_id": 30901, "event_skills": [290001, 290005, 290001, 299999]},
    # event_skills_en présent : il remplace event_skills.
    {"support_id": 30902, "event_skills": [290003], "event_skills_en": [290002]},
    # Carte inconnue du référentiel.
    {"support_id": 39999, "event_skills": [290001]},
    # Carte sans skill d'événement.
    {"support_id": 39998, "event_skills": []},
]


def json_reply(data: Any) -> http.Response:
    return reply(200, json.dumps(data), Content_Type="application/json")


def manifest(digest: str = "aaaa1111", **extra: str) -> http.Response:
    return json_reply({"support-cards": digest, "autre": "ffff0000", **extra})


def gametora(cards: Any = None, digest: str = "aaaa1111") -> FakeTransport:
    return FakeTransport(manifest(digest), json_reply(CARDS if cards is None else cards))


def fill(db_path: Path, cards: list[dict[str, Any]] | None = None, now: datetime = NOW) -> None:
    """Relevé factice, pour les tests des autres domaines."""
    result = event_skills.check(db_path, gametora(cards), now, manual=True)
    if result["status"] != "ok":
        raise AssertionError(result)


class EventSkillsTestCase(DbTestCase):
    def setUp(self) -> None:
        super().setUp()
        import_master(self.db_path, write_master(self.data_dir / "master.mdb"))

    def check(self, transport: FakeTransport, now: datetime = NOW, manual: bool = True, **kw: Any) -> dict[str, Any]:
        kw.setdefault("watch_settings", WatchSettings())
        return event_skills.check(self.db_path, transport, now, manual=manual, **kw)

    def rows(self, sql: str) -> list[tuple]:
        return [tuple(r) for r in self.conn().execute(sql)]

    def pairs(self) -> list[tuple]:
        return self.rows("SELECT support_card_id, skill_id, source_field FROM ref_support_card_event_skills "
                         "ORDER BY 1, 2")

    def enable(self) -> None:
        store.update(self.data_dir, {"event_skills_enabled": True})


KEPT = [(30901, 290001, "event_skills"), (30901, 290005, "event_skills"), (30902, 290002, "event_skills_en")]


class CheckTest(EventSkillsTestCase):
    def test_first_read_keeps_only_known_pairs(self) -> None:
        transport = gametora()
        out = self.check(transport)
        self.assertEqual((out["status"], out["kept"], out["discarded"]), ("ok", 3, 2))
        self.assertEqual(self.pairs(), KEPT)
        self.assertEqual([c["url"] for c in transport.calls], [event_skills.MANIFEST_URL,
                                                               DATA_URL.format("aaaa1111")])
        for call in transport.calls:
            self.assertEqual((call["method"], call["body"]), ("GET", None))
            self.assertEqual(set(call["headers"]), {"User-Agent", "Accept"})
            self.assertTrue(call["headers"]["User-Agent"].startswith("Paddock/"))
        state = event_skills.state(self.conn())
        self.assertEqual((state["manifest_hash"], state["kept"], state["discarded"]), ("aaaa1111", 3, 2))
        self.assertEqual((state["read_at"], state["checked_at"]), (http.iso(NOW), http.iso(NOW)))
        self.assertEqual(self.rows("SELECT service, status FROM outbound_calls"), [("gametora", 200)] * 2)

    def test_same_hash_downloads_nothing_more(self) -> None:
        self.check(gametora())
        transport = FakeTransport(manifest())
        out = self.check(transport, NOW + 7 * DAY)
        self.assertEqual((out["status"], len(transport.calls)), ("unchanged", 1))
        self.assertEqual(self.pairs(), KEPT)
        state = event_skills.state(self.conn())
        self.assertEqual((state["read_at"], state["checked_at"]), (http.iso(NOW), http.iso(NOW + 7 * DAY)))

    def test_new_hash_replaces_the_table(self) -> None:
        self.check(gametora())
        out = self.check(gametora([{"support_id": 30902, "event_skills": [290004, 290005, 290006]}], "bbbb2222"),
                         NOW + 7 * DAY)
        self.assertEqual((out["status"], out["kept"], out["discarded"]), ("ok", 3, 0))
        self.assertEqual(self.pairs(), [(30902, s, "event_skills") for s in (290004, 290005, 290006)])

    def test_null_or_empty_list_for_global_counts_as_absent(self) -> None:
        self.check(gametora([{"support_id": 30901, "event_skills": [290001], "event_skills_en": None},
                             {"support_id": 30902, "event_skills": [290003], "event_skills_en": []}]))
        self.assertEqual(self.pairs(), [(30901, 290001, "event_skills"), (30902, 290003, "event_skills")])

    def test_replaced_list_is_kept_aside_and_never_served(self) -> None:
        def aside() -> list[tuple]:
            return self.rows("SELECT support_card_id, skill_id FROM ref_support_card_event_skills_replaced")
        self.check(gametora())
        self.assertEqual(aside(), [(30902, 290003)])
        with db.transaction(self.db_path) as conn:
            event_skills.promote(conn)
        self.assertEqual(self.pairs(), KEPT)
        self.check(gametora([{"support_id": 30901, "event_skills": [290001, 290002, 290003]}], "bbbb2222"), NOW + DAY)
        self.assertEqual(aside(), [])

    def test_new_reader_version_reads_the_same_data_again(self) -> None:
        self.check(gametora())
        with mock.patch.object(event_skills, "READER_VERSION", event_skills.READER_VERSION + 1):
            self.assertEqual(self.check(gametora(), NOW + DAY)["status"], "ok")
            self.assertEqual(self.check(FakeTransport(manifest()), NOW + 2 * DAY)["status"], "unchanged")
        self.assertEqual(self.rows("SELECT reader_version FROM ref_event_skill_reads ORDER BY id"),
                         [(event_skills.READER_VERSION,), (event_skills.READER_VERSION + 1,)])

    def test_pairs_known_after_a_reference_import_come_in_without_any_call(self) -> None:
        self.check(gametora())
        data = master_data()
        data["support_card_data"].append({**data["support_card_data"][1], "id": 39999})
        pipeline.install_master(self.db_path, self.data_dir, write_master(self.data_dir / "new.mdb", data))
        self.assertIn((39999, 290001, "event_skills"), self.pairs())
        state = event_skills.state(self.conn())
        self.assertEqual((state["kept"], state["discarded"]), (4, 1))

    def test_reference_import_survives_a_failure_of_this_table(self) -> None:
        with mock.patch.object(event_skills, "promote", side_effect=sqlite3.OperationalError("panne")):
            with self.assertLogs("paddock.ref", "ERROR"):
                out = pipeline.install_master(self.db_path, self.data_dir, write_master(self.data_dir / "new.mdb"))
        self.assertEqual(out["status"], "imported")
        self.assertTrue((self.data_dir / "reference" / "master.mdb").is_file())

    def test_a_few_unreadable_cards_are_counted_and_skipped(self) -> None:
        cards = [{"support_id": 30901, "event_skills": [290001]}] + [
            {"support_id": 50000 + i, "event_skills": []} for i in range(20)] + [{"support_id": "x"}]
        out = self.check(gametora(cards))
        self.assertEqual((out["status"], out["kept"], out["discarded"]), ("ok", 1, 1))


class FailureTest(EventSkillsTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.check(gametora())
        self.later = NOW + 7 * DAY

    def assert_failed(self, transport: FakeTransport, text: str, calls: int) -> None:
        out = self.check(transport, self.later)
        self.assertEqual(out["status"], "error", out)
        self.assertIn(text, out["message"])
        self.assertEqual(len(transport.calls), calls)   # aucune relance
        self.assertEqual(self.pairs(), KEPT)            # la table précédente reste
        self.assertEqual(event_skills.state(self.conn())["last_error"], out["message"])

    def test_unexpected_answers_keep_the_previous_table(self) -> None:
        good = manifest("bbbb2222")
        cases = {
            "injoignable": (FakeTransport(http.TransportError("x")), 1),
            "volumineu": (FakeTransport(good, fetch.TooLarge("x")), 2),
            "HTTP 500": (FakeTransport(reply(500)), 1),
            "HTTP 404": (FakeTransport(good, reply(404)), 2),
            "redirection": (FakeTransport(reply(302, Location="https://example.com/x")), 1),
            "empreinte": (FakeTransport(json_reply({"autre": "1"})), 1),
            "JSON": (FakeTransport(good, reply(200, "<html></html>", Content_Type="text/html")), 2),
        }
        for text, (transport, calls) in cases.items():
            with self.subTest(text):
                self.assert_failed(transport, text, calls)
                self.later += DAY

    def test_hash_that_could_change_the_address_is_refused(self) -> None:
        for digest in ("../../x", "a/b", "", "a b", "x" * 200, 12, None, "a?b=1", "a.b@c"):
            with self.subTest(digest=digest):
                self.assert_failed(FakeTransport(json_reply({"support-cards": digest})), "empreinte", 1)
                self.later += DAY

    def test_changed_format(self) -> None:
        for data in ({}, [], [1, 2], [{"id": 30901}], [{"support_id": 30901, "event_skills": {"a": 1}}],
                     [{"support_id": 30901, "event_skills": [[290001]]}], [{"support_id": 30901}],
                     [{"support_id": 88888, "event_skills": [77777]}],
                     [{"support_id": 2 ** 70, "event_skills": [2 ** 70]}],
                     [{"support_id": True, "event_skills": [True]}],
                     [{"support_id": 30901, "event_skills": [290001], "event_skills_en": {}}],
                     [{"support_id": 30901, "event_skills": "x", "event_skills_en": [290001]}]):
            with self.subTest(data=data):
                self.assert_failed(gametora(data, "cccc3333"), "format", 2)
                self.later += DAY

    def test_partial_change_of_format(self) -> None:
        # Relevé précédent : 5 couples lus. Champ renommé sur presque toutes les cartes : 2 couples lus.
        cards = [{"support_id": 30901, "event_skills": [290001, 290005]},
                 {"support_id": 30902, "skills_v2": [290002]}, {"support_id": 39999, "skills_v2": [290001]}]
        self.assert_failed(gametora(cards, "eeee5555"), "format", 2)
        self.later += DAY
        cards[1]["event_skills"] = [290002]     # 3 sur 5 : au-dessus de la moitié
        self.assertEqual(self.check(gametora(cards, "eeee5555"), self.later)["status"], "ok")

    def test_database_error_while_replacing(self) -> None:
        with mock.patch.object(event_skills, "_replace", side_effect=sqlite3.OperationalError("secret interne")):
            with self.assertLogs("paddock.ref", "ERROR"):
                self.assert_failed(gametora(digest="bbbb2222"), "base", 2)
        self.assertNotIn("secret", event_skills.state(self.conn())["last_error"])
        self.assertEqual(self.rows("SELECT kind FROM watch_alerts"), [("event_skills_failed",)])
        self.assertEqual(self.rows("SELECT COUNT(*) FROM outbound_calls"), [(4,)])
        self.assertEqual(self.check(FakeTransport(), self.later + timedelta(hours=2))["status"], "deferred")

    def test_too_deep_json_is_an_error(self) -> None:
        deep = reply(200, "[" * 200_000, Content_Type="application/json")
        self.assert_failed(FakeTransport(manifest("dddd4444"), deep), "JSON", 2)

    def test_alert_once_per_failure_streak(self) -> None:
        def alerts() -> list[tuple]:
            return self.rows("SELECT kind FROM watch_alerts")
        sent = FakeTransport(reply(200))
        settings = WatchSettings(notify_url="https://ntfy.example/x")
        out = self.check(FakeTransport(reply(500)), self.later, notify_transport=sent, watch_settings=settings)
        self.assertIsNotNone(out["alert_id"])
        self.assertEqual((alerts(), len(sent.calls)), ([("event_skills_failed",)], 1))
        self.check(FakeTransport(reply(500)), self.later + 7 * DAY)
        self.assertEqual(len(alerts()), 1)
        self.assertEqual(self.check(FakeTransport(manifest()), self.later + 14 * DAY)["status"], "unchanged")
        self.assertIsNone(event_skills.state(self.conn())["last_error"])
        self.check(FakeTransport(reply(500)), self.later + 21 * DAY)
        self.assertEqual(len(alerts()), 2)


class ScheduleTest(EventSkillsTestCase):
    def test_one_real_read_per_day_even_after_a_failure(self) -> None:
        self.check(FakeTransport(reply(500)))
        for later in (timedelta(minutes=5), timedelta(hours=23, minutes=59)):
            out = self.check(FakeTransport(), NOW + later)
            self.assertEqual(out["status"], "deferred")
            self.assertIn("24 h", out["message"])
        self.assertEqual(self.check(gametora(), NOW + DAY)["status"], "ok")

    def test_one_hour_when_nothing_answered(self) -> None:
        self.check(FakeTransport(http.TransportError("x")))
        out = self.check(FakeTransport(), NOW + timedelta(minutes=59))
        self.assertEqual(out["status"], "deferred")
        self.assertIn("pas répondu", out["message"])
        # Le manifeste répond, pas les données : GameTora a été joint, 24 h.
        later = NOW + timedelta(hours=1)
        self.assertEqual(self.check(FakeTransport(manifest(), http.TransportError("x")), later)["status"], "error")
        self.assertEqual(self.check(FakeTransport(), later + timedelta(hours=2))["status"], "deferred")

    def test_one_early_try_after_a_format_failure_and_a_new_reader(self) -> None:
        self.enable()
        broken = FakeTransport(json_reply({"autre": "1"}))
        self.check(broken)
        soon = NOW + timedelta(minutes=5)
        self.assertEqual(self.check(FakeTransport(), soon)["status"], "deferred")
        with mock.patch.object(event_skills, "READER_VERSION", event_skills.READER_VERSION + 1):
            self.assertEqual(self.check(FakeTransport(json_reply({"autre": "1"})), soon, manual=False)["status"],
                             "error")
            # L'essai anticipé est consommé, quel que soit son résultat.
            self.assertEqual(self.check(FakeTransport(), soon + timedelta(minutes=5))["status"], "deferred")
        # Un processus resté à l'ancienne version ne rouvre pas l'essai.
        self.assertEqual(self.check(FakeTransport(), soon + timedelta(minutes=6))["status"], "deferred")

    def test_new_reader_gives_no_early_try_after_other_outcomes(self) -> None:
        for answers in ([reply(500)], [reply(302)], [manifest(), json_reply(CARDS)],
                        [reply(429, Retry_After="7200")]):
            with self.subTest(status=answers[0].status, calls=len(answers)):
                with db.transaction(self.db_path) as conn:
                    conn.execute("DELETE FROM watch_schedule")
                self.check(FakeTransport(*answers))
                with mock.patch.object(event_skills, "READER_VERSION", event_skills.READER_VERSION + 1):
                    self.assertEqual(self.check(FakeTransport(), NOW + timedelta(hours=1))["status"], "deferred")

    def test_early_try_is_reserved_in_base_for_every_process(self) -> None:
        self.check(FakeTransport(json_reply({})))
        results: list[str] = []
        transport = gametora()
        with mock.patch.object(event_skills, "READER_VERSION", event_skills.READER_VERSION + 1):
            def run() -> None:     # sans le verrou du processus
                conn = db.connect(self.db_path)
                try:
                    results.append(event_skills._check(conn, transport, NOW + timedelta(minutes=1), True, None,
                                                       WatchSettings())["status"])
                finally:
                    conn.close()
            threads = [threading.Thread(target=run) for _ in range(6)]
            for t in threads:
                t.start()
            for t in threads:
                t.join()
        self.assertEqual(sorted(results), ["deferred"] * 5 + ["ok"])

    def test_retry_after_is_respected(self) -> None:
        self.check(FakeTransport(reply(429, Retry_After="172800")))
        self.assertEqual(self.check(FakeTransport(), NOW + DAY)["status"], "deferred")
        self.assertEqual(self.check(gametora(), NOW + 2 * DAY)["status"], "ok")

    def test_automatic_read_only_when_enabled_and_due(self) -> None:
        self.assertEqual(self.check(FakeTransport(), manual=False)["status"], "disabled")
        self.enable()
        self.assertEqual(self.check(gametora(), manual=False)["status"], "ok")
        self.assertEqual(self.check(FakeTransport(), NOW + 6 * DAY, manual=False)["status"], "not_due")
        self.assertEqual(self.check(FakeTransport(manifest()), NOW + 7 * DAY, manual=False)["status"], "unchanged")

    def test_next_read_is_reserved_before_the_call(self) -> None:
        def dying(*_args: Any) -> http.Response:
            raise KeyboardInterrupt
        with self.assertRaises(KeyboardInterrupt):
            event_skills.check(self.db_path, dying, NOW, manual=True)
        self.assertEqual(self.check(FakeTransport(), NOW + timedelta(hours=1))["status"], "deferred")

    def test_simultaneous_clicks_make_one_read(self) -> None:
        results: list[str] = []
        transport = gametora()
        threads = [threading.Thread(target=lambda: results.append(self.check(transport)["status"]))
                   for _ in range(4)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.assertEqual(sorted(results), ["deferred", "deferred", "deferred", "ok"])

    def test_read_runs_with_the_reference_documents(self) -> None:
        with mock.patch.object(event_skills, "TRANSPORT", gametora()) as transport:
            fetch._cycle(self.db_path, None, None)
            self.assertEqual(transport.calls, [])       # coupé par défaut
            self.enable()
            fetch._cycle(self.db_path, None, None)
            self.assertEqual(len(transport.calls), 2)
        self.assertEqual(self.pairs(), KEPT)

    def test_failure_of_the_read_does_not_stop_the_documents(self) -> None:
        with mock.patch.object(event_skills, "check", side_effect=RuntimeError("panne")), \
                mock.patch.object(fetch, "check_due") as documents:
            with self.assertLogs("paddock.knowledge", "ERROR"):
                fetch._cycle(self.db_path, None, None)
        documents.assert_called_once()


class TransportTest(unittest.TestCase):
    def test_real_transport_is_bounded(self) -> None:
        with mock.patch.object(fetch, "bounded_transport") as bounded:
            event_skills.gametora_transport("GET", event_skills.MANIFEST_URL, {}, None, 5.0)
        self.assertEqual(bounded.call_args.kwargs, {"max_bytes": 5 * 1024 * 1024})


class ReadTest(EventSkillsTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.conn_ = db.connect(self.db_path)
        self.addCleanup(self.conn_.close)
        self.ctx = ToolContext(conn=self.conn_, account_id=self.account_id)

    def test_never_read_is_said(self) -> None:
        block = KINDS["support_card"].get(self.ctx, 30901)["event_skills"]
        self.assertEqual((block["state"], block["state_label"]), ("not_fetched", "non renseigné"))
        self.assertIsNone(block["skills"])
        self.assertIsNone(block["read_at"])
        source = KINDS["skill"].get(self.ctx, 290005)["event_from"]
        self.assertEqual((source["state"], source["cards"]), ("not_fetched", None))

    def test_support_card_block(self) -> None:
        self.check(gametora())
        block = KINDS["support_card"].get(self.ctx, 30901)["event_skills"]
        self.assertEqual((block["state"], block["source"], block["status"]), ("fetched", "GameTora", "guide"))
        self.assertEqual((block["read_at"], block["checked_at"]), (http.iso(NOW), http.iso(NOW)))
        self.assertEqual(block["source_field"], "event_skills")
        self.assertEqual(block["skills"][0], {"skill_id": 290001, "name": "Front Push", "rarity": 1,
                                              "need_skill_point": 180, "compatible": True, "conflicts": []})
        self.assertEqual([s["skill_id"] for s in block["skills"]], [290001, 290005])
        self.assertEqual(KINDS["support_card"].get(self.ctx, 30902)["event_skills"]["source_field"],
                         "event_skills_en")

    def test_card_without_event_skill_differs_from_never_read(self) -> None:
        self.check(gametora([{"support_id": 30901, "event_skills": [290001]}]))
        block = KINDS["support_card"].get(self.ctx, 30902)["event_skills"]
        self.assertEqual((block["state"], block["skills"], block["source_field"]), ("fetched", [], None))

    def test_compatibility_follows_the_rule_of_hints(self) -> None:
        self.check(gametora())
        found = queries.support_card_event_skills(self.conn_, 30901, style=2, distance=3, surface=1)
        self.assertEqual((found["total"], found["compatible"]), (2, 1))
        dirt = found["skills"][1]
        self.assertEqual((dirt["skill_id"], dirt["compatible"], dirt["conflicts"]),
                         (290005, False, ["ground_type==2"]))

    def test_skill_block_and_retired_objects(self) -> None:
        self.check(gametora())
        block = KINDS["skill"].get(self.ctx, 290005)["event_from"]
        self.assertEqual([(c["id"], c["name"]) for c in block["cards"]], [(30901, "[Test Card] Beta Comet")])
        self.assertEqual(KINDS["skill"].get(self.ctx, 290003)["event_from"]["cards"], [])
        with db.transaction(self.db_path) as conn:
            conn.execute("UPDATE ref_support_cards SET retired_at = '2026-12-24T00:00:00Z' WHERE id = 30901")
        self.assertEqual(KINDS["skill"].get(self.ctx, 290005)["event_from"]["cards"], [])


if __name__ == "__main__":
    unittest.main()
