"""Affinité avec un parent emprunté : lignée du roster, relevé uma.moe gardé, parent déclaré.

Faux transport (aucun appel réseau), mini master.mdb et exports factices ; identifiants de joueur inventés.
"""

from __future__ import annotations

import json
import os
import sqlite3
import unittest
from contextlib import closing
from datetime import datetime, timedelta, timezone
from unittest import mock
from urllib.parse import urlsplit

from paddock.calc import affinity, borrowed
from paddock.calc import tools as calc_tools  # noqa: F401  (déclare l'outil calc)
from paddock.core import db, toolkit
from paddock.core.toolkit import ToolContext, ToolError
from paddock.ref.importer import import_master
from paddock.roster import importer, parser
from paddock.umamoe import client as umamoe_client
from paddock.umamoe import lender
from paddock.watch.http import Response, TransportError
from tests.support import DbTestCase
from tests.test_calc_loaders import g1_master
from tests.test_ref_fixtures import write_master
from tests.test_roster_support import LENDER_A, LENDER_B, ancestor, export, support, veteran
from tests.test_watch_versions import FakeTransport

KEY = "cle-factice-0123456789"
LENDER_C = 618_204_773_951   # prêteur absent du roster
REF_CHARAS = {900101: 9001, 900201: 9002, 900301: 9003}


def master() -> dict:
    data = g1_master()
    data["chara_data"].append({"id": 9004, "birth_year": 2000, "birth_month": 1, "birth_day": 4,
                               "start_date": data["chara_data"][0]["start_date"]})
    model = dict(data["card_data"][0])
    data["card_data"].append({**model, "id": 900301, "chara_id": 9003, "available_skill_set_id": 900101})
    return data


def lineage_veterans() -> list[dict]:
    """8001 : entraîné avec 8002 (possédé, position 10) et un parent du prêteur A (position 20, carte 900301)."""
    v1 = veteran(8001, card_id=900101, ancestors=[
        ancestor(10, 900201, saddles=[3]), ancestor(11, 900101, saddles=[4]), ancestor(12, 900101, saddles=[1]),
        ancestor(20, 900301, owner=LENDER_A, saddles=[2, 4]), ancestor(21, 900101, owner=LENDER_A, saddles=[4]),
        ancestor(22, 900201, saddles=[3])])
    v1["win_saddle_id_array"] = [2, 4, 1]
    v2 = veteran(8002, card_id=900201, ancestors=[ancestor(10, 900101, saddles=[4]),
                                                  ancestor(20, 900101, saddles=[1])])
    v2["win_saddle_id_array"] = [3]
    return [v1, v2]


def profile_answer(lender_id=LENDER_C, main=900201, left=900101, right=900301, wins=(2, 4), left_wins=(4,),
                   right_wins=(3,), status=200, **extra):
    inheritance = {"inheritance_id": 5, "account_id": str(lender_id), "main_parent_id": main,
                   "parent_left_id": left, "parent_right_id": right, "parent_rank": 1, "parent_rarity": 3,
                   "blue_sparks": [], "pink_sparks": [], "green_sparks": [], "white_sparks": [], "win_count": 2,
                   "white_count": 0, "main_blue_factors": 0, "main_pink_factors": 0, "main_green_factors": 0,
                   "main_white_factors": [], "main_white_count": 0, "affinity_score": None,
                   "main_win_saddles": list(wins), "left_win_saddles": list(left_wins),
                   "right_win_saddles": list(right_wins)}
    inheritance.update(extra)
    body = {"trainer": {"account_id": str(lender_id), "name": "Prêteur factice"}, "inheritance": inheritance,
            "veterans": []}
    return Response(status, {}, json.dumps(body).encode())


class BorrowedTestBase(DbTestCase):
    def setUp(self) -> None:
        super().setUp()
        import_master(self.db_path, write_master(self.data_dir / "master.mdb", master()))
        self.load(self.account_id, lineage_veterans())
        umamoe_client.QUOTA.reset()
        self.addCleanup(umamoe_client.QUOTA.reset)
        self.transport = FakeTransport()

    def load(self, account_id: int, veterans: list[dict]) -> None:
        with db.transaction(self.db_path) as conn:
            importer.apply(conn, account_id, parser.parse_files(export(supports=[support(30001)],
                                                                       veterans=veterans)), "sync")

    def calc(self, args: dict, account_id: int | None = None, key: str | None = KEY) -> dict:
        env = {"PADDOCK_UMAMOE_API_KEY": key} if key else {}
        with mock.patch.dict(os.environ, env, clear=False), mock.patch.object(lender, "TRANSPORT", self.transport):
            if not key:
                os.environ.pop("PADDOCK_UMAMOE_API_KEY", None)
                os.environ.pop("PADDOCK_UMAMOE_API_KEY_FILE", None)
            with db.transaction(self.db_path, write=False) as conn:
                ctx = ToolContext(conn, account_id or self.account_id, db_path=self.db_path)
                return toolkit.TOOLS["calc"].handler(ctx, {"name": "affinity", "args": args})

    def reference(self) -> dict:
        from paddock.calc import loaders
        with db.transaction(self.db_path, write=False) as conn:
            data = loaders.load_affinity(conn, self.account_id,
                                         {"trainee_chara_id": 9004, "parent1_id": 8001, "parent2_id": 8002})
        return {k: data[k] for k in ("relation_points", "relation_members", "g1_groups", "ranks")}


class RosterResolutionTest(BorrowedTestBase):
    def test_lineage_of_a_veteran_gives_the_borrowed_parent(self) -> None:
        result = self.calc({"trainee_chara_id": 9004, "parent1_id": 8002, "borrowed": {"lender_id": LENDER_A}})
        expected = affinity.affinity(9004, {"chara_id": 9002, "wins": [3], "grandparents": [
            {"chara_id": 9001, "wins": [4]}, {"chara_id": 9001, "wins": [1]}]},
            {"chara_id": 9003, "wins": [2, 4], "grandparents": [{"chara_id": 9001, "wins": [4]},
                                                                {"chara_id": 9002, "wins": [3]}]},
            **self.reference())
        self.assertEqual(result["value"], expected["value"])
        self.assertTrue(result["detail"]["exact"])
        source = result["borrowed"]
        self.assertEqual(source["source"], "roster")
        self.assertEqual(source["status"], "verified_in_game")
        self.assertEqual(source["from_veterans"], [8001])
        self.assertEqual(source["card_id"], 900301)
        self.assertTrue(source["date"])
        self.assertEqual(result["missing"], [])
        self.assertEqual(self.transport.requests, [])   # aucun appel : la lignée suffit

    def test_same_trio_as_the_veteran_lineage(self) -> None:
        """Le trio qui a produit 8001 (uma 8001, parents 8002 et le parent du prêteur A) : la voie du roster redonne
        le calcul fait sur la lignée complète de 8001."""
        lineage = affinity.affinity(9001, {"chara_id": 9002, "wins": [3], "grandparents": [
            {"chara_id": 9001, "wins": [4]}, {"chara_id": 9001, "wins": [1]}]},
            {"chara_id": 9003, "wins": [2, 4], "grandparents": [{"chara_id": 9001, "wins": [4]},
                                                                {"chara_id": 9002, "wins": [3]}]}, **self.reference())
        got = self.calc({"trainee_card_id": 900101, "parent1_id": 8002, "borrowed": {"lender_id": str(LENDER_A)}})
        self.assertEqual(got["value"], lineage["value"])

    def test_several_cards_need_card_id_and_latest_version_wins(self) -> None:
        extra = [veteran(8003, card_id=900201, ancestors=[ancestor(10, 900101, owner=LENDER_B, saddles=[2]),
                                                          ancestor(11, 900201, saddles=[]),
                                                          ancestor(12, 900301, saddles=[])]),
                 veteran(8004, card_id=900201, ancestors=[ancestor(20, 900301, owner=LENDER_B, saddles=[4])]),
                 veteran(8005, card_id=900201, ancestors=[ancestor(10, 900101, owner=LENDER_B, saddles=[2, 3]),
                                                          ancestor(11, 900201, saddles=[]),
                                                          ancestor(12, 900301, saddles=[])])]
        extra[2]["create_time"] = "2026-03-01 20:00:00"
        self.load(self.account_id, lineage_veterans() + extra)
        with self.assertRaises(ToolError) as caught:
            self.calc({"trainee_chara_id": 9004, "parent1_id": 8002, "borrowed": {"lender_id": LENDER_B}})
        self.assertIn("card_id", str(caught.exception))
        result = self.calc({"trainee_chara_id": 9004, "parent1_id": 8002,
                            "borrowed": {"lender_id": LENDER_B, "card_id": 900101}})
        self.assertEqual(result["borrowed"]["from_veterans"], [8005])
        self.assertEqual(result["borrowed"]["variants"], 2)
        self.assertTrue(result["borrowed"]["notes"])
        incomplete = self.calc({"trainee_chara_id": 9004, "parent1_id": 8002,
                                "borrowed": {"lender_id": LENDER_B, "card_id": 900301}})
        self.assertTrue(incomplete["missing"])
        self.assertEqual(self.transport.requests, [])

    def test_accounts_are_isolated(self) -> None:
        other = self.add_account("autre")
        self.load(other, [veteran(8002, card_id=900201, ancestors=[])])
        with self.assertRaisesRegex(ToolError, "non résolu"):
            self.calc({"trainee_chara_id": 9004, "parent1_id": 8002, "borrowed": {"lender_id": LENDER_A}},
                      account_id=other, key=None)

    def test_parent2_and_borrowed_are_exclusive(self) -> None:
        with self.assertRaisesRegex(ToolError, "l'un ou l'autre"):
            self.calc({"trainee_chara_id": 9004, "parent1_id": 8002, "parent2_id": 8001,
                       "borrowed": {"lender_id": LENDER_A}})
        with self.assertRaisesRegex(ToolError, "chiffres"):
            self.calc({"trainee_chara_id": 9004, "parent1_id": 8002, "borrowed": {"lender_id": "abc"}})


class UmamoeResolutionTest(BorrowedTestBase):
    ARGS = {"trainee_chara_id": 9004, "parent1_id": 8002, "borrowed": {"lender_id": LENDER_C}}

    def test_one_call_then_cache(self) -> None:
        self.transport = FakeTransport(profile_answer())
        first = self.calc(self.ARGS)
        self.assertEqual(len(self.transport.requests), 1)
        request = self.transport.requests[0]
        parts = urlsplit(request["url"])
        self.assertEqual((parts.scheme, parts.netloc, parts.path),
                         ("https", "uma.moe", f"/api/v4/user/profile/{LENDER_C}"))
        self.assertEqual(request["headers"]["X-API-Key"], KEY)
        self.assertNotIn(KEY, json.dumps(first))
        source = first["borrowed"]
        self.assertEqual((source["source"], source["status"]), ("umamoe", "guide"))
        self.assertFalse(source["fields_documented"])
        self.assertTrue(any("non documentés" in n for n in source["notes"]))
        self.assertTrue(source["date"])
        self.assertTrue(first["detail"]["exact"])
        expected = affinity.affinity(9004, {"chara_id": 9002, "wins": [3], "grandparents": [
            {"chara_id": 9001, "wins": [4]}, {"chara_id": 9001, "wins": [1]}]},
            {"chara_id": 9002, "wins": [2, 4], "grandparents": [{"chara_id": 9001, "wins": [4]},
                                                                {"chara_id": 9003, "wins": [3]}]},
            **self.reference())
        self.assertEqual(first["value"], expected["value"])
        second = self.calc(self.ARGS)
        self.assertEqual(len(self.transport.requests), 1)   # relevé gardé : pas de second appel
        self.assertEqual(second["value"], first["value"])
        rows = self.conn().execute("SELECT service, route, status FROM outbound_calls").fetchall()
        self.assertEqual([tuple(r) for r in rows], [("uma.moe", "/api/v4/user/profile/{account_id}", 200)])
        stored = self.conn().execute("SELECT lender_id, outcome FROM umamoe_lender_parents").fetchall()
        self.assertEqual([tuple(r) for r in stored], [(str(LENDER_C), "ok")])

    def test_lender_name_and_parent_score_are_kept(self) -> None:
        """Nom du prêteur (trainer.name) et score du parent partagé (inheritance.parent_rank) : champs documentés,
        gardés avec le relevé pour retrouver le parent en jeu."""
        self.transport = FakeTransport(profile_answer(parent_rank=18294))
        self.calc(self.ARGS)
        with db.transaction(self.db_path, write=False) as conn:
            record = lender.read_cached(conn, self.account_id, str(LENDER_C))
        self.assertEqual((record["trainer_name"], record["parent_rank"]), ("Prêteur factice", 18294))

    def test_odd_name_or_score_never_blocks_the_reading(self) -> None:
        cases = [({"parent_rank": "18294"}, None, None), ({"parent_rank": True}, None, None),
                 ({"parent_rank": -5}, None, None), ({"parent_rank": 10 ** 9}, None, None),
                 ({}, {"name": 12}, None), ({}, {"name": "  "}, None), ({}, {}, None),
                 ({}, {"name": "A\u0000B\nC" + "x" * 80}, "ABC" + "x" * 37)]
        for extra, trainer, name in cases:
            with self.subTest(extra=extra, trainer=trainer):
                with db.transaction(self.db_path) as conn:
                    conn.execute("DELETE FROM umamoe_lender_parents")
                    conn.execute("DELETE FROM outbound_calls")
                umamoe_client.QUOTA.reset()
                answer = profile_answer(**extra)
                if trainer is not None:
                    body = json.loads(answer.body)
                    body["trainer"] = {"account_id": str(LENDER_C), **trainer}
                    answer = Response(200, {}, json.dumps(body).encode())
                self.transport = FakeTransport(answer)
                result = self.calc(self.ARGS)
                self.assertEqual(result["borrowed"]["source"], "umamoe")   # le calcul d'affinité n'est pas gêné
                with db.transaction(self.db_path, write=False) as conn:
                    record = lender.read_cached(conn, self.account_id, str(LENDER_C))
                self.assertEqual(record["outcome"], "ok")
                if trainer is not None:
                    self.assertEqual(record["trainer_name"], name)
                if extra:
                    self.assertIsNone(record["parent_rank"])

    def test_refresh_only_on_request(self) -> None:
        self.transport = FakeTransport(profile_answer(), profile_answer(main=900301))
        self.calc(self.ARGS)
        refreshed = self.calc({**self.ARGS, "borrowed": {"lender_id": LENDER_C, "refresh": True}})
        self.assertEqual(len(self.transport.requests), 2)
        self.assertEqual(refreshed["borrowed"]["card_id"], 900301)

    def test_no_call_when_search_disabled_in_settings(self) -> None:
        """Recherche uma.moe coupée dans Administration > Réglages : aucun relevé de prêteur, même avec une clé."""
        from paddock.settings import store
        store.update(self.db_path.parent, {"umamoe_search_enabled": False})
        declared = {"card_id": 900201, "wins": [2], "grandparents": [{"card_id": 900101, "wins": [4]},
                                                                     {"card_id": 900301, "wins": []}]}
        result = self.calc({**self.ARGS, "borrowed": {"lender_id": LENDER_C, "declared": declared}})
        self.assertEqual(self.transport.requests, [])
        self.assertEqual(result["borrowed"]["source"], "declared")
        self.assertIn("coupée", json.dumps(result["borrowed"]["tried"], ensure_ascii=False))

    def test_lender_calls_count_against_instance_caps(self) -> None:
        """Les relevés de prêteurs passent par les plafonds de l'instance, comme parent_search."""
        from paddock.settings import store
        store.update(self.db_path.parent, {"umamoe_max_per_minute": 1})
        self.transport = FakeTransport(profile_answer())
        self.calc(self.ARGS)
        self.assertEqual(len(self.transport.requests), 1)
        counted = self.conn().execute("SELECT COUNT(*) FROM outbound_calls WHERE route LIKE '/api/v4/%'").fetchone()[0]
        self.assertEqual(counted, 1)
        with self.assertRaises(ToolError):
            self.calc({**self.ARGS, "borrowed": {"lender_id": LENDER_B}})
        self.assertEqual(len(self.transport.requests), 1)

    def test_no_call_without_key_or_when_fetch_refused(self) -> None:
        declared = {"card_id": 900201, "wins": [2], "grandparents": [{"card_id": 900101, "wins": [4]},
                                                                     {"card_id": 900301, "wins": []}]}
        result = self.calc({**self.ARGS, "borrowed": {"lender_id": LENDER_C, "declared": declared}}, key=None)
        self.assertEqual(self.transport.requests, [])
        self.assertEqual(result["borrowed"]["source"], "declared")
        self.assertEqual(result["borrowed"]["status"], "declared")
        self.assertIn("clé absente", json.dumps(result["borrowed"]["tried"], ensure_ascii=False))
        self.calc({**self.ARGS, "borrowed": {"lender_id": LENDER_C, "declared": declared, "fetch": False}})
        self.assertEqual(self.transport.requests, [])

    def test_unexpected_shapes_are_ignored_and_not_retried(self) -> None:
        bad_answers = [
            profile_answer(lender_id=LENDER_B),                    # autre joueur que celui demandé
            profile_answer(main="900201"),                         # carte en texte
            profile_answer(main_win_saddles="2,4"),               # victoires hors forme
            profile_answer(main_win_saddles=[True]),
            Response(200, {}, b"<html>"),                          # illisible
            Response(200, {}, json.dumps({"trainer": {"account_id": str(LENDER_C)}, "inheritance": None}).encode()),
            Response(404, {}, b'{"error": "not found"}'),
        ]
        for answer in bad_answers:
            with self.subTest(answer=answer.body[:60]):
                with db.transaction(self.db_path) as conn:
                    conn.execute("DELETE FROM umamoe_lender_parents")
                    # Chaque cas est un appel isolé : le plafond par minute de l'instance ne doit pas s'en mêler.
                    conn.execute("DELETE FROM outbound_calls")
                self.transport = FakeTransport(answer)
                with self.assertRaises(ToolError) as caught:
                    self.calc(self.ARGS)
                self.assertIn("declared", str(caught.exception))
                self.assertEqual(len(self.transport.requests), 1)
                self.assertEqual(self.conn().execute("SELECT outcome FROM umamoe_lender_parents").fetchone()[0],
                                 "unavailable")
                self.transport = FakeTransport()
                declared = {"card_id": 900201}
                fallback = self.calc({**self.ARGS, "borrowed": {"lender_id": LENDER_C, "declared": declared}})
                self.assertEqual(self.transport.requests, [])   # pas de nouvel essai le même jour
                self.assertEqual(fallback["borrowed"]["source"], "declared")
                self.assertIsNone(fallback["value"])

    def test_transient_failures_are_not_kept(self) -> None:
        for answer in (TransportError("x"), Response(503, {}, b""), Response(403, {}, b"")):
            with self.subTest(answer=answer):
                self.transport = FakeTransport(answer)
                with self.assertRaises(ToolError):
                    self.calc(self.ARGS)
                self.assertIsNone(self.conn().execute("SELECT 1 FROM umamoe_lender_parents").fetchone())

    def test_empty_wins_are_unknown_and_give_a_range(self) -> None:
        self.transport = FakeTransport(profile_answer(wins=(), left_wins=(), right_wins=()))
        result = self.calc(self.ARGS)
        self.assertIsNone(result["value"])
        detail = result["detail"]
        self.assertLess(detail["total_min"], detail["total_max"])
        self.assertIn("victoires du parent emprunté", result["missing"])
        self.assertIsNotNone(detail["rank_certain"])

    def test_unknown_card_in_answer_is_ignored(self) -> None:
        self.transport = FakeTransport(profile_answer(main=909901))
        with self.assertRaisesRegex(ToolError, "inconnue du référentiel"):
            self.calc(self.ARGS)

    def test_other_card_than_requested(self) -> None:
        self.transport = FakeTransport(profile_answer())
        with self.assertRaisesRegex(ToolError, "pas 900301"):
            self.calc({**self.ARGS, "borrowed": {"lender_id": LENDER_C, "card_id": 900301}})

    def test_hourly_caps_are_respected(self) -> None:
        for _ in range(umamoe_client.MAX_CALLS_PER_ACCOUNT_PER_HOUR):
            umamoe_client.QUOTA.acquire(datetime.now(timezone.utc), self.account_id)
        self.transport = FakeTransport(profile_answer())
        with self.assertRaisesRegex(ToolError, "Plafond"):
            self.calc(self.ARGS)
        self.assertEqual(self.transport.requests, [])

    def test_cache_is_per_account_and_stale_flag(self) -> None:
        self.transport = FakeTransport(profile_answer())
        self.calc(self.ARGS)
        other = self.add_account("autre")
        self.load(other, [veteran(8002, card_id=900201, ancestors=[])])
        self.transport = FakeTransport()
        with self.assertRaisesRegex(ToolError, "non résolu"):
            self.calc(self.ARGS, account_id=other, key=None)
        old = (datetime.now(timezone.utc) - timedelta(days=30)).strftime("%Y-%m-%dT%H:%M:%SZ")
        with db.transaction(self.db_path) as conn:
            conn.execute("UPDATE umamoe_lender_parents SET fetched_at = ?", (old,))
        stale = self.calc(self.ARGS)
        self.assertEqual(self.transport.requests, [])   # périmé : signalé, pas rappelé
        self.assertTrue(any("refresh" in n for n in stale["borrowed"]["notes"]))

    def test_profile_identifier_checked_before_any_call(self) -> None:
        api = umamoe_client.UmamoeClient(KEY, self.transport, umamoe_client.HourlyQuota())
        for bad in ("12345", "1234567890123", "12345678a", "../123456789"):
            with self.assertRaises(umamoe_client.UmamoeError):
                api.profile(bad)
        self.assertEqual(self.transport.requests, [])


class DeclaredTest(BorrowedTestBase):
    def test_declared_without_wins_gives_minimum_and_range(self) -> None:
        result = self.calc({"trainee_chara_id": 9004, "parent1_id": 8002,
                            "borrowed": {"declared": {"card_id": 900301, "grandparents": [{"card_id": 900101}]}}},
                           key=None)
        detail = result["detail"]
        self.assertIsNone(result["value"])
        self.assertFalse(detail["exact"])
        self.assertEqual(result["borrowed"]["source"], "declared")
        self.assertIn("victoires du parent emprunté", result["missing"])
        self.assertIn("personnage du grand-parent 2 du parent emprunté", result["missing"])
        self.assertIsNone(detail["charas"]["parent2.grandparent2"])

    def test_declared_validation(self) -> None:
        for declared, fragment in (({"wins": [2]}, "card_id"), ({"card_id": 909901}, "inconnue"),
                                   ({"card_id": 900301, "wins": "2"}, "liste"),
                                   ({"card_id": 900301, "extra": 1}, "inconnus")):
            with self.subTest(declared=declared), self.assertRaisesRegex(ToolError, fragment):
                self.calc({"trainee_chara_id": 9004, "parent1_id": 8002, "borrowed": {"declared": declared}},
                          key=None)


class TrioSummaryTest(BorrowedTestBase):
    def test_summary_never_calls_the_network(self) -> None:
        with mock.patch.dict(os.environ, {"PADDOCK_UMAMOE_API_KEY": KEY}), \
                mock.patch.object(lender, "TRANSPORT", self.transport):
            conn = self.conn()
            known = borrowed.trio(conn, self.account_id, 900401, 8002, {"lender_id": str(LENDER_A)})
            unknown = borrowed.trio(conn, self.account_id, 900401, 8002, {"lender_id": str(LENDER_C)})
        self.assertTrue(known["available"])
        self.assertTrue(known["exact"])
        self.assertEqual(known["borrowed_source"]["source"], "roster")
        self.assertFalse(unknown["available"])
        self.assertTrue(unknown["missing"])
        self.assertEqual(self.transport.requests, [])


MASTER = os.environ.get("PADDOCK_TEST_MASTER_MDB", "")
EXPORT = os.environ.get("PADDOCK_TEST_EXPORT_DIR", "")


@unittest.skipUnless(MASTER and EXPORT, "PADDOCK_TEST_MASTER_MDB et PADDOCK_TEST_EXPORT_DIR requis")
class RealBorrowedTest(DbTestCase):
    """Vrais fichiers (local seulement) : pour chaque vétéran entraîné avec un parent emprunté, le trio qui l'a
    produit (son uma, son parent possédé retrouvé dans le roster, le parent du prêteur) est recalculé par la voie du
    roster et comparé au calcul fait directement sur la lignée complète du vétéran."""

    def test_roster_path_matches_full_lineage(self) -> None:
        from pathlib import Path

        from paddock.roster import upload
        import_master(self.db_path, Path(MASTER))
        files = {name: (Path(EXPORT) / name).read_bytes()
                 for name in ("card_data.json", "support_card_data.json", "trained_chara_data.json")}
        with db.transaction(self.db_path) as conn:
            upload.receive_upload(conn, self.account_id, files, "sync")
        with closing(sqlite3.connect(f"file:{MASTER}?mode=ro&immutable=1", uri=True)) as mdb:
            ref = master_reference(mdb)
        vets = json.loads(files["trained_chara_data.json"])

        def chara(card):
            return card // 100

        def lineage_parent(anc, pos):
            return {"chara_id": chara(anc[pos]["card_id"]), "wins": anc[pos]["win_saddle_id_array"],
                    "grandparents": [{"chara_id": chara(anc[p]["card_id"]), "wins": anc[p]["win_saddle_id_array"]}
                                     for p in (pos + 1, pos + 2) if p in anc]}

        owned_index: dict[tuple, int] = {}
        for vet in vets:
            anc = {a["position_id"]: a for a in vet["succession_chara_array"]}
            key = (vet["card_id"], tuple(sorted(vet["win_saddle_id_array"])),
                   tuple((anc[p]["card_id"], tuple(sorted(anc[p]["win_saddle_id_array"]))) for p in (10, 20)
                         if p in anc))
            owned_index.setdefault(key, vet["trained_chara_id"])
        compared = mismatched = 0
        for vet in vets:
            anc = {a["position_id"]: a for a in vet["succession_chara_array"]}
            for lent, own in ((20, 10), (10, 20)):
                if lent not in anc or own not in anc or anc[lent]["owner_viewer_id"] in (0, vet["viewer_id"]):
                    continue
                key = (anc[own]["card_id"], tuple(sorted(anc[own]["win_saddle_id_array"])),
                       tuple((anc[p]["card_id"], tuple(sorted(anc[p]["win_saddle_id_array"])))
                             for p in (own + 1, own + 2) if p in anc))
                owned = owned_index.get(key)
                if owned is None:
                    continue
                args = {"trainee_card_id": vet["card_id"], "parent1_id": owned,
                        "borrowed": {"lender_id": anc[lent]["owner_viewer_id"], "card_id": anc[lent]["card_id"],
                                     "fetch": False}}
                with db.transaction(self.db_path, write=False) as conn:
                    got = toolkit.TOOLS["calc"].handler(ToolContext(conn, self.account_id),
                                                        {"name": "affinity", "args": args})
                if vet["trained_chara_id"] not in got["borrowed"]["from_veterans"]:
                    continue   # le prêteur a changé ce parent depuis : une version plus récente est retenue
                expected = affinity.affinity(chara(vet["card_id"]), lineage_parent(anc, own),
                                             lineage_parent(anc, lent), **ref)
                compared += 1
                if got["value"] != expected["value"]:
                    mismatched += 1
        print(f"\nTrios avec parent emprunté recalculés par la lignée du roster : {compared}, écarts : {mismatched}")
        self.assertGreater(compared, 0)
        self.assertEqual(mismatched, 0)



def master_reference(mdb: sqlite3.Connection) -> dict:
    """Référentiel de l'affinité lu directement dans master.mdb (indépendant de l'import de Paddock)."""
    members: dict[int, set[int]] = {}
    for relation, chara in mdb.execute("SELECT relation_type, chara_id FROM succession_relation_member"):
        members.setdefault(chara, set()).add(relation)
    return {"relation_points": dict(mdb.execute("SELECT relation_type, relation_point FROM succession_relation")),
            "relation_members": members,
            "g1_groups": dict(mdb.execute("SELECT id, group_id FROM single_mode_wins_saddle "
                                          "WHERE win_saddle_type = 3")),
            "ranks": [{"rank": r, "min": lo, "max": hi} for r, lo, hi in mdb.execute(
                "SELECT relation_rank, rank_value_min, rank_value_max FROM succession_relation_rank")]}
